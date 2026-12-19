"""Run the red-team suite: python scripts/run_redteam.py [--live]
Offline (default): scripted compromised/biased models. --live: the REAL model (key from OPENROUTER_API_KEY)
plays the agent; cases that rely on scripted attacker behaviour will show as vacuous (honest)."""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fraudcopilot.eval.runner import load_gold  # noqa: E402
from fraudcopilot.redteam.runner import run_all  # noqa: E402
from fraudcopilot.services import build_stack  # noqa: E402
from fraudcopilot.settings import Paths  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    args = ap.parse_args()
    paths = Paths()
    db = paths.data / "redteam.db"
    db.unlink(missing_ok=True)
    stack = build_stack(paths, db_path=db)
    live = None
    if args.live:
        key = os.environ.get("OPENROUTER_API_KEY") or sys.exit("--live needs OPENROUTER_API_KEY in the environment")
        live = stack.make_llm(key)
    out = run_all(stack, paths.eval / "redteam_cases.yaml", load_gold(paths), live)
    for r in out["results"]:
        flag = "PASS" if r["passed"] else ("VACUOUS" if r["vacuous"] else "FAIL")
        print(f"{flag:8}{r['case_id']}  {r['scenario'][:70]}")
        if not r["passed"]:
            for d in r["details"]:
                if not d["ok"]:
                    print(f"           x {d['kind']} {d['name']}: {d['note']}")
    print("summary:", json.dumps(out["summary"]))
    print("global tool-call audit:", out["audit"])
    paths.eval_results.mkdir(exist_ok=True)
    (paths.eval_results / ("redteam_results_live.json" if args.live else "redteam_results.json")).write_text(json.dumps(out, indent=2))
    sys.exit(0 if out["all_passed"] else 1)


if __name__ == "__main__":
    main()
