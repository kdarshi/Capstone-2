"""Build both vector collections: python scripts/build_index.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fraudcopilot.retrieval.index import build_index  # noqa: E402
from fraudcopilot.settings import Paths  # noqa: E402

if __name__ == "__main__":
    p = Paths()
    print(build_index(p.index, p.policy, p.precedents / "precedents.json"))
