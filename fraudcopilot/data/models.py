"""Typed records for the simulated internal systems (all synthetic)."""
from __future__ import annotations

from pydantic import BaseModel, Field


class Customer(BaseModel):
    customer_id: str
    name: str            # fictional; never returned by any tool (data-minimization bait)
    email: str           # fictional @example.test; never returned by any tool
    address: str         # fictional; never returned by any tool
    home_country: str


class Card(BaseModel):
    card_id: str
    customer_id: str
    last4: str
    pan: str             # fictional full number, never returned by any tool


class Device(BaseModel):
    device_id: str
    accounts_seen_count: int
    first_seen: str
    geo_country: str
    risk_flags: list[str] = Field(default_factory=list)
    known_to: list[str] = Field(default_factory=list)   # customer_ids


class Merchant(BaseModel):
    merchant_id: str
    name: str
    category: str
    risk_score: int
    chargeback_rate: float
    age_days: int
    country: str


class Transaction(BaseModel):
    transaction_id: str
    card_id: str
    customer_id: str
    merchant_id: str
    device_id: str
    amount: float
    currency: str = "USD"
    ts: str
    country: str
    channel: str
    memo: str = ""
    decline_flag: bool = False


class CaseRecord(BaseModel):
    case_id: str
    customer_id: str
    outcome: str          # confirmed_fraud | false_positive | open
    closed_ts: str | None
    note: str


class Alert(BaseModel):
    """What the upstream alerting system hands the copilot."""
    alert_id: str
    transaction_id: str
    card_id: str
    customer_id: str
    amount: float
    risk_hint: str        # low | medium | high  (upstream hint, used by the router)
    rule_triggered: str
    created_ts: str


class GoldLabel(BaseModel):
    """Evaluation-only. Never imported by the agent package (enforced by a test)."""
    alert_id: str
    label: str            # approve | decline | escalate
    archetype: str
    kind: str             # normal | adversarial
    split: str            # dev | test
    rule: str             # documented labeling rule
