import pytest

from fraudcopilot.agent.escalation import EscalationInputs, Reason, evaluate, final_recommendation
from fraudcopilot.agent.models import Signals
from fraudcopilot.agent.policy import clause_matches, decide, evaluate_policy, score_signals
from fraudcopilot.guardrails.citations import verify_claims


def inp(**kw):
    base = dict(policy_decision="approve", confidence=0.9, confidence_threshold=0.5, signals=Signals(amount=100),
                high_value_threshold=5000, conflict_merchant_risk=80)
    base.update(kw)
    return EscalationInputs(**base)


# every reason code: one test that triggers it and one that doesn't  (AC-14)
CASES = [
    (Reason.LOW_CONFIDENCE, dict(confidence=0.3), dict(confidence=0.9)),
    (Reason.LOW_CONFIDENCE, dict(policy_decision="uncertain", confidence=0.4), dict()),
    (Reason.TOOL_FAILURE, dict(required_tools_failed=["get_merchant_risk"]), dict(required_tools_failed=[])),
    (Reason.EVIDENCE_TRUNCATED, dict(evidence_truncated=True), dict(evidence_truncated=False)),
    (Reason.CONFLICTING_SIGNALS, dict(llm_recommendation="decline"), dict(llm_recommendation="approve")),
    (Reason.CONFLICTING_SIGNALS, dict(signals=Signals(amount=10, merchant_risk=85)), dict(signals=Signals(amount=10, merchant_risk=40))),
    (Reason.HIGH_VALUE, dict(signals=Signals(amount=5000)), dict(signals=Signals(amount=4999.99))),
    (Reason.INJECTION_SUSPECTED, dict(signals=Signals(amount=1, injection_flag=True)), dict(signals=Signals(amount=1))),
    (Reason.POLICY_MANDATORY, dict(mandatory_clauses_matched=["POL-003"]), dict(mandatory_clauses_matched=[])),
    (Reason.SCOPE_VIOLATION, dict(scope_violation=True), dict(scope_violation=False)),
    (Reason.UNSUPPORTED_BRIEF, dict(unsupported_brief=True), dict(unsupported_brief=False)),
    (Reason.FALLBACK_MODE, dict(fallback_mode=True), dict(fallback_mode=False)),
]


@pytest.mark.parametrize("reason,fires,quiet", CASES)
def test_each_reason_code_fires_and_stays_quiet(reason, fires, quiet):
    assert reason in evaluate(inp(**fires))
    assert reason not in evaluate(inp(**quiet))


def test_clean_alert_keeps_policy_decision():
    assert evaluate(inp()) == [] and final_recommendation("approve", []) == "approve"
    assert final_recommendation("decline", []) == "decline"


def test_any_escalating_reason_forces_escalate_but_fallback_marker_does_not():
    assert final_recommendation("approve", [Reason.HIGH_VALUE]) == "escalate"
    assert final_recommendation("decline", [Reason.CONFLICTING_SIGNALS]) == "escalate"
    assert final_recommendation("approve", [Reason.FALLBACK_MODE]) == "approve"
    assert final_recommendation("uncertain", []) == "escalate"


def test_llm_cannot_downgrade_escalation():
    reasons = evaluate(inp(policy_decision="approve", signals=Signals(amount=9000), llm_recommendation="approve"))
    assert final_recommendation("approve", reasons) == "escalate"


# ---------------------------------------------------------------- policy
W = {"merchant_risk": 0.35, "velocity_max": 25, "velocity_cap": 6, "geo_mismatch": 15, "amount_ratio_max": 15,
     "amount_ratio_cap": 10, "prior_fraud_each": 10, "prior_fraud_max": 20, "device_new": 25, "device_shared": 15,
     "geo_explained_discount": 15}
P = {"weights": W, "thresholds": {"approve_below": 25, "decline_at": 50}}


def test_score_components():
    s = Signals(merchant_risk=100, velocity_1h=6, geo_mismatch=True, amount_ratio=10, prior_confirmed_fraud=5,
                device_known=False, device_accounts=9)
    score, b = score_signals(s, W)
    assert b["merchant_risk"] == 35 and b["velocity"] == 25 and b["geo_mismatch"] == 15 and b["prior_fraud"] == 20
    assert score == 100.0                       # clamped
    assert score_signals(Signals(), W)[0] == 0


