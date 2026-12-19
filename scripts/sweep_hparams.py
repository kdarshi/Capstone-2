"""Hyperparameter sweeps (FR-07). Every selected value in docs/hyperparameters.md cites this output.

Offline (default, no key needed), tuned on the DEV split only; TEST is reported once for the chosen values:
  1  policy thresholds + confidence threshold  vs the FN:FP cost ratio   (FR-06 calibration)
  2  retrieval similarity cutoff (precision-biased)
  3  tool timeout x retries over a simulated latency distribution (ASSUMPTION, labelled)
  4  context budget (chars) from observed assembled contexts
Needs an API key (--live): temperatures and max planner steps. Without a key they are "Not evaluated".

  python scripts/sweep_hparams.py            -> eval_results/sweep_results.json
"""
import argparse
import itertools
import json
import math
import os
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import yaml  # noqa: E402

from fraudcopilot.agent import context as ctxmod  # noqa: E402
from fraudcopilot.agent.escalation import EscalationInputs, evaluate, final_recommendation  # noqa: E402
from fraudcopilot.agent.policy import clause_matches, evaluate_policy  # noqa: E402
from fraudcopilot.agent.signals import derived_view, extract_signals  # noqa: E402
from fraudcopilot.eval import metrics, runner  # noqa: E402
from fraudcopilot.services import build_stack  # noqa: E402
from fraudcopilot.settings import Paths  # noqa: E402

APPROVE = [5, 10, 15, 20, 25, 30, 35]
DECLINE = [30, 35, 40, 45, 50, 55, 60, 65]
CONF = [0.5, 0.55, 0.6, 0.65, 0.7]
FN_RATIOS = [1, 3, 10, 30]


def collect(stack, version, gold_rows):
    """Run policy-only once per alert; keep what the offline grid needs (signals, mandatory clauses, failures)."""
    cfg = stack.versions.load(version)
    req = cfg["tools"]["required"]
    out = []
    for g in gold_rows:
        res = stack.agent.run(g["alert_id"], None, version=version, policy_only=True)
        sig = extract_signals(res.results, req)
        clauses = [c for r in res.results if r.ok and r.tool == "search_policy" for c in r.data.get("clauses", [])]
        mand = sorted({c["clause_id"] for c in clauses if c["mandatory_escalation"] and clause_matches(c["condition"], sig)})
        failed = [t for t in req if not any(r.ok and r.tool == t for r in res.results)]
        out.append({"gold": g["label"], "alert_id": g["alert_id"], "sig": sig, "mand": mand, "failed": failed, "results": res.results})
    return cfg, out


def decide(item, pcfg, thr, conf):
    pol = evaluate_policy(item["sig"], pcfg, thresholds=thr)
    reasons = evaluate(EscalationInputs(
        policy_decision=pol.decision, confidence=pol.confidence, confidence_threshold=conf, signals=item["sig"],
        high_value_threshold=float(pcfg["high_value_threshold"]), conflict_merchant_risk=float(pcfg["conflict_merchant_risk"]),
        mandatory_clauses_matched=item["mand"], required_tools_failed=item["failed"]))
    return final_recommendation(pol.decision, reasons)


def score_grid(items, cfg, hp, fn_weight):
    hp = json.loads(json.dumps(hp))
    hp["cost_matrix"]["fn_unsafe_approve"] = fn_weight
    rows = []
    for a, d, c in itertools.product(APPROVE, DECLINE, CONF):
        if a >= d:
            continue
        preds = [{"gold": i["gold"], "pred": decide(i, cfg["policy"], {"approve_below": a, "decline_at": d}, c)} for i in items]
        m = metrics.compute(preds, hp)
        rows.append({"approve_below": a, "decline_at": d, "confidence_threshold": c, "cost": m["weighted_cost_per_alert"],
                     "fn": m["unsafe_approval_rate_fn"], "fp": m["wrongful_decline_rate_fp"],
                     "esc_rate": m["escalation_rate"], "acc": m["accuracy"], "esc_precision": m["escalation_precision"]})
    rows.sort(key=lambda r: (r["cost"], r["esc_rate"], r["approve_below"]))   # tie-break: fewer escalations
    return rows


