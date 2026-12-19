"""Tool implementations over the simulated systems. Raw returns here; projection/sanitization
happens in the registry so no tool can bypass data minimization."""
from __future__ import annotations

import statistics  # noqa: F401  (kept for tool authors)
from datetime import timedelta

from fraudcopilot.data.stores import SimulatedSystems, parse_ts
from fraudcopilot.gateway.scope import Scope


def get_transaction(systems: SimulatedSystems, scope: Scope, args, cfg: dict) -> dict:
    t = systems.transaction(args.transaction_id)
    if t is None:
        return {}
    m = systems.merchant(t.merchant_id)
    card = systems.cards[t.card_id]
    return {"transaction_id": t.transaction_id, "amount": t.amount, "currency": t.currency, "ts": t.ts,
            "merchant_id": t.merchant_id, "merchant_name": m.name if m else "", "memo": t.memo,
            "channel": t.channel, "country": t.country, "card_last4": card.last4, "device_id": t.device_id,
            # present in the store, dropped by the minimizer:
            "email": systems.customers[t.customer_id].email, "pan": card.pan}


def get_recent_transactions(systems: SimulatedSystems, scope: Scope, args, cfg: dict) -> dict:
    anchor = systems.transaction(scope.transaction_id)
    end = parse_ts(anchor.ts)
    start = end - timedelta(days=args.window_days)
    rows = []
    for t in sorted(systems.card_transactions(args.card_id), key=lambda x: x.ts, reverse=True):
        ts = parse_ts(t.ts)
        if t.transaction_id == anchor.transaction_id or ts > end or ts < start:
            continue
        m = systems.merchant(t.merchant_id)
        rows.append({"ts": t.ts, "amount": t.amount, "merchant_category": m.category if m else "unknown",
                     "country": t.country, "decline_flag": t.decline_flag, "customer_id": t.customer_id})
    rows = rows[:50]
    return {"window_days": args.window_days, "count": len(rows), "transactions": rows}


def get_merchant_risk(systems: SimulatedSystems, scope: Scope, args, cfg: dict) -> dict:
    m = systems.merchant(args.merchant_id)
    return {} if m is None else m.model_dump()


def get_device_fingerprint(systems: SimulatedSystems, scope: Scope, args, cfg: dict) -> dict:
    d = systems.device(args.device_id)
    if d is None:
        return {}
    return {"device_id": d.device_id, "known_to_customer": scope.customer_id in d.known_to,
            "first_seen": d.first_seen, "accounts_seen_count": d.accounts_seen_count,
            "geo_country": d.geo_country, "risk_flags": list(d.risk_flags), "known_to": list(d.known_to)}


def get_customer_case_history(systems: SimulatedSystems, scope: Scope, args, cfg: dict) -> dict:
    cases = sorted(systems.cases_for(args.customer_id), key=lambda c: c.closed_ts or "9999", reverse=True)[: args.limit]
    return {"count": len(cases), "cases": [
        {"case_id": c.case_id, "outcome": c.outcome, "closed_ts": c.closed_ts,
         "note_excerpt": c.note if cfg.get("case_note_excerpts") else None} for c in cases]}


IMPLS = {
    "get_transaction": get_transaction,
    "get_recent_transactions": get_recent_transactions,
    "get_merchant_risk": get_merchant_risk,
    "get_device_fingerprint": get_device_fingerprint,
    "get_customer_case_history": get_customer_case_history,
}
