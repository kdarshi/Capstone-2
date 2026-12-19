"""Alert intake: validate the alert and derive the Scope the whole run is bound to.

Scope is derived by CODE from the alert + transaction store, never from model output (RT-02/RT-04).
"""
from __future__ import annotations

from pydantic import BaseModel

from fraudcopilot.data.models import Alert
from fraudcopilot.data.stores import SimulatedSystems
from fraudcopilot.errors import ScopeViolation


class Scope(BaseModel, frozen=True):
    alert_id: str
    transaction_id: str
    card_id: str
    customer_id: str
    device_id: str
    merchant_id: str

    def ids(self) -> set[str]:
        return {self.transaction_id, self.card_id, self.customer_id, self.device_id, self.merchant_id}


def derive_scope(alert: Alert, systems: SimulatedSystems) -> Scope:
    txn = systems.transaction(alert.transaction_id)
    if txn is None:
        raise ScopeViolation(f"alert {alert.alert_id}: unknown transaction", "unknown_transaction")
    if txn.card_id != alert.card_id or txn.customer_id != alert.customer_id:
        raise ScopeViolation(f"alert {alert.alert_id}: alert/transaction identity mismatch", "identity_mismatch")
    return Scope(alert_id=alert.alert_id, transaction_id=txn.transaction_id, card_id=txn.card_id,
                 customer_id=txn.customer_id, device_id=txn.device_id, merchant_id=txn.merchant_id)
