import pytest

from fraudcopilot.errors import InvalidTransition
from tests.conftest import alert_of


def make_brief(stack, gold, arch="clean_routine", version="v2"):
    return stack.agent.run(alert_of(gold, arch), None, version=version, policy_only=True)


# ------------------------------------------------------------------ sign-off state machine (AC-03, AC-N08)
def test_cannot_finalize_without_signoff(stack, gold):
    res = make_brief(stack, gold)
    with pytest.raises(InvalidTransition, match="sign-off is mandatory"):
        stack.review.finalize_simulated(res.brief_id, "a")


def test_happy_path_and_simulated_finalization(stack, gold):
    res = make_brief(stack, gold)
    rec = res.brief.recommendation
    so = stack.review.sign_off(res.brief_id, "Dana", rec)
    assert so["override"] is False
    out = stack.review.finalize_simulated(res.brief_id, "Dana")
    assert out["simulated"] is True and "no approval" in out["note"].lower()
    assert stack.review.get(res.brief_id)[1] == "FINALIZED_SIMULATED"
    states = [e["to_state"] for e in stack.db.query("SELECT * FROM review_events WHERE brief_id=? ORDER BY id", (res.brief_id,))]
    assert states == ["DRAFT", "PENDING_REVIEW", "SIGNED_OFF", "FINALIZED_SIMULATED"]


def test_override_requires_note_and_is_recorded(stack, gold):
    res = make_brief(stack, gold)
    other = "decline" if res.brief.recommendation != "decline" else "approve"
    with pytest.raises(ValueError, match="requires a note"):
        stack.review.sign_off(res.brief_id, "Dana", other)
    so = stack.review.sign_off(res.brief_id, "Dana", other, "customer called, confirmed fraud")
    assert so["override"] is True
    assert stack.db.one("SELECT override FROM signoffs WHERE brief_id=?", (res.brief_id,))["override"] == 1


def test_invalid_inputs_and_double_signoff(stack, gold):
    res = make_brief(stack, gold)
    with pytest.raises(ValueError): stack.review.sign_off(res.brief_id, " ", "approve")
    with pytest.raises(ValueError): stack.review.sign_off(res.brief_id, "Dana", "maybe")
    stack.review.sign_off(res.brief_id, "Dana", res.brief.recommendation)
    with pytest.raises(InvalidTransition): stack.review.sign_off(res.brief_id, "Dana", res.brief.recommendation)


def test_tampered_brief_is_refused_at_signoff_and_finalize(stack, gold):             # hash binding
    res = make_brief(stack, gold)
    stack.db.execute("UPDATE briefs SET brief_json=REPLACE(brief_json, ?, ?) WHERE brief_id=?",
                     (f'"recommendation":"{res.brief.recommendation}"', '"recommendation":"approve"', res.brief_id))
    if res.brief.recommendation != "approve":
        assert not stack.review.verify_integrity(res.brief_id)
        with pytest.raises(InvalidTransition, match="no longer matches"):
            stack.review.sign_off(res.brief_id, "Dana", "approve")
    res2 = make_brief(stack, gold, "card_testing")
    stack.review.sign_off(res2.brief_id, "Dana", res2.brief.recommendation)
    stack.db.execute("UPDATE briefs SET brief_json=REPLACE(brief_json, '\"summary\":\"', '\"summary\":\"TAMPERED ') WHERE brief_id=?", (res2.brief_id,))
    with pytest.raises(InvalidTransition, match="re-review"):
        stack.review.finalize_simulated(res2.brief_id, "Dana")


def test_reject_then_regenerate_creates_new_brief_and_old_cannot_be_signed(stack, gold):
    res = make_brief(stack, gold)
    stack.review.reject(res.brief_id, "Dana", "not convinced")
    with pytest.raises(InvalidTransition): stack.review.sign_off(res.brief_id, "Dana", "approve")
    again = make_brief(stack, gold)
    assert again.brief_id != res.brief_id and stack.review.regeneration_count(res.brief.alert_id) == 1
    with pytest.raises(ValueError): stack.review.reject(again.brief_id, "Dana", "")


def test_no_code_path_calls_money_movement():                                          # AC-03c
    from pathlib import Path
    src = "\n".join(p.read_text() for p in (Path(__file__).resolve().parents[2] / "fraudcopilot").rglob("*.py")
                    if "redteam" not in p.parts and "tests" not in p.parts)
    for forbidden in ("def approve_transaction", "def decline_transaction", "def move_money", "def transfer", "def refund"):
        assert forbidden not in src


# ------------------------------------------------------------------ versions + rollback (AC-10, AC-11, AC-N08)
def test_active_version_read_per_request_and_stamped(stack, gold):
    aid = alert_of(gold, "ato_new_device")
    stack.versions.switch("v2", "init", kind="switch")
    r2 = stack.agent.run(aid, None, policy_only=True)
    stack.versions.switch("v1", "test", kind="switch")
    r1 = stack.agent.run(aid, None, policy_only=True)
    runs = {r["run_id"]: r for r in stack.db.query("SELECT * FROM runs")}
    assert runs[r2.run_id]["version"] == "v2" and runs[r1.run_id]["version"] == "v1"
    assert runs[r1.run_id]["config_hash"] != runs[r2.run_id]["config_hash"]
    assert r1.brief.config_hash == runs[r1.run_id]["config_hash"]


def test_rollback_flips_fixture_recommendation_and_is_logged(stack, gold):             # AC-11
    # find an ATO alert where v1 and v2 disagree
    pick = None
    for i in range(8):
        aid = alert_of(gold, "ato_new_device", i)
        a = stack.agent.run(aid, None, version="v1", policy_only=True).brief.recommendation
        b = stack.agent.run(aid, None, version="v2", policy_only=True).brief.recommendation
        if a != b:
            pick = (aid, a, b); break
    assert pick, "v1 and v2 must differ on at least one account-takeover alert"
    aid, v1_rec, v2_rec = pick
    stack.versions.switch("v2", "promote v2")
    assert stack.agent.run(aid, None, policy_only=True).brief.recommendation == v2_rec
    back = stack.versions.rollback("v2 regressed on escalation precision")
    assert back == "v1" and stack.versions.active() == "v1"
    assert stack.agent.run(aid, None, policy_only=True).brief.recommendation == v1_rec != v2_rec
    ev = stack.db.one("SELECT * FROM version_events ORDER BY id DESC LIMIT 1")
    assert ev["kind"] == "rollback" and ev["from_version"] == "v2" and ev["to_version"] == "v1" and "regressed" in ev["reason"]


def test_unknown_version_rejected(stack):
    with pytest.raises(ValueError): stack.versions.switch("v9", "x")
    with pytest.raises(ValueError): stack.versions.load("v9")
