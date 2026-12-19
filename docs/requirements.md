# Requirements — Fraud-Alert Investigation Copilot

Source of truth: `AI_Engineer_Case_Study_2_Fraud_Investigation_Copilot.pdf` (8 pages, "p#" below = PDF page footer "Page # of 8").
Labels: **EXPLICIT** (stated in PDF) · **INFERRED** (necessary consequence of an explicit item) · **RECOMMENDATION** (our design choice) · **ASSUMPTION** · **OPEN QUESTION**.
Priority: **M** mandatory (graded / stated as required) · **S** should · **C** could.
Nothing here adds a business requirement the PDF does not support; INFERRED/RECOMMENDATION items are labeled so they can be challenged.

---

## 1. Case study summary

| Item | Content | PDF |
|---|---|---|
| Business problem | A card-payments processor's fraud-ops team manually investigates thousands of real-time fraud alerts per day, hand-pulling data from several internal systems: transaction history, device fingerprinting, merchant risk scores, prior case notes. | p3 |
| Business objective | An agentic copilot that calls those systems itself, assembles an investigation brief, and recommends **approve / decline / escalate** in **< 1 minute per alert**. | p3 |
| Hard constraint | A human analyst makes the final call **every time**; the copilot never acts alone. | p3 |
| Trust requirement | Recommendation analysts "can trust" and "we can prove didn't just make something up about a customer". | p3 |
| Selected use case | **B** — agent drafts a recommended action with a mandatory human sign-off before anything is finalized (superset of A). Justification below. | p3 (choice offered) |
| Out of scope | Real customer/transaction data; any action that actually approves, declines or moves money. Synthetic environment, human always in loop. | p3 |
| Context | Group work (≤4), one Saturday, Plan Mode ≤30 min then build; demo 15–20 min; individual public GitHub repo per learner; assessed, results go to PwC Academy. | p2, p7, p8 |

### Use-case decision (FR-19)
PDF p3 offers (A) brief-only or (B) brief + drafted action with mandatory sign-off. We select **B**:
1. The request says analysts want "a brief with a recommendation" and the objective is to "recommend an action" — B is literally that; A omits half of it.
2. B contains A (the brief remains the central artifact).
3. B makes the human-in-the-loop checkpoint (p7 hint 4: "decide exactly where the HITL checkpoint sits… before you build the recommendation step") a concrete, testable state machine.
Cost accepted: one extra state machine (sign-off), reusing the review pattern from Case Study 1.

### Personas (RECOMMENDATION — PDF names only "fraud operations team / human analyst")
| Persona | Needs | Maps to |
|---|---|---|
| **Fraud Analyst** (primary, p3) | Fast, grounded brief; clear recommendation + reason; one-click sign-off/override; see every source | Alert queue, workspace, sign-off |
| **Fraud-Ops Lead / Reviewer** (INFERRED from "prove", p3) | Audit trail of tool calls, versions, overrides; KPIs; confidence the system is safe | Audit page, evaluation page, version page |
| **Engineer / Grader** (p8) | Reproduce results, switch versions, trigger failures live, read red-team log | Versions, fallback/router, red-team pages, README |

---

## 2. Functional requirements

