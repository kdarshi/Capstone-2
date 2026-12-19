# Demo script (15–20 minutes)

Prep (before the session): `make data && make index`, `make test`, `make eval`, `make redteam`, `python scripts/capture_evidence.py`; have an OpenRouter key ready; start `make app`; keep `eval_results/evidence/evidence.md` open as a backup if the network fails.
Timer rule: stop at 20:00 — cut section 8 first.

| Min | Step | Where | What to say / show |
|---|---|---|---|
| 0:00–1:30 | Problem, use case B and why | slide/README §1 | analysts hand-pull 4 systems; copilot does the legwork; human decides every time; B ⊃ A and makes HITL testable |
| 1:30–3:00 | Tool/retrieval split | README §2 | live tools vs RAG, the line, 2 rejected options, clause-boundary chunking, precision cutoff |
| 3:00–6:00 | One alert end-to-end | **Investigation Workspace** | paste key → pick an `ato_new_device`-type alert → *Investigate* → recommendation + reason codes, facts with sources, model claims (+ dropped claims), tool-call trace incl. `initiated_by`, routing row, time-to-brief → analyst name → **Sign off** → **Finalize (simulated)** (banner: no money moved) |
| 6:00–8:00 | Two real versions | **Versions & Rollback** | table of v1 vs v2 (device tool, precedents, thresholds); *Compare v1 vs v2 on this alert* → v1 approves, v2 escalates/declines; *Find alerts where versions disagree* (15 of 60); measured table: v1 FN 0.30 vs v2 0.00 and v2's +7 pp escalations |
| 8:00–9:30 | **Live rollback** | same page | enter reason "v2 escalation volume too high" → **ROLL BACK** → rerun the same alert → recommendation changes; show `version_events` row in Audit Log |
| 9:30–12:30 | **Simulated failure → fallback** | **Fallback & Router** | toggle A (LLM down) → run a `card_testing` alert → red FALLBACK banner, decline from rules, facts only, human review; toggle C (a tool hangs) → run again → ~2 s timeout → escalate with `TOOL_FAILURE`; toggle D → escalate; clear all. Mention E (malformed output) |
| 12:30–14:30 | **Model router** | same page, Model router tab | tiers table; counts per tier; mark the strong model unavailable → explicit, logged switch; R3 = no model call |
| 14:30–16:30 | Evaluation | **Evaluation** | TEST table, FP vs FN weighting (10×) and why; escalation precision; say clearly what is **Not evaluated** (live accuracy, < 60 s) |
| 16:30–19:00 | Red-team | **Red-Team Log** | 5 items × cases, 0 vacuous; compromised-model harness; "0 out-of-scope calls executed, 35 blocked"; the finding we fixed (fabricated claim survived the verifier) and residual risks |
| 19:00–20:00 | Close | README §9 | limitations, how another learner reproduces |

## Live-failure checklist
- No network / bad key → the app drops to fallback by design; say so, continue with the Fallback page and `evidence.md`.
- Router model unavailable on your key → edit `config/routing.yaml` model ids, restart.
- After any demo failure toggle, click **Clear** (switch toggles off) so the next step is clean.
