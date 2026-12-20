"""run_verified_query: an SQL a steward approved for a question (R1-08, UC-07-02), run as the asker
when the planner judges the question is that one (sqlgen/verified.py).

Before 25/11/2026 an approved query answered a question before any model whose text equalled the
example's once its period words were taken out; a question worded otherwise never reached it, one
worded alike but asking more got it anyway. The planner now sees the approved questions (bounded,
in its context) and chooses. What the run checks is unchanged: the SQL is read-only and every table
it reads is a dataset the asker may read on one source (verified.origin_of), the executor applies
row and column policies and records the run, and quality_gate=True refuses a held-back table and
caps a warned one below VERIFIED (DF-08, AE-21). A table the question's purpose may not read
(an extracted table of another collection's purpose, documents/extracted_dataset.hidden) and, on an
agent version's eval run, one outside its data_scope are refused as forbidden.
"""

from __future__ import annotations

import uuid

from pydantic import Field
from sqlalchemy import select

from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import catalog, context
from services.worker_agent.agentic.tools.base import (
    Tool,
    ToolArgs,
    ToolContext,
    ToolResult,
    scope_refusal,
)
from services.worker_agent.documents import extracted_dataset
from services.worker_agent.failures import is_transient
from services.worker_agent.query.executor import run_query
from services.worker_agent.sqlgen import verified
from services.worker_agent.understand.packs.base import iso_answer
from services.worker_agent.understand.text import find_period

ROLE = "svc_qa"
QUERYABLE = ("active", "testing")


class RunVerifiedQueryArgs(ToolArgs):
    id: str = Field(description="id của truy vấn đã duyệt (trong mục <verified_queries>)")
    period: str | None = Field(
        default=None,
        description="kỳ ISO cho truy vấn có tham số kỳ ('2013', '2013-Q3', '2013-09') hoặc null;"
        " truy vấn cố định kỳ chỉ chạy cho đúng kỳ của nó",
    )
    title: str | None = Field(default=None, description="tên ngắn của bảng kết quả")


class RunVerifiedQuery(Tool):
    name = "run_verified_query"
    title = "Chạy truy vấn đã duyệt"
    description = (
        "chạy truy vấn SQL người phụ trách đã duyệt cho một câu hỏi mẫu trong <verified_queries>,"
        " khi câu hỏi đúng là câu đó (có thể khác kỳ); kết quả tin cậy 'verified', cao nhất"
    )
    Args = RunVerifiedQueryArgs

    async def run(self, ctx: ToolContext, args: RunVerifiedQueryArgs) -> ToolResult:  # type: ignore[override]
        try:
            example_id = uuid.UUID(args.id.strip())
        except ValueError:
            return ToolResult(
                False, f"id {args.id} không phải id truy vấn đã duyệt", failure="arguments"
            )
        async with scoped_session(ROLE, ctx.org_id, ctx.user_id) as session:
            row = await session.scalar(
                select(context.ExampleQuery).where(
                    context.ExampleQuery.id == example_id,
                    context.ExampleQuery.data_space_id == ctx.space_id,
                    context.ExampleQuery.status == "active",
                )
            )
            if row is None:
                return ToolResult(
                    False,
                    f"không có truy vấn đã duyệt {args.id} trong Data Space này",
                    failure="arguments",
                )
            question, sql = str(row.question), str(row.sql)
            period = iso_answer(args.period) if args.period else None
            if args.period and period is None:
                return ToolResult(
                    False, f"kỳ {args.period} không đúng dạng ISO", failure="arguments"
                )
            own = find_period(question, ctx.today, ctx.layer.vocabulary.calendar)
            if refusal := verified.period_refusal(sql, own, period):
                return ToolResult(False, refusal, failure="arguments")
            if verified.has_placeholders(sql):
                # The approved query's own period when the planner names none, as the example
                # was approved for it.
                period = period or own
                sql = verified.bind(sql, period, ctx.today)
            origin = await verified.origin_of(session, ctx.space_id, sql, ctx.user_id)
            if not origin.ok:
                # Its tables are not all datasets this asker may read on one source.
                return ToolResult(
                    False,
                    "truy vấn đã duyệt này không chạy được cho bạn (bảng ngoài quyền xem)",
                    failure="forbidden",
                )
            # As the SQL path reads: an extracted table of a collection of another purpose, or
            # one no longer in force, is not the question's to read (security review of 25/11).
            if set(origin.dataset_ids) & await extracted_dataset.hidden(
                session, ctx.space_id, ctx.purpose
            ):
                return ToolResult(
                    False,
                    "truy vấn đã duyệt này đọc bảng không dành cho mục đích của câu hỏi",
                    failure="forbidden",
                )
            if origin.source_id is None:
                from services.worker_agent import questions

                source = questions._internal_workspace_source(ctx.space_id, ctx.org_id)
            else:
                found = await session.get(catalog.Source, origin.source_id)
                if found is None:
                    return ToolResult(False, "nguồn của truy vấn không còn", failure="unavailable")
                session.expunge(found)
                source = found
        if source.mode != "federated" or source.status not in QUERYABLE:
            return ToolResult(
                False, "nguồn của truy vấn chưa được phép truy vấn tại chỗ", failure="unavailable"
            )
        refused = await scope_refusal(ctx, origin.dataset_ids)
        if refused is not None:
            return refused
        from services.worker_agent import questions

        outcome = await run_query(
            org_id=ctx.org_id,
            data_space_id=ctx.space_id,
            principal_id=ctx.user_id,
            caller_kind="question",
            caller_id=ctx.question_id,
            source=source,
            sql=sql,
            secrets=questions.secrets(),
            as_of=ctx.as_of,
            # DF-08, AE-21: a verified query reads no held-back table; a warned one caps it.
            quality_gate=True,
        )
        detail = {
            "example_query_id": str(example_id),
            "source": source.name,
            "query_run_id": str(outcome.query_run_id),
            "row_count": len(outcome.rows or []),
            "truncated": bool(outcome.truncated),
        }
        if not outcome.ok:
            return ToolResult(
                False,
                "truy vấn đã duyệt không chạy được (nguồn lỗi, quá thời gian, hoặc bảng bị chặn vì"
                " chất lượng)",
                detail=detail,
                failure="transient" if is_transient(outcome.status, outcome.error) else "logic",
            )
        warned = list(outcome.quality_warnings)
        ds = ctx.ws.add(
            title=args.title or question[:80],
            columns=[str(c.get("name")) for c in outcome.columns],
            rows=[list(r) for r in outcome.rows],
            # A table read with a quality warning is at most exploratory (AE-21).
            trust="exploratory" if warned else "verified",
            query_run_ids=[str(outcome.query_run_id)],
            step_id=ctx.step_id,
            tool=self.name,
            truncated=bool(outcome.truncated),
            coverage=(
                f"Bảng {', '.join(warned)} có cảnh báo chất lượng: số chưa ở mức đã kiểm."
                if warned
                else None
            ),
        )
        detail["dataset"] = ds.id
        said = f"truy vấn đã duyệt cho “{question}”" + (
            f" ({period.label})" if period is not None else ""
        )
        return ToolResult(True, f"{said}\n{ds.preview()}", [ds.id], detail)