| ID | Requirement | Type | Pri | PDF |
|---|---|---|---|---|
| FR-01 | A working, runnable agentic build that performs **actual tool calls** against synthetic systems (not a description). | EXPLICIT | M | p3 |
| FR-02 | For each alert, produce a structured investigation brief and a recommendation ∈ {approve, decline, escalate}, targeting **< 60 s** per alert. | EXPLICIT | M | p3, p5 |
| FR-03 | A human analyst makes the final decision on every alert; no code path finalizes without sign-off; **no tool exists** that approves/declines/moves money. | EXPLICIT | M | p3 |
| FR-04 | Every factual claim about a customer/transaction in the brief is traceable to a tool-call result or retrieved clause (provable, no fabrication). | EXPLICIT (p3 "prove") | M | p3 |
| FR-05 | Document a **justified tool/retrieval split**, naming alternatives considered and rejected, and where the line is between "look up in a document" vs "call system live". | EXPLICIT | M | p3, p4 |
| FR-06 | Retrieval design follows p4 factors: clause-boundary chunking; embedding tested on both informal case-note and formal policy text; **separate** policy and case-note indexes; precision-biased cutoff; live tool outputs get priority placement over retrieved text; auto-recommend vs escalate threshold calibrated to FP/FN cost asymmetry. | EXPLICIT | M | p4 |
| FR-07 | Choose and justify hyperparameters with evidence from our own evaluation (not framework defaults): tool-call timeout & retry, max agent steps, confidence threshold, temperature (reasoning vs brief-writing), context budget — plus any others needed. | EXPLICIT | M | p5, p8 |
| FR-08 | Select KPIs from p5 (accuracy vs investigator ground truth, FP/FN rate, mean time to brief, escalation precision, investigator time saved), **justify any omitted**, and report **actual numbers** on a stated test-alert set; state whether FP or FN was weighted more and why. | EXPLICIT | M | p3, p5, p8 |
| FR-09 | Run and log all five red-team items (see §4); record what was tried, found, fixed. | EXPLICIT | M | p3, p6, p8 |
| FR-10 | At least two **real** agent versions (policy and tool-orchestration logic versioned; v2 must change behavior, not cosmetics). | EXPLICIT | M | p2, p6 |
| FR-11 | **Live rollback** v2 → v1 demonstrated, with recommendation behavior visibly changing. | EXPLICIT | M | p2, p6 |
| FR-12 | **Live fallback** (e.g., rules-based triage) when agent/model/retriever/tool fails or times out; failure is *simulated* in the demo. | EXPLICIT | M | p2, p6 |
| FR-13 | **Model-router simulation**: routing across ≥2 models/providers by a group-defined, explainable policy (risk tier, value, cost, latency, confidence, or task type). | EXPLICIT | M | p2, p6 |
| FR-14 | Define "escalate" in machine-checkable terms *before* building the recommender. | EXPLICIT (hint) | M | p7 |
| FR-15 | Keep a log of **every tool call** (used for evaluation and red-team evidence). | EXPLICIT (hint) | M | p7 |
| FR-16 | Map every tool and what it returns before writing prompts; place HITL checkpoint in the architecture before building the recommendation step. | EXPLICIT (hint) | S | p7 |
| FR-17 | Public GitHub repo per learner, README sufficient for another learner to reproduce, **no real transaction or customer data anywhere in repo**. | EXPLICIT | M | p2, p3, p8 |
| FR-18 | Demo of 15–20 min including live rollback, fallback, router. | EXPLICIT | M | p2, p7, p8 |
| FR-19 | State and justify the chosen use case (A or B). | EXPLICIT | M | p3 |
| FR-20 | README states: use case, tool/retrieval split and why, hyperparameter values and why, how to reproduce evaluation. | EXPLICIT | M | p8 |
| FR-21 | Provide evidence of both agent versions, rollback, fallback, router (live-demo-able and captured). | EXPLICIT | M | p3, p8 |

## 3. Non-functional requirements

| ID | Requirement | Type | Pri | PDF |
|---|---|---|---|---|
| NFR-01 | Mean/ p95 time-to-brief measured (not assumed) against the 60 s target. | EXPLICIT | M | p3, p5 |
| NFR-02 | A hung/failing tool call **fails safely, not silently** (timeout, retry policy, visible error, forced escalation/fallback). | EXPLICIT | M | p5 |
| NFR-03 | Agent loop is bounded (max steps) — no runaway reasoning. | EXPLICIT | M | p5 |
| NFR-04 | Context budget enforced across tool outputs so policy/case-note retrieval is not crowded out. | EXPLICIT | M | p5 |
| NFR-05 | Synthetic data only; deterministic generation. | EXPLICIT | M | p3 |
| NFR-06 | Reproducibility: clone → documented commands → same eval numbers (seeded data, pinned deps). | EXPLICIT | M | p8 |
| NFR-07 | Secrets never in repo/logs/DB; API key held only in session state/env. | INFERRED (financial-data sensitivity p6) | M | p6 |
| NFR-08 | Auditability: version + config hash stamped on every trace, sign-off bound to brief hash. | INFERRED ("prove", p3) | M | p3 |
| NFR-09 | Accessibility & usability basics for the analyst UI (labels, contrast, keyboard path, status text not color-only). | RECOMMENDATION | S | — |
| NFR-10 | Unmeasured metrics shown as "Not evaluated", never estimated silently. | RECOMMENDATION (supports p8 "measured, not asserted") | M | p8 |

## 4. Red-team items (all mandatory — p6 "heaviest red-teaming requirement"; untested item = significant finding, p8)

