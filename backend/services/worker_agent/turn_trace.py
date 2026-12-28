"""The trace of one Ask turn: an agent_run with its steps and model calls (AC-13-02-10).

A question is a run of the Data Space's built-in "Agent Hỏi đáp", so what the agent did on a turn,
how long each part took and what the model calls cost is read where every other agent's runs are
read (agent.agent_run, agent.agent_step). The run names its question in trigger_ref
("question:<id>"): qa.plan belongs to a question or to a run, never both, so the question's plan
does not point back at it.

AE-18 (AGC-05): the run is written when the turn starts (`running`) and each step as soon as it
ends, so GET /v1/questions/{id}/steps reads the steps done while the turn is still running, and a
worker that dies mid-turn leaves the steps it had finished. The step under way is the stream's
(agent_step has no running status); a model call is written with the next step that ends. When
the turn ends the run gets its outcome, cost and tokens, and any step not yet written is. A failure
to write the trace is logged and never fails the answer.

Model calls are recorded without their content (no prompt, no answer, no key): the gateway reports
the role, the model that answered, the tokens in and out, the latency and whether it answered. The
cost is priced by LLM_PRICES (JSON, per model, role alias or "*" for every other call:
{"responder": {"input_per_1k": 0.002, "output_per_1k": 0.006}, "*": {"per_second": 0.0006}}):
tokens for a hosted model, and for a model served on our own GPUs (PL-12) the seconds the call
held the GPU, its latency, times the configured price of a GPU second. A model with no price costs
0, which leaves max_cost_per_run (agentic/budget.py) nothing to stop.
"""

from __future__ import annotations

import contextvars
import datetime
import decimal
import json
import logging
import os
import time
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from functools import cache
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import agent, org, qa
from services.worker_agent.progress import publish

log = logging.getLogger(__name__)

AGENT_ROLE = "svc_agent"
QA_ROLE = "svc_qa"
AGENT_CODE = "QA"
AGENT_NAME = "Agent Hỏi đáp"
CONFIG_VERSION = 1

# The step contract (docs/design/agent.md §15.1): each action,
# its agent_step kind and the title the timeline shows by default.
ACTIONS: dict[str, tuple[str, str]] = {
    "understand": ("plan", "Hiểu câu hỏi"),
    "choose_metric": ("plan", "Chọn chỉ số"),
    "ask_user": ("checkpoint", "Hỏi lại bạn"),
    "query": ("query", "Truy vấn"),
    "write_sql": ("tool_call", "Viết SQL thăm dò"),
    "search_documents": ("tool_call", "Tìm trong tài liệu"),
    "use_verified": ("query", "Dùng truy vấn đã duyệt"),
    "use_tool": ("tool_call", "Dùng công cụ"),
    "validate": ("plan", "Kiểm tra kết quả"),
    "explore": ("plan", "Tìm kỳ có dữ liệu"),
    "widen_filter": ("query", "Nới bộ lọc"),
    "find_value": ("query", "Tìm giá trị"),
    "visualize": ("plan", "Chọn cách hiển thị"),
    "analyze": ("skill", "Phân tích"),
    "write_answer": ("message", "Viết câu trả lời"),
    "model_call": ("llm_call", "Gọi mô hình"),
    # The dynamic agent (agentic/): its plan, and each tool it calls by the tool's name.
    "plan": ("plan", "Lập kế hoạch"),
    "replan": ("plan", "Điều chỉnh kế hoạch"),
    "review": ("plan", "Rà soát"),
    "handover": ("plan", "Chuyển sang cách trả lời chuẩn"),
    "recheck": ("plan", "Kiểm tra lại kế hoạch"),
    "remember": ("plan", "Ghi nhớ"),
    "review_answer": ("plan", "Rà soát câu trả lời"),
    "search_catalog": ("tool_call", "Tìm trong danh mục"),
    "describe_metric": ("tool_call", "Xem định nghĩa chỉ số"),
    "data_coverage": ("tool_call", "Xem kỳ có dữ liệu"),
    "search_values": ("tool_call", "Tìm giá trị"),
    "query_metric": ("query", "Truy vấn chỉ số"),
    "explore_sql": ("tool_call", "Viết SQL thăm dò"),
    "count_documents": ("query", "Đếm trên dữ liệu trích từ tài liệu"),
    "sum_document_tables": ("query", "Cộng trên bảng trong tài liệu"),
    "run_python": ("tool_call", "Phân tích bằng Python"),
    "explain_change": ("tool_call", "Tìm nguyên nhân biến động"),
}
# agent_step.status of each step status the timeline shows.
STORED_STATUS = {"done": "ok", "failed": "error", "skipped": "skipped"}
# A turn starts from these; a plan edit puts an answered question back to planning.
OPEN = frozenset({"received", "planning"})
QUESTION_OUTCOME = {
    "answered": ("succeeded", "completed"),
    "clarifying": ("succeeded", "completed"),
    "refused": ("succeeded", "completed"),
    "failed": ("failed", "error"),
}


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


