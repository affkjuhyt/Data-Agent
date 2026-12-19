"""What a tool is: a name, what it is for, the arguments it takes, and `run`.

A tool reads or computes; it never writes prose for the answer. What it found goes to the
workspace as datasets (or citations) and back to the model as an observation, a short text the
model reasons over. Adding a capability to the agent is adding one Tool to the registry.
"""

from __future__ import annotations

import datetime
import json
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, Literal, get_args

from pydantic import BaseModel, model_validator

from libs.dataagent_db import scoped_session
from services.worker_agent.agentic.corpus import CorpusBrief
from services.worker_agent.agentic.workspace import Workspace
from services.worker_agent.llm import Gateway
from services.worker_agent.semantic.loader import SpaceLayer
from services.worker_agent.understand.text import FoundPeriod

if TYPE_CHECKING:
    from services.worker_agent.data_scope import DataScope
    from services.worker_agent.semantic.uncertified import Uncertified

# What an observation may be at most when it goes back to the model.
MAX_OBSERVATION = 3000

# How the question reads the data (qa.question.knowledge_mode): as it is now, as filed for a
# closed period (period.published_result), or as it was known at knowledge_at.
KnowledgeMode = Literal["latest", "period_close", "at"]
EVERY_MODE: frozenset[str] = frozenset(get_args(KnowledgeMode))


