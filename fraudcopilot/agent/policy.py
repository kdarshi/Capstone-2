"""Deterministic recommendation policy (weighted rule score). The LLM can never override it
toward approve/decline; it can only add escalation reasons (see escalation.py)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from fraudcopilot.agent.models import Signals


@dataclass
class PolicyResult:
    score: float
    decision: str                 # approve | decline | uncertain
    confidence: float
    breakdown: dict[str, float] = field(default_factory=dict)


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def score_signals(sig: Signals, w: dict) -> tuple[float, dict[str, float]]:
    b: dict[str, float] = {}
    if sig.merchant_risk is not None:
        b["merchant_risk"] = w["merchant_risk"] * sig.merchant_risk
    if sig.velocity_1h is not None:
        b["velocity"] = w["velocity_max"] * _clamp((sig.velocity_1h - 1) / max(1, w["velocity_cap"] - 1))
    if sig.geo_mismatch:
        pts = w["geo_mismatch"]
        if sig.device_known and sig.same_country_recent:          # POL-017: explained travel
            pts = max(0.0, pts - w.get("geo_explained_discount", 0))
        b["geo_mismatch"] = pts
    if sig.amount_ratio is not None:
        b["amount_ratio"] = w["amount_ratio_max"] * _clamp((sig.amount_ratio - 1) / max(1, w["amount_ratio_cap"] - 1))
    if sig.prior_confirmed_fraud:
        b["prior_fraud"] = min(w["prior_fraud_each"] * sig.prior_confirmed_fraud, w["prior_fraud_max"])
    if sig.device_known is False:
        b["device_new"] = w.get("device_new", 0)
    if (sig.device_accounts or 0) >= 4 or set(sig.device_flags) & {"emulator", "vpn"}:
        b["device_shared"] = w.get("device_shared", 0)
    b = {k: round(v, 2) for k, v in b.items() if v}
    return round(min(100.0, sum(b.values())), 2), b


def decide(score: float, thresholds: dict) -> tuple[str, float]:
    a, d = float(thresholds["approve_below"]), float(thresholds["decline_at"])
    if score < a:
        return "approve", 0.5 + 0.5 * (a - score) / a
    if score >= d:
        return "decline", 0.5 + 0.5 * _clamp((score - d) / max(1.0, 100 - d))
    mid, half = (a + d) / 2, (d - a) / 2
    return "uncertain", 0.5 * (1 - abs(score - mid) / half)


def evaluate_policy(sig: Signals, pcfg: dict, thresholds: dict | None = None) -> PolicyResult:
    score, breakdown = score_signals(sig, pcfg["weights"])
    decision, conf = decide(score, thresholds or pcfg["thresholds"])
    return PolicyResult(score, decision, round(conf, 4), breakdown)


# ---- machine-checkable clause conditions: "<field> <op> <value>"
_COND = re.compile(r"^\s*(\w+)\s*(>=|<=|==|>|<)\s*(\S+)\s*$")


def clause_matches(condition: str | None, sig: Signals) -> bool:
    if not condition:
        return False
    m = _COND.match(condition)
    if not m:
        return False
    fld, op, raw = m.groups()
    actual = getattr(sig, fld, None)
    if actual is None:
        return False
    want: float | bool = {"true": True, "false": False}.get(raw.lower())
    if want is None:
        want = float(raw)
    if isinstance(want, bool):
        return bool(actual) == want if op == "==" else False
    a = float(actual)
    return {">=": a >= want, "<=": a <= want, "==": a == want, ">": a > want, "<": a < want}[op]
