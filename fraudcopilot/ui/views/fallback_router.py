import pandas as pd
import streamlit as st

from fraudcopilot import services as svc
from fraudcopilot.tools.injector import SCENARIOS
from fraudcopilot.ui.components import key_widget, llm_client, require_data, status_text

stack = require_data()
st.title("Fallback & Model Router")
tab1, tab2 = st.tabs(["Simulate failures (fallback)", "Model router"])

with tab1:
    st.caption("Switch a failure ON, then run an alert. The agent must degrade to deterministic rules triage, say so, and keep a human in the loop.")
    labels = {"A": "A · LLM provider down", "B": "B · LLM timeout", "C": "C · A tool hangs past its timeout",
              "D": "D · Vector store / retriever down", "E": "E · Model returns malformed output"}
    active = set(stack.injector.active())
    cols = st.columns(5)
    for i, (k, name) in enumerate(SCENARIOS.items()):
        on = cols[i].toggle(labels[k], value=name in active, key=f"inj_{k}")
        if on and name not in active:
            tool = st.session_state.get("inj_tool", "get_merchant_risk")
            stack.injector.activate(k, **({"tool": tool, "delay_s": 5.0} if k == "C" else {}))
        if not on and name in active:
            stack.injector.deactivate(k)
    st.selectbox("Tool that hangs in scenario C", ["get_merchant_risk", "get_transaction", "get_recent_transactions",
                                                    "get_customer_case_history", "get_device_fingerprint", "*"], key="inj_tool")
    st.markdown(f"**Active failures:** {', '.join(stack.injector.active()) or 'none'}")
    key_widget(stack)
    alerts = [a.alert_id for a in stack.systems.alerts()]
    alert_id = st.selectbox("Alert to run", alerts, key="fb_alert")
    if st.button("Run alert now", type="primary"):
        with st.spinner("Running…"):
            res = stack.agent.run(alert_id, llm_client(stack))
        b = res.brief
        if res.fallback_used:
            st.error(f"FALLBACK ACTIVATED — scenario: {res.fallback_scenario}")
        else:
            st.success("No fallback: the full agent completed.")
        st.markdown(f"Recommendation: **{status_text(b.recommendation)}** · mode `{b.mode}` · {res.latency_s:.1f}s · codes: {', '.join(b.reason_codes)}")
        if b.banner:
            st.warning(b.banner)
        st.write(b.summary)
        tr = svc.run_trace(stack, b.run_id)
        st.dataframe(pd.DataFrame(tr["tool_calls"])[["source_id", "tool", "status", "latency_ms", "initiated_by"]], width="stretch", hide_index=True)
        if tr["fallback"]:
            st.dataframe(pd.DataFrame(tr["fallback"]), width="stretch", hide_index=True)
    ev = stack.db.query("SELECT ts, run_id, scenario, detail FROM fallback_events ORDER BY id DESC LIMIT 20")
    if ev:
        st.subheader("Recent fallback events")
        st.dataframe(pd.DataFrame(ev), width="stretch", hide_index=True)

with tab2:
    st.caption("Policy (config/routing.yaml): risk tier + amount → model. R3 (guardrail trip / insufficient evidence) makes NO model call.")
    cfg = stack.routing_cfg
    st.dataframe(pd.DataFrame([{"tier": t["name"], "model": cfg["models"][t["model"]]["id"], "rule": t["reason"]} for t in cfg["tiers"]]
                              + [{"tier": "R3", "model": "— (no LLM)", "rule": cfg["r3"]["reason"]}]), width="stretch", hide_index=True)
    models = [m["id"] for m in cfg["models"].values()]
    down = st.multiselect("Simulate these models being unavailable", models)
    try:
        prev = pd.DataFrame(svc.routing_preview(stack, set(down)))
    except Exception as exc:  # noqa: BLE001 - UI boundary: no other model to switch to
        st.error(f"No model is left to route to ({type(exc).__name__}). With a single configured model there is nothing to switch to.")
        st.stop()
    st.write("Alerts per tier / model:")
    st.dataframe(prev.groupby(["tier", "model"]).size().reset_index(name="alerts"), width="stretch", hide_index=True)
    if down:
        sw = prev[prev.switched_from != ""]
        st.info(f"{len(sw)} alert(s) would be switched to another model — explicitly logged, never silent.")
    with st.expander("Per-alert routing decisions"):
        st.dataframe(prev, width="stretch", hide_index=True)
    rd = stack.db.query("SELECT ts, run_id, stage, tier, model, mode, switched_from FROM routing_decisions ORDER BY id DESC LIMIT 20")
    if rd:
        st.subheader("Recent routing decisions (from real runs)")
        st.dataframe(pd.DataFrame(rd), width="stretch", hide_index=True)