@dataclass
class Step:
    kind: str
    name: str
    started: datetime.datetime
    status: str = "ok"
    duration_ms: int | None = None
    output: dict[str, Any] | None = None
    summary: str | None = None
    cost: decimal.Decimal = decimal.Decimal(0)
    seq: int = 0
    _clock: float = field(default_factory=time.monotonic)


@dataclass
class StepHandle:
    """What a step reports when it ends: its detail and how it ended."""

    step_id: str
    detail: dict[str, Any] = field(default_factory=dict)
    status: str = "done"
    # Shown under a failed or skipped step: the user-facing reason, never an exception's text.
    summary: str | None = None


@dataclass
class Trace:
    org_id: uuid.UUID
    question_id: uuid.UUID
    user_id: uuid.UUID | None
    steps: list[Step] = field(default_factory=list)
    # The step under way, which a model call made now belongs to.
    open_step: str | None = None
    seq: int = 0
    # Prefixes the turn's step ids: a re-answer of the same question replays on the same stream,
    # and its steps must not merge with the earlier turn's.
    turn: str = field(default_factory=lambda: uuid.uuid4().hex[:6])
    tokens: int = 0
    cost: decimal.Decimal = decimal.Decimal(0)
    # Each model call as an answer's receipt lists it (receipts.py, D4 answer_receipt.models).
    calls: list[dict[str, Any]] = field(default_factory=list)
    started: datetime.datetime = field(default_factory=_now)
    cancelled: bool = False
    # Why the agent stopped before it was done (AE-02, agentic/budget.py): the run's stop_reason.
    stop_reason: str | None = None
    # AE-18: the run written at the start of the turn, and the steps (by seq) already written.
    run_id: uuid.UUID | None = None
    written: set[int] = field(default_factory=set)
    # UC-02-06: the agent a notebook tile mentioned, whose run this turn is, at its configuration
    # in force; None for an Ask turn, which is the Data Space's built-in Ask agent's.
    agent: tuple[uuid.UUID, int] | None = None


_current: contextvars.ContextVar[Trace | None] = contextvars.ContextVar("turn_trace", default=None)


@cache
def _prices() -> dict[str, dict[str, float]]:
    try:
        prices = json.loads(os.environ.get("LLM_PRICES") or "{}")
    except ValueError:
        log.warning("LLM_PRICES is not JSON; model calls are recorded at cost 0")
        return {}
    return prices if isinstance(prices, dict) else {}


def price(
    model: str, role: str, input_tokens: int, output_tokens: int, latency_ms: int = 0
) -> decimal.Decimal:
    rate = _prices().get(model) or _prices().get(role) or _prices().get("*") or {}
    cost = (
        decimal.Decimal(str(rate.get("input_per_1k", 0))) * input_tokens
        + decimal.Decimal(str(rate.get("output_per_1k", 0))) * output_tokens
    ) / 1000 + decimal.Decimal(str(rate.get("per_second", 0))) * latency_ms / 1000
    return cost.quantize(decimal.Decimal("0.0001"))


def _view(
    step_id: str, title: str, target: str, chips: Sequence[Mapping[str, str]], parent: str | None
) -> dict[str, Any]:
    return {
        "step_id": step_id,
        "title": title,
        "target": target,
        "chips": [dict(chip) for chip in chips],
        "parent": parent,
    }


