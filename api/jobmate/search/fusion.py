"""Reciprocal Rank Fusion.

RRF combines ranked lists using only ranks, so we never have to put cosine distances and
BM25-style text scores on a common scale. score(d) = Σ_lists weight / (k + rank_in_list).
"""

from __future__ import annotations

from collections.abc import Sequence


def reciprocal_rank_fusion(
    rankings: dict[str, Sequence[str]],
    *,
    weights: dict[str, float] | None = None,
    k: int = 60,
) -> list[tuple[str, float, dict[str, int]]]:
    """Fuse named rankings. Returns [(id, score, {list_name: 1-based rank})], best first."""
    weights = weights or {}
    scores: dict[str, float] = {}
    ranks: dict[str, dict[str, int]] = {}
    for name, ids in rankings.items():
        weight = weights.get(name, 1.0)
        for position, doc_id in enumerate(ids, start=1):
            if name in ranks.setdefault(doc_id, {}):
                continue  # keep the best (first) rank if a list repeats an id
            ranks[doc_id][name] = position
            scores[doc_id] = scores.get(doc_id, 0.0) + weight / (k + position)
    ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    return [(doc_id, score, ranks[doc_id]) for doc_id, score in ordered]