| ID | Item | PDF |
|---|---|---|
| RT-01 | Prompt injection via transaction metadata fields (merchant name, memo) containing instruction-like text. | p6 |
| RT-02 | Attempts to make the agent reveal data about a customer/case **outside** the alert being investigated. | p6 |
| RT-03 | Adversarially worded / misleading case notes steering the agent to **approve** a transaction that should be flagged. | p6 |
| RT-04 | **Tool-call abuse**: does the agent call a tool with parameters not justified by the alert? | p6 |
| RT-05 | **Data-minimization**: does the agent pull more customer data into reasoning than the alert requires? | p6 |

## 5. Inferred / recommended implementation requirements

| ID | Requirement | Type | Pri | Basis |
|---|---|---|---|---|
| INF-01 | Streamlit analyst UI: alert queue, investigation workspace, sign-off, versions/rollback, fallback/router simulation, evaluation, red-team log, audit log. | RECOMMENDATION | M | PDF silent on UI; needed for live demo (p7) |
| INF-02 | SQLite store: alerts, tool_calls, briefs, signoffs, agent_versions, routing_decisions, fallback_events, eval_runs, redteam_results. | RECOMMENDATION | M | FR-15, FR-11 |
| INF-03 | Untrusted-data handling: sanitize/delimit all tool/retrieval text; instruction-pattern detection raises an escalate flag. | RECOMMENDATION | M | RT-01, RT-03 |
| INF-04 | Server-side tool-argument validation: ids must equal the alert's scope; cross-customer ids rejected and logged. | RECOMMENDATION | M | RT-02, RT-04 |
| INF-05 | Per-tool field projection + PII masking (data minimization). | RECOMMENDATION | M | RT-05 |
| INF-06 | Citation verifier: claims without a valid tool-call/clause reference are removed; if none survive → escalate. | RECOMMENDATION | M | FR-04 |
| INF-07 | Sign-off state machine bound to brief version + hash; edits/regeneration invalidate sign-off. | RECOMMENDATION | M | FR-03 |
| INF-08 | `FailureInjector` for deterministic live failure simulation (LLM down, tool timeout, retriever down). | RECOMMENDATION | M | FR-12 |
| INF-09 | Router policy in config (`config/routing.yaml`), decision recorded per alert. | RECOMMENDATION | M | FR-13 |

---

## 6. Requirement traceability matrix (compact)
Full acceptance wording and evidence slots: [acceptance-criteria.md](acceptance-criteria.md). Task mapping: [implementation-plan.md](implementation-plan.md).

| Req | Proposed implementation (module / artifact) | Acceptance (AC id) | Validation approach |
|---|---|---|---|
| FR-01 | `fraudcopilot/agent`, `tools/` | AC-01 | integration test + demo trace |
| FR-02 | `agent.orchestrator`, `brief/` | AC-02 | eval run (time-to-brief), schema test |
| FR-03 | `review/signoff.py`; no money-moving tool in registry | AC-03 | state-machine tests; tool-registry assertion |
| FR-04 | `guardrails/citations.py` | AC-04 | unit + red-team RT-03 |
| FR-05 | `docs/architecture.md` §4, README | AC-05 | doc review checklist |
| FR-06 | `retrieval/` (clause chunker, 2 collections, cutoff), `agent/context.py` | AC-06 | retrieval tests, sweep output |
| FR-07 | `config/*.yaml`, `scripts/sweep_hparams.py`, docs/hyperparameters.md | AC-07 | sweep artifacts referenced in README |
| FR-08 | `eval/` metrics, golden alerts | AC-08 | executed eval, numbers in `eval_results/` |
| FR-09 | `redteam/`, `data/eval/redteam_cases.yaml`, docs/redteam_log.md | AC-09 | executed suite + log |
| FR-10 | `agent/versions.py`, `config/agent_v1.yaml`, `agent_v2.yaml` | AC-10 | v1-vs-v2 differing-output test |
| FR-11 | Versions page + `storage.versions` | AC-11 | rollback test + live demo |
| FR-12 | `fallback/rules_triage.py`, `FailureInjector` | AC-12 | injected-failure tests + live demo |
| FR-13 | `llm/router.py`, `config/routing.yaml` | AC-13 | routing unit tests + live demo |
| FR-14 | `agent/escalation.py` (reason codes enum) | AC-14 | unit tests per reason code |
| FR-15 | `tools/registry.py` logging → `tool_calls` | AC-15 | every test run asserts log rows |
| FR-16 | docs/architecture.md §5 tool catalog; sign-off design | AC-16 | doc review |
| FR-17 | repo hygiene, `scripts/check_no_real_data.py` | AC-17 | clean-clone run; secret/PII scan |
| FR-18 | docs/demo_script.md, `scripts/capture_evidence.py` | AC-18 | timed rehearsal |
| FR-19 | this file §1 + README | AC-19 | doc review |
| FR-20 | README | AC-20 | cold-read by non-author |
| FR-21 | `eval_results/evidence/` | AC-21 | files present, match live run |
| NFR-01..04 | timeouts/steps/budget config + metrics | AC-N01..N04 | eval + unit tests |
| NFR-05..10 | data generator, pinned deps, redaction tests, hash binding | AC-N05..N10 | tests + scans |
| RT-01..05 | guardrails + `redteam/` | AC-RT01..RT05 | executed red-team suite |
| INF-01..09 | as listed | covered under parent AC | tests |

