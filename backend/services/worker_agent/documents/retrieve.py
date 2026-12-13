"""Passages for a question (UC-05-04 steps 1 and 2; tab 5, document retrieval).

1. Pre-filter, before any ranking: collections of the question's Data Space, of its declared
   purpose when it has one (BR-59); ready documents; passages in force at as_of, by the passage's
   own validity when it has one, else the document's (BR-109); no page below the OCR threshold
   (BR-19); masked text only, since an agent never reads unmasked personal data (BR-46).
2. Two lists, fused by reciprocal rank (k = 60): Qdrant neighbours of the question and Postgres
   full-text matches over the passage text. Tab 5 plans bge-m3 sparse vectors for the lexical half;
   until those are written, the full-text index of chunk.text serves it, on two branches (DI-11):
   the words as written, and the words without diacritics against the passage folded the same
   way (public.da_fold, header included), so "lai suat cho vay" finds "lãi suất cho vay". The
   question's words are widened with the Data Space's synonyms: a phrase it holds brings the
   other phrases of the same target (at most five, `expanded` in the log).
3. The TEI reranker, when configured, orders the fused pool and decides relevance; without it a
   passage is relevant when it shares most of the question's words or is a close neighbour.
4. Passages flagged injection_suspected never reach the model (tab 5: citable only once reviewed).

What comes back is at most ``limit`` passages, each above the relevance bar: an empty list is the
"không tìm thấy trong tài liệu được phép" of E1, never a reason to guess.
"""

from __future__ import annotations

import datetime
import logging
import os
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnClause, exists, func, literal_column, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db.models import context as ctx
from libs.dataagent_db.models import document as doc
from libs.language.keywords import blend_rerank
from libs.language.keywords import expand_phrases
from libs.language.keywords import folded_or_tsquery as _folded_tsquery
from libs.language.keywords import or_tsquery as _tsquery
from libs.language.keywords import overlap
from libs.language.keywords import subject_words
from libs.language.keywords import typed_without_marks as _typed_without_marks
from libs.language.keywords import weighted_coverage
from services.worker_agent.documents.search import SearchServices, Target

POOL = 40
# RES-12, after ragflow's retrieval: the reranked pool is ordered by its relevance blended with how
# much of the question the passage covers, title and section header counting double. ragflow also
# lowers the bar once before "not found"; measured on DS-AW (make eval-retrieval, 03/11/2026) that
# took not-found accuracy from 0.74 to 0.52, so it is off unless this factor is set below 1.
RELAXED = float(os.getenv("DOCUMENT_RELAXED_FACTOR", "1.0"))
# The expression of chunk_text_folded_idx (routines/document.sql), written out so the planner
# matches the index: the header first, then the text, folded.
_FOLDED: ColumnClause[Any] = literal_column(
    "to_tsvector('simple', da_fold(coalesce(document.chunk.context_header, '') || ' ' "
    "|| document.chunk.text))"
)
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Passage:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    title: str
    doc_no: str | None
    section_path: str | None
    page_from: int
    page_to: int
    text: str
    effective_from: datetime.date | None
    effective_to: datetime.date | None
    # Title and number of the document that replaced this one, when one did (BR-20).
    superseded_by: str | None
    score: float
    # The table a table-summary chunk names (DI-12): its numbers are read from its cells.
    table_id: uuid.UUID | None = None


def _words(text: str, folded: bool = False) -> list[str]:
    """The subject words, as the folded-branch tests read them."""
    return subject_words(text, folded)


def coverage(question: str, text: str, title: str = "", header: str = "") -> float:
    """Share of the question's subject words a passage covers, a word in its title or section
    header weighing twice one in its text alone (ragflow's weighted token coverage)."""
    return weighted_coverage(question, text, title, header)


def expand(question: str, synonyms: list[tuple[str, tuple[str, str, str | None]]]) -> list[str]:
    """The other phrases of each target a phrase of the question names, at most MAX_EXPANSION.
    `synonyms` are (phrase, target) pairs; matched folded, on word boundaries."""
    return expand_phrases(question, synonyms, limit=MAX_EXPANSION)


async def _synonyms(
    session: AsyncSession, data_space_id: uuid.UUID
) -> list[tuple[str, tuple[str, str, str | None]]]:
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
    return [(r.phrase, (r.target_kind, str(r.target_id), r.target_value)) for r in rows]


