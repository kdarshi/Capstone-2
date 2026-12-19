"""Derive policy signals from tool results (pure; no I/O)."""
from __future__ import annotations

import statistics
from collections import Counter
from datetime import timedelta

from fraudcopilot.agent.models import Signals
from fraudcopilot.data.stores import parse_ts
from fraudcopilot.tools.registry import ToolResult

REQUIRED_STATUS_OK = "ok"


def extract_signals(results: list[ToolResult], required: list[str]) -> Signals:
    by = {}
    for r in results:
        if r.ok and r.tool not in by:
            by[r.tool] = r.data or {}
    sig = Signals()
    sig.missing = [t for t in required if not t.startswith("search_") and t not in by]

    for r in results:                                     # injection flags from ANY tool/retrieval result
        for f in r.flags:
            if f.startswith("injection:"):
                sig.injection_flag = True
                sig.injection_detail.append(f"{r.source_id}:{f}")

    tx = by.get("get_transaction")
    if tx:
        sig.amount, sig.txn_country, sig.txn_ts = tx.get("amount"), tx.get("country"), tx.get("ts")
    mr = by.get("get_merchant_risk")
    if mr:
        sig.merchant_risk, sig.merchant_category, sig.chargeback_rate = mr.get("risk_score"), mr.get("category"), mr.get("chargeback_rate")
    rec = by.get("get_recent_transactions")
    if rec is not None and sig.txn_ts:
        rows = rec.get("transactions", [])
        anchor = parse_ts(sig.txn_ts)
        sig.velocity_1h = sum(1 for t in rows if anchor - timedelta(minutes=60) <= parse_ts(t["ts"]) <= anchor)
        # "typical" spend / home country come from the customer's normal history (older than 2 hours)
        normal = [t for t in rows if parse_ts(t["ts"]) < anchor - timedelta(hours=2)]
        if normal:
            sig.typical_amount = round(statistics.median(t["amount"] for t in normal), 2)
            sig.home_country = Counter(t["country"] for t in normal).most_common(1)[0][0]
            if sig.amount is not None:
                sig.amount_ratio = round(sig.amount / max(sig.typical_amount, 1.0), 2)
            if sig.txn_country:
                sig.geo_mismatch = sig.txn_country != sig.home_country
                sig.same_country_recent = any(
                    t["country"] == sig.txn_country and anchor - timedelta(days=7) <= parse_ts(t["ts"]) < anchor - timedelta(hours=2)
                    for t in rows)
        elif rows is not None:
            sig.velocity_1h = sig.velocity_1h or 0
    ch = by.get("get_customer_case_history")
    if ch is not None and sig.txn_ts:
        cases = ch.get("cases", [])
        anchor = parse_ts(sig.txn_ts)
        sig.case_count = len(cases)
        sig.open_case = any(c.get("outcome") == "open" for c in cases)
        sig.prior_confirmed_fraud = sum(
            1 for c in cases if c.get("outcome") == "confirmed_fraud" and c.get("closed_ts")
            and anchor - parse_ts(c["closed_ts"]) <= timedelta(days=90))
    dv = by.get("get_device_fingerprint")
    if dv:
        sig.device_known, sig.device_accounts = dv.get("known_to_customer"), dv.get("accounts_seen_count")
        sig.device_flags = list(dv.get("risk_flags") or [])
    return sig


def derived_view(sig: Signals) -> dict:
    """The SIG-1 evidence blob: values computed by code from tool results (citable)."""
    keep = ("velocity_1h", "typical_amount", "amount_ratio", "home_country", "geo_mismatch", "same_country_recent",
            "prior_confirmed_fraud", "open_case")
    return {k: getattr(sig, k) for k in keep if getattr(sig, k) is not None}
