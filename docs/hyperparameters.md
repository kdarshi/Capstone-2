# Hyperparameters — values, evidence, and what is NOT evaluated

Every value below is in `config/agent_v*.yaml` and was chosen from output of `python scripts/sweep_hparams.py`
(`eval_results/sweep_results.json`) or measured directly — not left at a framework default (PDF p5, p8).
**Tuning used the DEV split only (33 alerts); headline numbers are on the held-out TEST split (27 alerts).** The data is synthetic and
the classes are well separated, so dev→test agreement is optimistic about real-world performance (see Limitations).

| Parameter (PDF p5) | Value | Evidence (executed run) | Why |
|---|---|---|---|
| **Tool-call timeout & retry** | `1.0 s`, `1 retry` | Sweep over timeout ∈ {0.5,1,2,3,5} × retries ∈ {0,1,2} on an **assumed** latency distribution (lognormal, median 0.25 s, 2 % hangs — *not measured on real systems*): 1 s × 1 retry → stage success **99.72 %**, p95 **1.32 s**. Rule: lowest worst-case budget with ≥ 99 % success and p95 ≤ 5 s. **Measured**: in-process tools p95 ≤ 3 ms; retrieval p95 ≈ 106 ms (max 115 ms) after warm-up. | A hung call must fail fast and visibly (NFR-02) while leaving the 60 s budget for the LLM. 1 s is ~10× the measured worst retrieval latency. |
| **Embedding cold start (found by red-team run)** | warm at `Retriever` start | First retrieval took **7.7 s** (model load) vs 16 ms warm, which made early alerts time out and fall back, and silently contaminated v1 eval numbers (12–18 % fallback). | Cold start must not eat the tool timeout. `run_eval.py` now aborts if a policy-only run contains any fallback. |
| **Max agent iterations** | `4` planner steps | **Not evaluated** with a real model (needs `OPENROUTER_API_KEY`). Offline: the cooperative planner needs 2 steps; the orchestrator completes any required tool the model skipped; a looping planner is capped (`test_planner_loop_is_bounded`). | Bounds runaway loops (NFR-03) and keeps ≤ 4 LLM calls on the planning path. Revisit with `--live`. |
| **Confidence threshold (auto-recommend vs escalate)** | v1 flat `0.5`; v2 `0.55` with `approve_below=10`, `decline_at=35` | Grid of 7×8×5 (approve_below × decline_at × confidence) scored with the cost matrix in `config/hparams.yaml` (unsafe approve = **10**, wrongful decline = 1, needless escalate = 0.2). Best v2 dev cost/alert = **0.0121**; the optimum is a **plateau** (e.g. (10,30,0.55), (10,35,0.55), (10,35,0.5) all tie), so we chose the plateau centre (10, 35, 0.55) instead of the arbitrary first tie-break. | PDF p4: calibrate to the FP/FN cost asymmetry, not a flat %. **Finding:** the selected point is identical for FN weights 1, 3, 10, 30 because the synthetic classes separate cleanly; cost-ratio calibration would matter on real, overlapping data. v1 is intentionally left untuned as the baseline. |
| **Temperature — reasoning vs write-up** | `0.1` / `0.3` | **Not evaluated** (needs a real model; `--live` sweep not yet run). | Reasoning should be near-deterministic; the write-up may be slightly more fluent, and is constrained by the citation verifier anyway. Treat as an unvalidated starting point. |
| **Context budget (chars)** | tools `4500`, policy `2000`, precedents `500` | Observed max over 60 alerts: tools 3286, policy 1555, precedents 311. Rule: max × 1.25 rounded up to 500. Truncation at a tools budget of 2000 / 3000 / ≥ 4000 → 60 / 6 / **0** of 60 alerts. | Live tool output has priority; nothing is truncated on the golden set, and truncation of required evidence forces escalate (`EVIDENCE_TRUNCATED`). |
| **Retrieval similarity cutoff** | policy `0.45`, precedents `0.55`; top-k 3 / 2 | Highest cutoff keeping recall 1.0 on the formal (code-generated) queries and **0** results for off-topic queries. Policy: formal recall 1.0, formal precision 0.52, **informal recall only 0.375**. Precedents: recall 1.0, precision 0.889. | PDF p4: favour precision; a missed precedent is recoverable by escalation, a wrongly cited one is not. The cost is low recall for informal phrasing of policy topics — a known limitation. |
| **Embedding model** | `sentence-transformers/all-MiniLM-L6-v2` | `eval_results/embedding_comparison.json`: mean MRR 0.903 (MiniLM) vs 0.906 (bge-small) — a tie (≤ 0.01) broken by the larger true-vs-off-topic similarity gap (0.185 vs 0.098 policy). Tested on **both** formal policy and informal case-note queries. | PDF p4. |
| **Router tiers** | R0 low & < 500; R2 high or ≥ 2000; else R1 | Policy is configuration (`config/routing.yaml`); effect is demonstrable (evidence/04_router.json). Cost/latency benefit per tier **not evaluated** without live runs. | Spend the strongest model where an error is costliest. |
| **High-value threshold** | `5000` | Defined by policy clause POL-002 (synthetic). | Always escalate (HIGH_VALUE). |
| **Fallback margins** | approve < 15, decline ≥ 65, conf ≥ 0.5, always add device tool | Fallback-only evaluation (`run_eval.py --fallback`, test split): v1-config acc 0.852, v2-config 0.815, **0 % unsafe approvals** in both, escalation rate 48–52 %. | A safety net must never be less safe than the main path. Before adding the device tool to the fallback, the v1-config fallback had a **17.8 %** unsafe-approval rate on all 60 alerts. |

