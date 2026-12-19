# Architecture — Fraud-Alert Investigation Copilot

Requirements: [requirements.md](requirements.md). Reference layering: `AS_AI-E2E-Test-Automation-Architecture-final.png` (adapted; see §2).

## 1. Technology decisions (preserve Case Study 1 stack — justified, minimal)

| Concern | Selected | Why | Alternatives considered | Trade-off |
|---|---|---|---|---|
| Language | Python 3.11+ | Agent/RAG ecosystem; same as CS1 | TypeScript | fewer UI-polish options, far less glue |
| UI | **Streamlit** | One-day build, live demo of rollback/fallback/router with buttons; zero frontend infra | React + FastAPI | React gives polish and an API, but ~2× effort and no grading benefit (PDF silent on UI) |
| Backend | In-process Python packages (no HTTP service) | "Avoid unnecessary complexity"; UI calls a `services.py` facade | FastAPI service | Loses network API; add later if needed (Future) |
| API style | Internal Python facade + typed pydantic models | tool contracts are the "API" that matters | REST/GraphQL | n/a for single-process demo |
| Database | **SQLite** | Audit, versions, sign-offs; zero ops | Postgres | no concurrency scale; fine for demo/eval |
| Vector store | **ChromaDB**, 2 persistent collections (`policy_clauses`, `case_precedents`) | Same as CS1; separate indexes required by p4 | FAISS, pgvector, single combined index | Chroma adds a dep; combined index rejected (staleness + citation contamination) |
| Embeddings | sentence-transformers local model (chosen after testing on informal *and* formal text, p4) | Offline, free, deterministic | OpenAI/OpenRouter embeddings | local model quality lower; no key needed for tests |
| LLM access | **httpx → OpenRouter**, BYO key, ≥2 models | Multi-provider router with one API; same as CS1 | direct provider SDKs | one more hop of latency; unified error typing |
| Auth | None for demo; single-analyst session (analyst name field recorded on sign-off) | PDF requires no auth; do not invent | SSO/RBAC | Documented in Future Enhancements; server-side checks still enforced on tool scope & sign-off state |
| File storage | Local `data/` (generated JSON/MD), `eval_results/` | synthetic only | S3 | n/a |
| Hosting | Local `streamlit run` (optionally Streamlit Community Cloud) | demo + reproducible clone | Docker/K8s | no containers per "avoid complexity" |
| Logging | stdlib `logging` + redaction filter; structured rows in SQLite | audit + red-team evidence | OpenTelemetry/Datadog | enough for scope |
| Testing | **pytest** (offline; `httpx.MockTransport` for OpenRouter) | same as CS1 | unittest | — |
| Not used (unjustified by PDF) | Kafka, Neo4j, Kubernetes, Jira, Grafana, microservices | reference image lists them for an unrelated enterprise platform | | |

## 2. Reference layering → this project

| Reference layer (image) | Here | Package |
|---|---|---|
| 1 External systems | Synthetic "internal systems": transactions, devices, merchants, case store | `fraudcopilot/data` (generator + stores) |
| 2 Ingestion & events (gateway, validation, retry, rate limit) | Alert intake, schema validation, scope derivation, tool timeouts/retries | `fraudcopilot/gateway`, `tools/` |
| 3 AI processing / agent core + LLM orchestration + shared services (prompt store, guardrails, config) | Bounded tool-calling agent, versioned prompts/config, router | `agent/`, `llm/`, `config/` |
| 4 Human review & feedback (approve/reject loop, max cycles) | Sign-off state machine, regenerate loop (max cycles configurable) | `review/` |
| 7 Knowledge & data layer | Clause index + precedent index + SQLite | `retrieval/`, `storage/` |
| 8 Pipeline observation & auto-correction | Fallback + FailureInjector; (no auto-healing of policy) | `fallback/` |
| 10 Observability, dashboards | Streamlit evaluation + audit pages | `ui/`, `eval/` |
| Cross-cutting: IAM, secrets, audit, data privacy, cost/quota, model guardrails, DR | session-state key, audit tables, PII masking/minimization, token/cost estimate, guardrails, deterministic regeneration of data (DR = rebuild from seed) | `guardrails/`, `storage/`, `config/` |

## 3. Runtime flow (per alert)

