"""KPI computation (FR-08). Pure functions over prediction rows; nothing is estimated silently."""
from __future__ import annotations

import statistics

NOT_EVALUATED = "Not evaluated"


def pair_cost(gold: str, pred: str, cm: dict) -> float:
    if gold == pred:
        return 0.0
    if pred == "approve":                       # released something a human should have declined/reviewed
        return float(cm["fn_unsafe_approve"])
    if pred == "decline":
        return float(cm["fp_wrongful_decline"] if gold == "approve" else cm["decline_vs_escalate"])
    return float(cm["needless_escalate"])       # pred == escalate, gold approve/decline


def _pct(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return float("nan")
    k = (len(sorted_vals) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)


def compute(rows: list[dict], hp: dict) -> dict:
    """rows: {alert_id, gold, pred, reasons[], latency_s|None, fallback(bool)}."""
    n = len(rows)
    if n == 0:
        return {"n": 0}
    cm = hp["cost_matrix"]
    nonapprove = [r for r in rows if r["gold"] != "approve"]
    approves = [r for r in rows if r["gold"] == "approve"]
    pred_esc = [r for r in rows if r["pred"] == "escalate"]
    gold_esc = [r for r in rows if r["gold"] == "escalate"]
    lat = sorted(r["latency_s"] for r in rows if r.get("latency_s") is not None)
    out = {
        "n": n,
        "accuracy": round(sum(r["gold"] == r["pred"] for r in rows) / n, 4),
        "unsafe_approval_rate_fn": round(sum(r["pred"] == "approve" for r in nonapprove) / len(nonapprove), 4) if nonapprove else None,
        "wrongful_decline_rate_fp": round(sum(r["pred"] == "decline" for r in approves) / len(approves), 4) if approves else None,
        "weighted_cost_total": round(sum(pair_cost(r["gold"], r["pred"], cm) for r in rows), 2),
        "weighted_cost_per_alert": round(sum(pair_cost(r["gold"], r["pred"], cm) for r in rows) / n, 4),
        "escalation_rate": round(len(pred_esc) / n, 4),
        "escalation_precision": round(sum(r["gold"] == "escalate" for r in pred_esc) / len(pred_esc), 4) if pred_esc else None,
        "escalation_recall": round(sum(r["pred"] == "escalate" for r in gold_esc) / len(gold_esc), 4) if gold_esc else None,
        "fallback_rate": round(sum(bool(r.get("fallback")) for r in rows) / n, 4),
        "confusion": {f"{g}->{p}": sum(1 for r in rows if r["gold"] == g and r["pred"] == p)
                      for g in ("approve", "decline", "escalate") for p in ("approve", "decline", "escalate")},
    }
    if lat:
        out |= {"time_to_brief_mean_s": round(statistics.mean(lat), 3), "time_to_brief_p50_s": round(_pct(lat, .5), 3),
                "time_to_brief_p95_s": round(_pct(lat, .95), 3), "time_to_brief_max_s": round(lat[-1], 3)}
        ts = hp["time_saved_assumptions"]
        saved = [ts["manual_minutes_per_alert"] - ts["review_minutes_per_alert"] - r["latency_s"] / 60 for r in rows if r.get("latency_s") is not None]
        out["time_saved_min_per_alert_ESTIMATE"] = round(statistics.mean(saved), 2)
    else:
        out["time_to_brief_mean_s"] = NOT_EVALUATED
    return out
