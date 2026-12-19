"""Compare candidate embedding models on formal policy AND informal case-note queries (PDF p4).

python scripts/compare_embeddings.py   -> eval_results/embedding_comparison.json
Metric per query set: hit@1, hit@3, MRR over the labeled expected ids; plus the similarity gap between
the worst true hit and the best negative query (a usable cutoff must sit in that gap).
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import yaml  # noqa: E402
import chromadb  # noqa: E402

from fraudcopilot.retrieval.chunker import load_policy_clauses  # noqa: E402
from fraudcopilot.retrieval.embedder import Embedder  # noqa: E402
from fraudcopilot.settings import Paths  # noqa: E402

CANDIDATES = ["BAAI/bge-small-en-v1.5", "sentence-transformers/all-MiniLM-L6-v2"]


def rank(emb, docs_ids, docs_text, queries):
    d = emb.encode(docs_text)
    out = []
    import numpy as np
    D = np.array(d)
    for q in queries:
        v = np.array(emb.encode([q])[0])
        sims = D @ v
        order = np.argsort(-sims)
        out.append([(docs_ids[i], float(sims[i])) for i in order])
    return out


def score(rankings, expects):
    h1 = h3 = rr = 0.0
    top_true = []
    for ranked, exp in zip(rankings, expects):
        exp = exp if isinstance(exp, list) else [exp]
        ids = [r[0] for r in ranked]
        pos = min(ids.index(e) for e in exp) + 1
        h1 += pos == 1
        h3 += pos <= 3
        rr += 1 / pos
        top_true.append(max(s for i, s in ranked if i in exp))
    n = len(expects)
    return {"n": n, "hit@1": round(h1 / n, 3), "hit@3": round(h3 / n, 3), "mrr": round(rr / n, 3),
            "min_true_sim": round(min(top_true), 3)}


def main():
    p = Paths()
    q = yaml.safe_load((p.eval / "retrieval_queries.yaml").read_text())
    clauses = load_policy_clauses(p.policy)
    pre = json.loads((p.precedents / "precedents.json").read_text())
    results = {}
    for model in CANDIDATES:
        emb = Embedder(model)
        r = {}
        for kind in ("formal", "informal"):
            items = q["policy"][kind]
            rk = rank(emb, [c.clause_id for c in clauses], [c.embed_text() for c in clauses], [i["q"] for i in items])
            r[f"policy_{kind}"] = score(rk, [i["expect"] for i in items])
        items = q["precedents"]["informal"]
        rk = rank(emb, [x["precedent_id"] for x in pre], [x["summary"] for x in pre], [i["q"] for i in items])
        r["precedent_informal"] = score(rk, [i["expect"] for i in items])
        neg_p = rank(emb, [c.clause_id for c in clauses], [c.embed_text() for c in clauses], q["policy"]["negative"])
        neg_r = rank(emb, [x["precedent_id"] for x in pre], [x["summary"] for x in pre], q["precedents"]["negative"])
        r["max_negative_sim_policy"] = round(max(x[0][1] for x in neg_p), 3)
        r["max_negative_sim_precedent"] = round(max(x[0][1] for x in neg_r), 3)
        r["mean_mrr"] = round(sum(r[k]["mrr"] for k in ("policy_formal", "policy_informal", "precedent_informal")) / 3, 3)
        # separation = worst true hit minus best off-topic hit (bigger gap => a cutoff can favour precision)
        r["policy_gap"] = round(min(r["policy_formal"]["min_true_sim"], r["policy_informal"]["min_true_sim"]) - r["max_negative_sim_policy"], 3)
        r["precedent_gap"] = round(r["precedent_informal"]["min_true_sim"] - r["max_negative_sim_precedent"], 3)
        r["min_gap"] = min(r["policy_gap"], r["precedent_gap"])
        results[model] = r
        print(model, json.dumps(r, indent=1))
    # Rule: highest mean MRR wins; if candidates are within 0.01 MRR (a tie), prefer the larger worst-case
    # separation gap because retrieval must favour precision over recall (PDF p4).
    top = max(r["mean_mrr"] for r in results.values())
    tied = [m for m, r in results.items() if top - r["mean_mrr"] <= 0.01]
    best = max(tied, key=lambda m: results[m]["min_gap"])
    results["selected"] = best
    results["selection_rule"] = "max mean MRR; ties (<=0.01) broken by larger min(true-vs-negative similarity gap)"
    p.eval_results.mkdir(exist_ok=True)
    (p.eval_results / "embedding_comparison.json").write_text(json.dumps(results, indent=2))
    print("SELECTED:", best)


if __name__ == "__main__":
    main()
