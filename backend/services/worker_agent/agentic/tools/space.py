"""Tools that say what the Data Space itself holds: what it is about and what can be asked of it
(describe_space), and the members of one of its cuts (list_members).

Before 25/11/2026 both were answered by rule ahead of any model (ask/describe.answer_overview: a
word list chose "overview", another "listing"), and a question the word lists missed went to the
metric reader. Every question is now the agent's (docs/design/agent.md §1): the planner calls these when
the question is about the space, the reporter writes the answer. They return facts, never prose for
the answer, and only what the asker may see.
"""

from __future__ import annotations

from typing import Any

from pydantic import Field

from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import org as org_models
from services.worker_agent.agentic.corpus import CorpusBrief
from services.worker_agent.agentic.tools.base import (
    EVERY_MODE,
    Tool,
    ToolArgs,
    ToolContext,
    ToolResult,
    cut,
)
from services.worker_agent.ask import describe
from services.worker_agent.understand.resolver import dimension_names
from services.worker_agent.understand.text import norm

ROLE = "svc_qa"
# Members a listing shows the model at most; the dataset holds them all.
MAX_MEMBERS_SAID = 200


class DescribeSpaceArgs(ToolArgs):
    tables: bool = Field(
        default=False,
        description="true khi người hỏi muốn xem danh sách bảng; mặc định chỉ đếm số bảng",
    )


class DescribeSpace(Tool):
    name = "describe_space"
    title = "Xem Data Space"
    description = (
        "Data Space này nói về gì và hỏi được gì: tên, mô tả của người phụ trách, các chỉ số"
        " (đã và chưa chứng nhận), các chiều xem được, bộ tài liệu, số bảng (tables=true để"
        " liệt kê bảng). Dùng cho câu hỏi về chính dữ liệu, không phải về một con số"
    )
    Args = DescribeSpaceArgs
    knowledge_modes = EVERY_MODE

    async def run(self, ctx: ToolContext, args: DescribeSpaceArgs) -> ToolResult:  # type: ignore[override]
        async with scoped_session(ROLE, ctx.org_id, ctx.user_id) as session:
            disabled = await describe.disabled_table_names(session, ctx.space_id, ctx.user_id)
            space_row = await session.get(org_models.DataSpace, ctx.space_id)
        brief = ctx.corpus or CorpusBrief((), (), (), (), (), ())
        space = describe.overview_of(
            brief,
            disabled,
            name=space_row.name if space_row else "",
            description=(space_row.description or "") if space_row else "",
            dimensions=describe.cut_names(ctx.layer.vocabulary),
        )
        # The drafts and measures query_metric can read for this asker (semantic/uncertified.py)
        # are what can be asked of the space too, beside the draft rows the corpus lists.
        drafts = tuple(
            dict.fromkeys([*space.drafts, *(f.entry.name for f in ctx.uncertified.values())])
        )
        found: dict[str, Any] = {
            "name": space.name,
            "description": space.description,
            "certified_metrics": list(space.certified),
            "uncertified_metrics": list(drafts),
            "cuts": list(space.dimensions),
            "documents": list(space.documents),
            "readable_tables": len(space.readable),
            "disabled_tables": len(space.disabled),
        }
        if args.tables:
            found["tables"] = list(space.readable)
            found["tables_disabled"] = list(space.disabled)
        # One citation holds what the space is, its counts in its source: a sentence that says
        # "46 bảng" is then traced to this read (verify.allowed_numbers), not dropped as typed.
        counts = (
            f"{len(space.certified)} chỉ số đã chứng nhận, {len(drafts)} chỉ số chưa chứng nhận,"
            f" {len(space.readable)} bảng truy vấn được, {len(space.disabled)} bảng đang tắt"
        )
        index = len(ctx.ws.citations) + 1
        ctx.ws.citations.append(
            {
                "index": index,
                "source": f"Data Space {space.name or ''}: {counts}".replace("  ", " "),
                "type": "catalog",
                "snippet": (space.description or space.name)[:300],
            }
        )
        found["cite"] = f"[{index}]"
        datasets: list[str] = []
        if args.tables and (space.readable or space.disabled):
            ds = ctx.ws.add(
                title="Bảng dữ liệu",
                columns=["Bảng", "Trạng thái"],
                rows=[[t, "truy vấn được"] for t in space.readable]
                + [[t, "đang tắt"] for t in space.disabled],
                trust="document",
                step_id=ctx.step_id,
                tool=self.name,
            )
            datasets.append(ds.id)
            found["dataset"] = ds.id
        return ToolResult(
            True,
            cut(found),
            datasets,
            detail={
                "metrics": len(space.certified) + len(drafts),
                "tables": len(space.readable),
                "documents": len(space.documents),
            },
        )


