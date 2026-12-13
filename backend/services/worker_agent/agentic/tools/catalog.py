"""Tools over the Data Space's semantic layer: what metrics, cuts and values exist. They read
metadata only, and only what the asker may see (invariant 13): the same functions the analyst
pass uses (understand/analyst.py)."""

from __future__ import annotations

from pydantic import Field

from services.worker_agent.agentic.tools.base import (
    EVERY_MODE,
    Tool,
    ToolArgs,
    ToolContext,
    ToolResult,
    cut,
)
from services.worker_agent.understand import analyst
from services.worker_agent.understand.packs.base import iso_answer
from services.worker_agent.understand.text import find_period, norm


class SearchCatalogArgs(ToolArgs):
    text: str = Field(description="cụm từ chỉ đại lượng hoặc chiều cần tìm")


class SearchCatalog(Tool):
    name = "search_catalog"
    title = "Tìm trong danh mục"
    description = (
        "tìm chỉ số (metric) và chiều (dimension) của Data Space theo tên, mã, từ đồng nghĩa; "
        "dùng trước khi truy vấn để biết mã"
    )
    Args = SearchCatalogArgs
    knowledge_modes = EVERY_MODE

    async def run(self, ctx: ToolContext, args: SearchCatalogArgs) -> ToolResult:  # type: ignore[override]
        metrics = analyst.search_metrics(ctx.layer, args.text)
        words = set(norm(args.text).split())
        dims = [
            {"dimension": d.code, "name": d.name, "time": d.is_time}
            for d in ctx.layer.vocabulary.dimensions
            if words & (set(norm(d.name).split()) | set(norm(d.code.replace("_", " ")).split()))
        ][:10]
        if not metrics:
            # Nothing shares a word: show the whole visible catalogue, it is small enough to read.
            metrics = [
                {"metric": code, "name": m.name, "certified": m.certified}
                for code, m in list(analyst._visible(ctx.layer).items())[:30]
            ]
        found = {"metrics": metrics, "dimensions": dims}
        return ToolResult(
            True,
            cut(found),
            detail={
                "metrics": [m["name"] for m in metrics][:8],
                "dimensions": [d["name"] for d in dims],
            },
        )


class DescribeMetricArgs(ToolArgs):
    metric: str = Field(description="mã chỉ số")


class DescribeMetric(Tool):
    name = "describe_metric"
    title = "Xem định nghĩa chỉ số"
    description = (
        "đơn vị, cách tính theo kỳ, chiều thời gian và các chiều được phép chia của một chỉ số"
    )
    Args = DescribeMetricArgs
    knowledge_modes = EVERY_MODE

    async def run(self, ctx: ToolContext, args: DescribeMetricArgs) -> ToolResult:  # type: ignore[override]
        found = analyst.describe_metric(ctx.layer, args.metric)
        if isinstance(found, str):
            return ToolResult(False, found)
        return ToolResult(True, cut(found), detail={"metric": found.get("name")})


# A cut with this many members or fewer is listed whole when none is called like the text.
MAX_MEMBERS_LISTED = 30


class SearchValuesArgs(ToolArgs):
    text: str = Field(description="giá trị cần tìm, ví dụ tên vùng, sản phẩm")
    dimension: str | None = Field(default=None, description="mã chiều, hoặc null")


class SearchValues(Tool):
    name = "search_values"
    title = "Tìm giá trị"
    description = "tìm mã giá trị thật của một chiều (ví dụ 'Mỹ' → United States) để lọc cho đúng"
    Args = SearchValuesArgs
    knowledge_modes = EVERY_MODE

    async def run(self, ctx: ToolContext, args: SearchValuesArgs) -> ToolResult:  # type: ignore[override]
        # A cut named with the text is looked in first: "2013" on Năm tài chính is its member
        # (fiscal 2013 is July 2013 - June 2014). Read as the calendar period, fiscal questions
        # were answered with the calendar year's figure (DS-AW, 02/12).
        if args.dimension:
            found = analyst.search_values(ctx.layer, args.text, args.dimension)
            if found:
                return ToolResult(True, cut(found), detail={"found": len(found)})
        # A bare "2013" or "2013-Q3" too: the rule reader wants "năm 2013" around it.
        period = find_period(args.text, ctx.today, ctx.layer.vocabulary.calendar) or iso_answer(
            args.text
        )
        if period is not None:
            # "2013" on a year dimension: a period, which query_metric takes as its period.
            iso = f"{period.start.isoformat()}/{period.end.isoformat()}"
            return ToolResult(
                True,
                f"'{args.text}' là một kỳ ({period.label}), không phải giá trị của chiều: "
                f'dùng period="{iso}" trong query_metric',
                detail={"period": period.label},
            )
        found = analyst.search_values(ctx.layer, args.text, args.dimension)
        if not found and args.dimension:
            # The members of the cut, when none is called like the text: "thanh toán bằng thẻ"
            # is "Credit card", which no similarity finds; told nothing, the planner filtered on
            # every payment code and read an empty figure (re5, 10/12/2026). The model picks.
            members = [
                v.label for v in ctx.layer.vocabulary.values if v.dimension_code == args.dimension
            ]
            if 0 < len(members) <= MAX_MEMBERS_LISTED:
                return ToolResult(
                    True,
                    f"không có giá trị nào tên giống '{args.text}'; chiều {args.dimension} có các "
                    f"giá trị: {', '.join(members)}. Lọc bằng đúng nhãn của giá trị có nghĩa ấy, "
                    "nếu có.",
                    detail={"found": 0, "members": len(members)},
                )
        return ToolResult(
            bool(found),
            cut(found) if found else f"không thấy giá trị nào giống '{args.text}'",
            detail={"found": len(found)},
        )
