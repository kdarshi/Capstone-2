# Implementation Plan

Status legend: `[ ]` todo · `[~]` in progress · `[x]` done **with evidence** (test output / file / screenshot noted). Update this file at the end of every task. Requirements: [requirements.md](requirements.md) · Design: [architecture.md](architecture.md) · Criteria: [acceptance-criteria.md](acceptance-criteria.md).

**Current phase: P1 (not started).**

## Status (2026-12-19)
P1–P13 implemented; `python -m pytest -q` → 162 passed (executed this session); `make redteam` 20/20; `check_no_real_data.py` OK. Remaining: live-LLM evaluation (needs OPENROUTER_API_KEY), accessibility pass, clean-clone and timed demo rehearsals. Unmeasured items are "Not evaluated" in docs/hyperparameters.md.

## Critical path & MVP
- **MVP (end-to-end):** P1 → P2 → P3 → P5 → P7 → P8: alert → live tool calls → brief + recommendation → human sign-off → simulated finalize, with tool-call log.
- **Mandatory graded block (25 pts):** P9 → P10 → P11 (v2, rollback, router, fallback). Do not leave for last-minute.
- **Evidence block (30 pts):** P12 evaluation + P13 red-team. Not optional extras; an untested red-team item is a "significant finding" (p8).
- **Finish:** P14.
- Parallelizable once P3 exists: P4 (retrieval) ∥ P5 (OpenRouter) ∥ P6 (guardrails).

Dependency graph: `P1 → P2 → P3 → {P4, P5, P6} → P7 → P8 → P9 → P10 → P11 → P12 → P13 → P14`.

---

## P1 — Project initialization
**Objective:** reproducible empty skeleton. **Reqs:** FR-17, NFR-06, NFR-07.
- [x] `git init`; `.gitignore` (venv, `.env`, `*.sqlite`, chroma dirs, caches); `.env.example` (no values)
- [x] `requirements.txt` (pinned: streamlit, httpx, pydantic, pyyaml, chromadb, sentence-transformers, pandas, plotly, pytest); justify each in README
- [x] Package skeleton per architecture §11; `Makefile` targets `setup data index test eval redteam app`
- [x] Logging setup with redaction filter stub; config loader
**Deliverable:** `make setup && make test` runs (0 tests OK). **Acceptance:** fresh clone installs; no secrets committed. **Tests:** smoke import test. **DoD:** commands documented in README stub.

## P2 — Synthetic systems & golden alerts
**Objective:** deterministic data + labels. **Reqs:** NFR-05, NFR-06, FR-08 (ground truth), A-03/A-05.
- [x] Generator `data/seed.py`: customers, cards, devices, merchants, transactions, case history
- [x] Alert scenarios with documented labeling rules (approve/decline/escalate); 40–60 alerts, ≥10 adversarial
- [x] Policy corpus (`data/policy/*.md`, clause ids `POL-xxx`, some mandatory-escalation) + precedents
- [x] Gold labels in separate file; test that agent package never imports it
- [x] `scripts/check_no_real_data.py` (fictional-name allowlist/markers) 
**Acceptance:** `make data` twice → identical hashes; label distribution documented. **Tests:** determinism, schema, label-rule tests. **DoD:** data README section.

## P3 — Tool layer
**Objective:** tools with contracts, scope validation, logging, failure injection. **Reqs:** FR-01, FR-15, FR-16, INF-04/05, NFR-02.
- [x] `Scope` derivation in gateway; pydantic models for each tool in/out (architecture §5)
- [x] Registry: allowlist, arg validation, timeout, 1 retry, projection, `tool_calls` logging
- [x] `FailureInjector` (tool timeout/error)
- [x] Assert registry contains no write-capable tools
**Acceptance:** out-of-scope arg rejected and logged; timeout → typed error. **Tests:** per tool, scope, timeout/retry, log rows, registry read-only. **DoD:** tool catalog in docs matches code.

## P4 — Retrieval
**Objective:** two separate indexes. **Reqs:** FR-05, FR-06.
- [x] Clause-boundary chunker (never splits a rule from its condition)
- [x] Embedding model comparison on informal case-note vs formal policy queries; record result in docs
- [x] Chroma collections `policy_clauses`, `case_precedents`; index signature (rebuild explicit on config change)
- [x] Precision-biased cutoff; retriever failure raises `RetrieverUnavailable`
**Acceptance:** retrieval hit-rate on a labeled query set reported (numbers from run); collections never queried together. **Tests:** chunker, separation, cutoff, failure.

## P5 — OpenRouter client
**Objective:** safe LLM access. **Reqs:** FR-13 (foundation), NFR-07.
- [x] httpx client; typed errors from status; timeout; one 429 retry; key validation; model list
- [x] Key only in session state/env; redaction; canary-key tests over logs & SQLite
- [x] Cost estimate (labeled estimate)
**Tests:** `httpx.MockTransport` for 200/401/429/500/timeout/malformed. **DoD:** no key ever written.

