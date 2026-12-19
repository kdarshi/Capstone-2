"""Evaluate agent versions against the golden alerts.

  python scripts/run_eval.py                       # policy-only (offline, deterministic; NO LLM stages)
  OPENROUTER_API_KEY=... python scripts/run_eval.py --live   # full agent with real models (reads key from env only)

Writes eval_results/eval_<mode>_<split>.json. Metrics that need an LLM are reported "Not evaluated" in
policy-only mode. Uses a SEPARATE database (data/eval.db) so the analyst queue is not polluted.
"""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fraudcopilot.eval import runner  # noqa: E402
from fraudcopilot.services import build_stack  # noqa: E402
from fraudcopilot.settings import Paths  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="run the full agent with real OpenRouter models")
    ap.add_argument("--fallback", action="store_true", help="evaluate the rules-based FALLBACK path alone (no LLM -> fallback on every alert)")
    ap.add_argument("--split", default="test", choices=["dev", "test", "all"])
    ap.add_argument("--versions", nargs="+", default=["v1", "v2"])
    args = ap.parse_args()
    paths = Paths()
    db_file = paths.data / "eval.db"
    db_file.unlink(missing_ok=True)
    stack = build_stack(paths, db_path=db_file)
    gold = runner.select(runner.load_gold(paths), args.split)
    llm = None
    if args.live:
        key = os.environ.get("OPENROUTER_API_KEY")
        if not key:
            sys.exit("--live needs OPENROUTER_API_KEY in the environment")
        llm = stack.make_llm(key)
    mode = "live" if args.live else ("fallback_only" if args.fallback else "policy_only")
    out = {"mode": mode, "split": args.split, "n_alerts": len(gold), "versions": {}}
    for v in args.versions:
        rows = runner.run_version(stack, v, gold, llm=llm, policy_only=not (args.live or args.fallback),
                                  progress=lambda i, n, a: print(f"\r{v} {i}/{n} {a}", end="", file=sys.stderr))
        print(file=sys.stderr)
        s = runner.summarize(stack, v, rows, args.split, mode)
        s["rows"] = rows
        out["versions"][v] = s
        m = s["metrics"]
        if mode == "policy_only" and m["fallback_rate"] > 0:
            sys.exit(f"INVALID EVALUATION: {v} had fallback_rate={m['fallback_rate']} in policy-only mode "
                     "(a tool/retriever failed). Numbers would mix fallback and normal behaviour; fix the cause and rerun.")
        print(f"[{mode}/{args.split}] {v}: n={m['n']} acc={m['accuracy']} FN={m['unsafe_approval_rate_fn']} "
              f"FP={m['wrongful_decline_rate_fp']} cost/alert={m['weighted_cost_per_alert']} "
              f"esc_prec={m['escalation_precision']} esc_rate={m['escalation_rate']} fallback={m['fallback_rate']}")
    paths.eval_results.mkdir(exist_ok=True)
    dest = paths.eval_results / f"eval_{mode}_{args.split}.json"
    dest.write_text(json.dumps(out, indent=2))
    print("wrote", dest)


if __name__ == "__main__":
    main()
