import pandas as pd
import streamlit as st

from fraudcopilot.ui.components import require_data

stack = require_data()
st.title("Audit Log")
st.caption("Every tool call (including rejected ones), run, routing decision, fallback event, version change and review transition.")
TABLES = {
    "Tool calls": "SELECT ts, run_id, source_id, tool, args_json, args_valid, rejected_reason, status, latency_ms, bytes_returned, initiated_by, flags FROM tool_calls ORDER BY id DESC LIMIT 1000",
    "Runs": "SELECT run_id, alert_id, version, config_hash, tier, model, status, mode, latency_ms, llm_calls, est_cost, fallback_used, started_ts FROM runs ORDER BY started_ts DESC LIMIT 500",
    "Briefs": "SELECT brief_id, run_id, alert_id, version, recommendation, confidence, reason_codes, mode, state, brief_hash, created_ts FROM briefs ORDER BY created_ts DESC LIMIT 500",
    "Sign-offs": "SELECT ts, brief_id, analyst, decision, override, note, brief_hash FROM signoffs ORDER BY id DESC",
    "Review transitions": "SELECT ts, brief_id, from_state, to_state, actor FROM review_events ORDER BY id DESC LIMIT 500",
    "Routing decisions": "SELECT ts, run_id, stage, tier, model, mode, switched_from, reason FROM routing_decisions ORDER BY id DESC LIMIT 500",
    "Fallback events": "SELECT ts, run_id, scenario, detail FROM fallback_events ORDER BY id DESC",
    "Version events": "SELECT ts, kind, from_version, to_version, reason, actor FROM version_events ORDER BY id DESC",
}
choice = st.selectbox("Table", list(TABLES))
df = pd.DataFrame(stack.db.query(TABLES[choice]))
if df.empty:
    st.info("No rows yet. Investigate an alert first.")
else:
    flt = st.text_input("Filter (substring on any column)")
    if flt:
        df = df[df.astype(str).apply(lambda r: r.str.contains(flt, case=False).any(), axis=1)]
    st.dataframe(df, width="stretch", hide_index=True)
    st.download_button("Download CSV", df.to_csv(index=False), file_name=f"{choice.lower().replace(' ', '_')}.csv")
