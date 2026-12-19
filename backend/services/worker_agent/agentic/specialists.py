"""Specialists: Claude Code-style subagents for the dynamic Ask engine.

The lead planner sees only a specialist's summary. Each specialist has its own short transcript,
a fixed tool allowlist, and writes datasets/citations onto the shared Workspace (blackboard).
Peer messaging and nested specialists are out of scope: parent → child → summary only.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from services.worker_agent.agentic.tools.base import Tool, ToolContext, ToolResult, cut
from services.worker_agent.data_scope import DataScope
from services.worker_agent.llm import ModelUnavailable

logger = logging.getLogger(__name__)

# Inner steps per specialist call: enough for catalog → query (or one search), not a second plan.
DEFAULT_INNER_STEPS = 4


class StepChoice(BaseModel):
    """One turn of a specialist: either run a tool, or finish with a summary for the lead."""

    done: bool = False
    tool: str | None = None
    instruction: str = ""
    args: dict[str, Any] = Field(default_factory=dict)
    summary: str = ""


@dataclass(frozen=True)
class Specialist:
    name: str
    title: str
    tool_names: frozenset[str]
    system: str
    # OP-2: planner-facing card (Claude Code agent frontmatter shape, product wording).
    when_to_use: str = ""
    max_inner_steps: int = DEFAULT_INNER_STEPS

    def card(self) -> str:
        """What the lead planner sees: whenToUse, allowlist, hard denials — never the transcript."""
        tools = ", ".join(sorted(self.tool_names)) or "(không)"
        when = self.when_to_use or self.title
        return (
            f"- {self.name} ({self.title}): whenToUse={when}; tools=[{tools}]; "
            "disallowed=mọi công cụ ngoài danh sách, không soạn câu trả lời cuối cho người hỏi"
        )


NUMBERS = Specialist(
    name="numbers",
    title="Chuyên gia số",
    tool_names=frozenset(
        {
            "search_catalog",
            "describe_metric",
            "search_values",
            "data_coverage",
            "query_metric",
            "explain_change",
            "explore_sql",
            "insights",
            "group_by_meaning",
            "filter_by_meaning",
            "match_by_meaning",
            "rollup_hierarchy",
            "analyze",
            "forecast_metric",
        }
    ),
    when_to_use=(
        "câu hỏi cần số / so sánh / xu hướng / xếp hạng / dự báo trên chỉ số hoặc SQL khám phá; "
        "hoặc nhánh số của câu hybrid (song song với documents)"
    ),
    system=(
        "Bạn là chuyên gia số liệu trong Data Space. Chỉ dùng các công cụ số được liệt kê. "
        "Không tìm tài liệu, không viết câu trả lời cuối. Khi đủ số trên workspace, done=true "
        "và summary mô tả dataset/con số đã có (không bịa số ngoài quan sát). "
        "Câu hỏi dự báo / forecast: dùng forecast_metric (không bịa số dự báo bằng lời)."
    ),
)

DOCUMENTS = Specialist(
    name="documents",
    title="Chuyên gia tài liệu",
    tool_names=frozenset(
        {"search_documents", "count_documents", "document_changes", "sum_document_tables"}
    ),
    when_to_use=(
        "câu hỏi cần dẫn nguồn công văn / ghi chú / chính sách; "
        "hoặc nhánh văn bản của câu hybrid (song song với numbers)"
    ),
    system=(
        "Bạn là chuyên gia tài liệu trong Data Space. Chỉ dùng search_documents, "
        "count_documents khi câu hỏi đếm hay cộng trên toàn bộ tài liệu của một bộ sưu tập, "
        "document_changes khi câu hỏi hỏi văn bản đổi gì theo thời gian hoặc bản nào thay "
        "bản nào, và sum_document_tables khi câu hỏi cộng, so sánh hay xếp hạng các số trong "
        "bảng của tài liệu (báo cáo, biểu, phụ lục). search_documents.query là MỘT câu đứng riêng: gỡ đại từ của lượt trước "
        "(“còn điều 5 thì sao?” thành câu có chủ đề của lượt trước), và khi câu hỏi gắn ngày "
        "hoặc nơi mà tiêu đề không lặp lại thì viết câu khái quát hơn, không viết thêm câu "
        "diễn đạt khác. Không truy vấn số liệu. Khi đủ đoạn trích để dẫn nguồn, done=true và "
        "summary liệt kê các cite [n] và ý chính (không bịa nội dung ngoài đoạn đã tìm). "
        "Đoạn có superseded_by hoặc hết hiệu lực thì nói bản nào đang thay, không lấy bản cũ "
        "làm căn cứ."
    ),
)


def planner_cards(scope: DataScope | None = None) -> str:
    """Cards for the lead planner prompt (investigate_* tools stay the call surface)."""
    return "\n".join(
        s.card()
        for s in (NUMBERS, DOCUMENTS)
        if scope is None or scope.admits_tool(f"investigate_{s.name}")
    )


def _cards(tools: dict[str, Tool], allow: frozenset[str]) -> str:
    return "\n".join(tools[n].card() for n in sorted(allow) if n in tools)


async def run(
    specialist: Specialist,
    ctx: ToolContext,
    goal: str,
    tools: dict[str, Tool],
) -> ToolResult:
    """Run the specialist until it finishes or hits its inner step budget.

    Datasets and citations land on `ctx.ws`. Only `observation` (the summary) goes back to the
    lead's plan step — the inner transcript stays here.
    """
    allow = frozenset(n for n in specialist.tool_names if n in tools)
    if not allow:
        return ToolResult(
            False,
            f"chuyên gia {specialist.name}: không có công cụ nào khả dụng",
            failure="unavailable",
        )
    # (what was done, what it returned): the last result is read nearly whole, the earlier ones
    # short (_transcript).
    steps: list[tuple[str, str | None]] = []
    datasets: list[str] = []
    # Surface ids Ask needs on the lead step (e.g. forecast_id → "Mở studio"), not the full
    # inner transcript.
    forwarded: dict[str, Any] = {}
    system = (
        f"{specialist.system}\n\n# Công cụ được phép\n{_cards(tools, allow)}\n\n"
        "# Định dạng\n"
        'Trả về JSON: {"done": false, "tool": "<tên>", "instruction": "...", "args": {...}, '
        '"summary": ""} khi còn việc; hoặc {"done": true, "tool": null, "instruction": "", '
        '"args": {}, "summary": "<tóm tắt cho trưởng nhóm>"} khi xong.'
    )
    for _ in range(specialist.max_inner_steps):
        user = (
            f"<goal>\n{goal}\n</goal>\n"
            f"<question>\n{ctx.question}\n</question>\n"
            f"<datasets>\n{ctx.ws.summary()}\n</datasets>\n"
            f"<transcript>\n" + ("\n".join(_transcript(steps)) if steps else "(trống)") + "\n"
            "</transcript>"
        )
        try:
            reply = await ctx.model.json_chat("planner", system, user, StepChoice, max_tokens=900)
        except ModelUnavailable as exc:
            return ToolResult(
                False,
                f"chuyên gia {specialist.name}: model không trả lời ({exc})",
                failure="unavailable",
            )
        choice = reply.content
        if choice.done:
            summary = (choice.summary or "đã xong").strip()
            return ToolResult(
                True,
                cut(summary),
                datasets=list(dict.fromkeys(datasets)),
                detail={
                    "specialist": specialist.name,
                    "inner_steps": len(steps),
                    **forwarded,
                },
            )
        name = (choice.tool or "").strip()
        if name not in allow:
            return ToolResult(
                False,
                f"chuyên gia {specialist.name}: không được dùng công cụ {name or '(trống)'}",
                failure="logic",
                detail={"specialist": specialist.name, "refused_tool": name},
            )
        tool = tools[name]
        try:
            args = tool.Args.model_validate(choice.args)
        except ValidationError as exc:
            steps.append((f"- {name}: tham số sai ({exc.error_count()} lỗi)", None))
            continue
        try:
            result = await tool.call(ctx, args)
        except Exception as exc:  # tool failure is feedback inside the specialist
            logger.exception("specialist %s tool %s failed", specialist.name, name)
            steps.append((f"- {name}: lỗi {type(exc).__name__}", None))
            continue
        datasets.extend(result.datasets)
        if isinstance(result.detail.get("forecast_id"), str):
            forwarded["forecast_id"] = result.detail["forecast_id"]
        note = choice.instruction.strip() or name
        steps.append((f"- {name} ({note})", result.observation))
        if result.clarify is not None:
            return ToolResult(
                result.ok,
                cut(result.observation),
                datasets=list(dict.fromkeys(datasets)),
                detail={"specialist": specialist.name, **forwarded},
                clarify=result.clarify,
                failure=result.failure,
            )
        if not result.ok and result.failure == "forbidden":
            return ToolResult(
                False,
                cut(result.observation),
                datasets=list(dict.fromkeys(datasets)),
                detail={"specialist": specialist.name, **forwarded},
                failure="forbidden",
            )
    return ToolResult(
        False,
        f"chuyên gia {specialist.name}: hết {specialist.max_inner_steps} bước trong mà chưa tóm tắt",
        datasets=list(dict.fromkeys(datasets)),
        failure="logic",
        detail={"specialist": specialist.name, "transcript": _transcript(steps)[-6:], **forwarded},
    )


# What the specialist reads of a tool's result: the last one nearly whole, the earlier ones short,
# so the prompt stays bounded over its steps. At 500 for every step, a document search showed
# less than one passage, and the documents specialist searched the same words again until its
# steps ran out (a meeting's owner of a follow-up, DS-AW, 13/12/2026).
LAST_OBSERVATION = 3000
EARLIER_OBSERVATION = 500


def _transcript(steps: list[tuple[str, str | None]]) -> list[str]:
    last = len(steps) - 1
    return [
        head
        if observation is None
        else f"{head}: {cut(observation, LAST_OBSERVATION if n == last else EARLIER_OBSERVATION)}"
        for n, (head, observation) in enumerate(steps)
    ]
