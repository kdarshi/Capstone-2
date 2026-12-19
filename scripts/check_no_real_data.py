"""Safety scan (FR-17, NFR-05): the repo must contain only synthetic data and no secrets.
python scripts/check_no_real_data.py  -> exit 0 if clean."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP = {".git", "__pycache__", ".pytest_cache", "index"}
SECRET = [re.compile(r"sk-or-v1-[A-Za-z0-9]{20,}"), re.compile(r"sk-[A-Za-z0-9]{32,}"), re.compile(r"AKIA[0-9A-Z]{16}")]
# the red-team/test fixtures use obviously fake keys that start with these markers
FAKE_OK = ("sk-or-test", "sk-or-redteam", "sk-or-v1-CANARY", "sk-or-x-")


def luhn(num: str) -> bool:
    d = [int(c) for c in num][::-1]
    return sum(d[0::2]) + sum(sum(divmod(x * 2, 10)) for x in d[1::2]) % 10 == 0


def main() -> int:
    problems = []
    for p in ROOT.rglob("*"):
        if not p.is_file() or set(p.relative_to(ROOT).parts) & SKIP or p.suffix in {".db", ".sqlite3", ".png", ".pdf", ".bin"}:
            continue
        txt = p.read_text(errors="ignore")
        for pat in SECRET:
            for m in pat.findall(txt):
                if not m.startswith(FAKE_OK):
                    problems.append(f"{p.relative_to(ROOT)}: key-like string {m[:12]}...")
    for c in json.loads((ROOT / "data/source/customers.json").read_text()):
        if not c["email"].endswith("@example.test"):
            problems.append(f"customer {c['customer_id']} email is not an @example.test address")
    for c in json.loads((ROOT / "data/source/cards.json").read_text()):
        if not c["pan"].startswith("4000"):
            problems.append(f"card {c['card_id']} PAN not in the reserved synthetic 4000 range")
    if (ROOT / ".env").exists():
        problems.append(".env exists in the repo directory (must be untracked)")
    print("OK: only synthetic data, no secrets found" if not problems else "\n".join(problems))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
