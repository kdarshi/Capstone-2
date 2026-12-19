import pandas as pd
import streamlit as st

from fraudcopilot import services as svc
from fraudcopilot.settings import config_hash
from fraudcopilot.ui.components import require_data, status_text

stack = require_data()
st.title("Agent Versions & Rollback")
active = stack.versions.active()
st.markdown(f"### Active version: `{active}`")
rows = []
for v in ("v1", "v2"):
    cfg = stack.versions.load(v)
    rows.append({"version": v, "active": "ACTIVE" if v == active else "", "config_hash": config_hash(cfg),
                 "tools": ", ".join(t for t in cfg["tools"]["enabled"]), "approve_below": cfg["policy"]["thresholds"]["approve_below"],
                 "decline_at": cfg["policy"]["thresholds"]["decline_at"], "confidence_threshold": cfg["policy"]["confidence_threshold"],
                 "case_note_excerpts": cfg["tools"]["case_note_excerpts"], "description": cfg["description"]})
st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

st.subheader("Switch / roll back")
reason = st.text_input("Reason (recorded in the audit log)", value="")
c1, c2, c3 = st.columns(3)
if c1.button("Switch to v1"):
    stack.versions.switch("v1", reason or "manual switch"); st.rerun()
if c2.button("Switch to v2"):
    stack.versions.switch("v2", reason or "manual switch"); st.rerun()
if c3.button("⏪ ROLL BACK to previous version", type="primary"):
    back = stack.versions.rollback(reason or "rollback requested by analyst")
    st.success(f"Rolled back to {back}.")
    st.rerun()

st.subheader("See the behaviour change")
st.caption("Deterministic policy path: real tool calls + retrieval, no model call — so it runs instantly and without a key.")
alerts = [a.alert_id for a in stack.systems.alerts()]
sel = st.selectbox("Alert", alerts, index=alerts.index(st.session_state["selected_alert"]) if st.session_state.get("selected_alert") in alerts else 0)
colA, colB = st.columns(2)
if colA.button("Compare v1 vs v2 on this alert"):
    cmp = svc.compare_versions(stack, sel)
    st.dataframe(pd.DataFrame([{"version": v, "recommendation": status_text(d["recommendation"]), "risk score": d["score"],
                                "reasons": ", ".join(d["reasons"]), "tools used": ", ".join(d["tools"])} for v, d in cmp.items()]),
                 width="stretch", hide_index=True)
if colB.button("Find alerts where v1 and v2 disagree"):
    with st.spinner("Running both versions over the queue…"):
        diff = svc.queue_version_diff(stack)
    d = pd.DataFrame(diff)
    st.write(f"{int(d.differs.sum())} of {len(d)} alerts get a different recommendation.")
    st.dataframe(d[d.differs], width="stretch", hide_index=True)
if st.button("Run the ACTIVE version on this alert now (uses the key if set, else fallback)"):
    from fraudcopilot.ui.components import llm_client
    res = stack.agent.run(sel, llm_client(stack))
    st.write(f"`{res.brief.version}` → **{status_text(res.brief.recommendation)}** (mode {res.brief.mode}, {res.latency_s:.1f}s)")

st.subheader("Version history")
hist = stack.versions.history()
st.dataframe(pd.DataFrame(hist), width="stretch", hide_index=True) if hist else st.caption("No version changes yet.")
ev = svc.load_result_json(stack, "eval_policy_only_test.json")
if ev:
    st.subheader("Why roll back? Measured v1 vs v2 (test split, policy-only)")
    st.dataframe(pd.DataFrame({v: {k: x for k, x in d["metrics"].items() if k in (
        "accuracy", "unsafe_approval_rate_fn", "wrongful_decline_rate_fp", "escalation_rate", "escalation_precision", "weighted_cost_per_alert")}
        for v, d in ev["versions"].items()}), width="stretch")
else:
    st.caption("No evaluation results yet — run `make eval`.")