class ToolArgs(BaseModel):
    """A tool's arguments as the planner writes them. A null for an argument that takes no null
    and has a default (top_desc, group_by, filters…) is that argument left out: Qwen3.6-35B writes
    "top_desc": null on every question that ranks nothing, and every plan was refused on it (re7,
    11/12/2026), where Qwen3-14B left the key out."""

    @model_validator(mode="before")
    @classmethod
    def _null_is_default(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        return {
            k: v
            for k, v in data.items()
            if not (v is None and k in cls.model_fields and not _takes_null(cls, k))
        }


def _takes_null(model: type[BaseModel], name: str) -> bool:
    info = model.model_fields[name]
    if info.is_required():
        # A required argument written null is the planner's mistake, said as one.
        return True
    annotation = info.annotation
    return annotation is Any or annotation is None or type(None) in get_args(annotation)


def cut(value: Any, limit: int = MAX_OBSERVATION) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[:limit] + "…"


@dataclass
class ToolContext:
    org_id: uuid.UUID
    space_id: uuid.UUID
    user_id: uuid.UUID
    question_id: uuid.UUID
    question: str
    today: datetime.date
    as_of: datetime.date | None
    purpose: str | None
    layer: SpaceLayer
    model: Gateway
    ws: Workspace
    # The period the question names, read by rule (find_period): a year or a month in the
    # question is a period, never a member to look up.
    period: FoundPeriod | None = None
    # Tables, drafts and documents prepare loaded for the planner. None until that load;
    # the planner renders an empty brief rather than failing the turn.
    corpus: CorpusBrief | None = None
    # Model calls made inside tools (sqlgen), for the receipt.
    models: list[dict[str, Any]] = field(default_factory=list)
    step_id: str = ""
    # Fingerprints of explore_sql statements the semantic audit already refused this turn (RES-02).
    # Shared across dataclasses.replace copies so a replan cannot rewrite the same SQL.
    refused_sql: list[str] = field(default_factory=list)
    # The draft metrics and bare measures this asker may read (semantic/uncertified.py), by code:
    # the planner's catalogue lists them, query_metric reads one on its definition, exploratory.
    uncertified: dict[str, Uncertified] = field(default_factory=dict)
    # The totals explain_change compared (metric, period, compare_to, now, then), shared the same
    # way: the answer checks the question's premise against them (F3).
    changes: list[dict[str, Any]] = field(default_factory=list)
    # An agent version's eval run (agent_evals.py): the data_scope its config allows. A tool reads
    # no table or source outside it (scope_refusal); its metrics are bound in the layer.
    scope: DataScope | None = None
    # A question asked as the data was known then (knowledge_mode "at", AC-10-01-03): a metric
    # is compiled to read only the rows recorded by this time (invariant: point in time).
    knowledge_at: datetime.datetime | None = None
    # Earlier turns and the slots they settled. search_documents rewrites a follow-up into one
    # sentence against history (RG-07). Empty on the first turn.
    history: str = ""
    slots: str = ""
    # The question's knowledge_mode; knowledge_at is set exactly when it is "at". Which tools may
    # run under it is Tool.knowledge_modes (C4).
    knowledge_mode: str = "latest"


@dataclass
class Clarify:
    question: str
    options: list[str] = field(default_factory=list)


# Why a tool failed, which decides what the engine does next (AGC-02):
#   arguments    the arguments were wrong (a period not ISO, a cut the metric has not, code that
#                fails): the executor writes them again with the error, in place
#   transient    the source may come back (a timeout, a dropped connection): the same arguments
#                run once more after a pause
#   unavailable  the capability is off, or its source cannot be queried in place: no retry; the
#                planner may choose another tool
#   forbidden    the asker may not see what the step reads: no retry and no replan, so the
#                planner never looks for another way round a permission (invariant 13)
#   logic        anything else (nothing found, a step in the wrong order): the planner decides
Failure = Literal["arguments", "transient", "unavailable", "forbidden", "logic"]


@dataclass
class ToolResult:
    ok: bool
    observation: str
    datasets: list[str] = field(default_factory=list)
    # What the timeline shows of the step (never SQL text nor rows).
    detail: dict[str, Any] = field(default_factory=dict)
    clarify: Clarify | None = None
    # Read only when `ok` is False.
    failure: Failure = "logic"


class Tool:
    name: ClassVar[str]
    title: ClassVar[str]  # the bold verb on the timeline
    description: ClassVar[str]
    Args: ClassVar[type[BaseModel]]
    # How long one run may take before the engine stops it as a transient failure; above the
    # source's own query timeout (120 s by default), so this only catches a tool that hangs.
    timeout_seconds: ClassVar[float] = 180.0
    # The knowledge modes this tool's readings honour (C4, 13/12/2026). A question asked as filed
    # or as known at a time is answered only from readings that honour it, and the receipt says
    # so: a VERIFIED answer whose receipt said knowledge_at while explore_sql had read today's
    # rows was the counterexample. A tool not declaring a mode is refused before it runs (`call`),
    # so a new tool reads current data for a question about current data only.
    knowledge_modes: ClassVar[frozenset[str]] = frozenset({"latest"})

    async def run(self, ctx: ToolContext, args: BaseModel) -> ToolResult:
        raise NotImplementedError

    async def call(self, ctx: ToolContext, args: BaseModel) -> ToolResult:
        """`run`, unless the question's knowledge mode is one this tool does not honour: every
        caller (the engine, a specialist) goes through here."""
        refused = mode_refusal(self, ctx)
        if refused is not None:
            return refused
        scope = getattr(ctx, "scope", None)
        if scope is not None and not scope.admits_tool(self.name):
            # An agent run's turn uses only what its config's grants open (data_scope.tools).
            return ToolResult(
                False,
                f"{self.name} không dùng được: cấu hình agent chưa cấp công cụ này",
                failure="forbidden",
            )
        return await self.run(ctx, args)

    @classmethod
    def schema(cls) -> dict[str, Any]:
        return cls.Args.model_json_schema()

    @classmethod
    def card(cls) -> str:
        """The tool as the planner and executor read it."""
        props = cls.schema().get("properties", {})
        args = ", ".join(
            f"{k}: {v.get('description') or v.get('type') or 'any'}" for k, v in props.items()
        )
        return f"- {cls.name}({args}): {cls.description}"


def mode_refusal(tool: Tool, ctx: ToolContext) -> ToolResult | None:
    """Unavailable when the question's knowledge mode is not one `tool` honours: nothing runs, and
    the planner is told which reading does honour it."""
    mode = getattr(ctx, "knowledge_mode", "latest") or "latest"
    if mode in tool.knowledge_modes:
        return None
    if mode == "period_close":
        why = (
            "câu hỏi hỏi theo số đã nộp của kỳ chốt, còn công cụ này đọc dữ liệu hiện tại; số đã"
            " nộp chỉ đọc bằng query_metric (chỉ số và kỳ, không lọc, không so kỳ)"
        )
    else:
        at = getattr(ctx, "knowledge_at", None)
        when = at.isoformat() if isinstance(at, datetime.datetime) else "mốc đã chọn"
        why = (
            f"câu hỏi hỏi theo dữ liệu như đã biết tại {when}, còn công cụ này không lọc được theo"
            " thời điểm ghi nhận; dùng query_metric, rollup_hierarchy hoặc explain_change"
        )
    return ToolResult(
        False,
        f"{tool.name} không dùng được: {why}",
        detail={"knowledge_mode": mode},
        failure="unavailable",
    )


async def scope_refusal(ctx: ToolContext, dataset_ids: Any) -> ToolResult | None:
    """A forbidden failure when a table the step would read is outside the turn's data_scope;
    None when every one is inside (or the turn has no scope). Checked by the tool before it runs
    anything, so the model is never the one keeping to the scope."""
    scope = getattr(ctx, "scope", None)
    if scope is None or not scope.narrows_tables:
        return None
    ids = set(dataset_ids)
    async with scoped_session("svc_qa", ctx.org_id, ctx.user_id) as session:
        allowed = await scope.allowed(session, ids)
    if ids <= allowed:
        return None
    return ToolResult(
        False, "bảng cần đọc nằm ngoài phạm vi dữ liệu của agent", failure="forbidden"
    )
