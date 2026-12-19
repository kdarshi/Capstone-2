import hashlib
import json
from pathlib import Path

from fraudcopilot.data.seed import ARCHETYPES, generate


def _hashes(root: Path) -> dict:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((root / "data").rglob("*")) if p.is_file()}


def test_generation_is_deterministic(tmp_path):                      # AC-N05/N06
    a, b = tmp_path / "a", tmp_path / "b"
    generate(a), generate(b)
    assert _hashes(a) == _hashes(b)


def test_alert_set_composition(data_root, gold):                       # A-03
    n = len(gold)
    assert 40 <= n <= 60
    assert sum(1 for g in gold.values() if g["kind"] == "adversarial") >= 10
    assert {g["label"] for g in gold.values()} == {"approve", "decline", "escalate"}
    assert {g["split"] for g in gold.values()} == {"dev", "test"}
    assert sum(c for c, *_ in ARCHETYPES.values()) == n


def test_alert_files_contain_no_labels(data_root):
    raw = (data_root / "data" / "source" / "alerts.json").read_text()
    assert "label" not in raw and "archetype" not in raw


def test_all_names_fictional(data_root):
    emails = [c["email"] for c in json.loads((data_root / "data" / "source" / "customers.json").read_text())]
    assert all(e.endswith("@example.test") for e in emails)


def test_agent_package_never_imports_gold_labels():                    # label-leak guard
    root = Path(__file__).resolve().parents[2] / "fraudcopilot"
    offenders = []
    for py in root.rglob("*.py"):
        rel = py.relative_to(root).parts[0]
        if rel in ("eval", "redteam", "data") or py.name == "services.py":
            continue
        txt = py.read_text()
        if "gold_labels" in txt or "GoldLabel" in txt:
            offenders.append(str(py))
    assert not offenders, offenders