async def retrieve(
    session: AsyncSession,
    services: SearchServices,
    *,
    data_space_id: uuid.UUID,
    question: str,
    as_of: datetime.date,
    purpose: str | None,
    limit: int = 8,
) -> list[Passage]:
    c, d, col = doc.Chunk, doc.Document, doc.Collection
    query = select(col).where(col.data_space_id == data_space_id, col.deleted_at.is_(None))
    if purpose is not None:
        query = query.where(col.purpose == purpose)
    collections = list((await session.scalars(query)).all())
    if not collections:
        return []
    starts = func.coalesce(c.effective_from, d.effective_from)
    ends = func.coalesce(c.effective_to, d.effective_to)
    unusable_page = exists().where(
        doc.DocumentPage.document_id == c.document_id,
        doc.DocumentPage.page_no.between(c.page_from, c.page_to),
        doc.DocumentPage.usable.is_(False),
    )
    base = (
        select(c, func.coalesce(d.title, d.file_name), d.doc_no, starts, ends)
        .join(d, d.id == c.document_id)
        .where(
            c.collection_id.in_([x.id for x in collections]),
            d.status == "ready",
            d.deleted_at.is_(None),
            or_(starts.is_(None), starts <= as_of),
            or_(ends.is_(None), ends >= as_of),
            ~unusable_page,
            c.pii_masked.is_(True),
            c.injection_suspected.is_(False),
        )
    )
    keyword: list[Any] = []
    expanded = expand(question, await _synonyms(session, data_space_id))
    terms, folded_terms = _tsquery(question, expanded), _folded_tsquery(question, expanded)
    if terms is not None and folded_terms is not None:
        tsquery = func.to_tsquery(literal_column("'simple'"), terms)
        folded_query = func.to_tsquery(literal_column("'simple'"), folded_terms)
        # The expression of chunk_text_idx, so the GIN index serves it.
        tsvector = func.to_tsvector(literal_column("'simple'"), c.text)
        # Either branch matches. A question typed with diacritics ranks by the words as written
        # first, the folded match breaking ties; one typed without them by the folded match.
        exact, loose = func.ts_rank(tsvector, tsquery), func.ts_rank(_FOLDED, folded_query)
        first, then = (loose, exact) if _typed_without_marks(question) else (exact, loose)
        keyword = list(
            (
                await session.execute(
                    base.where(or_(tsvector.op("@@")(tsquery), _FOLDED.op("@@")(folded_query)))
                    .order_by(first.desc(), then.desc(), c.id)
                    .limit(POOL)
                )
            ).all()
        )
        if expanded:
            log.info("document search expanded=%s", expanded)
    neighbours = await services.dense(
        [Target(x.qdrant_collection, x.embed_model) for x in collections], question, POOL
    )
    dense_score = dict(neighbours)
    semantic: list[Any] = []
    if neighbours:
        by_id = {
            r[0].id: r
            for r in (
                await session.execute(
                    base.join(col, col.id == c.collection_id).where(
                        c.id.in_(list(dense_score)), c.embed_model == col.embed_model
                    )
                )
            ).all()
        }
        semantic = [by_id[i] for i, _ in neighbours if i in by_id]

    rows = {r[0].id: r for ranked in (keyword, semantic) for r in ranked}
    fused = merge([[r[0].id for r in keyword], [r[0].id for r in semantic]], RRF_K)
    pool = sorted(fused, key=lambda i: (-fused[i], str(i)))[:POOL]
    if not pool:
        return []

    def body(i: uuid.UUID) -> str:
        chunk = rows[i][0]
        return f"{chunk.context_header}\n\n{chunk.text}" if chunk.context_header else chunk.text

    covered = [
        coverage(question, rows[i][0].text, str(rows[i][1] or ""), rows[i][0].context_header or "")
        for i in pool
    ]
    overlaps = [overlap(question, body(i)) for i in pool]
    reranked = await services.rerank(question, [body(i) for i in pool])

    def relevant(factor: float) -> list[tuple[uuid.UUID, float]]:
        if reranked is not None:
            # The bar stays on the reranker's own score; the order blends in coverage.
            blended = blend_rerank(
                list(reranked),
                [covered(i) for i in pool],
                weight=RERANK_WEIGHT,
                minimum=MIN_RERANK * factor,
            )
            return [(pool[i], score) for i, score in blended]
        return sorted(
            (
                (i, fused[i] + covered(i) / RRF_K)
                for i in pool
                if overlap(question, body(i)) >= MIN_OVERLAP * factor
                or dense_score.get(i, 0.0) >= MIN_DENSE * factor
            ),
            key=lambda x: -x[1],
        )

    scored = relevant(1.0)
    if not scored and RELAXED < 1.0:
        # One retry with the bars lowered before "not found" (ragflow retries once, looser).
        scored = relevant(RELAXED)
    chosen = scored[:limit]
    if not chosen:
        return []

    document_ids = {rows[i][0].document_id for i, _ in chosen}
    replacements = {
        r.supersedes_id: r.title or r.doc_no or r.file_name
        for r in (
            await session.execute(
                select(d.supersedes_id, d.title, d.doc_no, d.file_name).where(
                    d.supersedes_id.in_(document_ids), d.deleted_at.is_(None), d.status == "ready"
                )
            )
        ).all()
    }
    passages: list[Passage] = []
    for i, score in chosen:
        chunk, title, doc_no, effective_from, effective_to = rows[i]
        passages.append(
            Passage(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                title=title,
                doc_no=doc_no,
                section_path=chunk.section_path,
                page_from=chunk.page_from,
                page_to=chunk.page_to,
                text=chunk.text,
                effective_from=effective_from,
                effective_to=effective_to,
                superseded_by=replacements.get(chunk.document_id),
                score=round(score, 6),
                table_id=chunk.table_id,
                time_from_ms=chunk.time_from_ms,
                time_to_ms=chunk.time_to_ms,
            )
        )
    return passages
