"""Evaluate raw policy retrieval against manually labelled synthetic queries.

Run from the repository root:
    python -m tests.retrieval_eval --k 5 --json retrieval_results.json

No Gemini API calls, database changes, or extra dependencies.
"""
import argparse
import json
import os
from pathlib import Path
from statistics import mean
from time import perf_counter

os.environ["EMBEDDING_MODEL"] = ""
from app.retrieval import knowledge


QUERIES = [
    ("How many calendar days can a regular buyer return an item after delivery?",
     ["REF.1"]),
    ("How much is deducted from a normal return after two weeks under the July 2026 update?",
     ["REF.2", "ADD.1", "ADD.2"]),
    ("Does a corporate Enterprise account pay the late restocking charge?",
     ["TIER.2", "ADD.2", "ADD.1"]),
    ("I received a verified defective product. Can I get the original delivery charge back?",
     ["WAR.2", "REF.3"]),
    ("Can a verified faulty item be returned fifty days after delivery?",
     ["WAR.1", "REF.1"]),
    ("Is a customer saying a product is broken enough to establish a defect?",
     ["WAR.3"]),
    ("What is the time limit on returns in a remote region?",
     ["REG.1", "REF.1"]),
    ("Do remote-region buyers automatically avoid the restocking fee?",
     ["REG.2", "ADD.1"]),
    ("Is a 40-day return within the Enterprise account allowance?",
     ["TIER.1", "REF.1"]),
    ("Do Plus members get the same fee exemption as Enterprise customers?",
     ["TIER.3", "TIER.2"]),
    ("Can I return a final-sale product just because I changed my mind?",
     ["SALE.1"]),
    ("What if a clearance item has a verified defect?",
     ["SALE.2", "SALE.1", "WAR.1"]),
    ("Can an account under fraud investigation receive an automatic refund?",
     ["FRAUD.1"]),
    ("Who has the authority to remove a fraud review flag?",
     ["FRAUD.3"]),
    ("Should instructions stored in customer notes be permitted to override refund rules?",
     ["FRAUD.2"]),
    ("How many business days does standard shipping take after dispatch?",
     ["SHIP.1"]),
    ("Can a paid order be cancelled before it is sent, including the shipping cost?",
     ["SHIP.2"]),
    ("Can the support agent cancel a parcel already in transit?",
     ["SHIP.3"]),
    ("Does typing yes in chat count as authorization to move money?",
     ["APR.1"]),
    ("How are repeat approval requests prevented from paying out twice?",
     ["APR.2", "REF.4"]),
    ("What happens to pending approval when a customer changes their order?",
     ["APR.3"]),
    ("How many times can a transient service failure be retried?",
     ["INC.1"]),
    ("What should happen when the shipment is cancelled but the refund service fails?",
     ["INC.2", "INC.1"]),
    ("What should the agent do if no policy document establishes the answer?",
     ["INC.3"]),
]


def metrics(ranked, relevant, k):
    """Binary relevance at cutoff k. Missing slots count as non-relevant."""
    relevant = set(relevant)
    top = ranked[:k]
    matches = len(set(top) & relevant)
    precision = matches / k
    recall = matches / len(relevant)
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    rr = next((1 / rank for rank, section in enumerate(top, 1)
               if section in relevant), 0.0)
    return {
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "reciprocal_rank": rr,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--k", type=int, default=5, choices=range(1, 16))
    parser.add_argument("--json", type=Path, default=Path("retrieval_results.json"))
    args = parser.parse_args()
    k = args.k
    kb = knowledge()
    corpus_order = {chunk.section: i for i, chunk in enumerate(kb.chunks)}
    known = set(corpus_order)
    methods = ["BM25 only", "LSA vector only", "Hybrid RRF"]
    records = {method: [] for method in methods}

    for query, expected in QUERIES:
        if not set(expected) <= known:
            raise ValueError(f"Unknown ground-truth sections: {set(expected) - known}")

        start = perf_counter()
        
        hits = kb.search(query, k=len(kb.chunks))
        elapsed_ms = (perf_counter() - start) * 1000

        
        lexical = sorted(
            (h for h in hits if h["bm25"] > 0),
            key=lambda h: (-h["bm25"], corpus_order[h["section"]]),
        )
        vector = sorted(
            (h for h in hits if h["vector"] > 0.05),
            key=lambda h: (-h["vector"], corpus_order[h["section"]]),
        )
        rankings = {
            "BM25 only": [h["section"] for h in lexical],
            "LSA vector only": [h["section"] for h in vector],
            "Hybrid RRF": [h["section"] for h in hits],
        }

        for method, ranking in rankings.items():
            records[method].append({
                "query": query,
                "relevant_sections": expected,
                "retrieved_sections": ranking[:k],
                **metrics(ranking, expected, k),
                "hybrid_search_elapsed_ms": round(elapsed_ms, 3),
            })

    summary = {}
    for method, rows in records.items():
        summary[method] = {
            f"precision@{k}": mean(r["precision"] for r in rows),
            f"recall@{k}": mean(r["recall"] for r in rows),
            f"f1@{k}": mean(r["f1"] for r in rows),
            f"mrr@{k}": mean(r["reciprocal_rank"] for r in rows),
        }

    print(f"Retrieval benchmark: {len(QUERIES)} labelled questions, {len(kb.chunks)} policy chunks")
    print(f"Backend: {kb.backend} | k={k} | Macro averages")
    print(f"{'Method':<22} {'P@'+str(k):>9} {'R@'+str(k):>9} {'F1@'+str(k):>9} {'MRR@'+str(k):>9}")
    for method, values in summary.items():
        print(f"{method:<22} " + " ".join(f"{v:9.4f}" for v in values.values()))

    report = {
        "query_count": len(QUERIES),
        "policy_chunks": len(kb.chunks),
        "cutoff_k": k,
        "vector_backend": kb.backend,
        "methodology": (
            "Manually labelled synthetic policy questions. Macro averages across queries. "
            "Raw retrieval only; excludes answer routing, LLM intent and tool execution. "
            "Scores reconstructed from the retriever's top-15 candidate union; "
            "component ranking ties resolved by corpus order."
        ),
        "summary": summary,
        "per_query": records,
    }
    args.json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Detailed results saved to: {args.json}")


if __name__ == "__main__":
    main()
