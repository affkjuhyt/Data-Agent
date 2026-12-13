"""How the two document searches order a fused pool (the agent's retrieve and the api's
search). One function, so a reranker on one door cannot order a different list from the other.

Reciprocal rank uses k = 60, the constant the keyword path already fuses with. Qdrant's own
RRF defaults to k = 2 and only accepts another k from server 1.16; the cluster image is
1.13.6, so a fusion that moved onto that default would reorder every search.
"""

from __future__ import annotations

import os
from typing import TypeVar

from libs.language.keywords import subject_words, typed_without_marks

T = TypeVar("T")

RRF_K = 60
MIN_RERANK = float(os.getenv("DOCUMENT_MIN_RERANK", "0.2"))
MIN_DENSE = float(os.getenv("DOCUMENT_MIN_DENSE", "0.55"))
MIN_OVERLAP = float(os.getenv("DOCUMENT_MIN_OVERLAP", "0.6"))
RERANK_WEIGHT = float(os.getenv("DOCUMENT_RERANK_WEIGHT", "0.7"))


def coverage(question: str, text: str, title: str = "", header: str = "") -> float:
    """Share of the question's subject words a passage covers, a word in its title or section
    header weighing twice one in its text alone."""
    folded = typed_without_marks(question)
    asked = set(subject_words(question, folded))
    if not asked:
        return 0.0
    in_text, in_heads = (
        set(subject_words(text, folded)),
        set(subject_words(f"{title} {header}", folded)),
    )
    weight = sum(2.0 if w in in_heads else 1.0 if w in in_text else 0.0 for w in asked)
    return min(weight / len(asked), 2.0) / 2.0


def merge(lists: list[list[T]], k: int = RRF_K) -> dict[T, float]:
    """Reciprocal rank across lists that do not share a score scale. Position 0 of one list
    scores 1/(k+1); a hit in two lists adds both."""
    scores: dict[T, float] = {}
    for ranked in lists:
        for position, item in enumerate(ranked):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + position + 1)
    return scores


def choose(
    pool: list[T],
    *,
    reranked: list[float] | None,
    covered: list[float],
    overlaps: list[float],
    fused: dict[T, float],
    dense: dict[T, float],
    factor: float = 1.0,
    min_rerank: float = MIN_RERANK,
    min_overlap: float = MIN_OVERLAP,
    min_dense: float = MIN_DENSE,
    rerank_weight: float = RERANK_WEIGHT,
    rrf_k: int = RRF_K,
) -> list[tuple[T, float]]:
    """The passages that clear the bar, best first. With a reranker the bar is its own score
    and the order blends in coverage; without one, a passage needs the question's words or a
    close neighbour."""
    if reranked is not None:
        top = max(reranked) or 1.0
        chosen = [
            (item, rerank_weight * (score / top) + (1 - rerank_weight) * covered[n])
            for n, (item, score) in enumerate(zip(pool, reranked, strict=True))
            if score >= min_rerank * factor
        ]
    else:
        chosen = [
            (item, fused.get(item, 0.0) + covered[n] / rrf_k)
            for n, item in enumerate(pool)
            if overlaps[n] >= min_overlap * factor or dense.get(item, 0.0) >= min_dense * factor
        ]
    chosen.sort(key=lambda pair: -pair[1])
    return chosen
