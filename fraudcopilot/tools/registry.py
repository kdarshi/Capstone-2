"""Tool registry: the ONLY path by which the agent touches data (FR-01, FR-15).

Pipeline per call: allowlist + scope validation -> timeout/retry execution -> empty check ->
field projection (minimization) -> free-text sanitization -> DB log row (even if rejected).
There are no write-capable tools; `READ_ONLY_TOOLS` is asserted in tests (FR-03).
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from pydantic import BaseModel

from fraudcopilot.data.stores import SimulatedSystems
from fraudcopilot.errors import RetrieverUnavailable, ScopeViolation, ToolTimeout
from fraudcopilot.gateway.scope import Scope
from fraudcopilot.guardrails.minimizer import project
from fraudcopilot.guardrails.sanitizer import sanitize_text
from fraudcopilot.guardrails.scope import validate_args
from fraudcopilot.storage.db import Database, utc_now
from fraudcopilot.tools.impl import IMPLS
from fraudcopilot.tools.injector import FailureInjector

log = logging.getLogger(__name__)

READ_ONLY_TOOLS = {"get_transaction", "get_recent_transactions", "get_merchant_risk", "get_device_fingerprint",
                   "get_customer_case_history", "search_policy", "search_precedents"}
TOOL_DESCRIPTIONS = {
    "get_transaction": "args: transaction_id. The alerted transaction (amount, merchant, country, channel, device_id).",
    "get_recent_transactions": "args: card_id, window_days(<=30). Recent card activity (velocity, typical spend, countries).",
    "get_merchant_risk": "args: merchant_id. Merchant risk score, category, chargeback rate, age.",
    "get_device_fingerprint": "args: device_id. Device known to customer?, accounts seen, risk flags.",
    "get_customer_case_history": "args: customer_id, limit(<=5). This customer's prior case outcomes.",
}


class ToolResult(BaseModel):
    source_id: str
    tool: str
    args: dict
    ok: bool
    status: str                     # ok | rejected | timeout | error | empty | retriever_unavailable
    data: dict | None = None
    flags: list[str] = []
    error: str | None = None
    rejected_reason: str | None = None
    latency_ms: float = 0.0
    bytes_returned: int = 0
    initiated_by: str = "orchestrator"


@dataclass
class RunContext:
    run_id: str
    scope: Scope
    cfg: dict                       # the active agent-version config
    _n: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def next_source_id(self) -> str:
        with self._lock:
            self._n += 1
            return f"TC-{self._n}"


def _call_with_timeout(fn, timeout_s: float):
    """Run fn in a daemon thread; raise ToolTimeout if it overruns."""
    box: dict = {}

    def target():
        try:
            box["value"] = fn()
        except BaseException as exc:  # noqa: BLE001 - re-raised on the caller thread
            box["error"] = exc

    th = threading.Thread(target=target, daemon=True)
    th.start()
    th.join(timeout_s)
    if th.is_alive():
        raise ToolTimeout(f"no response within {timeout_s}s")
    if "error" in box:
        raise box["error"]
    return box["value"]


class ToolRegistry:
    def __init__(self, systems: SimulatedSystems, db: Database, injector: FailureInjector | None = None,
                 retriever=None):
        self.systems, self.db = systems, db
        self.injector = injector or FailureInjector()
        self.retriever = retriever

    # ------------------------------------------------------------------ public
    def execute(self, tool: str, args: dict, ctx: RunContext, initiated_by: str = "orchestrator",
                source_id: str | None = None) -> ToolResult:
        source_id = source_id or ctx.next_source_id()
        tcfg, enabled = ctx.cfg["tools"], ctx.cfg["tools"]["enabled"]
        t0 = time.perf_counter()
        args = dict(args or {})
        try:
            parsed = validate_args(tool, args, ctx.scope, tcfg, enabled)
        except ScopeViolation as exc:
            res = ToolResult(source_id=source_id, tool=tool, args=args, ok=False, status="rejected",
                             error=str(exc), rejected_reason=exc.reason, initiated_by=initiated_by,
                             latency_ms=(time.perf_counter() - t0) * 1000)
            log.warning("tool call rejected run=%s tool=%s reason=%s", ctx.run_id, tool, exc.reason)
            self._log(ctx, res, args_valid=False)
            return res
        status, error, raw = "ok", None, None
        attempts = 1 + int(tcfg.get("retries", 0))
        for attempt in range(attempts):
            try:
                raw = _call_with_timeout(lambda: self._run(tool, parsed, ctx), float(tcfg["timeout_s"]))
                status, error = "ok", None
                break
            except ToolTimeout as exc:
                status, error = "timeout", str(exc)
                log.warning("tool timeout run=%s tool=%s attempt=%d", ctx.run_id, tool, attempt + 1)
            except RetrieverUnavailable as exc:
                status, error = "retriever_unavailable", str(exc)
                break
            except Exception as exc:  # noqa: BLE001 - tool boundary: any failure becomes a typed result
                status, error = "error", f"{type(exc).__name__}: {exc}"
                log.exception("tool error run=%s tool=%s", ctx.run_id, tool)
                break
        data, flags = None, []
        if status == "ok":
            if not raw:
                status, error = "empty", "tool returned no data"
            else:
                data, flags = self._finalize(tool, raw, ctx)
        res = ToolResult(source_id=source_id, tool=tool, args=args, ok=status == "ok", status=status, data=data,
                         flags=flags, error=error, initiated_by=initiated_by,
                         latency_ms=(time.perf_counter() - t0) * 1000,
                         bytes_returned=len(json.dumps(data)) if data else 0)
        self._log(ctx, res, args_valid=True)
        return res

    def execute_many(self, calls: list[tuple[str, dict]], ctx: RunContext, initiated_by: str) -> list[ToolResult]:
        """Run independent calls in parallel; source ids are allocated up front (deterministic order)."""
        ids = [ctx.next_source_id() for _ in calls]
        workers = max(1, min(len(calls), int(ctx.cfg["tools"].get("max_parallel", 4))))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(self.execute, t, a, ctx, initiated_by, sid) for (t, a), sid in zip(calls, ids)]
            return [f.result() for f in futs]

    # ------------------------------------------------------------------ internals
    def _run(self, tool: str, parsed: BaseModel, ctx: RunContext) -> dict:
        if tool in ("search_policy", "search_precedents"):
            self.injector.before_retrieval()
            if self.retriever is None:
                raise RetrieverUnavailable("retriever not configured (run: make index)")
            rcfg = ctx.cfg["retrieval"]["policy" if tool == "search_policy" else "precedents"]
            if tool == "search_policy":
                return {"clauses": self.retriever.search_policy(parsed.query, rcfg["top_k"], rcfg["min_similarity"])}
            return {"precedents": self.retriever.search_precedents(parsed.query, rcfg["top_k"], rcfg["min_similarity"])}
        self.injector.before_tool(tool)
        return IMPLS[tool](self.systems, ctx.scope, parsed, ctx.cfg["tools"])

    def _finalize(self, tool: str, raw: dict, ctx: RunContext) -> tuple[dict, list[str]]:
        data = project(tool, raw)
        flags: list[str] = []
        allowed = ctx.scope.ids()

        def clean(container: dict, key: str, label: str, max_len: int = 160) -> None:
            val = container.get(key)
            if not val:
                return
            s = sanitize_text(str(val), max_len=max_len, allowed_ids=allowed)
            container[key] = s.clean
            if s.flagged:
                flags.extend(f"injection:{label}:{r}" for r in s.reasons)

        if tool == "get_transaction":
            clean(data, "merchant_name", "merchant_name")
            clean(data, "memo", "memo")
        elif tool == "get_customer_case_history":
            for c in data.get("cases", []):
                clean(c, "note_excerpt", "case_note", 120)
        elif tool == "search_precedents":
            for p in data.get("precedents", []):
                clean(p, "summary", "precedent", 200)
        return data, flags

    def _log(self, ctx: RunContext, res: ToolResult, args_valid: bool) -> None:
        out_hash = hashlib.sha256(json.dumps(res.data, sort_keys=True, default=str).encode()).hexdigest()[:16] if res.data else None
        self.db.insert("tool_calls", run_id=ctx.run_id, source_id=res.source_id, tool=res.tool,
                       args_json=json.dumps(res.args, default=str), args_valid=int(args_valid),
                       rejected_reason=res.rejected_reason, status=res.status, latency_ms=round(res.latency_ms, 2),
                       bytes_returned=res.bytes_returned, output_hash=out_hash, initiated_by=res.initiated_by,
                       flags=json.dumps(res.flags), ts=utc_now())
