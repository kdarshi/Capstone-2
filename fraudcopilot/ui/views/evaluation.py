import pandas as pd
import streamlit as st

from fraudcopilot import services as svc
from fraudcopilot.ui.components import require_data

stack = require_data()
st.title("Evaluation (KPIs vs. ground truth)")
st.caption("Ground truth = labels derived from the documented synthetic-data rules (docs/synthetic_data.md). "
           "Synthetic labels are not proof of real-world accuracy. Anything not executed is shown as 'Not evaluated'.")
KEYS = ["n", "accuracy", "unsafe_approval_rate_fn", "wrongful_decline_rate_fp", "weighted_cost_per_alert", "escalation_rate",
        "escalation_precision", "escalation_recall", "fallback_rate", "time_to_brief_mean_s", "time_to_brief_p95_s",
        "time_saved_min_per_alert_ESTIMATE", "latency_scope"]
NAMES = {"unsafe_approval_rate_fn": "FN rate (unsafe approvals)", "wrongful_decline_rate_fp": "FP rate (wrongful declines)"}


def table(name: str):
    d = svc.load_result_json(stack, name)
    if not d:
        return None
    df = pd.DataFrame({v: {NAMES.get(k, k): x["metrics"].get(k, "Not evaluated") for k in KEYS} for v, x in d["versions"].items()})
    return d, df.astype(str)


if st.button("Re-run policy-only evaluation now (≈15 s, separate database)"):
    from fraudcopilot.eval import runner
    from fraudcopilot.services import build_stack
    with st.spinner("Evaluating v1 and v2 on the dev and test splits…"):
        s2 = build_stack(stack.paths, db_path=":memory:")
        gold = runner.load_gold(stack.paths)
        import json
        for split in ("dev", "test"):
            out = {"mode": "policy_only", "split": split, "n_alerts": 0, "versions": {}}
            for v in ("v1", "v2"):
                rows = runner.run_version(s2, v, runner.select(gold, split), policy_only=True)
                summ = runner.summarize(s2, v, rows, split, "policy_only")
                summ["rows"] = rows
                out["versions"][v] = summ
            (stack.paths.eval_results / f"eval_policy_only_{split}.json").write_text(json.dumps(out, indent=2))
    st.success("Done.")

for split, label in (("test", "TEST split (held out — headline numbers)"), ("dev", "DEV split (used for tuning)")):
    t = table(f"eval_policy_only_{split}.json")
    st.subheader(f"Policy-only evaluation — {label}")
    if t is None:
        st.info("Not evaluated yet. Run `make eval`.")
        continue
    st.dataframe(t[1], width="stretch")
    with st.expander("Confusion (gold → predicted)"):
        for v, x in t[0]["versions"].items():
            st.write(v)
            st.json(x["metrics"]["confusion"])
st.warning("Policy-only runs exercise tools, retrieval, guardrails and the deterministic policy — **not** the LLM stages. "
           "Time-to-brief there excludes model latency and must not be read as the < 60 s KPI.")
live = table("eval_live_test.json")
st.subheader("Live evaluation (full agent with real models)")
if live:
    st.dataframe(live[1], width="stretch")
else:
    st.info("**Not evaluated** — requires `OPENROUTER_API_KEY` and `python scripts/run_eval.py --live`. "
            "Time-to-brief (< 60 s) and model-dependent KPIs are only claimed from that run.")
sw = svc.load_result_json(stack, "sweep_results.json")
with st.expander("Hyperparameter sweep results (see docs/hyperparameters.md)"):
    st.json(sw) if sw else st.caption("Run `python scripts/sweep_hparams.py`.")
emb = svc.load_result_json(stack, "embedding_comparison.json")
with st.expander("Embedding model comparison (formal policy vs informal case-note language)"):
    st.json(emb) if emb else st.caption("Run `python scripts/compare_embeddings.py`.")
