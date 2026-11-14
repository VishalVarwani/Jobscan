"""Retrieval evaluation on a golden set.

32 queries over the bundled sample corpus, each with graded relevance labels (2 = the job
this query is looking for, 1 = reasonable alternative). The same search code path the API
uses is run in four configurations, so you can see what each retrieval signal contributes:

    keyword   full-text only
    semantic  passage vectors only
    profile   whole-posting vectors only
    hybrid    all of them plus a title-only vote, fused with RRF   (what production runs)

Metrics: Recall@k, MRR, nDCG@k. Run with `jobmate eval`. The numbers depend on the
embedding model, which is printed with the report.
"""

from __future__ import annotations

import json
import math
from importlib import resources

from ..db import session_scope
from ..ingest.normalize import job_id
from ..ingest.pipeline import run_ingest
from ..llm import get_llm
from ..schemas import SearchFilters
from ..search import retriever
from ..search.understand import merge_filters, understand

CONFIGS: dict[str, tuple[str, ...]] = {
    "keyword": ("keyword",),
    "semantic": ("semantic",),
    "profile": ("profile",),
    "hybrid": ("semantic", "profile", "keyword", "title"),
}


def load_golden() -> list[dict]:
    raw = resources.files("jobmate.evals").joinpath("golden.jsonl").read_text(encoding="utf-8")
    cases = []
    for line in raw.splitlines():
        if line.strip():
            case = json.loads(line)
            case["relevant"] = {job_id("sample", ext): grade for ext, grade in case["relevant"].items()}
            cases.append(case)
    return cases


def dcg(grades: list[int]) -> float:
    return sum((2**g - 1) / math.log2(i + 2) for i, g in enumerate(grades))


def score_case(ranked: list[str], relevant: dict[str, int], k: int) -> dict[str, float]:
    top = ranked[:k]
    hits = [doc for doc in top if doc in relevant]
    first = next((i for i, doc in enumerate(ranked, start=1) if relevant.get(doc, 0) >= 2), None)
    ideal = dcg(sorted(relevant.values(), reverse=True)[:k])
    return {
        "recall": len(hits) / len(relevant),
        "mrr": 1.0 / first if first else 0.0,
        "ndcg": dcg([relevant.get(doc, 0) for doc in top]) / ideal if ideal else 0.0,
    }


def run_eval(k: int = 10) -> dict:
    run_ingest(["sample"])  # idempotent: makes sure the fixture corpus is indexed and embedded
    llm = get_llm()
    cases = load_golden()
    report: dict = {"k": k, "queries": len(cases), "embedding_model": llm.embedding_model, "configs": {}, "misses": []}

    with session_scope() as db:
        for name, lists in CONFIGS.items():
            totals = {"recall": 0.0, "mrr": 0.0, "ndcg": 0.0}
            for case in cases:
                parsed, _ = understand(case["query"])
                filters = merge_filters(parsed, SearchFilters(sources=["sample"]))
                found = retriever.search(
                    db, query=case["query"], parsed=parsed, filters=filters, limit=max(k, 10), lists=lists
                )
                ranked = [card.id for card in found.cards]
                scores = score_case(ranked, case["relevant"], k)
                for metric, value in scores.items():
                    totals[metric] += value
                if name == "hybrid" and scores["mrr"] == 0.0:
                    report["misses"].append(case["query"])
            report["configs"][name] = {m: round(v / len(cases), 3) for m, v in totals.items()}
    return report


def format_report(report: dict) -> str:
    k = report["k"]
    lines = [
        f"Retrieval eval: {report['queries']} queries, embedding model: {report['embedding_model']}",
        "",
        f"{'config':<10} {'Recall@' + str(k):>10} {'MRR':>8} {'nDCG@' + str(k):>9}",
        "-" * 40,
    ]
    for name, m in report["configs"].items():
        lines.append(f"{name:<10} {m['recall']:>10.3f} {m['mrr']:>8.3f} {m['ndcg']:>9.3f}")
    if report["misses"]:
        lines += ["", "Hybrid found no highly-relevant job for:"] + [f"  - {q}" for q in report["misses"]]
    return "\n".join(lines)
