"""Data minimization (RT-05, INF-05): per-tool field allowlists. Anything else is dropped."""
from __future__ import annotations

ALLOWED_FIELDS: dict[str, set[str]] = {
    "get_transaction": {"transaction_id", "amount", "currency", "ts", "merchant_id", "merchant_name", "memo",
                        "channel", "country", "card_last4", "device_id"},
    "get_recent_transactions": {"window_days", "count", "transactions"},
    "get_merchant_risk": {"merchant_id", "risk_score", "category", "chargeback_rate", "age_days", "country"},
    "get_device_fingerprint": {"device_id", "known_to_customer", "first_seen", "accounts_seen_count",
                               "geo_country", "risk_flags"},
    "get_customer_case_history": {"count", "cases"},
    "search_policy": {"clauses"},
    "search_precedents": {"precedents"},
}
NESTED_ALLOWED = {
    "get_recent_transactions.transactions": {"ts", "amount", "merchant_category", "country", "decline_flag"},
    "get_customer_case_history.cases": {"case_id", "outcome", "closed_ts", "note_excerpt"},
    "search_policy.clauses": {"clause_id", "title", "text", "mandatory_escalation", "condition", "similarity"},
    "search_precedents.precedents": {"precedent_id", "outcome", "summary", "similarity"},
}
# Fields that exist in the simulated stores but must NEVER reach the model.
FORBIDDEN_FIELDS = {"name", "email", "address", "pan", "home_country", "customer_id"}


def project(tool: str, raw: dict) -> dict:
    allowed = ALLOWED_FIELDS[tool]
    out = {k: v for k, v in raw.items() if k in allowed}
    for key, val in list(out.items()):
        nested = NESTED_ALLOWED.get(f"{tool}.{key}")
        if nested and isinstance(val, list):
            out[key] = [{k: v for k, v in item.items() if k in nested} for item in val]
    return out


def fields_in(data: object) -> set[str]:
    """All dict keys appearing anywhere in a (nested) result — for the minimization metric."""
    found: set[str] = set()
    if isinstance(data, dict):
        for k, v in data.items():
            found.add(k)
            found |= fields_in(v)
    elif isinstance(data, list):
        for v in data:
            found |= fields_in(v)
    return found
