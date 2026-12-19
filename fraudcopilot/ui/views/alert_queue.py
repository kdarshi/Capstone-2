import pandas as pd
import streamlit as st

from fraudcopilot.services import queue_rows
from fraudcopilot.ui.components import require_data

stack = require_data()
st.title("Alert Queue")
st.caption("Real-time fraud alerts (synthetic). Select an alert, then open the Investigation Workspace.")

rows = queue_rows(stack)
if not rows:
    st.info("The queue is empty. Run `make data` to generate synthetic alerts.")
    st.stop()
df = pd.DataFrame(rows)
c1, c2, c3 = st.columns([2, 2, 2])
search = c1.text_input("Search alert id", placeholder="e.g. A-007")
risk = c2.multiselect("Risk hint", sorted(df.risk_hint.unique()), default=sorted(df.risk_hint.unique()))
status = c3.selectbox("Status", ["All"] + sorted(df.status.unique()))
view = df[df.risk_hint.isin(risk)]
if search:
    view = view[view.alert_id.str.contains(search.strip(), case=False)]
if status != "All":
    view = view[view.status == status]
st.dataframe(view.drop(columns=["brief_id"]), width="stretch", hide_index=True)
if view.empty:
    st.info("No alerts match these filters.")
    st.stop()
pick = st.selectbox("Alert to investigate", view.alert_id.tolist(),
                    index=0 if st.session_state.get("selected_alert") not in view.alert_id.tolist()
                    else view.alert_id.tolist().index(st.session_state["selected_alert"]))
st.session_state["selected_alert"] = pick
if st.button("Open in Investigation Workspace", type="primary"):
    st.switch_page("views/workspace.py")
n_done = int((df.status != "NOT_INVESTIGATED").sum())
st.caption(f"{len(df)} alerts · {n_done} investigated · {int((df.status == 'PENDING_REVIEW').sum())} awaiting analyst sign-off")
