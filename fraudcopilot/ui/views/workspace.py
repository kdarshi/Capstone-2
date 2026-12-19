import json

import pandas as pd
import streamlit as st

from fraudcopilot import services as svc
from fraudcopilot.errors import InvalidTransition
from fraudcopilot.ui.components import key_widget, llm_client, reason_list, require_data, status_text

stack = require_data()
st.title("Investigation Workspace")
key_widget(stack)

alerts = [a.alert_id for a in stack.systems.alerts()]
sel = st.session_state.get("selected_alert", alerts[0])
alert_id = st.selectbox("Alert", alerts, index=alerts.index(sel) if sel in alerts else 0)
st.session_state["selected_alert"] = alert_id
alert = stack.systems.alert(alert_id)
route = stack.router.route(alert)
cfg_max = stack.versions.active_config()[1]["agent"]["max_regenerations"]
c1, c2, c3, c4 = st.columns(4)
c1.metric("Amount", f"{alert.amount:,.2f}")
c2.metric("Upstream risk hint", alert.risk_hint)
c3.metric("Router tier", route.tier)
c4.metric("Agent version", stack.versions.active())
st.caption(f"Route preview: {route.reason} → `{route.model_id}`")

if st.button("Investigate this alert", type="primary"):
    try:
        with st.spinner("Calling tools, retrieving policy, writing the brief…"):
            res = stack.agent.run(alert_id, llm_client(stack))
        st.session_state["last_run"] = res.run_id
        if res.fallback_used:
            st.warning(f"Fallback activated ({res.fallback_scenario}). Rules triage used; human review required.")
        st.success(f"Brief ready in {res.latency_s:.1f}s with {res.llm_calls} model call(s).")
    except Exception as exc:  # noqa: BLE001 - UI boundary: a plain message, never a stack trace
        st.error(f"The investigation could not be completed: {type(exc).__name__}: {exc}")

brief_id = svc.latest_brief_id(stack, alert_id)
if not brief_id:
    st.info("This alert has not been investigated yet. Click **Investigate this alert**.")
    st.stop()
brief, state = svc.brief_with_state(stack, brief_id)
st.divider()
h1, h2, h3 = st.columns([2, 1, 1])
h1.subheader(f"Recommendation: {status_text(brief.recommendation)}")
h2.metric("Confidence", f"{brief.confidence:.2f}")
h3.metric("Review state", state)
if brief.banner:
    st.error(brief.banner)
if brief.mode == "guardrail":
    st.warning("Guardrail path (R3): no model wrote this brief; it contains only code-derived, cited facts.")
st.write(brief.summary)
if brief.rationale:
    st.caption(f"Model rationale (verified wording): {brief.rationale}")
st.markdown("**Why (reason codes)**")
reason_list(brief.reason_codes)
if brief.matched_clauses:
    st.caption("Mandatory policy clauses matched: " + ", ".join(brief.matched_clauses))

t1, t2, t3, t4 = st.tabs(["Evidence & claims", "Policy score", "Tool-call trace", "Routing"])
with t1:
    st.markdown("**Facts (derived by code from tool results)**")
    st.dataframe(pd.DataFrame([{"fact": f.text, "sources": ", ".join(f.sources)} for f in brief.facts]), width="stretch", hide_index=True)
    st.markdown("**Model-written claims** — verified for citations, numbers and wording, *not for meaning*. The facts above are authoritative.")
    if brief.claims:
        st.dataframe(pd.DataFrame([{"claim": c.text, "sources": ", ".join(c.sources)} for c in brief.claims]), width="stretch", hide_index=True)
    else:
        st.caption("None (fallback/guardrail brief, or no claim could be verified).")
    if brief.dropped_claims:
        with st.expander(f"{len(brief.dropped_claims)} model claim(s) were REMOVED by the verifier"):
            st.dataframe(pd.DataFrame(brief.dropped_claims), width="stretch", hide_index=True)
with t2:
    if brief.policy_score is not None:
        st.metric("Rule score (0–100)", brief.policy_score)
        st.bar_chart(pd.Series(brief.score_breakdown, name="points") if brief.score_breakdown else pd.Series({"none": 0}))
    else:
        st.caption("Not available.")
trace = svc.run_trace(stack, brief.run_id)
with t3:
    tc = pd.DataFrame(trace["tool_calls"])
    if tc.empty:
        st.caption("No tool calls recorded.")
    else:
        st.dataframe(tc, width="stretch", hide_index=True)
        st.caption("Every call — including rejected ones — is logged. `rejected_reason` shows blocked abuse.")
with t4:
    st.dataframe(pd.DataFrame(trace["routing"]), width="stretch", hide_index=True)
    if trace["fallback"]:
        st.dataframe(pd.DataFrame(trace["fallback"]), width="stretch", hide_index=True)
    st.caption(f"Run `{brief.run_id}` · version `{brief.version}` · config hash `{brief.config_hash}` · brief hash `{brief.content_hash()[:12]}`")

st.divider()
st.subheader("Analyst decision (mandatory human sign-off)")
if state == "PENDING_REVIEW":
    with st.form("signoff"):
        who = st.text_input("Analyst name")
        decision = st.radio("Your decision", ["approve", "decline", "escalate"], index=["approve", "decline", "escalate"].index(brief.recommendation), horizontal=True)
        note = st.text_area("Note (required if you override the copilot or reject the brief)")
        b1, b2 = st.columns(2)
        sign = b1.form_submit_button("Sign off", type="primary")
        rej = b2.form_submit_button("Reject brief (needs regeneration)")
    try:
        if sign:
            r = stack.review.sign_off(brief_id, who, decision, note)
            st.success(f"Signed off: {r['decision']}" + (" (OVERRIDE of the copilot recommendation)" if r["override"] else ""))
            st.rerun()
        if rej:
            if stack.review.regeneration_count(alert_id) + 1 > cfg_max:
                st.error(f"Maximum of {cfg_max} regeneration cycles reached; escalate this alert manually.")
            else:
                stack.review.reject(brief_id, who, note)
                st.info("Brief rejected. Click 'Investigate this alert' to regenerate.")
                st.rerun()
    except (ValueError, InvalidTransition) as exc:
        st.error(str(exc))
elif state == "SIGNED_OFF":
    st.success("Signed off by an analyst. Finalization is SIMULATED — no approval, decline or money movement occurs.")
    if st.button("Finalize (simulated)"):
        try:
            rec = stack.review.finalize_simulated(brief_id, "")
            st.json(rec)
            st.rerun()
        except InvalidTransition as exc:
            st.error(str(exc))
elif state == "FINALIZED_SIMULATED":
    so = stack.db.one("SELECT analyst, decision, override, note, ts FROM signoffs WHERE brief_id=? ORDER BY id DESC LIMIT 1", (brief_id,))
    st.success(f"Finalized (SIMULATED) — decision **{so['decision']}** by {so['analyst']}" + (" · override" if so["override"] else ""))
else:
    st.info(f"This brief is {state}. Investigate again to produce a new brief.")
with st.expander("Review timeline"):
    st.dataframe(pd.DataFrame(svc.review_timeline(stack, brief_id)), width="stretch", hide_index=True)
