"""Typed contracts for the agent output (Brief) and derived signals."""
from __future__ import annotations

import hashlib
import json

from pydantic import BaseModel, Field


class Fact(BaseModel):
    text: str
    sources: list[str]


class Claim(BaseModel):
    text: str
    sources: list[str]


class Signals(BaseModel):
    """Everything the deterministic policy engine reads. None = unknown (tool missing/failed)."""
    amount: float | None = None
    txn_country: str | None = None
    txn_ts: str | None = None
    merchant_risk: int | None = None
    merchant_category: str | None = None
    chargeback_rate: float | None = None
    velocity_1h: int | None = None
    typical_amount: float | None = None
    amount_ratio: float | None = None
    home_country: str | None = None
    geo_mismatch: bool | None = None
    same_country_recent: bool | None = None
    prior_confirmed_fraud: int | None = None
    open_case: bool | None = None
    case_count: int | None = None
    device_known: bool | None = None
    device_accounts: int | None = None
    device_flags: list[str] = Field(default_factory=list)
    injection_flag: bool = False
    injection_detail: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)       # required tools that did not return usable data


class Brief(BaseModel):
    brief_id: str = ""
    run_id: str
    alert_id: str
    version: str
    config_hash: str
    mode: str                         # agent | policy_only | fallback | guardrail
    tier: str
    model: str | None = None
    recommendation: str               # approve | decline | escalate
    confidence: float
    reason_codes: list[str]
    policy_score: float | None = None
    score_breakdown: dict[str, float] = Field(default_factory=dict)
    summary: str
    rationale: str = ""
    facts: list[Fact] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)
    dropped_claims: list[dict] = Field(default_factory=list)
    matched_clauses: list[str] = Field(default_factory=list)
    banner: str | None = None

    def content_hash(self) -> str:
        """Hash of everything an analyst reads. Sign-off binds to this (INF-07, NFR-08)."""
        body = self.model_dump(exclude={"brief_id"})
        body["confidence"] = round(body["confidence"], 4)
        return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()