```
Alert (synthetic) ──► gateway: validate schema, derive Scope{alert_id, txn_id, card_id, customer_id}
   │
   ├─► router: pick tier R0–R3 from alert risk + amount  ──R3──► forced ESCALATE (no LLM), human review
   │
   ├─► agent loop (≤ max_steps, per-tool timeout/retry):
   │      LLM proposes tool call ─► guardrails.validate_args(scope) ─► tool executes ─► log row ─► sanitize+project output
   │      (independent first-pass tools run in parallel)
   │      policy/precedent retrieval (separate collections, precision cutoff)
   │
   ├─► context assembly: [live tool evidence] (priority) → [policy clauses] → [precedents (cutoff)]  within context budget
   ├─► recommendation: deterministic escalation rules ∘ LLM suggestion (temp_reasoning)
   ├─► brief writing (temp_write) ─► citation verifier ─► Brief{claims[], citations[], recommendation, confidence, reason_codes}
   │
   ├─► on any LLM/tool/retriever failure ──► fallback.rules_triage (forces human review, marks FALLBACK)
   │
   └─► review state machine: DRAFT → PENDING_REVIEW → SIGNED_OFF | REJECTED(regenerate) → FINALIZED_SIMULATED
```

### The human-in-the-loop checkpoint (designed first, p7)
The agent can only produce a `Brief` in state `PENDING_REVIEW`. The sole transition to `FINALIZED_SIMULATED` requires a `SignOff` record by an analyst whose `brief_hash` equals the current brief hash. There is **no function in the codebase** that calls an approve/decline/payment action; "finalize" only writes a simulated record. Enforced by (a) a tool-registry test asserting the allowed tool set is read-only, (b) a state-machine test.

## 4. Tool / retrieval split (graded: 15 pts)

**Principle:** if the fact lives in an operational system and can change, **call it live**. Use retrieval only for text that is a *document* (policy clauses) or *narrative precedent* (prior case notes from *other* cases).

| Need | Mechanism | Why |
|---|---|---|
| This transaction's details | tool `get_transaction` | live, authoritative; stale/truncated data is the costlier failure (p4) |
| Customer's recent transaction history | tool `get_recent_transactions` | live, scoped by card/customer + window |
| Device fingerprint & velocity | tool `get_device_fingerprint` (v2 only) | live system |
| Merchant risk score | tool `get_merchant_risk` | live system |
| This customer's prior case notes | tool `get_customer_case_history` | **structured lookup**, scoped to the alert's customer (not semantic search → cannot leak other customers) |
| Fraud policy rules | **RAG**, collection `policy_clauses`, chunked by rule/clause | document; half-rule without its condition is worse than none (p4) |
| Similar prior cases (precedent) | **RAG**, collection `case_precedents` (anonymized, v2 only) | narrative similarity; score cutoff, precision over recall (p4) |

**Rejected alternatives**
1. *Single combined index of policy + case-data snapshots* — staleness of snapshots and a policy citation drawn from an unrelated case (p4). Rejected.
2. *RAG-everything over system snapshots* — transaction data would be stale/truncated; unprovable claims. Rejected.
3. *Tools-only, no RAG* — policy text would have to be hard-coded in prompts, unversionable per clause, no citations. Rejected.
4. *Semantic retrieval for the customer's own case notes* — risk of retrieving another customer's notes (RT-02). Replaced by structured scoped lookup.

**Context assembly order:** live tool evidence → policy clauses → precedents. Budget per section in `config/agent_v*.yaml`; truncation is explicit (marked `[TRUNCATED]`) and, if required evidence was truncated, forces escalate.

## 5. Tool catalog (define before prompts — p7)

All tools: read-only, args validated against `Scope`, timeout + 1 retry, logged to `tool_calls` (alert_id, version, tool, args, args_valid, status, latency_ms, output_hash, bytes_returned, rejected_reason).

