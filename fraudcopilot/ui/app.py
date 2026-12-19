"""Fraud Investigation Copilot — Streamlit entry point.  Run: make app"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import streamlit as st  # noqa: E402

from fraudcopilot.ui.components import get_stack  # noqa: E402

st.set_page_config(page_title="Fraud Investigation Copilot", page_icon="🛡️", layout="wide")

VIEWS = Path(__file__).parent / "views"
pages = [
    st.Page(str(VIEWS / "alert_queue.py"), title="Alert Queue", icon="📋", default=True),
    st.Page(str(VIEWS / "workspace.py"), title="Investigation Workspace", icon="🔎"),
    st.Page(str(VIEWS / "versions.py"), title="Versions & Rollback", icon="🔁"),
    st.Page(str(VIEWS / "fallback_router.py"), title="Fallback & Router", icon="🧭"),
    st.Page(str(VIEWS / "evaluation.py"), title="Evaluation", icon="📊"),
    st.Page(str(VIEWS / "redteam.py"), title="Red-Team Log", icon="🧪"),
    st.Page(str(VIEWS / "audit.py"), title="Audit Log", icon="🧾"),
]
try:
    stack = get_stack()
    with st.sidebar:
        st.markdown("### 🛡️ Fraud Copilot")
        st.caption("SYNTHETIC DATA ONLY · a human analyst decides every alert · nothing moves money")
        st.markdown(f"**Active agent version:** `{stack.versions.active()}`")
        st.markdown(f"**Retriever:** {'ready' if stack.retriever_error is None else 'UNAVAILABLE — ' + stack.retriever_error}")
        active_failures = stack.injector.active()
        st.markdown(f"**Injected failures:** {', '.join(active_failures) if active_failures else 'none'}")
        st.markdown(f"**API key:** {'set (session only)' if st.session_state.get('api_key') else 'not set → fallback mode'}")
except FileNotFoundError:
    st.error("Synthetic data not found. Run `make data` and `make index`, then restart the app.")
    st.stop()
st.navigation(pages).run()
