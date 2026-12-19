"""End-to-end UI flow via Streamlit AppTest (offline: no API key => the deterministic fallback path).
Uses the repo's generated data (`make data && make index`) with a temporary database."""
import pytest
from streamlit.testing.v1 import AppTest

from tests.conftest import REPO

pytestmark = pytest.mark.skipif(not (REPO / "data/source/alerts.json").exists() or not (REPO / "data/index/signature.json").exists(),
                                reason="run `make data && make index` first")


def click(at, label):
    next(b for b in at.button if b.label == label).click()
    return at.run()


def test_investigate_signoff_finalize_flow(tmp_path, monkeypatch):
    monkeypatch.setenv("FRAUDCOPILOT_DB_PATH", str(tmp_path / "ui.db"))
    at = AppTest.from_file(str(REPO / "fraudcopilot/ui/views/workspace.py"), default_timeout=180)
    at.session_state["selected_alert"] = "A-001"
    at.run()
    assert not at.exception, at.exception
    assert any("FALLBACK mode" in w.value for w in at.warning)                    # no key => clearly announced
    assert any("not been investigated" in i.value for i in at.info)               # empty state
    at = click(at, "Investigate this alert")
    assert not at.exception, at.exception
    assert any("FALLBACK" in e.value for e in at.error)                           # banner on the brief
    assert any("Analyst decision" in s.value for s in at.subheader)
    # sign-off requires a name
    at = click(at, "Sign off")
    assert any("analyst name is required" in e.value for e in at.error)
    next(t for t in at.text_input if t.label == "Analyst name").set_value("Dana Analyst")   # form values travel with the submit run
    at = click(at, "Sign off")
    assert not at.exception, at.exception
    assert any("Finalize (simulated)" == b.label for b in at.button)
    at = click(at, "Finalize (simulated)")
    assert any("SIMULATED" in s.value for s in at.success)
    # the database shows the full review trail
    import sqlite3
    c = sqlite3.connect(tmp_path / "ui.db")
    states = [r[0] for r in c.execute("SELECT to_state FROM review_events ORDER BY id")]
    assert states == ["DRAFT", "PENDING_REVIEW", "SIGNED_OFF", "FINALIZED_SIMULATED"]


def test_every_page_renders_without_exception(tmp_path, monkeypatch):
    monkeypatch.setenv("FRAUDCOPILOT_DB_PATH", str(tmp_path / "ui2.db"))
    for page in ("alert_queue", "versions", "fallback_router", "evaluation", "redteam", "audit", "workspace"):
        at = AppTest.from_file(str(REPO / f"fraudcopilot/ui/views/{page}.py"), default_timeout=180)
        at.run()
        assert not at.exception, (page, at.exception)
