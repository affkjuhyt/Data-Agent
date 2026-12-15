"""data_coverage: where a metric has data, before a query for a period it may never reach (AGC-10).

Without it the agent learned that a quarter is empty only by querying it, then had nothing to try
but the same quarter again, and handed the question over. The probe is semantic/coverage.py."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from services.worker_agent.agentic.tools.base import (
    Tool,
    ToolArgs,
    ToolContext,
    ToolResult,
    scope_refusal,
)
from services.worker_agent.agentic.tools.query import QUERYABLE, _secrets, _source_for
from services.worker_agent.semantic import compiler as c
from services.worker_agent.semantic import coverage
from services.worker_agent.understand import analyst


class DataCoverageArgs(ToolArgs):
    metric: str = Field(description="mã chỉ số")
    grain: Literal["month", "quarter", "year"] = Field(
        default="month", description="độ chi tiết của các kỳ cần xem"
    )
    filters: dict[str, list[str]] = Field(
        default_factory=dict, description="{mã chiều: [mã giá trị]}, như query_metric, có thể rỗng"
    )


class DataCoverage(Tool):
    name = "data_coverage"
    title = "Xem kỳ có dữ liệu"
    description = (
        "chỉ số có dữ liệu từ kỳ nào đến kỳ nào, kỳ cuối có bị cắt dở không, kỳ được hỏi có nằm "
        "trong đó không; dùng trước query_metric khi kỳ được hỏi có thể chưa có dữ liệu (tương lai, "
        "rất cũ) hoặc khi cần biết kỳ đầy đủ gần nhất"
    )
    Args = DataCoverageArgs
    knowledge_modes = frozenset({"latest", "at"})

    async def run(self, ctx: ToolContext, args: DataCoverageArgs) -> ToolResult:  # type: ignore[override]
        entry = analyst._visible(ctx.layer).get(args.metric)
        if entry is None:
            return ToolResult(
                False,
                f"không có chỉ số {args.metric} (hoặc bạn không được xem); dùng search_catalog",
            )
        version = ctx.layer.versions[entry.metric_id]
        found = await _coverage(ctx, version, args.grain, args.filters)
        if found is None:
            # No time dimension, a source not queryable in place, or one that did not answer.
            return ToolResult(
                False,
                f"không dò được các kỳ có dữ liệu của {entry.name}",
                failure="unavailable",
            )
        asked = c.Period(ctx.period.start, ctx.period.end) if ctx.period is not None else None
        return ToolResult(
            True,
            coverage.describe(found, entry.name, asked),
            detail={
                "metric": entry.name,
                "first": coverage.label(found.first, found.grain) if found.first else None,
                "last": coverage.label(found.last, found.grain) if found.last else None,
                "last_complete": coverage.label(found.last_complete, found.grain)
                if found.last_complete
                else None,
                "partial_last": found.partial_last,
                "query_run_id": str(found.query_run_id) if found.query_run_id else None,
            },
        )


async def _coverage(
    ctx: ToolContext,
    version: c.MetricVersion,
    grain: str,
    filters: dict[str, list[str]] | None = None,
) -> coverage.Coverage | None:
    try:
        first = c.compile_metric(c.Request(version), ctx.layer.layer, dialect="postgres")
    except c.CompileError:
        return None
    if await scope_refusal(ctx, first.dataset_ids) is not None:
        return None
    source = await _source_for(ctx, first.dataset_ids[0])
    if source is None or source.mode != "federated" or source.status not in QUERYABLE:
        return None
    return await coverage.probe(
        ctx.layer,
        version,
        source,
        org_id=ctx.org_id,
        space_id=ctx.space_id,
        user_id=ctx.user_id,
        caller_id=ctx.question_id,
        secrets=_secrets(),
        as_of=ctx.as_of,
        grain=grain,
        filters=filters,
        # A question asked as known at a time sees how far the data went then (C4).
        knowledge_at=getattr(ctx, "knowledge_at", None),
    )


async def months_held(ctx: ToolContext, version: c.MetricVersion) -> tuple[str, str] | None:
    """The first and the latest month the metric has data in ('2013-11'); None when it has no
    time or its source cannot be probed."""
    found = await _coverage(ctx, version, "month")
    if found is None or found.first is None or found.last is None:
        return None
    return coverage.label(found.first, "month"), coverage.label(found.last, "month")


async def undated_note(ctx: ToolContext, version: c.MetricVersion) -> str | None:
    """What a figure read over all the data covers, by month: from the first month with data to
    the latest. None when the metric has no time or its source cannot be probed."""
    found = await _coverage(ctx, version, "month")
    if found is None or found.first is None or found.last is None:
        return None
    first, last = coverage.label(found.first, "month"), coverage.label(found.last, "month")
    cut = " (tháng này chưa đủ dữ liệu)" if found.partial_last else ""
    return (
        f"Câu hỏi không nêu kỳ: số tính trên toàn bộ dữ liệu, từ {first} đến {last}; dữ liệu mới"
        f" nhất thuộc tháng {last}{cut}."
    )


async def for_planning(ctx: ToolContext, codes: list[str]) -> str:
    """The coverage of the metrics the question most likely reads, for the planner's situation,
    when the question names a period: one line each, nothing when a probe fails. A period the
    data does not reach is said with the nearest one it does, for the planner to propose."""
    if ctx.period is None:
        return ""
    asked = c.Period(ctx.period.start, ctx.period.end)
    # By month whatever the question's grain: a quarter holding two whole months and a cut-off
    # third does not look cut off, the third month does.
    grain = "month"
    visible = analyst._visible(ctx.layer)
    drafts = getattr(ctx, "uncertified", {}) or {}
    lines = []
    for code in codes:
        entry = visible.get(code)
        if entry is not None:
            version = ctx.layer.versions[entry.metric_id]
        elif code in drafts:
            # A draft or a measure the catalogue offers (S1's rules held when it was loaded).
            entry, version = drafts[code].entry, drafts[code].version
        else:
            continue
        found = await _coverage(ctx, version, grain)
        if found is None:
            continue
        lines.append(f"{code}: {coverage.describe(found, entry.name, asked)}")
    return "\n".join(lines)