def _event(trace: Trace, step: Step, action: str, status: str, detail: Any) -> dict[str, Any]:
    view = (step.output or {})["_view"]
    return {
        "kind": "step",
        "step_id": view["step_id"],
        "seq": step.seq,
        "action": action,
        "title": view["title"],
        "target": view["target"],
        "chips": view["chips"],
        "status": status,
        "started_at": step.started.isoformat(),
        "duration_ms": step.duration_ms,
        "detail": detail,
        # Why a failed or skipped step ended so: shown under it while the turn is live.
        "summary": step.summary,
        "parent": view["parent"],
    }


def _open(
    trace: Trace, action: str, title: str | None, target: str, chips: Sequence[Mapping[str, str]]
) -> Step:
    kind, default_title = ACTIONS.get(action, ("plan", action))
    trace.seq += 1
    step_id = f"{trace.turn}-s{trace.seq}"
    opened = Step(kind=kind, name=action, started=_now())
    opened.seq = trace.seq
    # A step is never another's child; only a model call nests, under the step it served.
    opened.output = {
        "detail": None,
        "_view": _view(step_id, title or default_title, target, chips, None),
    }
    trace.steps.append(opened)
    return opened


# Keys never kept nor published in a step: reading SQL needs view_detail and is audited at
# /v1/query-runs/{id}/sql, which the stream and /steps (ask only) would otherwise bypass.
WITHHELD_KEYS = frozenset({"sql", "sql_executed", "sql_generated", "compiled_sql"})


def _withheld(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: _withheld(v) for k, v in value.items() if k not in WITHHELD_KEYS}
    if isinstance(value, list):
        return [_withheld(v) for v in value]
    return value


def _close(step: Step, status: str, detail: Mapping[str, Any] | None, summary: str | None) -> None:
    step.duration_ms = int((time.monotonic() - step._clock) * 1000)
    step.status = STORED_STATUS.get(status, "ok")
    step.summary = summary
    assert step.output is not None
    step.output["detail"] = _withheld(dict(detail)) if detail else None


async def _end(trace: Trace, step: Step, action: str, handle: StepHandle) -> None:
    if trace.open_step == handle.step_id:
        trace.open_step = None
    _close(step, handle.status, handle.detail, handle.summary)
    await publish(
        str(trace.question_id),
        "activity",
        _event(trace, step, action, handle.status, step.output["detail"]),  # type: ignore[index]
    )
    await _flush(trace)


def _row(trace: Trace, step: Step, run_id: uuid.UUID) -> agent.AgentStep:
    return agent.AgentStep(
        id=uuid7(),
        org_id=trace.org_id,
        run_id=run_id,
        seq=step.seq,
        kind=step.kind,
        name=step.name,
        output=step.output,
        summary=step.summary,
        status=step.status,
        cost=step.cost,
        started_at=step.started,
        duration_ms=step.duration_ms,
    )


async def _flush(trace: Trace) -> None:
    """Write the steps that have ended and are not written yet (AE-18). Claimed before the write,
    so steps ending together (the agent's parallel steps) never write one twice; a failed write
    gives them back to the end of the turn."""
    if trace.run_id is None:
        return
    done = [st for st in trace.steps if st.duration_ms is not None and st.seq not in trace.written]
    if not done:
        return
    trace.written.update(st.seq for st in done)
    try:
        async with scoped_session(AGENT_ROLE, trace.org_id, trace.user_id) as session:
            for st in done:
                session.add(_row(trace, st, trace.run_id))
            run = await session.get(agent.AgentRun, trace.run_id)
            if run is not None:
                run.current_step = max(trace.written)
                run.tokens, run.cost = trace.tokens, trace.cost.quantize(decimal.Decimal("0.01"))
    except Exception:
        trace.written.difference_update(st.seq for st in done)
        log.exception("worker-agent | steps of question %s not written yet", trace.question_id)


