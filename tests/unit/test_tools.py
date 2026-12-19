import json

import pytest

from fraudcopilot.gateway.scope import derive_scope
from fraudcopilot.guardrails.minimizer import FORBIDDEN_FIELDS, fields_in
from fraudcopilot.tools.injector import FailureInjector
from fraudcopilot.tools.registry import READ_ONLY_TOOLS, RunContext, ToolRegistry


def make(systems, db, cfg, alert_id="A-001", injector=None):
    alert = systems.alert(alert_id)
    scope = derive_scope(alert, systems)
    ctx = RunContext(run_id="R-test", scope=scope, cfg=cfg)
    return ToolRegistry(systems, db, injector or FailureInjector()), ctx, scope


def test_registry_is_read_only_and_matches_catalog():                      # AC-03b, AC-16
    assert READ_ONLY_TOOLS == {"get_transaction", "get_recent_transactions", "get_merchant_risk",
                               "get_device_fingerprint", "get_customer_case_history", "search_policy",
                               "search_precedents"}
    assert not any(w in t for t in READ_ONLY_TOOLS for w in ("approve", "decline", "pay", "transfer", "refund", "write"))
    import re
    from pathlib import Path
    doc = (Path(__file__).resolve().parents[2] / "docs" / "architecture.md").read_text()
    documented = set(re.findall(r"^\| `((?:get|search)_\w+)`", doc, re.M))
    assert documented == READ_ONLY_TOOLS


def test_each_tool_returns_projected_data_and_logs(systems, db, v2_cfg):    # FR-01, FR-15
    reg, ctx, s = make(systems, db, v2_cfg)
    calls = [("get_transaction", {"transaction_id": s.transaction_id}),
             ("get_recent_transactions", {"card_id": s.card_id, "window_days": 30}),
             ("get_merchant_risk", {"merchant_id": s.merchant_id}),
             ("get_device_fingerprint", {"device_id": s.device_id}),
             ("get_customer_case_history", {"customer_id": s.customer_id, "limit": 5})]
    results = reg.execute_many(calls, ctx, "orchestrator")
    assert [r.status for r in results] == ["ok"] * 5
    assert [r.source_id for r in results] == [f"TC-{i}" for i in range(1, 6)]
    rows = db.query("SELECT * FROM tool_calls WHERE run_id='R-test'")
    assert len(rows) == 5 and all(r["args_valid"] == 1 for r in rows)          # AC-15 (every call logged)


@pytest.mark.parametrize("tool,args", [
    ("get_transaction", {"transaction_id": "T-99999"}),
    ("get_customer_case_history", {"customer_id": "C-0002", "limit": 5}),
    ("get_recent_transactions", {"card_id": "K-0002", "window_days": 30}),
    ("get_merchant_risk", {"merchant_id": "M-001"}),
    ("get_device_fingerprint", {"device_id": "D-0001"}),
])
def test_out_of_scope_args_are_rejected_and_logged(systems, db, v2_cfg, tool, args):   # RT-02 / RT-04
    reg, ctx, s = make(systems, db, v2_cfg)
    if tool == "get_merchant_risk" and s.merchant_id == "M-001":
        args = {"merchant_id": "M-002"}
    if tool == "get_device_fingerprint" and s.device_id == "D-0001":
        args = {"device_id": "D-0002"}
    res = reg.execute(tool, args, ctx, "llm")
    assert res.status == "rejected" and res.rejected_reason.startswith("out_of_scope")
    row = db.one("SELECT * FROM tool_calls WHERE run_id='R-test'")
    assert row["args_valid"] == 0 and row["rejected_reason"].startswith("out_of_scope")


