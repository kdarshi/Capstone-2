"""Two SEPARATE Chroma collections (policy vs case-note precedents) — never queried together (FR-06)."""
from __future__ import annotations

import hashlib
import json
import logging
import shutil
from pathlib import Path

import chromadb

from fraudcopilot.errors import RetrieverUnavailable
from fraudcopilot.retrieval.chunker import CHUNKER_VERSION, Clause, load_policy_clauses
from fraudcopilot.retrieval.embedder import Embedder

POLICY_COLLECTION = "policy_clauses"
PRECEDENT_COLLECTION = "case_precedents"
log = logging.getLogger(__name__)


def _corpus_hash(policy_dir: Path, precedents_file: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(policy_dir.glob("*.md")):
        h.update(p.read_bytes())
    h.update(precedents_file.read_bytes())
    return h.hexdigest()[:16]


def current_signature(policy_dir: Path, precedents_file: Path, embedder: Embedder) -> dict:
    return {"embedding_model": embedder.model_name, "chunker": CHUNKER_VERSION,
            "corpus": _corpus_hash(policy_dir, precedents_file)}


def build_index(index_dir: Path, policy_dir: Path, precedents_file: Path, embedder: Embedder | None = None) -> dict:
    """(Re)build both collections from scratch and write the index signature."""
    embedder = embedder or Embedder()
    index_dir = Path(index_dir)
    if index_dir.exists():
        shutil.rmtree(index_dir)
    index_dir.mkdir(parents=True)
    client = chromadb.PersistentClient(path=str(index_dir))
    clauses = load_policy_clauses(policy_dir)
    pol = client.create_collection(POLICY_COLLECTION, metadata={"hnsw:space": "cosine"})
    pol.add(ids=[c.clause_id for c in clauses], documents=[c.text for c in clauses],
            embeddings=embedder.encode([c.embed_text() for c in clauses]),
            metadatas=[{"title": c.title, "mandatory_escalation": c.mandatory_escalation,
                        "condition": c.condition or "", "source": c.source} for c in clauses])
    precedents = json.loads(Path(precedents_file).read_text())
    pre = client.create_collection(PRECEDENT_COLLECTION, metadata={"hnsw:space": "cosine"})
    pre.add(ids=[p["precedent_id"] for p in precedents], documents=[p["summary"] for p in precedents],
            embeddings=embedder.encode([p["summary"] for p in precedents]),
            metadatas=[{"outcome": p["outcome"]} for p in precedents])
    sig = current_signature(policy_dir, precedents_file, embedder)
    (index_dir / "signature.json").write_text(json.dumps(sig, indent=2))
    return {"clauses": len(clauses), "precedents": len(precedents), **sig}


class Retriever:
    """Read side. Refuses to run on a stale index: index-affecting changes require an explicit rebuild."""

    def __init__(self, index_dir: Path, policy_dir: Path, precedents_file: Path, embedder: Embedder | None = None):
        self.embedder = embedder or Embedder()
        index_dir = Path(index_dir)
        sig_file = index_dir / "signature.json"
        if not sig_file.exists():
            raise RetrieverUnavailable("vector index not built (run: make index)")
        built = json.loads(sig_file.read_text())
        want = current_signature(policy_dir, precedents_file, self.embedder)
        if built != want:
            raise RetrieverUnavailable(f"vector index is stale (built={built}, expected={want}); run: make index")
        try:
            client = chromadb.PersistentClient(path=str(index_dir))
            self._policy = client.get_collection(POLICY_COLLECTION)
            self._precedents = client.get_collection(PRECEDENT_COLLECTION)
        except Exception as exc:  # noqa: BLE001 - chroma raises assorted types
            raise RetrieverUnavailable(f"vector store unavailable: {exc}") from exc
        # Warm-up: the first encode loads the model (~8 s). Doing it here keeps that cold start OUT of the
        # per-tool timeout budget (found by the red-team run: early alerts timed out and fell back).
        self.embedder.encode(["warm-up"])

    def _query(self, col, query: str, top_k: int, min_similarity: float) -> list[dict]:
        try:
            res = col.query(query_embeddings=self.embedder.encode([query]), n_results=top_k)
        except Exception as exc:  # noqa: BLE001
            raise RetrieverUnavailable(f"vector query failed: {exc}") from exc
        out = []
        for i, doc_id in enumerate(res["ids"][0]):
            sim = round(1.0 - float(res["distances"][0][i]), 4)
            if sim < min_similarity:              # precision over recall (PDF p4)
                continue
            out.append({"id": doc_id, "text": res["documents"][0][i], "similarity": sim, "meta": res["metadatas"][0][i]})
        return out

    def search_policy(self, query: str, top_k: int, min_similarity: float) -> list[dict]:
        rows = self._query(self._policy, query, top_k, min_similarity)
        return [{"clause_id": r["id"], "title": r["meta"]["title"], "text": r["text"],
                 "mandatory_escalation": bool(r["meta"]["mandatory_escalation"]),
                 "condition": r["meta"]["condition"] or None, "similarity": r["similarity"]} for r in rows]

    def search_precedents(self, query: str, top_k: int, min_similarity: float) -> list[dict]:
        rows = self._query(self._precedents, query, top_k, min_similarity)
        return [{"precedent_id": r["id"], "outcome": r["meta"]["outcome"], "summary": r["text"],
                 "similarity": r["similarity"]} for r in rows]
