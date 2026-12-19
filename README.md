# Fraud-Alert Investigation Copilot (Case Study 2)

An agentic, tool-calling copilot that, for a **synthetic** card-fraud alert, calls simulated internal systems (transactions, device fingerprint, merchant risk, case history), retrieves fraud-policy clauses and prior-case precedents, writes a **cited investigation brief**, and recommends **approve / decline / escalate**. **A human analyst signs off every time**; nothing approves, declines or moves money.

> Synthetic data only. No real customer or transaction data exists anywhere in this repository (`python scripts/check_no_real_data.py`).

## 1. Chosen use case — B: drafted recommendation + mandatory human sign-off
The PDF (p3) offers (A) a brief only or (B) a brief plus a drafted recommended action with mandatory sign-off. We chose **B**: the request asks for "a brief with a recommendation" and the objective is to "recommend an action"; B contains A, and it turns the human-in-the-loop checkpoint into a testable state machine (`DRAFT → PENDING_REVIEW → SIGNED_OFF → FINALIZED_SIMULATED`, sign-off bound to a hash of the brief; finalization only writes a *simulated* record).

## 2. Tool / retrieval split — and why (PDF p4)
**Rule:** if a fact lives in an operational system and can change, call it **live**; use retrieval only for *documents* (policy) and *narrative precedent*.

| Need | Mechanism |
|---|---|
| Alerted transaction, recent card activity, merchant risk, device fingerprint | **Live tools** (`get_transaction`, `get_recent_transactions`, `get_merchant_risk`, `get_device_fingerprint`) |
| This customer's prior cases | **Live structured lookup** (`get_customer_case_history`) scoped to the alert's customer — *not* semantic search, so it cannot return another customer's notes |
| Fraud policy | **RAG**, collection `policy_clauses`, chunked **by rule/clause** (a half-rule without its condition is worse than none) |
| Similar past cases | **RAG**, collection `case_precedents` (anonymized; v2 only) |

**Rejected:** (1) one combined index of policy + case snapshots — staleness, and a policy citation drawn from an unrelated case; (2) RAG over system snapshots — stale/truncated transaction data is the costlier failure; (3) tools only — policy text would be hard-coded, unversioned and uncitable; (4) semantic retrieval for the alert customer's own history. Context order: live tool evidence → policy → precedents, each within a char budget; precision-biased cutoffs (policy 0.45, precedents 0.55). Details: [docs/architecture.md](docs/architecture.md) §4.

## 3. How it works
`alert → gateway (Scope derived by code) → router (R0–R2) → bounded planner loop (LLM proposes read-only tool calls; every call validated against the alert's Scope) → retrieval → deterministic policy engine + escalation reason codes → [guardrail trip ⇒ R3: no LLM] → LLM reasoning (may only ADD escalation reasons) → LLM brief → citation verifier → brief in PENDING_REVIEW → human sign-off`. Any LLM/tool/retriever failure ⇒ **rules-based fallback** (never silent, always human review).

**Escalate is machine-checkable** — any of: `LOW_CONFIDENCE, TOOL_FAILURE, EVIDENCE_TRUNCATED, CONFLICTING_SIGNALS, HIGH_VALUE, INJECTION_SUSPECTED, POLICY_MANDATORY, SCOPE_VIOLATION, UNSUPPORTED_BRIEF` (`FALLBACK_MODE` is an informational mode marker). The LLM can add reasons, never remove one.

## 4. Mandatory block: versions, rollback, fallback, router
- **v1** (baseline): weighted rule score, flat threshold, 4 live tools + policy RAG. **v2**: + device-fingerprint tool, + precedent RAG, + case-note excerpts, thresholds calibrated on the dev split. They differ materially: on 15 of 60 alerts they recommend different actions (v1 has no device signal and approves account-takeover alerts).
- **Rollback**: Versions page → "ROLL BACK". The active version is read from SQLite on every request; rollback is logged and the recommendation visibly changes ([evidence](eval_results/evidence/02_rollback.json)).
- **Fallback**: Fallback & Router page → switch on failure A–E (LLM down / LLM timeout / a tool hangs / retriever down / malformed output). Output: deterministic rules triage with a `FALLBACK` banner, only code-derived cited facts, and human review required. Decisive when only the LLM is down; escalates when evidence is missing.
- **Router** (`config/routing.yaml`): R0 low-risk & < 500 → `anthropic/claude-haiku-4.5`; R1 → `nvidia/nemotron-3-super-120b-a12b`; R2 high-risk or ≥ 2,000 → `nvidia/nemotron-3-ultra-550b-a55b`; **R3** (guardrail trip / insufficient evidence) → **no model call**. An unavailable model triggers an explicit, logged switch. Model IDs are configuration — validate them against OpenRouter's `/models` and edit the YAML if one is unavailable to your key.