## Results these values produce (policy-only run: tools + retrieval + guardrails + deterministic policy; **no LLM stage**)

TEST split (n = 27), `python scripts/run_eval.py --split test`:

| KPI | v1 | v2 |
|---|---|---|
| Triage accuracy vs ground truth | 0.741 | **0.963** |
| FN rate — unsafe approvals (approve when gold ≠ approve) — **weighted 10×** | 0.300 | **0.000** |
| FP rate — wrongful declines | 0.000 | 0.000 |
| Weighted cost / alert | 2.230 | **0.0074** |
| Escalation rate | 0.296 | 0.370 |
| Escalation precision | 0.875 | 0.900 |
| Escalation recall | 0.778 | 1.000 |
| Fallback rate (must be 0) | 0 | 0 |

**FP vs FN:** we weight a *missed* fraud / unsafe approval 10× a wrongful decline, because an approved fraud loses money and trust irrecoverably, while a wrongly declined good customer can be re-reviewed by a human (and the copilot never acts alone). v2's price is **+7.4 pp more escalations** (analyst workload), which is exactly the cost asymmetry doing its job.

### KPIs and the PDF p5 list
| PDF KPI | Status |
|---|---|
| Alert-triage accuracy vs ground truth | Measured (above), policy-only. **Live agent accuracy: Not evaluated.** |
| FP / FN rate | Measured (above). |
| Mean time to investigation brief (< 60 s) | **Not evaluated for the real agent** — needs live model calls. Policy-only path (tools + retrieval, no LLM): mean 0.13 s, p95 0.18 s, which is *not* the KPI. |
| Escalation precision | Measured (above). |
| Investigator time saved (estimated) | **Not claimed.** `config/hparams.yaml` holds ASSUMPTIONS (12 min manual, 2 min review per alert) that would yield ≈ 10 min/alert, but those figures are illustrative, not measured with analysts. |

## Limitations (read before trusting any number)
- Synthetic, rule-labelled data with cleanly separated archetypes; accuracy ≈ 0.96 is *not* a real-world estimate.
- Tuning on 33 dev alerts, evaluating on 27 test alerts: tiny samples, no confidence intervals.
- LLM-dependent hyperparameters (temperatures, max steps) and live latency are unmeasured until a keyed run (`python scripts/run_eval.py --live`).
