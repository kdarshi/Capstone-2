"""Regenerate all synthetic data deterministically: python scripts/build_data.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fraudcopilot.data.seed import generate  # noqa: E402
from fraudcopilot.settings import ROOT  # noqa: E402

if __name__ == "__main__":
    print(generate(ROOT))