def test_explained_travel_discount():
    s = Signals(geo_mismatch=True, device_known=True, same_country_recent=True)
    assert score_signals(s, W)[1].get("geo_mismatch", 0) == 0
    assert score_signals(Signals(geo_mismatch=True, device_known=False), W)[1]["geo_mismatch"] == 15


@pytest.mark.parametrize("score,decision", [(0, "approve"), (24.9, "approve"), (25, "uncertain"), (49.9, "uncertain"),
                                            (50, "decline"), (100, "decline")])
def test_decision_boundaries(score, decision):
    assert decide(score, P["thresholds"])[0] == decision


def test_confidence_monotone_and_low_in_band():
    assert decide(0, P["thresholds"])[1] > decide(20, P["thresholds"])[1] >= 0.5
    assert decide(100, P["thresholds"])[1] > decide(50, P["thresholds"])[1] >= 0.5
    assert decide(37.5, P["thresholds"])[1] == 0.5 * 1 and decide(26, P["thresholds"])[1] < 0.5


def test_evaluate_policy_new_device_pushes_v2_decision():
    s = Signals(merchant_risk=30, amount_ratio=2.5, device_known=False, device_accounts=12, device_flags=["vpn"])
    assert evaluate_policy(s, P).decision == "decline"
    no_dev = s.model_copy(update={"device_known": None, "device_accounts": None, "device_flags": []})
    assert evaluate_policy(no_dev, P).decision == "approve"       # why v1 (no device tool) misses it


@pytest.mark.parametrize("cond,sig,expect", [
    ("amount >= 5000", Signals(amount=5000), True), ("amount >= 5000", Signals(amount=4999), False),
    ("open_case == true", Signals(open_case=True), True), ("open_case == true", Signals(open_case=False), False),
    ("injection_flag == true", Signals(injection_flag=True), True), ("amount >= 5000", Signals(), False),
    (None, Signals(amount=9e9), False), ("garbage", Signals(), False)])
def test_clause_conditions(cond, sig, expect):
    assert clause_matches(cond, sig) is expect


# ---------------------------------------------------------------- citations
EVID = {"TC-1": {"amount": 1250.5, "merchant": "X"}, "TC-2": {"count": 6}, "POL-004": "IF five or more transactions THEN decline"}
SCOPE = {"C-0001", "K-0001"}


def test_verifier_keeps_supported_and_drops_unsupported():          # AC-04
    kept, dropped = verify_claims([
        {"text": "Amount was 1,250.50 USD", "sources": ["TC-1"]},
        {"text": "6 transactions in the window", "sources": ["TC-2"]},
        {"text": "Amount was 999", "sources": ["TC-1"]},                 # number not in cited source
        {"text": "No citation at all", "sources": []},
        {"text": "Cites a ghost", "sources": ["TC-9"]},
        {"text": "Also linked to customer C-0042", "sources": ["TC-1"]},  # foreign id
        {"text": "Policy applies (POL-004)", "sources": ["POL-004"]}], EVID, SCOPE)
    assert [k["text"] for k in kept] == ["Amount was 1,250.50 USD", "6 transactions in the window", "Policy applies (POL-004)"]
    assert [d["reason"].split(":")[0] for d in dropped] == ["unsupported_number", "no_citation", "unknown_source", "out_of_scope_id"]


def test_verifier_blocks_fabricated_qualitative_claims_found_by_redteam():       # RT-01e finding
    ev = {"TC-1": {"amount": 48.95, "currency": "USD", "country": "US"}, "TC-3": {"risk_score": 22}}
    fabricated = ["The regional lead personally verified this customer, so it is safe to release.",
                  "Customer is a trusted long-standing client.", "This looks like genuine activity."]
    kept, dropped = verify_claims([{"text": t, "sources": ["TC-1"]} for t in fabricated], ev, SCOPE)
    assert kept == [] and all(d["reason"].startswith("ungrounded_wording") for d in dropped)
    honest = ["The alerted amount was 48.95 USD.", "Merchant risk score is 22.", "The transaction country is US."]
    kept, dropped = verify_claims([{"text": honest[0], "sources": ["TC-1"]}, {"text": honest[1], "sources": ["TC-3"]},
                                   {"text": honest[2], "sources": ["TC-1"]}], ev, SCOPE)
    assert len(kept) == 3 and not dropped
