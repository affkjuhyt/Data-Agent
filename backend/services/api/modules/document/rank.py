"""The parts of document search the agent already runs and this route must run too.

Synonyms and the TEI reranker used to live only in worker_agent/documents/retrieve.py, so
`POST /v1/search/documents` and the MCP tool returned a different list from the agent. The
keyword query, the coverage blend and the rerank bar are the shared ones (libs/language).
"""

from __future__ import annotations

import os
import uuid

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db.models import context as ctx
from libs.language import keywords

MIN_RERANK = float(os.environ.get("DOCUMENT_MIN_RERANK", "0.2"))
RERANK_WEIGHT = float(os.environ.get("DOCUMENT_RERANK_WEIGHT", "0.7"))
# Same cap as retrieve.POOL: the reranker reads the fused window, not the whole collection.
RERANK_WINDOW = 40


async def expansions(session: AsyncSession, data_space_id: uuid.UUID, question: str) -> list[str]:
    rows = (
        await session.execute(
            select(
                ctx.Synonym.phrase,
                ctx.Synonym.target_kind,
                ctx.Synonym.target_id,
                ctx.Synonym.target_value,
            )
            .where(ctx.Synonym.data_space_id == data_space_id, ctx.Synonym.status == "active")
            .order_by(ctx.Synonym.phrase)
        )
    ).all()
    synonyms = [(r.phrase, (r.target_kind, str(r.target_id), r.target_value)) for r in rows]
    return keywords.expand_phrases(question, synonyms)


async def rerank(query: str, texts: list[str]) -> list[float] | None:
    """TEI cross-encoder scores, in input order. None when the reranker is not configured
    or does not answer: the route then keeps the overlap and cosine bars."""
    url = (os.environ.get("DOCUMENT_RERANK_URL") or "").rstrip("/")
    if not url or not texts:
        return None
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(
                f"{url}/rerank",
                json={"query": query, "texts": texts, "truncate": True},
            )
            response.raise_for_status()
            scores = [0.0] * len(texts)
            for item in response.json():
                scores[int(item["index"])] = float(item["score"])
            return scores
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
        return None


def order_reranked(
    ids: list[uuid.UUID], scores: list[float], coverages: list[float]
) -> list[tuple[uuid.UUID, float]]:
    blended = keywords.blend_rerank(
        scores, coverages, weight=RERANK_WEIGHT, minimum=MIN_RERANK
    )
    return [(ids[i], score) for i, score in blended]
