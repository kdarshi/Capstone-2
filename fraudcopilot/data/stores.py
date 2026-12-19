"""Simulated internal systems: read-only stores over the synthetic JSON files."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from fraudcopilot.data.models import Alert, Card, CaseRecord, Customer, Device, Merchant, Transaction


def parse_ts(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")


class SimulatedSystems:
    """Stands in for the transaction, device, merchant and case-management systems."""

    def __init__(self, source_dir: Path | str):
        d = Path(source_dir)

        def load(name, model):
            return [model(**row) for row in json.loads((d / name).read_text())]

        self.customers = {c.customer_id: c for c in load("customers.json", Customer)}
        self.cards = {c.card_id: c for c in load("cards.json", Card)}
        self.devices = {c.device_id: c for c in load("devices.json", Device)}
        self.merchants = {c.merchant_id: c for c in load("merchants.json", Merchant)}
        self.transactions = {c.transaction_id: c for c in load("transactions.json", Transaction)}
        self._cases = load("cases.json", CaseRecord)
        self._alerts = load("alerts.json", Alert)
        self._by_card: dict[str, list[Transaction]] = {}
        for t in self.transactions.values():
            self._by_card.setdefault(t.card_id, []).append(t)

    # ---- alert queue (ingestion)
    def alerts(self) -> list[Alert]:
        return list(self._alerts)

    def alert(self, alert_id: str) -> Alert | None:
        return next((a for a in self._alerts if a.alert_id == alert_id), None)

    # ---- operational systems (only reachable through tools)
    def transaction(self, transaction_id: str) -> Transaction | None:
        return self.transactions.get(transaction_id)

    def card_transactions(self, card_id: str) -> list[Transaction]:
        return list(self._by_card.get(card_id, []))

    def merchant(self, merchant_id: str) -> Merchant | None:
        return self.merchants.get(merchant_id)

    def device(self, device_id: str) -> Device | None:
        return self.devices.get(device_id)

    def cases_for(self, customer_id: str) -> list[CaseRecord]:
        return [c for c in self._cases if c.customer_id == customer_id]