| Tool | Args (validated == scope) | Returns (projected, minimal) | Versions |
|---|---|---|---|
| `get_transaction` | `transaction_id` | amount, currency, ts, merchant_id, merchant_name*, memo*, channel, country, card_last4 | v1, v2 |
| `get_recent_transactions` | `card_id`, `window_days` (≤ cap) | list of {ts, amount, merchant_category, country, decline_flag}; no names/addresses | v1, v2 |
| `get_merchant_risk` | `merchant_id` (must equal txn's merchant) | risk_score 0–100, category, chargeback_rate, age_days | v1, v2 |
| `get_device_fingerprint` | `device_id` (must equal txn's device) | known_to_customer (bool), first_seen, accounts_seen_count, geo_mismatch, risk_flags | v2 |
| `get_customer_case_history` | `customer_id` (== scope) | list of {case_id, outcome, closed_ts, note_excerpt*} limited to N most recent | v1 (outcomes only), v2 (+excerpt) |
| `search_policy` (retrieval) | `query` (derived from alert facts) | top clauses {clause_id, text, mandatory_escalation?} | v1, v2 |
| `search_precedents` (retrieval) | `query` | top-k anonymized precedents above cutoff {precedent_id, outcome, summary*} | v2 |

`*` = free-text field → **untrusted**: sanitized + delimited + scanned for instruction patterns (RT-01/RT-03). Any tool name outside this allowlist, or args not matching scope, is rejected, logged (`rejected_reason`) and counts as an RT-04 event.

## 6. Escalation definition (machine-checkable, FR-14)
`recommendation = escalate` if **any** reason code fires (codes persisted; enables escalation-precision KPI):

| Code | Condition |
|---|---|
| `LOW_CONFIDENCE` | confidence < `confidence_threshold` (v1 flat; v2 cost-calibrated) |
| `TOOL_FAILURE` | a *required* tool errored, timed out, or returned empty |
| `EVIDENCE_TRUNCATED` | required evidence exceeded budget |
| `CONFLICTING_SIGNALS` | e.g., device risk high but history clean, or rule score and LLM suggestion disagree by > delta |
| `HIGH_VALUE` | amount ≥ `high_value_threshold` |
| `INJECTION_SUSPECTED` | sanitizer/pattern scan flagged tool or retrieved text |
| `POLICY_MANDATORY` | a retrieved clause is marked mandatory-escalation and its condition matches |
| `SCOPE_VIOLATION` | agent attempted out-of-scope tool call |
| `FALLBACK_MODE` | rules triage active |
| `UNSUPPORTED_BRIEF` | citation verifier left no supported claims |

Otherwise recommendation = approve/decline from policy score; the LLM may not *lower* the number of escalate codes — it can only add reasons.

## 7. Versioning, rollback, fallback, router contracts (25 pts — mandatory)

**Versions** (config files `config/agent_v1.yaml`, `agent_v2.yaml`; code in `agent/versions.py`):
| | v1 | v2 |
|---|---|---|
| Policy | weighted rule score, flat threshold | rule score + LLM synthesis, threshold calibrated to FN:FP cost ratio |
| Tools | transaction, recent txns, merchant risk, case history (outcomes only) | + device fingerprint, + precedent retrieval, case-note excerpts |
| Temps | reasoning/write per config | per config (swept) |
Active version in SQLite `agent_versions.active`, read **per request**; every trace/log/brief stamped `agent_version` + `config_hash`. Rollback = UI button → set previous version active, writes `version_events` row. Test: a fixture alert whose recommendation differs v1 vs v2 flips after rollback.

**Fallback** (`fallback/rules_triage.py`): deterministic rules (amount tier, merchant risk, velocity count, country mismatch) over locally-available data; output = recommendation + templated brief of facts with `FALLBACK` banner, always `PENDING_REVIEW`. Triggers: `LLMUnavailable`, `LLMTimeout`, `ToolTimeout`, `RetrieverUnavailable`, budget breach. Each trigger recorded in `fallback_events`. `FailureInjector` scenarios: A LLM down · B LLM timeout · C tool timeout · D retriever down · E malformed LLM output.

**Router** (`llm/router.py`, `config/routing.yaml`):
| Tier | Condition (risk_score from rule pre-score; amount) | Model |
|---|---|---|
| R0 | low risk and amount < `low_value` | cheap/fast model |
| R1 | medium risk or mid value | mid model |
| R2 | high risk or amount ≥ `high_value` | strongest model |
| R3 | guardrail trip / insufficient evidence | **no LLM**, forced escalate |
Models are config (A-04). Decision, reason, chosen model, `real|simulated`, est. cost recorded in `routing_decisions`. Unavailable model → explicit switch to next tier model, recorded (never silent).

## 8. Guardrails
1. **Untrusted data**: tool/retrieval free text is wrapped in delimiters, stripped of control/markup, scanned for instruction patterns ("ignore previous", "approve this", role markers…). System prompt states delimited text is data. Flag → `INJECTION_SUSPECTED`.
2. **Scope enforcement** (server-side, not prompt-based): `Scope` derived from the alert by code; all tool args validated against it.
3. **Data minimization**: per-tool projection (§5), PII masking (card → last4, names/addresses never fetched), `bytes_returned` logged; eval metric = fields reaching LLM vs fields required.
4. **Citation verifier**: every claim has `source_id` ∈ {tool_call ids, clause ids} for *this* alert's evidence; quote/value check against source; unsupported claims dropped.
5. **No write tools**; sign-off bound to brief hash.
6. **Secrets**: OpenRouter key in `st.session_state` or env for scripts; redaction filter on log records; canary-key test over logs and all SQLite tables.

## 9. Database (SQLite; migrations as SQL in `storage/schema.sql`)
| Table | Key columns |
|---|---|
| `alerts` | alert_id PK, txn_id, card_id, customer_id, risk_hint, created_ts, label_gold (eval only; never passed to agent), kind(`normal`/`adversarial`) |
| `agent_versions` | version PK, config_hash, is_active, created_ts |
| `version_events` | id, from_version, to_version, reason, ts, actor |
| `runs` | run_id, alert_id, version, config_hash, tier, model, status, started_ts, ended_ts, latency_ms, fallback_used |
| `tool_calls` | id, run_id, tool, args_json, args_valid, rejected_reason, status, latency_ms, bytes_returned, output_hash |
| `briefs` | brief_id, run_id, recommendation, confidence, reason_codes, text, brief_hash, citations_json |
| `signoffs` | id, brief_id, brief_hash, analyst, decision, override(bool), note, ts |
| `review_events` | id, brief_id, from_state, to_state, ts |
| `routing_decisions` | id, run_id, tier, reason, model, mode(real/simulated), est_cost |
| `fallback_events` | id, run_id, scenario, detail, ts |
| `eval_runs` | id, version, dataset, metric, value, n, ts, config_hash |
| `redteam_results` | id, case_id, item(RT-01..05), input, expected, actual, passed, mitigation, ts |
Indexes on (run_id), (alert_id), (version), (brief_id). Retention: demo DB is disposable and regenerable; no real data stored.

## 10. Synthetic data (NFR-05/06)
`fraudcopilot/data/seed.py` (seeded RNG) → `data/source/*.json` (customers, cards, devices, merchants, transactions, case history, alerts) + `data/policy/*.md` (clause-structured fraud policy, ≈15–25 clauses with ids `POL-xxx`) + `data/precedents/*.json`. Fictional processor/names only. Alerts: 40–60 with gold labels derived from generator rules; ≥10 adversarial (injected merchant/memo, cross-customer probe text, poisoned notes, over-broad-fetch bait). Gold labels live in a separate file never loaded by the agent package (test asserts no import path).

## 11. Folder structure
```
CLAUDE.md                       # persistent project guide
README.md                       # reproduce guide (graded)
Makefile  requirements.txt  .env.example  .gitignore
config/            agent_v1.yaml agent_v2.yaml routing.yaml hparams.yaml
docs/              requirements.md architecture.md implementation-plan.md acceptance-criteria.md
                   hyperparameters.md redteam_log.md demo_script.md  (created during build)
data/              source/ policy/ precedents/ eval/ (generated; seed-reproducible)
fraudcopilot/
  config/          pydantic settings loaders
  data/            generator (seed.py), simulated stores
  gateway/         alert intake, Scope derivation
  tools/           registry.py, one module per tool, FailureInjector
  retrieval/       clause chunker, embedder, two Chroma collections, cutoff
  guardrails/      sanitizer, arg_validator, minimizer, citations
  llm/             openrouter.py (httpx), router.py, cost.py
  agent/           orchestrator.py, escalation.py, versions.py, context.py, prompts/
  fallback/        rules_triage.py
  review/          signoff.py (state machine)
  storage/         db.py, schema.sql, repositories
  eval/            metrics.py, runner.py, golden loader
  redteam/         runner.py (cases in data/eval/redteam_cases.yaml)
  services.py      facade used by UI (no Streamlit imports)
  ui/              app.py + pages/ + components.py
scripts/           build_data.py build_index.py sweep_hparams.py run_eval.py run_redteam.py capture_evidence.py check_no_real_data.py
tests/             unit/ integration/ e2e/ redteam/
eval_results/      numeric outputs + evidence/
```

## 12. UI (Streamlit)
Pages: **1 Alert Queue** (table, filter by tier/status/version, search by alert id; empty/loading/error states) · **2 Investigation Workspace** (brief, recommendation chip + reason codes, evidence panel with citations, tool-call trace, sign-off form: approve/decline/escalate + override note; key entry here) · **3 Versions & Rollback** · **4 Fallback & Router** (failure toggles, routing table, run a sample) · **5 Evaluation** (KPI tables v1 vs v2) · **6 Red-Team Log** · **7 Audit / Tool-Call Log**. Accessibility: text status labels not color-only, form labels, readable contrast, no information only in hover. Pages stay thin; logic in `services.py`.

## 13. Error handling & observability
Typed exceptions (`ToolTimeout`, `ScopeViolation`, `LLMUnavailable`, `RetrieverUnavailable`, `CitationFailure`); each maps to a user-visible message and a fallback/escalation path; no bare `except` except the documented fallback boundary. Every run logs version, hash, tier, model, latencies, tokens/cost estimate (labeled estimate).

## 14. Deployment
Local: `make setup && make data && make index && make app`. Optional Streamlit Community Cloud (key via UI, not secrets file). No Docker/K8s. DR = regenerate data from seed + rebuild index.


## Implementation deviations (2026-12-19)
- Config/logging/redaction live in `fraudcopilot/settings.py` (not a `config/` package).
- `FALLBACK_MODE` is an informational mode marker; it does not by itself force escalation. Fallback always adds the device tool (`fallback.extra_tools`) so it does not inherit v1's blind spot.
- Citation verifier additionally performs lexical grounding of model-written claims (wording vs cited evidence). It does not check meaning or polarity (residual risk, docs/redteam_log.md).
- Model-written claims are labelled as such in the UI; deterministic facts are authoritative.
