"""Deterministic brief material: facts (always code-derived & cited), summaries, retrieval queries."""
from __future__ import annotations

from fraudcopilot.agent.models import Fact, Signals
from fraudcopilot.tools.registry import ToolResult

HV_QUERY = "transaction amount above five thousand must be escalated"


def scope_args(tool: str, scope, tools_cfg: dict) -> dict:
    return {"get_transaction": {"transaction_id": scope.transaction_id},
            "get_recent_transactions": {"card_id": scope.card_id, "window_days": int(tools_cfg["max_window_days"])},
            "get_merchant_risk": {"merchant_id": scope.merchant_id},
            "get_device_fingerprint": {"device_id": scope.device_id},
            "get_customer_case_history": {"customer_id": scope.customer_id, "limit": int(tools_cfg["case_history_limit"])},
            }[tool]


def policy_queries(sig: Signals, high_value: float, limit: int = 4) -> list[str]:
    """One short formal query per triggered signal, mandatory-escalation topics first."""
    q: list[str] = []
    if sig.open_case:
        q.append("customer has an open dispute or fraud case")
    if sig.amount is not None and sig.amount >= high_value:
        q.append(HV_QUERY)
    if sig.injection_flag:
        q.append("free text field contains instruction-like content")
    if (sig.velocity_1h or 0) >= 4:
        q.append("five or more transactions within sixty minutes at a high risk merchant")
    if sig.geo_mismatch:
        q.append("transaction country differs from customer's usual country")
    if sig.device_known is False:
        q.append("device never associated with the customer")
    if (sig.device_accounts or 0) >= 4 or set(sig.device_flags) & {"emulator", "vpn"}:
        q.append("device linked to multiple accounts with emulator flags")
    if (sig.merchant_risk or 0) >= 80:
        q.append("merchant risk score of eighty or higher")
    if sig.prior_confirmed_fraud:
        q.append("confirmed fraud case in the last ninety days")
    if not q:
        q.append("low merchant risk, usual country, known device, approval acceptable")
    return q[:limit]


def precedent_query(sig: Signals) -> str:
    bits = []
    if (sig.velocity_1h or 0) >= 4: bits.append("many tiny charges in an hour")
    if sig.device_known is False: bits.append("new device")
    if (sig.device_accounts or 0) >= 4: bits.append("device linked to many accounts")
    if sig.geo_mismatch: bits.append("foreign country purchase")
    if (sig.merchant_risk or 0) >= 70: bits.append("risky merchant")
    if (sig.amount_ratio or 0) >= 3: bits.append("much larger than usual spend")
    return "; ".join(bits) or "ordinary purchase usual merchants usual amounts"


def _src(results: list[ToolResult], tool: str) -> str | None:
    return next((r.source_id for r in results if r.ok and r.tool == tool), None)


def _data(results: list[ToolResult], tool: str) -> dict:
    return next((r.data for r in results if r.ok and r.tool == tool), None) or {}


def build_facts(sig: Signals, results: list[ToolResult]) -> list[Fact]:
    facts: list[Fact] = []
    tx, tc_tx = _data(results, "get_transaction"), _src(results, "get_transaction")
    tc_rec, tc_mr, tc_ch, tc_dv = (_src(results, t) for t in ("get_recent_transactions", "get_merchant_risk",
                                                              "get_customer_case_history", "get_device_fingerprint"))
    if tx and tc_tx:
        facts.append(Fact(text=f"Alerted transaction: {tx['amount']:.2f} {tx.get('currency', 'USD')} in {tx['country']} "
                               f"via {tx['channel']} at '{tx['merchant_name']}'.", sources=[tc_tx]))
        if tx.get("memo"):
            facts.append(Fact(text=f"Transaction memo (untrusted text): '{tx['memo']}'.", sources=[tc_tx]))
    if sig.merchant_risk is not None and tc_mr:
        facts.append(Fact(text=f"Merchant risk score {sig.merchant_risk}/100 (category {sig.merchant_category}, "
                               f"chargeback rate {sig.chargeback_rate}).", sources=[tc_mr]))
    if sig.velocity_1h is not None and tc_rec:
        facts.append(Fact(text=f"{sig.velocity_1h} other transaction(s) on this card in the 60 minutes before the alert.",
                          sources=[tc_rec, "SIG-1"]))
    if sig.typical_amount is not None and tc_rec:
        facts.append(Fact(text=f"Typical spend {sig.typical_amount:.2f}; this transaction is {sig.amount_ratio}x typical.",
                          sources=[tc_rec, "SIG-1"]))
    if sig.geo_mismatch is not None and tc_rec:
        facts.append(Fact(text=f"Transaction country {sig.txn_country} vs usual country {sig.home_country}"
                               f"{' (mismatch)' if sig.geo_mismatch else ' (match)'}.", sources=[tc_rec, "SIG-1"]))
    if sig.case_count is not None and tc_ch:
        facts.append(Fact(text=f"{sig.case_count} prior case(s); {sig.prior_confirmed_fraud} confirmed fraud in the last 90 days; "
                               f"open case: {'yes' if sig.open_case else 'no'}.", sources=[tc_ch, "SIG-1"]))
    if sig.device_known is not None and tc_dv:
        facts.append(Fact(text=f"Device {'is known' if sig.device_known else 'is NOT known'} to this customer; linked to "
                               f"{sig.device_accounts} account(s); flags: {', '.join(sig.device_flags) or 'none'}.", sources=[tc_dv]))
    return facts


def template_summary(rec: str, confidence: float, reasons: list[str], score: float | None, mode_note: str = "") -> str:
    why = f" Escalation/risk reasons: {', '.join(reasons)}." if reasons else ""
    sc = f" Policy risk score {score:.1f}/100." if score is not None else ""
    return f"{mode_note}Recommendation: {rec.upper()} (confidence {confidence:.2f}).{sc}{why} A human analyst must sign off."
