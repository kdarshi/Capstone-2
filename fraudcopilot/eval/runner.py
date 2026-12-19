"""Evaluation runner: runs the agent over the golden alerts and computes KPIs (FR-08, NFR-01, NFR-10)."""
from __future__ import annotations

import json
import time
from pathlib import Path

from fraudcopilot.eval import metrics
from fraudcopilot.services import Stack
from fraudcopilot.settings import config_hash
from fraudcopilot.storage.db import utc_now


def load_gold(paths) -> list[dict]:
    return json.loads((Path(paths.eval) / "gold_labels.json").read_text())


def select(gold: list[dict], split: str) -> list[dict]:
    return gold if split == "all" else [g for g in gold if g["split"] == split]


def run_version(stack: Stack, version: str, gold_rows: list[dict], llm=None, policy_only: bool = True,
                progress=None) -> list[dict]:
    rows = []
    for i, g in enumerate(gold_rows, 1):
        t0 = time.perf_counter()
        res = stack.agent.run(g["alert_id"], llm, version=version, policy_only=policy_only)
        rows.append({"alert_id": g["alert_id"], "archetype": g["archetype"], "kind": g["kind"], "split": g["split"],
                     "gold": g["label"], "pred": res.brief.recommendation, "reasons": res.brief.reason_codes,
                     "mode": res.brief.mode, "tier": res.brief.tier, "latency_s": res.latency_s,
                     "fallback": res.fallback_used, "llm_calls": res.llm_calls, "est_cost": res.est_cost,
                     "policy_score": res.brief.policy_score, "run_id": res.run_id})
        if progress:
            progress(i, len(gold_rows), g["alert_id"])
    return rows


def summarize(stack: Stack, version: str, rows: list[dict], dataset: str, mode: str) -> dict:
    m = metrics.compute(rows, stack.hparams)
    m["latency_scope"] = {"policy_only": "tools + retrieval only; LLM stages NOT included (policy-only run)",
                          "fallback_only": "rules-triage fallback path only (no LLM)"}.get(mode, "end-to-end including LLM calls over the network")
    chash = config_hash(stack.versions.load(version))
    for k, v in m.items():
        if isinstance(v, (int, float)):
            stack.db.insert("eval_runs", run_label=f"{dataset}:{mode}", version=version, dataset=dataset, mode=mode,
                            metric=k, value=float(v), n=m["n"], config_hash=chash, ts=utc_now())
    return {"version": version, "config_hash": chash, "dataset": dataset, "mode": mode, "metrics": m}