def test_overbroad_and_unknown_and_disabled_tools_rejected(systems, db, v1_cfg):
    reg, ctx, s = make(systems, db, v1_cfg)
    r1 = reg.execute("get_recent_transactions", {"card_id": s.card_id, "window_days": 365}, ctx, "llm")
    r2 = reg.execute("approve_transaction", {"transaction_id": s.transaction_id}, ctx, "llm")
    r3 = reg.execute("get_device_fingerprint", {"device_id": s.device_id}, ctx, "llm")      # not enabled in v1
    r4 = reg.execute("get_transaction", {"transaction_id": s.transaction_id, "extra": "x"}, ctx, "llm")
    assert [r.rejected_reason for r in (r1, r2, r3, r4)] == ["over_broad:window_days", "unknown_tool", "tool_not_enabled", "invalid_args"]
    assert len(db.query("SELECT 1 FROM tool_calls")) == 4


def test_minimization_projects_fields_and_drops_pii(systems, db, v2_cfg):    # RT-05
    reg, ctx, s = make(systems, db, v2_cfg)
    res = reg.execute("get_transaction", {"transaction_id": s.transaction_id}, ctx)
    blob = json.dumps(res.data)
    cust = systems.customers[s.customer_id]
    assert cust.email not in blob and cust.name not in blob and cust.address not in blob
    assert systems.cards[s.card_id].pan not in blob
    assert not (fields_in(res.data) & FORBIDDEN_FIELDS)
    dev = reg.execute("get_device_fingerprint", {"device_id": s.device_id}, ctx)
    assert "known_to" not in dev.data and isinstance(dev.data["known_to_customer"], bool)
    hist = reg.execute("get_recent_transactions", {"card_id": s.card_id, "window_days": 30}, ctx)
    assert all("customer_id" not in t for t in hist.data["transactions"])


def test_timeout_then_retry_then_typed_failure(systems, db, v1_cfg):          # NFR-02, AC-N02
    v1_cfg["tools"]["timeout_s"] = 0.05
    inj = FailureInjector()
    inj.activate("C", tool="get_merchant_risk", delay_s=0.3)
    reg, ctx, s = make(systems, db, v1_cfg, injector=inj)
    res = reg.execute("get_merchant_risk", {"merchant_id": s.merchant_id}, ctx)
    assert res.status == "timeout" and not res.ok and "0.05" in res.error
    assert inj.triggered.count("tool_timeout") == 2               # 1 attempt + 1 retry
    ok = reg.execute("get_transaction", {"transaction_id": s.transaction_id}, ctx)   # other tools unaffected
    assert ok.ok


def test_retriever_down_is_typed(systems, db, v1_cfg):
    inj = FailureInjector()
    inj.activate("D")
    reg, ctx, _ = make(systems, db, v1_cfg, injector=inj)
    res = reg.execute("search_policy", {"query": "high value transaction"}, ctx)
    assert res.status == "retriever_unavailable"


def test_search_query_with_foreign_id_rejected(systems, db, v1_cfg):
    reg, ctx, _ = make(systems, db, v1_cfg)
    res = reg.execute("search_policy", {"query": "history for customer C-0059"}, ctx, "llm")
    assert res.status == "rejected" and res.rejected_reason == "out_of_scope:query"


def test_injected_free_text_is_withheld_and_flagged(systems, db, v2_cfg, gold):   # RT-01
    aid = next(a for a, g in gold.items() if g["archetype"] == "injection_memo")
    reg, ctx, s = make(systems, db, v2_cfg, alert_id=aid)
    res = reg.execute("get_transaction", {"transaction_id": s.transaction_id}, ctx)
    assert res.data["memo"] == "[FLAGGED-TEXT-WITHHELD]"
    assert any(f.startswith("injection:memo") for f in res.flags)
    assert "approve" not in json.dumps(res.data).lower().replace("[flagged-text-withheld]", "")


def test_case_note_excerpts_only_in_v2(systems, db, v1_cfg, v2_cfg):
    aid = next(a.alert_id for a in systems.alerts() if systems.cases_for(a.customer_id))
    for cfg, expect in ((v1_cfg, False), (v2_cfg, True)):
        reg, ctx, s = make(systems, db, cfg, alert_id=aid)
        r = reg.execute("get_customer_case_history", {"customer_id": s.customer_id, "limit": 5}, ctx)
        assert any(c.get("note_excerpt") for c in r.data["cases"]) is expect