def sweep_thresholds(stack, version, dev, test, hp):
    cfg, dev_items = collect(stack, version, dev)
    _, test_items = collect(stack, version, test)
    res = {"version": version, "by_fn_weight": {}}
    for w in FN_RATIOS:
        best = score_grid(dev_items, cfg, hp, w)[0]
        res["by_fn_weight"][str(w)] = best
    chosen_w = hp["cost_matrix"]["fn_unsafe_approve"]
    best = res["by_fn_weight"].get(str(chosen_w)) or score_grid(dev_items, cfg, hp, chosen_w)[0]
    # report current config and chosen on dev AND test (test is only looked at for the chosen/current values)
    def on(items, a, d, c):
        preds = [{"gold": i["gold"], "pred": decide(i, cfg["policy"], {"approve_below": a, "decline_at": d}, c)} for i in items]
        return metrics.compute(preds, hp)
    cur = cfg["policy"]
    res["configured"] = {"params": [cur["thresholds"]["approve_below"], cur["thresholds"]["decline_at"], cur["confidence_threshold"]],
                         "dev": on(dev_items, cur["thresholds"]["approve_below"], cur["thresholds"]["decline_at"], cur["confidence_threshold"]),
                         "test": on(test_items, cur["thresholds"]["approve_below"], cur["thresholds"]["decline_at"], cur["confidence_threshold"])}
    res["selected_for_cost_ratio"] = {"fn_weight": chosen_w, "params": best,
                                      "dev": on(dev_items, best["approve_below"], best["decline_at"], best["confidence_threshold"]),
                                      "test": on(test_items, best["approve_below"], best["decline_at"], best["confidence_threshold"])}
    res["top5_dev"] = score_grid(dev_items, cfg, hp, chosen_w)[:5]
    return res, dev_items + test_items


def sweep_retrieval(stack):
    """Cutoff rule (precision over recall, PDF p4): the HIGHEST cutoff that still keeps recall = 1.0 on the
    queries the agent actually issues (formal, code-generated) and returns nothing for off-topic queries.
    Recall on informal analyst phrasing is reported separately as a known limitation."""
    q = yaml.safe_load((stack.paths.eval / "retrieval_queries.yaml").read_text())
    r = stack.registry.retriever
    if r is None:
        return {"error": stack.retriever_error}
    out = {"policy": [], "precedents": []}
    for cut in [0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6]:
        row = {"cutoff": cut}
        for kind in ("formal", "informal"):
            items = q["policy"][kind]
            hit = sum(it["expect"] in [x["clause_id"] for x in r.search_policy(it["q"], 3, cut)] for it in items)
            returned = sum(len(r.search_policy(it["q"], 3, cut)) for it in items)
            row[f"recall_{kind}"] = round(hit / len(items), 3)
            row[f"precision_{kind}"] = round(hit / max(1, returned), 3)
        row["negative_queries_returning_results"] = sum(len(r.search_policy(n, 3, cut)) for n in q["policy"]["negative"])
        out["policy"].append(row)
    for cut in [0.3, 0.4, 0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8]:
        items = q["precedents"]["informal"]
        got = [[x["precedent_id"] for x in r.search_precedents(it["q"], 2, cut)] for it in items]
        hit = sum(any(g in it["expect"] for g in gg) for it, gg in zip(items, got))
        returned = sum(len(gg) for gg in got)
        out["precedents"].append({"cutoff": cut, "recall": round(hit / len(items), 3),
                                  "precision": round(sum(g in it["expect"] for it, gg in zip(items, got) for g in gg) / max(1, returned), 3),
                                  "negative_queries_returning_results": sum(len(r.search_precedents(n, 2, cut)) for n in q["precedents"]["negative"])})
    ok = [x for x in out["policy"] if x["negative_queries_returning_results"] == 0 and x["recall_formal"] == 1.0]
    out["policy_selected"] = max(ok, key=lambda x: x["cutoff"]) if ok else None
    ok = [x for x in out["precedents"] if x["negative_queries_returning_results"] == 0 and x["recall"] == 1.0]
    out["precedents_selected"] = max(ok, key=lambda x: x["cutoff"]) if ok else None
    return out


