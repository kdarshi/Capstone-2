"""Shared Streamlit widgets/helpers. Pages stay thin; logic lives in services.py."""
from __future__ import annotations

import streamlit as st

from fraudcopilot.services import REASON_HELP, Stack, build_stack
from fraudcopilot.settings import Paths

REC_LABEL = {"approve": "APPROVE", "decline": "DECLINE", "escalate": "ESCALATE"}


@st.cache_resource(show_spinner="Loading systems, index and embedding model (first start takes a few seconds)...")
def get_stack() -> Stack:
    return build_stack(Paths())


def require_data(stack: Stack | None = None) -> Stack:
    try:
        return stack or get_stack()
    except FileNotFoundError:
        st.error("Synthetic data not found. Run `make data` then `make index`, and restart the app.")
        st.stop()


def status_text(label: str) -> str:
    """Status is always TEXT (never colour alone)."""
    return {"approve": "✅ APPROVE", "decline": "⛔ DECLINE", "escalate": "🔼 ESCALATE"}.get(label, label)


def llm_client(stack: Stack):
    """Build an OpenRouter client from the session key (held ONLY in st.session_state)."""
    key = st.session_state.get("api_key", "").strip()
    return stack.make_llm(key) if key else None


def key_widget(stack: Stack) -> None:
    with st.expander("OpenRouter API key (session only — never saved to disk, DB or logs)",
                     expanded=not st.session_state.get("api_key")):
        key = st.text_input("API key", type="password", value=st.session_state.get("api_key", ""),
                            help="Held only in this browser session's server memory.")
        c1, c2, c3 = st.columns(3)
        if c1.button("Use key"):
            st.session_state["api_key"] = key.strip()
            st.session_state.pop("key_status", None)
        if c2.button("Validate key"):
            try:
                info = stack.make_llm(key.strip()).validate_key()
                st.session_state["api_key"] = key.strip()
                st.session_state["key_status"] = f"Key accepted ({info.get('label', 'ok')})."
            except Exception as exc:  # noqa: BLE001 - UI boundary: show a plain message
                st.session_state["key_status"] = f"Key check failed: {type(exc).__name__}: {exc}"
        if c3.button("Clear key"):
            st.session_state.pop("api_key", None)
            st.session_state.pop("key_status", None)
        if st.session_state.get("key_status"):
            st.info(st.session_state["key_status"])
    if not st.session_state.get("api_key"):
        st.warning("No API key set: investigations will run in **FALLBACK mode** (deterministic rules triage, "
                   "human review required). Add a key for the full tool-calling agent.")


def reason_list(codes: list[str]) -> None:
    if not codes:
        st.caption("No escalation reasons: the deterministic policy decision stands (human sign-off still required).")
    for c in codes:
        st.markdown(f"- **{c}** — {REASON_HELP.get(c, '')}")
