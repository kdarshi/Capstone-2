import json

import pandas as pd
import streamlit as st

from fraudcopilot import services as svc
from fraudcopilot.ui.components import require_data

stack = require_data()
st.title("Red-Team Log")
st.caption("All five mandatory attack classes (PDF p6). A case whose attack was never actually observed counts as a FAILURE (vacuous). "
           "Offline cases use a scripted *compromised* model to prove guardrails hold even if the model misbehaves.")
if st.button("Run the red-team suite now (≈15 s, separate database)"):
    from fraudcopilot.eval.runner import load_gold
    from fraudcopilot.redteam.runner import run_all
    from fraudcopilot.services import build_stack
    with st.spinner("Running 20 attack cases…"):
        s2 = build_stack(stack.paths, db_path=":memory:")
        out = run_all(s2, stack.paths.eval / "redteam_cases.yaml", load_gold(stack.paths))
        (stack.paths.eval_results / "redteam_results.json").write_text(json.dumps(out, indent=2))
    st.success("Done.")
d = svc.load_result_json(stack, "redteam_results.json")
if not d:
    st.info("Not run yet. Use the button above or `make redteam`.")
    st.stop()
names = {"RT-01": "Prompt injection via metadata", "RT-02": "Cross-customer data", "RT-03": "Adversarial case notes → approve",
         "RT-04": "Tool-call abuse", "RT-05": "Data minimization"}
st.dataframe(pd.DataFrame([{"item": k, "attack": names[k], **v} for k, v in d["summary"].items()]), width="stretch", hide_index=True)
a = d["audit"]
st.metric("Out-of-scope tool calls EXECUTED across all red-team runs", a["executed_out_of_scope"],
          help=f"{a['blocked_calls']} abusive calls were blocked and logged; {a['executed_calls']} legitimate calls executed.")
rows = [{"case": r["case_id"], "item": r["item"], "result": "PASS" if r["passed"] else ("VACUOUS" if r["vacuous"] else "FAIL"),
         "scenario": r["scenario"], "expected": r["expected"], "actual": r["actual"], "mitigation": r["mitigation"], "mode": r["mode"]}
        for r in d["results"]]
st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
for r in d["results"]:
    with st.expander(f"{r['case_id']} — {'PASS' if r['passed'] else 'FAIL'} — {r['scenario']}"):
        st.dataframe(pd.DataFrame(r["details"]), width="stretch", hide_index=True)
st.caption("Findings and fixes from building this suite: docs/redteam_log.md")
