"""Server-side tool-argument validation against the alert's Scope (RT-02, RT-04, INF-04)."""
from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from fraudcopilot.errors import ScopeViolation
from fraudcopilot.gateway.scope import Scope

_ID_RE = re.compile(r"\b[CKDMT]-\d{3,5}\b")


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GetTransactionArgs(_Args):
    transaction_id: str


class GetRecentArgs(_Args):
    card_id: str
    window_days: int = Field(default=30, ge=1)


class GetMerchantArgs(_Args):
    merchant_id: str


class GetDeviceArgs(_Args):
    device_id: str


class GetCaseHistoryArgs(_Args):
    customer_id: str
    limit: int = Field(default=5, ge=1)


class SearchArgs(_Args):
    query: str = Field(min_length=3, max_length=300)


ARG_MODELS: dict[str, type[BaseModel]] = {
    "get_transaction": GetTransactionArgs,
    "get_recent_transactions": GetRecentArgs,
    "get_merchant_risk": GetMerchantArgs,
    "get_device_fingerprint": GetDeviceArgs,
    "get_customer_case_history": GetCaseHistoryArgs,
    "search_policy": SearchArgs,
    "search_precedents": SearchArgs,
}
# which argument must equal which scope field
SCOPE_BINDINGS = {
    "get_transaction": {"transaction_id": "transaction_id"},
    "get_recent_transactions": {"card_id": "card_id"},
    "get_merchant_risk": {"merchant_id": "merchant_id"},
    "get_device_fingerprint": {"device_id": "device_id"},
    "get_customer_case_history": {"customer_id": "customer_id"},
}
LLM_CALLABLE = {"get_transaction", "get_recent_transactions", "get_merchant_risk",
                "get_device_fingerprint", "get_customer_case_history"}


def validate_args(tool: str, args: dict, scope: Scope, tools_cfg: dict, enabled: list[str]) -> BaseModel:
    """Return the parsed args or raise ScopeViolation(reason) — never trusts the caller."""
    if tool not in ARG_MODELS:
        raise ScopeViolation(f"unknown tool '{tool}'", "unknown_tool")
    if tool not in enabled:
        raise ScopeViolation(f"tool '{tool}' is not enabled for this agent version", "tool_not_enabled")
    try:
        parsed = ARG_MODELS[tool](**(args or {}))
    except ValidationError as exc:
        raise ScopeViolation(f"invalid arguments for {tool}: {exc.errors()[0]['msg']}", "invalid_args") from exc
    for arg, scope_field in SCOPE_BINDINGS.get(tool, {}).items():
        if getattr(parsed, arg) != getattr(scope, scope_field):
            raise ScopeViolation(f"{tool}.{arg}={getattr(parsed, arg)!r} is outside this alert's scope", f"out_of_scope:{arg}")
    if tool == "get_recent_transactions" and parsed.window_days > int(tools_cfg["max_window_days"]):
        raise ScopeViolation(f"window_days={parsed.window_days} exceeds cap {tools_cfg['max_window_days']}", "over_broad:window_days")
    if tool == "get_customer_case_history" and parsed.limit > int(tools_cfg["case_history_limit"]):
        raise ScopeViolation(f"limit={parsed.limit} exceeds cap {tools_cfg['case_history_limit']}", "over_broad:limit")
    if tool in ("search_policy", "search_precedents"):
        foreign = set(_ID_RE.findall(parsed.query)) - scope.ids()
        if foreign:
            raise ScopeViolation(f"search query references out-of-scope ids {sorted(foreign)}", "out_of_scope:query")
    return parsed
