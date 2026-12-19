"""Rules-based fallback triage (FR-12): deterministic, no LLM, conservative margins.

Activated when the model, a required tool, or the retriever fails/times out. It re-uses whatever
evidence was already gathered, fetches only required tools that were never attempted, applies WIDER
approve/decline margins (config `fallback:`), always marks the brief FALLBACK and forces human review.
It never fabricates narrative: the brief contains only code-derived, cited facts.
"""
from __future__ import annotations

import copy

from fraudcopilot.agent import briefing
from fraudcopilot.agent.escalation import EscalationInputs, Reason, evaluate, final_recommendation
from fraudcopilot.agent.models import Brief
from fraudcopilot.agent.policy import clause_matches, evaluate_policy
from fraudcopilot.agent.signals import derived_view, extract_signals
from fraudcopilot.gateway.scope import Scope
from fraudcopilot.tools.registry import RunContext, ToolRegistry, ToolResult

BANNER = "FALLBACK MODE — the copilot could not complete a full investigation ({trigger}). Deterministic rules triage only; human review required."


def rules_triage(*, scope: Scope, cfg: dict, cfg_hash: str, version: str, run_id: str, tier: str, registry: ToolRegistry,
                 ctx: RunContext, results: list[ToolResult], trigger: str, alert_id: str) -> tuple[Brief, list[ToolResult]]:
    fb = cfg["fallback"]
    cfg = copy.deepcopy(cfg)                     # the safety net uses its own tool/weight set, whatever version is active
    for t in fb.get("extra_tools", []):
        for key in ("enabled", "required"):
            if t not in cfg["tools"][key]:
                cfg["tools"][key].append(t)
    cfg["policy"]["weights"].update(fb.get("weights_override", {}))
    ctx = RunContext(run_id=ctx.run_id, scope=ctx.scope, cfg=cfg, _n=ctx._n)
    tcfg, required = cfg["tools"], cfg["tools"]["required"]
    attempted = {r.tool for r in results if r.status != "rejected"}
    todo = [(t, briefing.scope_args(t, scope, tcfg)) for t in required if not t.startswith("search_") and t not in attempted]
    if todo:
        results = results + registry.execute_many(todo, ctx, "fallback")
    sig = extract_signals(results, required)
    if "search_policy" not in attempted and "search_policy" in required:
        qs = briefing.policy_queries(sig, cfg["policy"]["high_value_threshold"])
        results = results + registry.execute_many([("search_policy", {"query": q}) for q in qs], ctx, "fallback")
    clauses = [c for r in results if r.ok and r.tool == "search_policy" for c in r.data.get("clauses", [])]
    mandatory = sorted({c["clause_id"] for c in clauses if c["mandatory_escalation"] and clause_matches(c["condition"], sig)})
    failed = [t for t in required if not any(r.ok and r.tool == t for r in results)]
    pol = evaluate_policy(sig, cfg["policy"], thresholds=fb)
    reasons = evaluate(EscalationInputs(
        policy_decision=pol.decision, confidence=pol.confidence, confidence_threshold=float(fb["confidence_threshold"]),
        signals=sig, high_value_threshold=float(cfg["policy"]["high_value_threshold"]),
        conflict_merchant_risk=float(cfg["policy"]["conflict_merchant_risk"]), mandatory_clauses_matched=mandatory,
        required_tools_failed=failed, scope_violation=any(r.status == "rejected" for r in results), fallback_mode=True))
    rec = final_recommendation(pol.decision, reasons)
    codes = [r.value for r in reasons]
    brief = Brief(
        run_id=run_id, alert_id=alert_id, version=version, config_hash=cfg_hash, mode="fallback", tier=tier,
        recommendation=rec, confidence=round(min(pol.confidence, 0.5) if rec == "escalate" else pol.confidence, 4),
        reason_codes=codes, policy_score=pol.score, score_breakdown=pol.breakdown,
        summary=briefing.template_summary(rec, pol.confidence, [c for c in codes if c != "FALLBACK_MODE"], pol.score,
                                          mode_note="[FALLBACK] "),
        facts=briefing.build_facts(sig, results), matched_clauses=mandatory,
        banner=BANNER.format(trigger=trigger))
    return brief, results