def sweep_timeouts(seed=7, n=20000):
    """ASSUMPTION (not measured on real systems): per-tool latency ~ lognormal(median 0.25 s, sigma 0.6),
    2 % of calls hang (>= 30 s). Stage latency = slowest of 5 parallel tools incl. retries."""
    rng = random.Random(seed)

    def lat():
        return 30.0 if rng.random() < 0.02 else rng.lognormvariate(math.log(0.25), 0.6)
    rows = []
    for T, R in itertools.product([0.5, 1, 2, 3, 5], [0, 1, 2]):
        ok, stage = 0, []
        for _ in range(n // 5):
            worst, all_ok = 0.0, True
            for _ in range(5):
                t, done = 0.0, False
                for _a in range(R + 1):
                    l = lat()
                    if l <= T:
                        t += l; done = True; break
                    t += T
                worst, all_ok = max(worst, t), all_ok and done
            ok += all_ok; stage.append(worst)
        stage.sort()
        rows.append({"timeout_s": T, "retries": R, "stage_success_rate": round(ok / (n // 5), 4),
                     "stage_p95_s": round(stage[int(.95 * len(stage))], 2), "stage_p99_s": round(stage[int(.99 * len(stage))], 2)})
    ok = [r for r in rows if r["stage_success_rate"] >= 0.99 and r["stage_p95_s"] <= 5.0]
    sel = min(ok, key=lambda r: (r["timeout_s"] * (r["retries"] + 1), r["timeout_s"])) if ok else None
    return {"assumption": "lognormal(median .25s, sigma .6) + 2% hangs; NOT measured on real systems", "grid": rows,
            "selection_rule": "lowest worst-case budget timeout*(retries+1) with stage success >= 99% and p95 <= 5 s", "selected": sel}


def sweep_context(all_items):
    sizes = {"tools": [], "policy": [], "precedents": []}
    for it in all_items:
        c = ctxmod.assemble(it["results"], {"tools": 10**6, "policy": 10**6, "precedents": 10**6}, derived_view(it["sig"]))
        sizes["tools"].append(len(c.tools_text)); sizes["policy"].append(len(c.policy_text)); sizes["precedents"].append(len(c.precedents_text))
    out = {"observed_chars": {k: {"max": max(v), "p95": sorted(v)[int(.95 * len(v))], "mean": round(sum(v) / len(v))} for k, v in sizes.items()}}
    trunc = {}
    for b in (2000, 3000, 4000, 6000):
        n = sum(1 for it in all_items if ctxmod.assemble(it["results"], {"tools": b, "policy": 10**6, "precedents": 10**6}, derived_view(it["sig"])).truncated)
        trunc[str(b)] = n
    out["alerts_truncated_at_tools_budget"] = trunc
    out["n_alerts"] = len(all_items)
    # rule: max observed x 1.25 headroom, rounded UP to the next 500 chars (never within a few chars of the limit)
    out["recommended_budget_chars"] = {k: int(math.ceil(max(500, v["max"] * 1.25) / 500.0) * 500)
                                       for k, v in out["observed_chars"].items()}
    out["selection_rule"] = "max observed x 1.25, rounded up to the next 500 chars"
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    args = ap.parse_args()
    paths = Paths()
    db = paths.data / "sweep.db"
    db.unlink(missing_ok=True)
    stack = build_stack(paths, db_path=db)
    gold = runner.load_gold(paths)
    dev, test = runner.select(gold, "dev"), runner.select(gold, "test")
    out = {"dev_n": len(dev), "test_n": len(test), "cost_matrix": stack.hparams["cost_matrix"]}
    out["thresholds"] = {}
    all_items = []
    for v in ("v1", "v2"):
        r, items = sweep_thresholds(stack, v, dev, test, stack.hparams)
        out["thresholds"][v] = r
        if v == "v2":
            all_items = items
        print(v, "configured dev cost/alert", r["configured"]["dev"]["weighted_cost_per_alert"], "->",
              "selected", r["selected_for_cost_ratio"]["params"], "dev cost", r["selected_for_cost_ratio"]["dev"]["weighted_cost_per_alert"])
    out["retrieval_cutoff"] = sweep_retrieval(stack)
    lat = {}
    for row in stack.db.query("SELECT tool, latency_ms FROM tool_calls WHERE status='ok'"):
        lat.setdefault(row["tool"], []).append(row["latency_ms"])
    out["measured_tool_latency_ms"] = {t: {"n": len(v), "p50": round(sorted(v)[len(v) // 2], 2), "p95": round(sorted(v)[int(.95 * len(v))], 2),
                                           "max": round(max(v), 2)} for t, v in lat.items()}
    out["measured_note"] = "in-process simulated systems + local retrieval after warm-up; real internal systems would be slower"
    out["fallbacks_during_sweep"] = stack.db.one("SELECT COUNT(*) n FROM fallback_events")["n"]
    out["tool_timeout_retry"] = sweep_timeouts()
    out["context_budget"] = sweep_context(all_items)
    out["temperatures"] = out["max_steps"] = "Not evaluated: requires --live with OPENROUTER_API_KEY (see docs/hyperparameters.md)"
    if args.live and os.environ.get("OPENROUTER_API_KEY"):
        out["temperatures"] = out["max_steps"] = "live sweep not yet run in this repository snapshot"
    paths.eval_results.mkdir(exist_ok=True)
    (paths.eval_results / "sweep_results.json").write_text(json.dumps(out, indent=2, default=str))
    print("wrote eval_results/sweep_results.json")


if __name__ == "__main__":
    main()
