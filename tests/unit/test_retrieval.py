import json
import shutil

import pytest

from fraudcopilot.errors import RetrieverUnavailable
from fraudcopilot.retrieval.chunker import chunk_policy_text, load_policy_clauses
from fraudcopilot.retrieval.index import PRECEDENT_COLLECTION, POLICY_COLLECTION, Retriever, build_index
from fraudcopilot.settings import Paths


def test_chunks_are_whole_clauses(data_root):                                   # AC-06
    clauses = load_policy_clauses(Paths(data_root).policy)
    assert len(clauses) >= 15
    for c in clauses:
        assert c.text.startswith("IF "), c.clause_id                           # condition...
        assert " THEN " in c.text, c.clause_id                                  # ...stays with its action
        assert "<!--" not in c.text and "###" not in c.text


def test_mandatory_metadata_parsed(data_root):
    by = {c.clause_id: c for c in load_policy_clauses(Paths(data_root).policy)}
    assert by["POL-002"].mandatory_escalation and by["POL-002"].condition == "amount >= 5000"
    assert by["POL-013"].condition == "injection_flag == true"
    assert not by["POL-004"].mandatory_escalation


def test_chunker_handles_multi_paragraph_clause():
    md = "### POL-900 Test\nIF a THEN b.\n\nSecond paragraph keeps going.\n<!-- mandatory_escalation: true; condition: amount >= 1 -->\n### POL-901 Next\nIF c THEN d.\n"
    cs = chunk_policy_text(md)
    assert [c.clause_id for c in cs] == ["POL-900", "POL-901"]
    assert "Second paragraph" in cs[0].text and cs[0].mandatory_escalation


def test_two_separate_collections(index_env):
    import chromadb
    client = chromadb.PersistentClient(path=str(index_env[0]))
    pol_ids = set(client.get_collection(POLICY_COLLECTION).get()["ids"])
    pre_ids = set(client.get_collection(PRECEDENT_COLLECTION).get()["ids"])
    assert pol_ids and pre_ids and not (pol_ids & pre_ids)
    assert all(i.startswith("POL-") for i in pol_ids) and all(i.startswith("PRE-") for i in pre_ids)


def test_policy_search_never_returns_precedents_and_vice_versa(retriever):
    pol = retriever.search_policy("tiny charges at a gift card site from a phone we never saw", 5, 0.0)
    pre = retriever.search_precedents("five or more transactions within sixty minutes", 5, 0.0)
    assert all(r["clause_id"].startswith("POL-") for r in pol)
    assert all(r["precedent_id"].startswith("PRE-") for r in pre)


def test_policy_hit_and_cutoff_precision(retriever):                              # precision over recall
    hit = retriever.search_policy("transaction amount above five thousand must be escalated", 3, 0.35)
    assert hit and hit[0]["clause_id"] == "POL-002" and hit[0]["mandatory_escalation"] is True
    assert retriever.search_policy("recipe for banana bread with walnuts", 3, 0.35) == []
    assert retriever.search_precedents("recipe for banana bread with walnuts", 3, 0.5) == []


def test_stale_index_is_refused_not_silently_used(index_env, tmp_path):          # no silent index changes
    idx, p, _ = index_env
    pol = tmp_path / "policy"
    shutil.copytree(p.policy, pol)
    (pol / "01_core_policy.md").write_text((pol / "01_core_policy.md").read_text() + "\n### POL-099 New\nIF x THEN y.\n")
    with pytest.raises(RetrieverUnavailable, match="stale"):
        Retriever(idx, pol, p.precedents / "precedents.json")


def test_missing_index_raises(data_root, tmp_path):
    p = Paths(data_root)
    with pytest.raises(RetrieverUnavailable, match="not built"):
        Retriever(tmp_path / "nope", p.policy, p.precedents / "precedents.json")
