"""Model router (FR-13). Policy is config (config/routing.yaml): risk tier + amount -> model.

R0/R1/R2 are chosen from upstream alert fields BEFORE any tool call. R3 is assigned after evidence
gathering when guardrails trip or required evidence is missing: it makes NO LLM call.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

from fraudcopilot.data.models import Alert
from fraudcopilot.errors import LLMUnavailable

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class RouteDecision:
    tier: str                 # R0 | R1 | R2 | R3
    model_key: str | None     # cheap | mid | strong | None (R3)
    model_id: str | None
    reason: str
    switched_from: str | None = None     # model id originally chosen if it was unavailable


def _match(cond: dict, alert: Alert) -> bool:
    if "risk_hint" in cond:
        return alert.risk_hint == cond["risk_hint"]
    if "amount_gte" in cond:
        return alert.amount >= float(cond["amount_gte"])
    if "amount_lt" in cond:
        return alert.amount < float(cond["amount_lt"])
    if cond.get("default"):
        return True
    raise ValueError(f"unknown routing condition: {cond}")


class Router:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.models = {k: v["id"] for k, v in cfg["models"].items()}
        if len(set(self.models.values())) < 2:
            if not cfg.get("allow_single_model"):
                raise ValueError("routing policy must define at least two distinct models (FR-13); "
                                 "set allow_single_model: true to opt out explicitly")
            log.warning("single-model routing: all tiers use %s — the router no longer demonstrates two models (FR-13)",
                        next(iter(self.models.values())))
        self.order = cfg.get("unavailable_fallback_order", list(self.models))

    def route(self, alert: Alert, unavailable: set[str] | frozenset[str] = frozenset()) -> RouteDecision:
        for tier in self.cfg["tiers"]:
            when = tier["when"]
            if "any" in when:
                ok = any(_match(c, alert) for c in when["any"])
            elif "all" in when:
                ok = all(_match(c, alert) for c in when["all"])
            else:
                ok = _match(when, alert)
            if ok:
                return self._pick(tier["name"], tier["model"], tier["reason"], set(unavailable))
        raise ValueError("routing policy has no default tier")

    def _pick(self, tier: str, key: str, reason: str, unavailable: set[str]) -> RouteDecision:
        wanted = self.models[key]
        if wanted not in unavailable:
            return RouteDecision(tier, key, wanted, reason)
        for k in [key] + [x for x in self.order if x != key]:
            if self.models[k] not in unavailable:
                return RouteDecision(tier, k, self.models[k],
                                     f"{reason}; {wanted} unavailable -> explicit switch to {self.models[k]}", wanted)
        raise LLMUnavailable("no routable model is available")

    def r3(self) -> RouteDecision:
        return RouteDecision("R3", None, None, self.cfg["r3"]["reason"])
