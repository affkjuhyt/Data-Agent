"""The Data Space's documents (policies, definitions, reports): passages the answer may cite.
Retrieval is the same as the documents path (documents/retrieve.py); the passages become the
turn's citations, numbered so the reporter can cite them as [1], [2].

A number asked of a table the search found is read from its cell (documents/table_query, DI-12,
24/11 for the agent): the figure becomes a dataset of the turn,
trusted as a document, cited to its cell (table, row, column, page, box), so the answer's number
is the cell's and passes the number check. Two cells as good with other numbers are given back
both, for the agent to ask which, never one guessed."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from libs.dataagent_db import scoped_session
from services.worker_agent.agentic.tools.base import Tool, ToolArgs, ToolContext, ToolResult, cut
from services.worker_agent.documents.retrieval_query import retrieval_query
from services.worker_agent.documents.retrieve import retrieve

ROLE = "svc_qa"
PASSAGE_CHARS = 600


class SearchDocumentsArgs(ToolArgs):
    query: str = Field(description="điều cần tìm trong tài liệu")


class SearchDocuments(Tool):
    name = "search_documents"
    title = "Tìm trong tài liệu"
    description = (
        "tìm đoạn văn trong tài liệu của Data Space (quy định, định nghĩa, báo cáo) để giải thích "
        "hoặc dẫn nguồn; trả về đoạn trích đánh số để trích dẫn [n]"
    )
    Args = SearchDocumentsArgs
    knowledge_modes = frozenset({"latest", "period_close"})

    async def run(self, ctx: ToolContext, args: SearchDocumentsArgs) -> ToolResult:  # type: ignore[override]
        from services.worker_agent import questions

        rewritten = await retrieval_query(
            ctx.model, question=args.query, history=ctx.history, slots=ctx.slots
        )
        if rewritten.model is not None:
            ctx.models.append(
                {
                    "task": "retrieval_query",
                    "model_name": rewritten.model,
                    "tokens": rewritten.tokens,
                }
            )
        asked = rewritten.query
        async with scoped_session(ROLE, ctx.org_id, ctx.user_id) as session:
            passages = await retrieve(
                session,
                questions.search_services(),
                data_space_id=ctx.space_id,
                question=asked,
                as_of=ctx.as_of or ctx.today,
                purpose=ctx.purpose,
            )
            read = await _from_tables(session, asked, passages) if passages else None
        if not passages:
            return ToolResult(False, "không thấy đoạn nào trong tài liệu", detail={"found": 0})
        found: list[dict[str, Any]] = []
        cells = _cells(ctx, read, passages)
        # One handle per passage for the whole turn (ragflow's evidence registry): a passage two
        # searches find is cited by the number it got the first time.
        known = {c.get("chunk_id"): c["index"] for c in ctx.ws.citations}
        for p in passages[:6]:
            if str(p.chunk_id) in known:
                index = known[str(p.chunk_id)]
                found.append(_hit(index, p))
                continue
            index = len(ctx.ws.citations) + 1
            known[str(p.chunk_id)] = index
            ctx.ws.citations.append(
                {
                    "index": index,
                    # A recording's moment is part of its source, so every place that shows a
                    # citation shows when it was said (DA-15).
                    "source": " · ".join(
                        [p.title, *([_where(p)["at"]] if "at" in _where(p) else [])]
                    ),
                    "type": "document",
                    "snippet": p.text[:PASSAGE_CHARS],
                    "doc_id": str(p.document_id),
                    "page": p.page_from,
                    "chunk_id": str(p.chunk_id),
                    # A recording's passage is found by its moment, not its stored page (DA-15).
                    **(
                        {"time_from_ms": p.time_from_ms, "time_to_ms": p.time_to_ms}
                        if p.time_from_ms is not None
                        else {}
                    ),
                }
            )
            found.append(_hit(index, p))
        return ToolResult(
            True,
            cut([*cells, *found], 4000),
            datasets=[str(c["dataset"]) for c in cells if "dataset" in c],
            detail={
                "query": asked,
                "hits": [
                    {"title": f["title"], "page": f.get("page"), "at": f.get("at")} for f in found
                ],
                **({"cells": len(cells)} if cells else {}),
            },
        )


async def _from_tables(session: Any, question: str, passages: list[Any]) -> Any:
    """The cell a question asks of the tables retrieval found (table summary chunks), if any:
    table_query.Found, table_query.Ambiguous or None."""
    from services.worker_agent.documents import table_query

    table_ids = [p.table_id for p in passages if getattr(p, "table_id", None) is not None]
    if not table_ids:
        return None
    return table_query.answer_from_grids(question, await table_query.load_grids(session, table_ids))


def _cells(ctx: ToolContext, read: Any, passages: list[Any]) -> list[dict[str, Any]]:
    """The table cell the query asks for, as a cited dataset; or both candidates when two fit."""
    from services.worker_agent.documents import table_query

    if read is None:
        return []
    if isinstance(read, table_query.Ambiguous):
        return [
            {
                "ambiguous": "hai ô khớp như nhau, cần hỏi lại người dùng muốn ô nào",
                "options": [
                    {"row": o.row_label, "column": o.column_label, "value": str(o.value)}
                    for o in read.options
                ],
            }
        ]
    found = read
    cell = found.cell
    passage = next(
        (p for p in passages if getattr(p, "table_id", None) == found.table_id), passages[0]
    )
    index = len(ctx.ws.citations) + 1
    ctx.ws.citations.append(
        {
            "index": index,
            "source": passage.title,
            "type": "document",
            "kind": "table_cell",
            "snippet": f"{found.row_label} - {found.column_label}: {cell.text}",
            "doc_id": str(passage.document_id),
            "page": cell.page,
            "chunk_id": str(passage.chunk_id),
            "cell": {
                "table_id": str(found.table_id),
                "row": cell.row,
                "col": cell.col,
                "page": cell.page,
                "bbox": cell.bbox,
                "text": cell.text,
                "value": str(found.value),
                "unit": found.unit,
            },
        }
    )
    ds = ctx.ws.add(
        title=found.caption or f"{found.row_label} - {found.column_label}",
        columns=["hàng", "cột", "giá trị"],
        rows=[[found.row_label, found.column_label, found.value]],
        trust="document",
        step_id=ctx.step_id,
        tool="search_documents",
        unit=found.unit,
        # What the answer's reconciliation (documents/reconcile.py, AE-13) reads the cell's period
        # and members from, and how far the document stands: one an amendment replaced is the
        # original, outranked by the amendment.
        cell={
            "row": found.row_label,
            "column": found.column_label,
            "caption": found.caption,
            "document": passage.title,
            "document_id": str(passage.document_id),
            "cite": index,
            "effective_from": passage.effective_from.isoformat()
            if passage.effective_from
            else None,
            "superseded_by": passage.superseded_by,
        },
    )
    return [
        {
            "cell": f"[{index}]",
            "dataset": ds.id,
            "row": found.row_label,
            "column": found.column_label,
            "value": table_query.spoken(found.value, found.unit),
        }
    ]


def _hit(index: int, passage: Any) -> dict[str, Any]:
    """One citable passage, with the dates a later version would outrank."""
    row: dict[str, Any] = {
        "cite": f"[{index}]",
        "title": passage.title,
        **_where(passage),
        "text": passage.text[:PASSAGE_CHARS],
    }
    if passage.effective_from is not None:
        row["effective_from"] = passage.effective_from.isoformat()
    if passage.effective_to is not None:
        row["effective_to"] = passage.effective_to.isoformat()
    if passage.superseded_by:
        row["superseded_by"] = passage.superseded_by
    return row


class DocumentChangesArgs(ToolArgs):
    doc_no: str = Field(description="số hiệu văn bản cần so các bản theo thời gian")


class DocumentChanges(Tool):
    name = "document_changes"
    title = "Thay đổi theo thời gian"
    description = (
        "so các bản của một văn bản trên chuỗi thay thế: mục nào thêm, bỏ, đổi giữa hai bản "
        "kề nhau. Dùng khi câu hỏi hỏi văn bản đổi gì, bản nào thay bản nào"
    )
    Args = DocumentChangesArgs
    # The documents are read as they are under either mode, as search_documents reads them (C4).
    knowledge_modes = frozenset({"latest", "period_close"})

    async def run(  # type: ignore[override]
        self, ctx: ToolContext, args: DocumentChangesArgs
    ) -> ToolResult:
        import datetime
        import itertools
        import uuid

        from sqlalchemy import or_, select

        from libs.dataagent_db.models import document as doc
        from services.worker_agent.documents.changes import section_diff

        number = " ".join(args.doc_no.split())
        if not number:
            return ToolResult(False, "thiếu số hiệu")
        d, col = doc.Document, doc.Collection
        # What search_documents may read, and no more (retrieve): the collections of the
        # question's purpose (BR-59), ready documents, and passages masked and not suspected of
        # an injection (the security review of 79f26f78).
        readable = select(col.id).where(col.data_space_id == ctx.space_id, col.deleted_at.is_(None))
        if ctx.purpose is not None:
            readable = readable.where(col.purpose == ctx.purpose)
        async with scoped_session(ROLE, ctx.org_id, ctx.user_id) as session:
            seeds = (
                await session.scalars(
                    select(d).where(
                        d.collection_id.in_(readable),
                        d.status == "ready",
                        d.deleted_at.is_(None),
                        d.doc_no == number,
                    )
                )
            ).all()
            if not seeds:
                return ToolResult(False, "không có văn bản mang số hiệu này")
            found = {row.id: row for row in seeds}
            frontier: set[uuid.UUID] = set(found) | {
                row.supersedes_id for row in seeds if row.supersedes_id
            }
            for _ in range(50):
                rows = (
                    await session.scalars(
                        select(d).where(
                            or_(d.id.in_(frontier), d.supersedes_id.in_(frontier)),
                            d.collection_id.in_(readable),
                            d.status == "ready",
                            d.deleted_at.is_(None),
                        )
                    )
                ).all()
                new = [row for row in rows if row.id not in found]
                if not new:
                    break
                found.update({row.id: row for row in new})
                frontier = {row.id for row in new} | {
                    row.supersedes_id for row in new if row.supersedes_id
                }
            timeline = sorted(
                found.values(),
                key=lambda row: (
                    row.effective_from or datetime.date.max,
                    row.created_at,
                ),
            )
            sections: dict[uuid.UUID, list[tuple[str, str]]] = {}
            chunks = (
                await session.execute(
                    select(doc.Chunk.document_id, doc.Chunk.section_path, doc.Chunk.text)
                    .where(
                        doc.Chunk.document_id.in_(found),
                        doc.Chunk.pii_masked.is_(True),
                        doc.Chunk.injection_suspected.is_(False),
                    )
                    .order_by(doc.Chunk.document_id, doc.Chunk.page_from, doc.Chunk.id)
                )
            ).all()
            for document_id, path, text in chunks:
                sections.setdefault(document_id, []).append((path or "", text))
        steps: list[dict[str, Any]] = []
        for earlier, later in itertools.pairwise(timeline):
            diff = section_diff(sections.get(earlier.id, []), sections.get(later.id, []))
            steps.append(
                {
                    "from": earlier.doc_no or earlier.title or str(earlier.id),
                    "to": later.doc_no or later.title or str(later.id),
                    "effective_from": later.effective_from.isoformat()
                    if later.effective_from
                    else None,
                    "changes": diff[:12],
                }
            )
        if len(timeline) < 2:
            return ToolResult(
                True,
                "chỉ có một bản",
                detail={"versions": [_version(row) for row in timeline]},
            )
        return ToolResult(
            True,
            f"{len(timeline)} bản, {sum(len(s['changes']) for s in steps)} thay đổi",
            detail={"versions": [_version(row) for row in timeline], "steps": steps},
        )


def _version(row: Any) -> dict[str, Any]:
    return {
        "doc_no": row.doc_no,
        "title": row.title,
        "effective_from": row.effective_from.isoformat() if row.effective_from else None,
        "effective_to": row.effective_to.isoformat() if row.effective_to else None,
        "status": row.status,
    }


def _where(p: Any) -> dict[str, Any]:
    """Where a passage stands, as the executor cites it: its page, or for a recording the moment
    it is said (DA-15), "12:05-13:40"."""
    if getattr(p, "time_from_ms", None) is None:
        return {"page": p.page_from}
    return {"at": f"{clock(p.time_from_ms)}-{clock(p.time_to_ms or p.time_from_ms)}"}


def clock(ms: int) -> str:
    """12:05, or 1:02:05 past the hour."""
    hours, rest = divmod(ms // 1000, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"