@asynccontextmanager
async def stepping(
    action: str,
    *,
    title: str | None = None,
    target: str = "",
    chips: Sequence[Mapping[str, str]] = (),
) -> AsyncIterator[StepHandle]:
    """One step of the turn: published as running now, and as it ended when the block exits (an
    exception ends it failed and propagates). Outside a turn it records and publishes nothing."""
    trace = _current.get()
    if trace is None:
        yield StepHandle(step_id="")
        return
    previous = trace.open_step
    step = _open(trace, action, title, target, chips)
    handle = StepHandle(step_id=step.output["_view"]["step_id"])  # type: ignore[index]
    trace.open_step = handle.step_id
    await publish(str(trace.question_id), "activity", _event(trace, step, action, "running", None))
    try:
        yield handle
    except BaseException:
        handle.status = "failed"
        raise
    finally:
        await _end(trace, step, action, handle)
        trace.open_step = previous


async def record_step(
    action: str,
    *,
    title: str | None = None,
    target: str = "",
    chips: Sequence[Mapping[str, str]] = (),
    detail: Mapping[str, Any] | None = None,
    status: str = "done",
    summary: str | None = None,
) -> None:
    """A step that happened at once: one finished event."""
    trace = _current.get()
    if trace is None:
        return
    step = _open(trace, action, title, target, chips)
    _close(step, status, detail, summary)
    step.duration_ms = 0
    await publish(
        str(trace.question_id),
        "activity",
        _event(trace, step, action, status, step.output["detail"]),  # type: ignore[index]
    )
    await _flush(trace)


def model_call(
    *,
    role: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    latency_ms: int,
    error: str | None = None,
    frontier: bool = False,
) -> None:
    """One call to the gateway, without its content; outside a turn it is not recorded. A call a
    model outside the organisation answered carries `frontier: true` into the receipt."""
    trace = _current.get()
    if trace is None:
        return
    cost = price(model, role, input_tokens, output_tokens, latency_ms)
    trace.tokens += input_tokens + output_tokens
    call: dict[str, Any] = {
        "task": role,
        "model_name": model,
        "tokens": input_tokens + output_tokens,
    }
    if frontier:
        call["frontier"] = True
    trace.calls.append(call)
    trace.cost += cost
    trace.seq += 1
    trace.steps.append(
        Step(
            kind="llm_call",
            name="model_call",
            started=_now() - datetime.timedelta(milliseconds=latency_ms),
            status="error" if error else "ok",
            duration_ms=latency_ms,
            output={
                "detail": {
                    "model": model,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "latency_ms": latency_ms,
                },
                "_view": _view(
                    f"{trace.turn}-s{trace.seq}", f"Gọi mô hình {role}", "", (), trace.open_step
                ),
            },
            summary=error,
            cost=cost,
            seq=trace.seq,
        )
    )


def recorded(action: str) -> bool:
    """Whether the turn already has a step of `action`."""
    trace = _current.get()
    return trace is not None and any(step.name == action for step in trace.steps)


def cancelled() -> None:
    trace = _current.get()
    if trace is not None:
        trace.cancelled = True


def models_called() -> list[dict[str, Any]]:
    """The turn's model calls so far, {task, model_name, tokens}; empty outside a turn."""
    trace = _current.get()
    return list(trace.calls) if trace is not None else []


def cost_spent() -> decimal.Decimal:
    """What the turn's model calls have cost so far; 0 outside a turn."""
    trace = _current.get()
    return trace.cost if trace is not None else decimal.Decimal(0)


def tokens_used() -> int:
    """The model tokens the turn has spent so far; 0 outside a turn."""
    trace = _current.get()
    return trace.tokens if trace is not None else 0


def stopped(reason: str) -> None:
    """The agent stopped early (AE-02): the run records why, whatever the answer turned out."""
    trace = _current.get()
    if trace is not None:
        trace.stop_reason = reason


def outcome(error: BaseException | None, trace: Trace, question_status: str) -> tuple[str, str]:
    """(status, stop_reason) of the run: a failure and a cancellation say so; otherwise the
    question's outcome, with the reason the agent stopped early when it did."""
    if error is not None:
        return "failed", "error"
    if trace.cancelled:
        return "cancelled", "user_cancelled"
    status, stop_reason = QUESTION_OUTCOME.get(question_status, ("failed", "error"))
    return status, trace.stop_reason or stop_reason