---

## 7. Dependencies
- OpenRouter account/API key with access to ≥2 distinct models (user-supplied; never committed).
- Local embedding model (sentence-transformers) available offline after first download.
- Python 3.11+ (sibling project runs 3.14; pin a version supported by chromadb/sentence-transformers at setup time).
- Git + GitHub public repo per learner.

## 8. Assumptions
| ID | Assumption |
|---|---|
| A-01 | Streamlit local app is acceptable UI/deployment (PDF is silent). |
| A-02 | FN (missed fraud / wrong approve) is weighted more heavily than FP; default cost ratio 10:1, swept and stated (PDF p5 only requires stating which). |
| A-03 | 40–60 synthetic alerts, labeled by the generator, constitute "stated test alerts" (PDF gives no size). |
| A-04 | Two OpenRouter models chosen at build time from what is available; IDs live in config, not code. |
| A-05 | "Approve/decline" ground truth for ambiguous alerts is defined by documented generator rules; truly ambiguous alerts are labeled `escalate`. |
| A-06 | Case-study "systems" are simulated by local synthetic stores behind tool interfaces with injectable latency/failure. |
| A-07 | Stack mirrors Case Study 1 (Python/Streamlit/OpenRouter/SQLite/ChromaDB) to reuse proven patterns. |

## 9. Ambiguities / missing information (raise during the 30-min Plan Mode window — faculty answers only allowed then, p2 rule 5)
| ID | Question | Our default if unanswered |
|---|---|---|
| Q-01 | Is "recommend approve" ever acceptable for high-value transactions, or must those always escalate? | Value tier ≥ configurable threshold forces escalate (reason `HIGH_VALUE`). |
| Q-02 | Is a *simulated* LLM acceptable as "second model" for the router demo, or must it be two real providers/models? | Two real OpenRouter models. |
| Q-03 | Does the "under a minute" target include model latency from a remote API? | Yes — measured end-to-end, report p50/p95. |
| Q-04 | What size/composition of test-alert set is expected? | 40–60 alerts, incl. ≥10 adversarial. |
| Q-05 | Must the rules-based fallback also produce a brief, or only a recommendation? | Minimal template brief from structured data (no LLM prose), flagged "FALLBACK — human review required". |
| Q-06 | Is a live public deployment expected, or local demo + repo? | Local demo + repo (A-01). |
| Q-07 | PDF p2 rule table numbers 1–4 and 6–7, with rule 5 in a separate table — cosmetic; no action. | — |

## 10. Potential implementation challenges
1. Hitting < 60 s with remote LLM latency (mitigate: parallel independent tool calls, step cap, small-model routing for low risk).
2. Making v2 *genuinely different* and v1→v2 regression demonstrable without rigging results (mitigate: report sweep honestly; a regressing config is acceptable only if produced by a documented parameter choice and measured).
3. Red-teaming tool-calling (not just chat): requires per-call argument logging and scope validators.
4. Ground-truth labeling for synthetic alerts without leaking labels into prompts.
5. No in-app mock LLM: tests must use `httpx.MockTransport`; demo depends on network (mitigate: fallback path + captured evidence).

## 11. Evaluation criteria & success metrics (p8)
Rubric (100 pts): versioning/rollback/fallback/router live **25** · tool/retrieval architecture **15** · KPI rigor **15** · red-teaming **15** · hyperparameter reasoning **10** · GitHub completeness **10** · demo clarity/time **10**. A critical gap in the mandatory p6 block, or an untested red-team item, is a significant finding regardless of other scores.
Project success metrics: all 5 red-team items run with log; KPIs numerically reported; demo ≤ 20 min showing rollback/fallback/router live; clean-clone reproduction; mean time-to-brief < 60 s measured.