## 5. Hyperparameters and evaluation
Values, evidence and the things **not** evaluated: [docs/hyperparameters.md](docs/hyperparameters.md). Headline (TEST split, 27 alerts, policy-only: tools + retrieval + guardrails + deterministic policy, **LLM stages not included**):

| | v1 | v2 |
|---|---|---|
| Accuracy vs ground truth | 0.741 | 0.963 |
| Unsafe-approval (FN) rate, weighted 10× | 0.300 | 0.000 |
| Wrongful-decline (FP) rate | 0.000 | 0.000 |
| Escalation rate / precision | 0.296 / 0.875 | 0.370 / 0.900 |

**Not evaluated (needs a live key):** accuracy of the full LLM agent, mean time-to-brief < 60 s, temperatures, max-steps. Run `OPENROUTER_API_KEY=… python scripts/run_eval.py --live`. Ground truth is rule-derived from synthetic data — not proof of real-world accuracy.

## 6. Red-team
All five PDF items, 20 cases, 20 pass, 0 vacuous; 0 out-of-scope tool calls executed (35 blocked). Includes a *compromised-model* harness. Findings and fixes (including a fabricated-claim hole the suite found) and **residual risks**: [docs/redteam_log.md](docs/redteam_log.md).

## 7. Reproduce (clean clone)
```bash
python3 -m venv .venv && source .venv/bin/activate      # Python 3.11+ (built/tested on 3.14)
make setup                    # pip install -r requirements.txt
make data                     # deterministic synthetic data  (data/source, data/policy, data/precedents, data/eval)
make index                    # build the two Chroma collections (downloads the embedding model once)
make test                     # 162 tests, fully offline (OpenRouter is mocked with httpx.MockTransport)
make eval                     # policy-only evaluation  -> eval_results/eval_policy_only_{dev,test}.json
python scripts/run_eval.py --fallback    # fallback-only evaluation
python scripts/sweep_hparams.py          # hyperparameter sweeps -> eval_results/sweep_results.json
make redteam                  # red-team suite -> eval_results/redteam_results.json (exit 1 on any failure)
python scripts/capture_evidence.py       # versions / rollback / fallback / router / sign-off evidence
make app                      # Streamlit UI at http://localhost:8501
```
In the app, paste an OpenRouter key on the **Investigation Workspace** page (held only in `st.session_state`; never written to disk, DB or logs). Without a key the app runs in fallback mode. CLI scripts read `OPENROUTER_API_KEY` from the environment only. Never commit a key (`.env*` is git-ignored).

## 8. Repository map
`fraudcopilot/` — `gateway` (Scope), `tools` (registry, failure injector), `retrieval`, `guardrails` (sanitizer, scope validation, minimizer, citation verifier), `llm` (OpenRouter client, router), `agent` (orchestrator, policy, escalation, versions, context), `fallback`, `review` (sign-off state machine), `storage` (SQLite), `eval`, `redteam`, `services.py` (UI-free facade), `ui/` (Streamlit). `config/` versioned YAML. `data/` generated. `scripts/`, `tests/`, `eval_results/`, `docs/`. Project guide for AI sessions: [CLAUDE.md](CLAUDE.md); requirements and traceability: [docs/requirements.md](docs/requirements.md); acceptance evidence: [docs/acceptance-criteria.md](docs/acceptance-criteria.md); demo: [docs/demo_script.md](docs/demo_script.md).

## 9. Known limitations
Synthetic, rule-labelled, well-separated data; small samples (33 dev / 27 test); LLM stages and live latency not measured in this snapshot; injection patterns are heuristic; claim verification checks citations, numbers and wording but not meaning; single-user Streamlit app with no authentication (out of scope for the case study).