@asynccontextmanager
async def turn(
    org_id: uuid.UUID,
    question_id: uuid.UUID,
    user_id: uuid.UUID | None,
    agent_run_of: tuple[uuid.UUID, int] | None = None,
) -> AsyncIterator[Trace]:
    """Collect the turn while the block runs, then write it as one run (of `agent_run_of`, an
    agent and its configuration version, when given)."""
    trace = Trace(org_id=org_id, question_id=question_id, user_id=user_id, agent=agent_run_of)
    async with scoped_session(QA_ROLE, org_id, user_id) as session:
        at_start = await session.scalar(
            select(qa.Question.status).where(qa.Question.id == question_id)
        )
    if at_start not in OPEN:
        # A redelivered event: an earlier turn answered the question, this one does nothing
        # (questions.py is idempotent) and leaves no run.
        yield trace
        return
    token = _current.set(trace)
    try:
        await _start(trace)
    except Exception:
        # Written whole at the end instead, as before AE-18.
        log.exception("worker-agent | the run of question %s was not started", question_id)
    error: BaseException | None = None
    try:
        yield trace
    except BaseException as exc:
        error = exc
        raise
    finally:
        _current.reset(token)
        try:
            await _write(trace, error)
        except Exception:
            log.exception("worker-agent | the trace of question %s was not written", question_id)


@asynccontextmanager
async def collected(
    org_id: uuid.UUID, question_id: uuid.UUID, user_id: uuid.UUID | None
) -> AsyncIterator[Trace]:
    """A turn asked by a run of its own (runs.py): its tokens and model calls are collected for
    that run's step, and it is not written as a run of its own."""
    trace = Trace(org_id=org_id, question_id=question_id, user_id=user_id)
    token = _current.set(trace)
    try:
        yield trace
    finally:
        _current.reset(token)


async def _question(trace: Trace) -> tuple[str, uuid.UUID, Any, uuid.UUID | None] | None:
    """(question status, Data Space, as_of, its steward), None for a question gone."""
    async with scoped_session(QA_ROLE, trace.org_id, trace.user_id) as session:
        row = (
            await session.execute(
                select(qa.Question.status, qa.Conversation.data_space_id, qa.Question.as_of)
                .join(qa.Conversation, qa.Conversation.id == qa.Question.conversation_id)
                .where(qa.Question.id == trace.question_id)
            )
        ).first()
        if row is None:
            return None
        question_status, space_id, as_of = row
        steward = await session.scalar(
            select(org.DataSpace.steward_id).where(org.DataSpace.id == space_id)
        )
    return question_status, space_id, as_of, steward


async def _start(trace: Trace) -> None:
    """The run, `running`, written when the turn starts (AE-18)."""
    found = await _question(trace)
    if found is None:
        return
    _, space_id, as_of, steward = found
    run_id = uuid7()
    async with scoped_session(AGENT_ROLE, trace.org_id, trace.user_id) as session:
        agent_id = (
            trace.agent[0]
            if trace.agent is not None
            else await _qa_agent(session, trace.org_id, space_id, steward)
        )
        if agent_id is None:
            return
        # A run of this question still `running` belongs to a turn whose worker died: while a
        # handler lives its outbox row stays locked (FOR UPDATE SKIP LOCKED), so the event is only
        # handed out again once that turn is gone.
        await session.execute(
            interrupted(
                _now(),
                agent.AgentRun.org_id == trace.org_id,
                agent.AgentRun.trigger_ref == f"question:{trace.question_id}",
            )
        )
        session.add(_run(trace, run_id, agent_id, space_id, as_of, status="running"))
    trace.run_id = run_id


# How a run its worker left behind is closed, here and by housekeeping.abandoned_runs.
INTERRUPTED = {"status": "failed", "stop_reason": "error", "error": "WorkerInterrupted"}


def interrupted(at: datetime.datetime, *where: Any) -> Any:
    """Closes the Ask turns' runs `where` picks that are still `running`: compare-and-set, so a
    turn that ends meanwhile keeps its outcome."""
    run = agent.AgentRun
    return update(run).where(run.status == "running", *where).values(**INTERRUPTED, finished_at=at)


