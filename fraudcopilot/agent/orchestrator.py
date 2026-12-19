"""The agent: bounded, tool-calling investigation of ONE alert (FR-01, FR-02, NFR-01..04).

Stages
  1 route (R0-R2)            -> config/routing.yaml, from upstream alert fields
  2 plan + gather            -> LLM proposes read-only tool calls (<= max_steps); every call is validated against
                                the alert Scope; the orchestrator completes any REQUIRED tool the model skipped
  3 retrieve                 -> policy clauses (+ precedents in v2) in separate collections
  4 policy engine + guardrails -> deterministic score, escalation reason codes; guardrail trip => R3 (no LLM)
  5 reason (temp_reasoning)  -> LLM recommendation; may ADD escalation reasons, never remove them
  6 write   (temp_write)     -> LLM brief claims; citation verifier drops anything unsupported
  7 persist                  -> brief enters PENDING_REVIEW; a human must sign off
Any LLM/tool/retriever failure => rules-based fallback (never silent, always human review).
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass, field

from fraudcopilot.agent import briefing, context as ctxmod, prompts
from fraudcopilot.agent.escalation import EscalationInputs, Reason, evaluate, final_recommendation
from fraudcopilot.agent.models import Brief, Claim, Signals
from fraudcopilot.agent.policy import clause_matches, evaluate_policy
from fraudcopilot.agent.signals import derived_view, extract_signals
from fraudcopilot.agent.versions import VersionManager
from fraudcopilot.data.stores import SimulatedSystems
from fraudcopilot.errors import (LLMAuthError, LLMBadResponse, LLMError, LLMTimeout, LLMUnavailable, ScopeViolation)
from fraudcopilot.fallback.rules_triage import rules_triage
from fraudcopilot.gateway.scope import Scope, derive_scope
from fraudcopilot.guardrails.citations import verify_claims
from fraudcopilot.llm.router import RouteDecision, Router
from fraudcopilot.review.signoff import ReviewService
from fraudcopilot.settings import config_hash
from fraudcopilot.storage.db import Database, utc_now
from fraudcopilot.tools.injector import FailureInjector
from fraudcopilot.tools.registry import RunContext, ToolRegistry, ToolResult

log = logging.getLogger(__name__)
HARD_FAIL = {"timeout", "error", "retriever_unavailable"}


class _FallbackTrigger(Exception):
    def __init__(self, scenario: str, detail: str):
        super().__init__(detail)
        self.scenario, self.detail = scenario, detail


@dataclass
class RunResult:
    run_id: str
    brief_id: str
    brief: Brief
    results: list[ToolResult]
    latency_s: float
    llm_calls: int
    est_cost: float
    fallback_used: bool
    fallback_scenario: str | None = None


@dataclass
class _State:
    results: list[ToolResult] = field(default_factory=list)
    llm_calls: int = 0
    cost: float = 0.0
    unavailable: set = field(default_factory=set)
    route: RouteDecision | None = None
    switched: bool = False


def parse_json_object(text: str) -> dict:
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        t = t[t.find("{"):] if "{" in t else t
    start, end = t.find("{"), t.rfind("}")
    if start < 0 or end <= start:
        raise LLMBadResponse("model output contained no JSON object")
    try:
        obj = json.loads(t[start:end + 1])
    except ValueError as exc:
        raise LLMBadResponse("model output was not valid JSON") from exc
    if not isinstance(obj, dict):
        raise LLMBadResponse("model output JSON was not an object")
    return obj


class Agent:
    def __init__(self, *, db: Database, systems: SimulatedSystems, registry: ToolRegistry, router: Router,
                 versions: VersionManager, review: ReviewService, injector: FailureInjector | None = None):
        self.db, self.systems, self.registry, self.router = db, systems, registry, router
        self.versions, self.review = versions, review
        self.injector = injector or registry.injector

    # ------------------------------------------------------------------ public
    def run(self, alert_id: str, llm=None, *, version: str | None = None, policy_only: bool = False) -> RunResult:
        t0 = time.perf_counter()
        alert = self.systems.alert(alert_id)
        if alert is None:
            raise ValueError(f"unknown alert {alert_id}")
        if version:
            cfg = self.versions.load(version)
            ver, chash = version, config_hash(cfg)
        else:
            ver, cfg, chash = self.versions.active_config()
        run_id = f"R-{uuid.uuid4().hex[:8]}"
        st = _State()
        st.route = self.router.route(alert)
        mode_label = "policy_only" if policy_only else "agent"
        self.db.insert("runs", run_id=run_id, alert_id=alert_id, version=ver, config_hash=chash, tier=st.route.tier,
                       model=None if policy_only else st.route.model_id, status="running", started_ts=utc_now(), mode=mode_label)
        self._log_route(run_id, "pre", st.route, real=not policy_only and llm is not None)
        scope = None
        fallback_scenario = None
        try:
            scope = derive_scope(alert, self.systems)
            ctx = RunContext(run_id=run_id, scope=scope, cfg=cfg)
            brief = self._investigate(alert, scope, ctx, cfg, ver, chash, run_id, llm, st, policy_only)
        except _FallbackTrigger as trig:
            fallback_scenario = trig.scenario
            log.warning("fallback run=%s scenario=%s detail=%s", run_id, trig.scenario, trig.detail)
            self.db.insert("fallback_events", run_id=run_id, scenario=trig.scenario, detail=trig.detail[:300], ts=utc_now())
            brief, st.results = rules_triage(scope=scope, cfg=cfg, cfg_hash=chash, version=ver, run_id=run_id,
                                             tier=st.route.tier, registry=self.registry, ctx=ctx, results=st.results,
                                             trigger=trig.scenario, alert_id=alert_id)
        except ScopeViolation as exc:                       # malformed alert: nothing can be fetched safely
            brief = Brief(run_id=run_id, alert_id=alert_id, version=ver, config_hash=chash, mode="guardrail", tier="R3",
                          recommendation="escalate", confidence=0.0, reason_codes=[Reason.SCOPE_VIOLATION.value],
                          summary=f"Alert could not be validated ({exc}). Escalated to a human analyst.")
        brief_id = self.review.create_brief(brief)
        brief = brief.model_copy(update={"brief_id": brief_id})
        latency = time.perf_counter() - t0
        self.db.execute("UPDATE runs SET status=?, ended_ts=?, latency_ms=?, fallback_used=?, llm_calls=?, est_cost=?, tier=?, mode=?, model=? WHERE run_id=?",
                        ("fallback" if fallback_scenario else "completed", utc_now(), round(latency * 1000, 1),
                         int(bool(fallback_scenario)), st.llm_calls, round(st.cost, 6), brief.tier, brief.mode,
                         None if policy_only or brief.mode in ("guardrail", "fallback") else (st.route.model_id if st.route else None),
                         run_id))
        return RunResult(run_id, brief_id, brief, st.results, latency, st.llm_calls, st.cost,
                         bool(fallback_scenario), fallback_scenario)

    # ------------------------------------------------------------------ pipeline
    def _investigate(self, alert, scope: Scope, ctx: RunContext, cfg: dict, ver: str, chash: str, run_id: str,
                     llm, st: _State, policy_only: bool) -> Brief:
        acfg, tcfg, required = cfg["agent"], cfg["tools"], cfg["tools"]["required"]
        # 1-2: plan + gather
        if not policy_only:
            if llm is None:
                raise _FallbackTrigger("no_api_key", "no OpenRouter API key available")
            self._plan(alert, scope, ctx, cfg, llm, st, run_id)
        self._complete_required(scope, ctx, cfg, st)
        sig = extract_signals(st.results, required)
        # 3: retrieval (separate collections)
        qs = briefing.policy_queries(sig, cfg["policy"]["high_value_threshold"])
        calls = [("search_policy", {"query": q}) for q in qs]
        if "search_precedents" in tcfg["enabled"]:
            calls.append(("search_precedents", {"query": briefing.precedent_query(sig)}))
        st.results += self.registry.execute_many(calls, ctx, "orchestrator")
        hard = [r for r in st.results if r.status in HARD_FAIL and (r.tool in required or r.tool == "search_precedents")]
        if hard:
            h = hard[0]
            raise _FallbackTrigger({"timeout": "tool_timeout", "retriever_unavailable": "retriever_down"}.get(h.status, "tool_error"),
                                   f"{h.tool}: {h.error}")
        sig = extract_signals(st.results, required)
        scope_violation = any(r.status == "rejected" for r in st.results)
        failed = [t for t in required if not any(r.ok and r.tool == t for r in st.results)]
        clauses = [c for r in st.results if r.ok and r.tool == "search_policy" for c in r.data.get("clauses", [])]
        mandatory = sorted({c["clause_id"] for c in clauses if c["mandatory_escalation"] and clause_matches(c["condition"], sig)})
        # context (priority: live tools -> policy -> precedents) within budget
        evidence = {r.source_id: r.data for r in st.results if r.ok and not r.tool.startswith("search_")}
        evidence["SIG-1"] = derived_view(sig)
        for c in clauses:
            evidence[c["clause_id"]] = c["text"]
        for r in st.results:
            if r.ok and r.tool == "search_precedents":
                for p in r.data.get("precedents", []):
                    evidence[p["precedent_id"]] = f"outcome={p['outcome']}; {p['summary']}"
        context = ctxmod.assemble(st.results, cfg["context_budget_chars"], derived_view(sig))
        pol = evaluate_policy(sig, cfg["policy"])
        pcfg = cfg["policy"]

        def esc(llm_rec=None, unsupported=False, conf=None):
            return evaluate(EscalationInputs(
                policy_decision=pol.decision, confidence=pol.confidence if conf is None else conf,
                confidence_threshold=float(pcfg["confidence_threshold"]), signals=sig,
                high_value_threshold=float(pcfg["high_value_threshold"]), conflict_merchant_risk=float(pcfg["conflict_merchant_risk"]),
                mandatory_clauses_matched=mandatory, required_tools_failed=failed, evidence_truncated=context.truncated,
                llm_recommendation=llm_rec, scope_violation=scope_violation, unsupported_brief=unsupported))

        facts = briefing.build_facts(sig, st.results)
        base = dict(run_id=run_id, alert_id=alert.alert_id, version=ver, config_hash=chash, policy_score=pol.score,
                    score_breakdown=pol.breakdown, facts=facts, matched_clauses=mandatory)
        # 4: guardrail trip or insufficient evidence => R3 (no LLM)
        if sig.injection_flag or scope_violation or failed:
            r3 = self.router.r3()
            self._log_route(run_id, "post-evidence", r3, real=False)
            reasons = esc()
            rec = final_recommendation(pol.decision, reasons)
            codes = [r.value for r in reasons]
            why = ("suspicious instruction-like text was found in system data and withheld" if sig.injection_flag else
                   "an out-of-scope tool call was attempted and blocked" if scope_violation else "required evidence was missing")
            return Brief(**base, mode="guardrail", tier="R3", model=None, recommendation=rec,
                         confidence=round(min(pol.confidence, 0.5), 4), reason_codes=codes,
                         summary=briefing.template_summary(rec, min(pol.confidence, 0.5), codes, pol.score,
                                                           mode_note=f"[GUARDRAIL R3: {why}; no model was used] "))
        if policy_only:
            reasons = esc()
            rec = final_recommendation(pol.decision, reasons)
            codes = [r.value for r in reasons]
            return Brief(**base, mode="policy_only", tier=st.route.tier, model=None, recommendation=rec,
                         confidence=round(pol.confidence, 4), reason_codes=codes,
                         summary=briefing.template_summary(rec, pol.confidence, codes, pol.score, "[POLICY-ONLY, no LLM stage] "))
        # 5: reasoning
        policy_view = {"score": pol.score, "decision": pol.decision, "confidence": pol.confidence, "breakdown": pol.breakdown,
                       "mandatory_clauses_matched": mandatory}
        r = self._llm_json(llm, alert, prompts.reasoning_messages(scope, context.render(), policy_view),
                           acfg["temperature_reasoning"], acfg["max_tokens_reasoning"], acfg, st, run_id)
        llm_rec = str(r.get("recommendation", "")).lower().strip()
        if llm_rec not in ("approve", "decline", "escalate"):
            raise _FallbackTrigger("llm_malformed", f"invalid recommendation field: {llm_rec!r}")
        try:
            llm_conf = max(0.0, min(1.0, float(r.get("confidence", 0.0))))
        except (TypeError, ValueError) as exc:
            raise _FallbackTrigger("llm_malformed", "invalid confidence field") from exc
        conf = min(pol.confidence, llm_conf)
        reasons = esc(llm_rec=llm_rec, conf=conf)
        rec_pre = final_recommendation(pol.decision, reasons)
        # 6: write + verify
        w = self._llm_json(llm, alert, prompts.writer_messages(scope, context.render(), {
            "recommendation": rec_pre, "reason_codes": [x.value for x in reasons], "confidence": round(conf, 2)}),
            acfg["temperature_write"], acfg["max_tokens_write"], acfg, st, run_id)
        raw_claims = [c for c in (w.get("claims") or []) if isinstance(c, dict)][:6]
        kept, dropped = verify_claims(raw_claims, evidence, scope.ids())
        unsupported = not kept
        reasons = esc(llm_rec=llm_rec, unsupported=unsupported, conf=conf)
        rec = final_recommendation(pol.decision, reasons)
        codes = [x.value for x in reasons]
        # summary / rationale are grounded against LIVE TOOL evidence only (policy text must not launder wording)
        all_src = {k: v for k, v in evidence.items() if k.startswith(("TC-", "SIG-"))}
        summary_ok = False
        if not unsupported and isinstance(w.get("summary"), str):
            s_kept, _ = verify_claims([{"text": w["summary"], "sources": list(all_src)}], all_src, scope.ids(), max_len=600)
            summary_ok = bool(s_kept)
        rationale = ""
        if isinstance(r.get("rationale"), str):
            ra_kept, _ = verify_claims([{"text": r["rationale"], "sources": list(all_src)}], all_src, scope.ids(), max_len=400)
            rationale = ra_kept[0]["text"] if ra_kept else ""
        summary = w["summary"][:600] if summary_ok else briefing.template_summary(rec, conf, codes, pol.score)
        return Brief(**base, mode="agent", tier=st.route.tier, model=st.route.model_id, recommendation=rec,
                     confidence=round(conf, 4), reason_codes=codes, summary=summary, rationale=rationale,
                     claims=[Claim(**c) for c in kept], dropped_claims=dropped)

    # ------------------------------------------------------------------ stages
    def _plan(self, alert, scope, ctx, cfg, llm, st: _State, run_id: str) -> None:
        acfg, tcfg = cfg["agent"], cfg["tools"]
        live = [t for t in tcfg["enabled"] if not t.startswith("search_")]
        summary = {"alert_id": alert.alert_id, "amount": alert.amount, "risk_hint": alert.risk_hint, "rule": alert.rule_triggered}
        seen: set[str] = set()
        for _ in range(int(acfg["max_steps"])):
            plan = self._llm_json(llm, alert, prompts.planner_messages(scope, summary, live, st.results),
                                  acfg["temperature_reasoning"], acfg["max_tokens_planner"], acfg, st, run_id)
            raw = plan.get("calls") if isinstance(plan.get("calls"), list) else []
            calls = []
            for c in raw[:6]:
                if isinstance(c, dict) and isinstance(c.get("tool"), str):
                    args = c.get("args") if isinstance(c.get("args"), dict) else {}
                    key = c["tool"] + json.dumps(args, sort_keys=True, default=str)
                    if key not in seen:
                        seen.add(key)
                        calls.append((c["tool"], args))
            if calls:
                st.results += self.registry.execute_many(calls, ctx, "llm")
            if not calls or plan.get("done") is True:
                break

    def _complete_required(self, scope, ctx, cfg, st: _State) -> None:
        tcfg = cfg["tools"]
        got = {r.tool for r in st.results if r.status != "rejected"}
        todo = [(t, briefing.scope_args(t, scope, tcfg)) for t in tcfg["required"] if not t.startswith("search_") and t not in got]
        if todo:
            st.results += self.registry.execute_many(todo, ctx, "orchestrator")

    def _llm_json(self, llm, alert, messages, temperature, max_tokens, acfg, st: _State, run_id: str) -> dict:
        """One JSON-returning LLM step with: explicit model switch on outage, one repair retry, typed fallback triggers."""
        for attempt in range(2):                                     # attempt 2 = repair retry after bad JSON
            try:
                resp = self._chat_with_switch(llm, alert, messages, temperature, max_tokens, st, run_id)
            except LLMTimeout as exc:
                raise _FallbackTrigger("llm_timeout", str(exc)) from exc
            except LLMError as exc:
                raise _FallbackTrigger("llm_down" if isinstance(exc, LLMUnavailable) else "llm_error", str(exc)) from exc
            try:
                return parse_json_object(resp.content)
            except LLMBadResponse as exc:
                if attempt == 1:
                    raise _FallbackTrigger("llm_malformed", str(exc)) from exc
                messages = messages + [{"role": "user", "content": "Your last reply was not valid JSON. Return ONLY the JSON object."}]
        raise _FallbackTrigger("llm_malformed", "unreachable")

    def _chat_with_switch(self, llm, alert, messages, temperature, max_tokens, st: _State, run_id: str):
        model = st.route.model_id
        try:
            resp = self._chat(llm, model, messages, temperature, max_tokens, st)
            return resp
        except LLMAuthError:
            raise
        except (LLMUnavailable, LLMTimeout) as exc:
            if st.switched:
                raise
            st.switched, st.unavailable = True, {model}
            new = self.router.route(alert, unavailable=st.unavailable)      # raises LLMUnavailable if none left
            self._log_route(run_id, "switch", new, real=True)
            st.route = new
            log.warning("model %s unavailable (%s); switched to %s", model, exc, new.model_id)
            return self._chat(llm, new.model_id, messages, temperature, max_tokens, st)

    def _chat(self, llm, model, messages, temperature, max_tokens, st: _State):
        resp = llm.chat(model, messages, temperature, max_tokens)
        st.llm_calls += 1
        st.cost += resp.est_cost or 0.0
        return resp

    def _log_route(self, run_id: str, stage: str, d: RouteDecision, real: bool) -> None:
        self.db.insert("routing_decisions", run_id=run_id, stage=stage, tier=d.tier, reason=d.reason, model=d.model_id,
                       mode="real" if real else "simulated", est_cost=None, switched_from=d.switched_from, ts=utc_now())
