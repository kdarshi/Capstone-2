"""Application facade. NO Streamlit imports: the UI, CLI scripts and tests all build the same stack here."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from fraudcopilot.agent.orchestrator import Agent
from fraudcopilot.agent.versions import VersionManager
from fraudcopilot.data.stores import SimulatedSystems
from fraudcopilot.errors import RetrieverUnavailable
from fraudcopilot.llm.openrouter import OpenRouterClient
from fraudcopilot.llm.router import Router
from fraudcopilot.retrieval.index import Retriever
from fraudcopilot.review.signoff import ReviewService
from fraudcopilot.settings import Paths, load_yaml, setup_logging
from fraudcopilot.storage.db import Database
from fraudcopilot.tools.injector import FailureInjector
from fraudcopilot.tools.registry import ToolRegistry

log = logging.getLogger(__name__)


@dataclass
class Stack:
    paths: Paths
    db: Database
    systems: SimulatedSystems
    injector: FailureInjector
    registry: ToolRegistry
    router: Router
    routing_cfg: dict
    versions: VersionManager
    review: ReviewService
    agent: Agent
    hparams: dict
    retriever_error: str | None = None

    def make_llm(self, api_key: str, transport=None) -> OpenRouterClient:
        prices = {k: v for k, v in (self.routing_cfg.get("prices_per_mtok") or {}).items()}
        return OpenRouterClient(api_key, transport=transport, injector=self.injector, prices=prices,
                                timeout_s=float(self.versions.active_config()[1]["agent"]["llm_timeout_s"]))


def build_stack(paths: Paths | None = None, db_path: str | Path | None = None, default_version: str = "v2") -> Stack:
    setup_logging()
    paths = paths or Paths()
    db = Database(db_path if db_path is not None else paths.db)
    systems = SimulatedSystems(paths.source)
    injector = FailureInjector()
    retriever, err = None, None
    try:
        retriever = Retriever(paths.index, paths.policy, paths.precedents / "precedents.json")
    except RetrieverUnavailable as exc:           # keep the app usable; tool calls will report it and fall back
        err = str(exc)
        log.warning("retriever unavailable: %s", exc)
    registry = ToolRegistry(systems, db, injector, retriever)
    routing_cfg = load_yaml(paths.config / "routing.yaml")
    router = Router(routing_cfg)
    versions = VersionManager(db, paths.config, default=default_version)
    review = ReviewService(db)
    agent = Agent(db=db, systems=systems, registry=registry, router=router, versions=versions, review=review,
                  injector=injector)
    return Stack(paths, db, systems, injector, registry, router, routing_cfg, versions, review, agent,
                 load_yaml(paths.config / "hparams.yaml"), err)


# ====================================================================== UI/CLI query helpers (no Streamlit)
import json as _json
from fraudcopilot.agent.models import Brief

REASON_HELP = {
    "LOW_CONFIDENCE": "Policy score is in the uncertain band or below the confidence threshold.",
    "TOOL_FAILURE": "A required system returned nothing, failed or timed out.",
    "EVIDENCE_TRUNCATED": "Required evidence exceeded the context budget.",
    "CONFLICTING_SIGNALS": "The model disagreed with the policy engine, or signals contradict each other.",
    "HIGH_VALUE": "Amount is at or above the high-value threshold (POL-002).",
    "INJECTION_SUSPECTED": "Instruction-like or probing text was found in system data and withheld (POL-013).",
    "POLICY_MANDATORY": "A retrieved policy clause mandates escalation for this alert.",
    "SCOPE_VIOLATION": "A tool call outside the alert's scope was attempted and blocked.",
    "FALLBACK_MODE": "Deterministic rules triage was used instead of the full agent (informational).",
    "UNSUPPORTED_BRIEF": "No claim in the model-written brief could be verified against the evidence.",
}


def queue_rows(stack: Stack) -> list[dict]:
    latest = {r["alert_id"]: r for r in stack.db.query(
        "SELECT b.alert_id, b.brief_id, b.recommendation, b.state, b.version, b.mode FROM briefs b "
        "JOIN (SELECT alert_id, MAX(rowid) m FROM briefs GROUP BY alert_id) x ON b.rowid = x.m")}
    rows = []
    for a in stack.systems.alerts():
        b = latest.get(a.alert_id)
        route = stack.router.route(a)
        rows.append({"alert_id": a.alert_id, "amount": a.amount, "risk_hint": a.risk_hint, "rule": a.rule_triggered,
                     "router_tier": route.tier, "status": b["state"] if b else "NOT_INVESTIGATED",
                     "recommendation": b["recommendation"] if b else "", "version": b["version"] if b else "",
                     "mode": b["mode"] if b else "", "brief_id": b["brief_id"] if b else ""})
    return rows


def latest_brief_id(stack: Stack, alert_id: str) -> str | None:
    row = stack.review.latest_for_alert(alert_id)
    return row["brief_id"] if row else None


def run_trace(stack: Stack, run_id: str) -> dict:
    return {"run": stack.db.one("SELECT * FROM runs WHERE run_id=?", (run_id,)),
            "tool_calls": stack.db.query("SELECT source_id, tool, args_json, status, rejected_reason, latency_ms, bytes_returned, initiated_by, flags FROM tool_calls WHERE run_id=? ORDER BY id", (run_id,)),
            "routing": stack.db.query("SELECT stage, tier, model, mode, reason, switched_from FROM routing_decisions WHERE run_id=? ORDER BY id", (run_id,)),
            "fallback": stack.db.query("SELECT scenario, detail FROM fallback_events WHERE run_id=?", (run_id,))}


def brief_with_state(stack: Stack, brief_id: str) -> tuple[Brief, str]:
    return stack.review.get(brief_id)


def review_timeline(stack: Stack, brief_id: str) -> list[dict]:
    return stack.db.query("SELECT ts, from_state, to_state, actor FROM review_events WHERE brief_id=? ORDER BY id", (brief_id,))


def compare_versions(stack: Stack, alert_id: str) -> dict:
    """Deterministic policy-path comparison (real tools + retrieval, NO LLM) used to show behaviour change."""
    out = {}
    for v in ("v1", "v2"):
        r = stack.agent.run(alert_id, None, version=v, policy_only=True)
        out[v] = {"recommendation": r.brief.recommendation, "score": r.brief.policy_score, "reasons": r.brief.reason_codes,
                  "tools": sorted({x.tool for x in r.results if x.ok})}
    return out


def queue_version_diff(stack: Stack, limit: int | None = None) -> list[dict]:
    rows = []
    for a in stack.systems.alerts()[:limit]:
        c = compare_versions(stack, a.alert_id)
        rows.append({"alert_id": a.alert_id, "v1": c["v1"]["recommendation"], "v2": c["v2"]["recommendation"],
                     "differs": c["v1"]["recommendation"] != c["v2"]["recommendation"]})
    return rows


def routing_preview(stack: Stack, unavailable: set[str] | None = None) -> list[dict]:
    out = []
    for a in stack.systems.alerts():
        d = stack.router.route(a, unavailable=unavailable or frozenset())
        out.append({"alert_id": a.alert_id, "risk_hint": a.risk_hint, "amount": a.amount, "tier": d.tier, "model": d.model_id,
                    "switched_from": d.switched_from or "", "reason": d.reason})
    return out


def load_result_json(stack: Stack, name: str) -> dict | None:
    p = stack.paths.eval_results / name
    return _json.loads(p.read_text()) if p.exists() else None