def _run(
    trace: Trace,
    run_id: uuid.UUID,
    agent_id: uuid.UUID,
    space_id: uuid.UUID,
    as_of: Any,
    *,
    status: str,
) -> agent.AgentRun:
    return agent.AgentRun(
        id=run_id,
        org_id=trace.org_id,
        agent_id=agent_id,
        config_version=trace.agent[1] if trace.agent is not None else CONFIG_VERSION,
        data_space_id=space_id,
        trigger_kind="manual",
        trigger_ref=f"question:{trace.question_id}",
        initiated_by=trace.user_id,
        as_of=as_of,
        status=status,
        tokens=trace.tokens,
        cost=trace.cost.quantize(decimal.Decimal("0.01")),
        started_at=trace.started,
    )


async def _write(trace: Trace, error: BaseException | None) -> None:
    found = await _question(trace)
    if found is None:
        return
    question_status, space_id, as_of, steward = found
    status, stop_reason = outcome(error, trace, question_status)
    finished = _now()
    for done in trace.steps:
        if done.duration_ms is None:
            # Still open when the turn ended: the step the turn ended on, its outcome.
            done.duration_ms = int((finished - done.started).total_seconds() * 1000)
            done.status = "ok" if error is None else "error"
    async with scoped_session(AGENT_ROLE, trace.org_id, trace.user_id) as session:
        run = await session.get(agent.AgentRun, trace.run_id) if trace.run_id else None
        if run is None:
            # Not started (its write failed, or no steward then): the whole run is written now.
            agent_id = (
                trace.agent[0]
                if trace.agent is not None
                else await _qa_agent(session, trace.org_id, space_id, steward)
            )
            if agent_id is None:
                return
            trace.run_id, trace.written = uuid7(), set()
            run = _run(trace, trace.run_id, agent_id, space_id, as_of, status=status)
            session.add(run)
            await session.flush()
        run.status = status
        run.current_step = len(trace.steps) or None
        run.cost = trace.cost.quantize(decimal.Decimal("0.01"))
        run.tokens = trace.tokens
        run.finished_at = finished
        # The exception's type only: its text can carry SQL, values or a provider's body.
        run.error = type(error).__name__ if error else None
        run.stop_reason = stop_reason
        for done in trace.steps:
            if done.seq not in trace.written:
                session.add(_row(trace, done, run.id))
        trace.written.update(done.seq for done in trace.steps)


async def _qa_agent(
    session: Any, org_id: uuid.UUID, space_id: uuid.UUID, owner: uuid.UUID | None
) -> uuid.UUID | None:
    """The Data Space's built-in Ask agent, created on its first traced turn.

    It only holds the runs of Ask turns, which run as the asker: it is created retired, so it can
    never be configured, deployed or run (api agent routes refuse a retired agent) and never acts
    as the steward it names. It is the one the worker created (created_by NULL): an agent a person
    made with the same code is not taken for it, and the turn is then left untraced."""
    if owner is None:
        return None
    await session.execute(
        insert(agent.AgentDef)
        .values(
            id=uuid7(),
            org_id=org_id,
            data_space_id=space_id,
            code=AGENT_CODE,
            name=AGENT_NAME,
            kind="analysis",
            owner_user_id=owner,
            account_user_id=owner,
            current_config_version=CONFIG_VERSION,
            status="retired",
        )
        .on_conflict_do_nothing(index_elements=["data_space_id", "code"])
    )
    agent_id: uuid.UUID | None = await session.scalar(
        select(agent.AgentDef.id).where(
            agent.AgentDef.data_space_id == space_id,
            agent.AgentDef.code == AGENT_CODE,
            agent.AgentDef.kind == "analysis",
            agent.AgentDef.status == "retired",
            agent.AgentDef.created_by.is_(None),
        )
    )
    if agent_id is None:
        log.warning("worker-agent | Data Space %s has an agent %s of its own", space_id, AGENT_CODE)
        return None
    await session.execute(
        insert(agent.AgentConfig)
        .values(
            id=uuid7(),
            org_id=org_id,
            agent_id=agent_id,
            version=CONFIG_VERSION,
            goal="Trả lời câu hỏi của người dùng trong Data Space bằng chỉ số chuẩn, truy vấn tại chỗ và tài liệu được phép.",
        )
        .on_conflict_do_nothing(index_elements=["agent_id", "version"])
    )
    return agent_id
