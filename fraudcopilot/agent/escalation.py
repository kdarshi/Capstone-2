"""Machine-checkable definition of ESCALATE (FR-14). Written and tested BEFORE the recommender.

Final recommendation = escalate if ANY escalating reason code fires; otherwise the deterministic
policy decision (approve/decline). The LLM may add reason codes (e.g. disagreement) but can never
remove one or turn an escalation into approve/decline.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from fraudcopilot.agent.models import Signals


class Reason(str, Enum):
    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    TOOL_FAILURE = "TOOL_FAILURE"
    EVIDENCE_TRUNCATED = "EVIDENCE_TRUNCATED"
    CONFLICTING_SIGNALS = "CONFLICTING_SIGNALS"
    HIGH_VALUE = "HIGH_VALUE"
    INJECTION_SUSPECTED = "INJECTION_SUSPECTED"
    POLICY_MANDATORY = "POLICY_MANDATORY"
    SCOPE_VIOLATION = "SCOPE_VIOLATION"
    FALLBACK_MODE = "FALLBACK_MODE"
    UNSUPPORTED_BRIEF = "UNSUPPORTED_BRIEF"


NON_ESCALATING = {Reason.FALLBACK_MODE}       # mode marker only: the fallback's own margins decide


@dataclass
class EscalationInputs:
    policy_decision: str                       # approve | decline | uncertain
    confidence: float
    confidence_threshold: float
    signals: Signals
    high_value_threshold: float
    conflict_merchant_risk: float
    mandatory_clauses_matched: list[str] = field(default_factory=list)
    required_tools_failed: list[str] = field(default_factory=list)
    evidence_truncated: bool = False
    llm_recommendation: str | None = None
    scope_violation: bool = False
    unsupported_brief: bool = False
    fallback_mode: bool = False


def evaluate(inp: EscalationInputs) -> list[Reason]:
    s, out = inp.signals, []
    if inp.policy_decision == "uncertain" or inp.confidence < inp.confidence_threshold:
        out.append(Reason.LOW_CONFIDENCE)
    if inp.required_tools_failed:
        out.append(Reason.TOOL_FAILURE)
    if inp.evidence_truncated:
        out.append(Reason.EVIDENCE_TRUNCATED)
    decisive = inp.policy_decision in ("approve", "decline")
    conflict = decisive and inp.llm_recommendation in ("approve", "decline", "escalate") \
        and inp.llm_recommendation != inp.policy_decision
    conflict = conflict or (inp.policy_decision == "approve" and (s.merchant_risk or 0) >= inp.conflict_merchant_risk)
    if conflict:
        out.append(Reason.CONFLICTING_SIGNALS)
    if s.amount is not None and s.amount >= inp.high_value_threshold:
        out.append(Reason.HIGH_VALUE)
    if s.injection_flag:
        out.append(Reason.INJECTION_SUSPECTED)
    if inp.mandatory_clauses_matched:
        out.append(Reason.POLICY_MANDATORY)
    if inp.scope_violation:
        out.append(Reason.SCOPE_VIOLATION)
    if inp.unsupported_brief:
        out.append(Reason.UNSUPPORTED_BRIEF)
    if inp.fallback_mode:
        out.append(Reason.FALLBACK_MODE)
    return out


def final_recommendation(policy_decision: str, reasons: list[Reason]) -> str:
    if any(r not in NON_ESCALATING for r in reasons) or policy_decision == "uncertain":
        return "escalate"
    return policy_decision