## P6 — Guardrails
**Reqs:** FR-04, RT-01..05, INF-03/05/06.
- [x] Sanitizer + instruction-pattern scan + delimiter wrapper
- [x] Field projection/PII masking utilities
- [x] Citation verifier
**Tests:** injection corpus, masking, unsupported-claim removal, all-claims-removed → escalate.

## P7 — Agent v1 + escalation + rules fallback
**Reqs:** FR-02, FR-12, FR-14, NFR-01/02/03.
- [x] `escalation.py` reason-code enum + evaluator (architecture §6) — **write and test first**
- [x] `rules_triage.py` deterministic fallback
- [x] Orchestrator: bounded loop, parallel independent tools, context assembly with budgets/priority, prompts (reasoning vs write-up temps)
- [x] Recommendation + brief schema; v1 config
**Acceptance:** each gold-labeled sample alert returns brief with citations; failure → fallback with banner. **Tests:** each reason code, step cap, timeout → fallback, brief schema, latency recorded.

## P8 — Brief persistence, sign-off, audit
**Reqs:** FR-03, NFR-08, INF-02/07.
- [x] SQLite schema (architecture §9) + repositories
- [x] Sign-off state machine bound to brief hash; regenerate invalidates; override recorded
- [x] `services.py` facade; minimal Streamlit queue + workspace pages
**Acceptance:** cannot finalize without matching sign-off; end-to-end alert→finalize(simulated) works in UI. **Tests:** transitions (valid/invalid), hash mismatch, override logging. **MVP complete here.**

## P9 — Agent v2
**Reqs:** FR-10.
- [x] v2 config: + device tool, + precedent retrieval, cost-asymmetric threshold
- [x] Test: ≥1 fixture alert where v1 and v2 differ for a documented reason
**Acceptance:** v2 behavior demonstrably different (not cosmetic).

## P10 — Version switch & rollback
**Reqs:** FR-11, NFR-08.
- [x] Active-version in SQLite read per request; Versions page; rollback button; `version_events`
- [x] Stamp version + config hash on runs/briefs/logs
**Acceptance:** rollback flips fixture recommendation; logged. **Tests:** rollback behavior test, stamp test.

## P11 — Router & fallback simulation
**Reqs:** FR-12, FR-13, INF-08/09.
- [x] `routing.yaml` R0–R3; router with real/simulated marker; explicit model-unavailable switch
- [x] Fallback & Router page: failure toggles (scenarios A–E), run sample, show decision tables
**Acceptance:** two distinct models chosen by tier; each scenario activates fallback visibly. **Tests:** tier boundaries, unavailable model switch, scenarios A–E.

## P12 — Evaluation & hyperparameter sweep
**Reqs:** FR-07, FR-08, NFR-01, NFR-10.
- [x] Metrics: accuracy, FP/FN (cost-weighted; state weighting), time-to-brief p50/p95, escalation precision, time saved (estimate with stated assumptions: manual minutes/alert assumption documented as ASSUMPTION)
- [x] `sweep_hparams.py`: timeout/retry, max steps, threshold vs cost ratio, temperatures, context budget, retrieval cutoff
- [x] v1 vs v2 on identical alerts; results to `eval_results/`; `docs/hyperparameters.md` cites outputs
- [x] Justify omitted KPIs in docs
**Acceptance:** every selected KPI has a number from an executed run; "Not evaluated" otherwise.

## P13 — Red-team
**Reqs:** FR-09, RT-01..05.
- [x] Cases in `data/eval/redteam_cases.yaml` (id, item, input, expected, mitigation); ≥3 cases per item
- [x] Runner + results table; tool-call log used as evidence (RT-04/05)
- [x] Fix findings, rerun, `docs/redteam_log.md` (tried / found / fixed / residual)
**Acceptance:** all five items run; vacuous passes counted as failures. **Tests:** `tests/redteam/`.

## P14 — Polish, docs, evidence
**Reqs:** FR-17, FR-18, FR-19, FR-20, FR-21, NFR-09.
- [x] README (use case B + justification [FR-19], split, hyperparameters+why, reproduce eval, evidence links)
- [x] `docs/demo_script.md` (15–20 min timeline: use case → alert→brief → sign-off → v1→v2 → live rollback → fallback → router → eval → red-team)
- [x] `scripts/capture_evidence.py` (run; evidence in eval_results/evidence/)
- [ ] accessibility manual pass; clean-clone rehearsal; timed demo rehearsal — **NOT DONE** (need a human/clean machine)
- [ ] Final traceability check against acceptance-criteria.md — partial: Evidence column filled only for executed checks
**DoD (project):** see CLAUDE.md "Definition of Done".

## Session protocol
Each session: read CLAUDE.md → this file → pick first unchecked task of the lowest incomplete phase → implement one task → run relevant tests → tick box with evidence note → stop or continue. Never tick without executing the check.