class ListMembersArgs(ToolArgs):
    dimension: str = Field(description="mã chiều (hoặc tên chiều) cần liệt kê các giá trị")


class ListMembers(Tool):
    name = "list_members"
    title = "Liệt kê giá trị"
    description = (
        "các giá trị của một chiều (ví dụ các nhóm sản phẩm, các khu vực) từ chỉ mục giá trị;"
        " chiều không có trong chỉ mục, hoặc người hỏi chỉ được xem một phần dữ liệu, thì công cụ"
        " từ chối và cần explore_sql trên bảng"
    )
    Args = ListMembersArgs
    knowledge_modes = EVERY_MODE

    async def run(self, ctx: ToolContext, args: ListMembersArgs) -> ToolResult:  # type: ignore[override]
        vocab = ctx.layer.vocabulary
        asked = norm(args.dimension)
        dim = next((d for d in vocab.dimensions if d.code == args.dimension), None) or next(
            (
                d
                for d in vocab.dimensions
                if any(norm(n) == asked for n in dimension_names(d.code, vocab))
            ),
            None,
        )
        if dim is None or dim.is_time:
            known = ", ".join(f"{d.code} ({d.name})" for d in vocab.dimensions if not d.is_time)
            return ToolResult(
                False,
                f"không có chiều {args.dimension} để liệt kê; các chiều: {known[:1500]}",
                failure="arguments",
            )
        async with scoped_session(ROLE, ctx.org_id, ctx.user_id) as session:
            sees_less = await describe.sees_less(session, ctx.layer, ctx.space_id, ctx.user_id)
        # An agent version's eval run held to some tables: the index is every table's.
        scope = getattr(ctx, "scope", None)
        sees_less = sees_less or (scope is not None and scope.narrows_tables)
        if sees_less:
            # The value index is the whole space's: an asker held to some rows or under an access
            # policy would be shown members outside them (the security review of 24/11). The
            # tables apply their limits; the planner may read the members there.
            return ToolResult(
                False,
                "danh sách giá trị chung của Data Space không dùng được cho bạn vì bạn chỉ được"
                " xem một phần dữ liệu; liệt kê bằng explore_sql trên bảng",
                failure="unavailable",
            )
        members = sorted({v.label for v in vocab.values if v.dimension_code == dim.code})
        if not members:
            # A dimension of hundreds of members is not indexed: its table holds them.
            return ToolResult(
                False,
                f"chiều {dim.name} không có trong chỉ mục giá trị; liệt kê bằng explore_sql",
                failure="unavailable",
            )
        ds = ctx.ws.add(
            # The count in the title: "Nhóm sản phẩm có 4 giá trị" is then a traced number.
            title=f"{dim.name[:1].upper()}{dim.name[1:]}: {len(members)} giá trị",
            columns=[dim.name],
            rows=[[m] for m in members],
            trust="document",
            step_id=ctx.step_id,
            tool=self.name,
        )
        said = members[:MAX_MEMBERS_SAID]
        more = len(members) - len(said)
        return ToolResult(
            True,
            cut(
                {
                    "dataset": ds.id,
                    "dimension": dim.name,
                    "count": len(members),
                    "members": said,
                    **({"more": more} if more > 0 else {}),
                }
            ),
            [ds.id],
            detail={"dimension": dim.name, "members": len(members)},
        )
