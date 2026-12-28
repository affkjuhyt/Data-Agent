"""Agent runs (UC-13-04, UC-13-06): the executor behind POST /v1/agents/{id}/test-runs, triggers
and onboarding's try-agent.

ADR-37 puts agent runs on Temporal (R3). Until it runs, this outbox executor stands in, under the
three guarantees tab 5 G1.1 asks of a non-Temporal worker: every step is written as it ends, so a
run picks up after the last recorded step; the run's state lives in PostgreSQL and is re-read at
each step boundary, so the api's pause and cancel (routes.py writes the status itself) are obeyed
without a message to this worker; and a redelivered event finds nothing left to do.

Each question of the goal is asked of the agent (asking.py), as the run's principal and within
the config's data scope, as a person's question is answered; the agent plans, reads and writes the
answer. A goal of several lines is a report: one question per line (questions_of), one step each,
the answer numbered by part. Where an answer stands against its metric's threshold watch is added
to it. An agent given notify.internal then tells the result in the app, after its checkpoint was
approved in the inbox when it has one. A wait is reminded and times out, and a source or model that
may come back is asked again, on durable timers (TIMER). A run at its limit asks its owner for 50%
more and waits (AC-08-05-04). Deferred: the monthly budget alerts, no_progress and plan edits.
A run whose executor died is taken up again when its queued event comes back, and one run has one
executor at a time (agent_run.executor_epoch). Runs execute inline, so a long run holds this
worker's poll loop for at most its BR-170 duration.
"""

from __future__ import annotations

import datetime
import decimal
import hashlib
import json
import logging
import math
import re
import time
import unicodedata
import uuid
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from libs import language
from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import agent, catalog, context, notify, qa
from libs.dataagent_db.models import query as q
from libs.dataagent_db.outbox_relay import Event, Handler
from services.worker_agent import asking, background_tasks, failures
from services.worker_agent.answer.insights import written
from services.worker_agent.answer.narrate import Figure
from services.worker_agent.answer.thresholds import judged
from services.worker_agent.answer.thresholds import load as load_threshold
from services.worker_agent.audit.findings import audit
from services.worker_agent.audit.run import AuditFailed, Target, gather, load_target
from services.worker_agent.blast_radius import needs_checkpoint as blast_needs_checkpoint
from services.worker_agent.data_scope import tools_granted
from services.worker_agent.query.executor import ROLE as QUERY_ROLE
from services.worker_agent.query.scope import can_ask_data_space
from services.worker_agent.questions import (
    dialect_for_source,
    secrets,
)
from services.worker_agent.understand.text import norm

logger = logging.getLogger(__name__)

EVENT_TYPE = "run.status_changed"
# A durable timer in agent.outbox: its payload's `not_before` keeps it unclaimed until then
# (events.OutboxTableSource), so a reminder, a timeout or a retry survives a restart.
TIMER = "run.timer"
# AC-13-06-04: a passing failure is tried again after 5, 15 and 60 minutes, then the run fails.
RETRY_DELAYS = (
    datetime.timedelta(minutes=5),
    datetime.timedelta(minutes=15),
    datetime.timedelta(minutes=60),
)
# AC-13-06-05: a run waiting for a person is reminded on day 1 and 3, and ends on day 7.
REMINDERS = (datetime.timedelta(days=1), datetime.timedelta(days=3))
WAIT_LIMIT = datetime.timedelta(days=7)
ROLE = "svc_agent"
QA_ROLE = "svc_qa"
NOTIFY_ROLE = "svc_notify"
NOTIFY_TOOL = "notify.internal"
# The read tool a data-quality agent audits with (tool_def: quality.status).
AUDIT_TOOL = "quality.status"
TERMINAL = frozenset({"succeeded", "failed", "cancelled"})
# Request noise a fingerprint leaves out (tab 5 G4.4): the same call twice is the same call.
_NOISE = frozenset({"request_id", "idempotency_key", "timestamp", "at"})
# The builder's draft grants the read tool as "query" (api agent routes, draft-from-text).
_ALIASES = {"query": "query.semantic"}
# The grant that lets an agent read data: each question of its goal is asked of the agent with it.
ASK_TOOL = "query.semantic"
LOOP_REPEATS = 3
# A report's questions: each may cost a planner call before any budget step is counted.
MAX_QUESTIONS = 10
ROWS_KEPT = 50


@dataclass(frozen=True)
class Limits:
    max_steps: int
    max_tokens: int
    max_duration_s: int


# BR-170 background ceilings (api agent/rules.py LIMIT_CEILINGS); agent_config.limits only lowers.
CEILINGS = Limits(max_steps=60, max_tokens=400_000, max_duration_s=30 * 60)
# AC-08-05-04: a run at its limit asks its owner for this much more, once per request granted.
BUDGET_CHECKPOINT = "budget"
BUDGET_STEP = 1.5


def wants_execution(payload: Mapping[str, Any]) -> bool:
    """A run is ready to go when the api queued it (create, retry, resume before it started) or
    resumed it mid-way, after a pause or once its checkpoint was decided. This executor's other
    transitions and pause/cancel need nothing."""
    status, previous = payload.get("status"), payload.get("previous_status")
    if status == "queued":
        return previous in (None, "failed", "paused")
    return status == "running" and previous in ("paused", "waiting_human")


def wait_timers(since: datetime.datetime) -> list[tuple[str, datetime.datetime]]:
    return [("reminder", since + d) for d in REMINDERS] + [("timeout", since + WAIT_LIMIT)]


_MARKER = re.compile(r"^\s*(?:[-•*+]|\d+[.)])\s*")


def questions_of(goal: str) -> list[str]:
    """The questions a goal asks, one per line: a report's parts ("- Tỷ lệ nợ xấu theo vùng").
    List markers go; a first line ending in ":" is the report's title, not a question. A goal of
    one line is one question, as it was written."""
    lines = [_MARKER.sub("", line).strip() for line in goal.splitlines()]
    lines = [line for line in lines if line]
    if len(lines) > 1 and lines[0].endswith(":"):
        lines = lines[1:]
    return lines if len(lines) > 1 else [goal.strip()]


def retries_in_a_row(statuses: Sequence[str]) -> int:
    """How often the question being asked was retried: query steps since the last one that ran."""
    n = 0
    for status in reversed(statuses):
        if status != "retried":
            break
        n += 1
    return n


def needs_checkpoint(
    level: str,
    *,
    autonomy: str,
    checkpoints: Sequence[str],
    requires_checkpoint: bool,
    over_budget: bool = False,
) -> bool:
    """Whether a tool call waits for a person (tab 5 G4.1). Source of truth: blast_radius.py
    (OP-3). Sending outside always does (AC-13-02-05); writing derived data follows BR-70 and
    autonomy (suggest_only always pauses); write_source is forbid and raises."""
    return blast_needs_checkpoint(
        level,
        autonomy=autonomy,
        checkpoints=checkpoints,
        requires_checkpoint=requires_checkpoint,
        over_budget=over_budget,
    )


def effective_limits(limits: Mapping[str, Any]) -> Limits:
    def lowered(key: str, ceiling: int, scale: int = 1) -> int:
        value = limits.get(key)
        if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
            return ceiling
        return min(ceiling, int(value * scale))

    return Limits(
        lowered("max_steps", CEILINGS.max_steps),
        lowered("max_tokens", CEILINGS.max_tokens),
        lowered("max_duration_min", CEILINGS.max_duration_s, 60),
    )


def _normal(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(k): _normal(v) for k, v in value.items() if str(k) not in _NOISE}
    if isinstance(value, list | tuple):
        return [_normal(v) for v in value]
    if isinstance(value, datetime.datetime | datetime.date):
        return value.isoformat()
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, uuid.UUID | decimal.Decimal):
        return str(value)
    return value


def fingerprint(tool: str, args: Mapping[str, Any]) -> str:
    """SHA-256 of the tool and its normalised arguments (tab 5 G4.4)."""
    body = json.dumps(_normal(args), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(f"{tool}\n{body}".encode()).hexdigest()


def is_loop(calls: Sequence[tuple[str | None, str | None]]) -> bool:
    """AC-13-02-09: the same call with the same result three times is a hard loop."""
    return any(n >= LOOP_REPEATS for n in Counter(calls).values())


def authority(
    tool: str, granted: Mapping[str, str], *, is_test: bool
) -> Literal["run", "simulate", "denied"]:
    """The agent may call only the tools its config grants; a test run does not write or send
    (UC-13-04 step 1), it records what it would have done."""
    levels = {_ALIASES.get(code, code): level for code, level in granted.items()}
    level = levels.get(tool)
    if level is None:
        return "denied"
    return "simulate" if is_test and level != "read" else "run"


def narrative(text: str, state: str, at: datetime.datetime) -> dict[str, str]:
    """One entry of agent_run.narrative as the run screens draw it ({at, text, state})."""
    return {"at": at.isoformat(), "text": text, "state": state}


def _told(entries: Sequence[Any] | None, text: str, state: str, at: datetime.datetime) -> list[Any]:
    """The narrative with one more entry; what was going on ("now") is done once the run moves."""
    past = [
        {**e, "state": "done"} if isinstance(e, dict) and e.get("state") == "now" else e
        for e in (entries or [])
    ]
    return [*past, narrative(text, state, at)]


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def _plain(value: Any) -> Any:
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, datetime.datetime | datetime.date):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


class RunFailed(Exception):
    """The run cannot go on; the message is the sentence the owner reads. `tell_owner`: the owner
    is told in the app too (a run that gave up after its retries, AC-13-06-04). `error_class`:
    why, as failures.py names it; the run's stop_detail records it with its route."""

    def __init__(
        self,
        message: str,
        stop_reason: str = "error",
        *,
        tell_owner: bool = False,
        error_class: failures.ErrorClass | None = None,
    ) -> None:
        super().__init__(message)
        self.stop_reason = stop_reason
        self.tell_owner = tell_owner
        self.error_class = error_class

    def detail(self) -> dict[str, Any]:
        if self.error_class is None:
            return {}
        route = failures.ROUTES[self.error_class]
        return {
            "error_class": self.error_class.value,
            "route": route.action,
            "code": route.code.value,
        }


class Superseded(Exception):
    """Another executor took the run up (Run.claim raised executor_epoch past this one's): this
    one stops at the step boundary it reached, writing nothing more, and the newer one carries on
    from the last recorded step."""


def _questions(goal: str, saved: Mapping[str, Any]) -> list[str]:
    """The questions the run asks: those its plan step saved, or the goal's (questions_of)."""
    asked = [str(q["text"]) for q in saved.get("questions") or [] if q.get("text")]
    asked = asked or questions_of(goal)
    if len(asked) > MAX_QUESTIONS:
        raise RunFailed(
            f"Mục tiêu có {len(asked)} câu hỏi; một lượt chạy trả lời tối đa {MAX_QUESTIONS} câu. "
            "Hãy rút gọn mục tiêu hoặc chia thành nhiều agent.",
            "budget_steps",
        )
    return asked


def status_event(run: agent.AgentRun, previous: str | None) -> agent.Outbox:
    """The same event the api writes on a transition (routes._status_changed)."""
    return agent.Outbox(
        id=uuid7(),
        org_id=run.org_id,
        aggregate_type="agent_run",
        aggregate_id=run.id,
        event_type=EVENT_TYPE,
        payload={
            "run_id": str(run.id),
            "agent_id": str(run.agent_id),
            "config_version": run.config_version,
            "is_test": run.is_test,
            "previous_status": previous,
            "status": run.status,
            "stop_reason": run.stop_reason,
        },
    )


def _timer(run: agent.AgentRun, timer: str, at: datetime.datetime, **extra: Any) -> agent.Outbox:
    return agent.Outbox(
        id=uuid7(),
        org_id=run.org_id,
        aggregate_type="agent_run",
        aggregate_id=run.id,
        event_type=TIMER,
        payload={"run_id": str(run.id), "timer": timer, "not_before": at.isoformat(), **extra},
    )


async def _tell(
    org_id: uuid.UUID,
    principal: uuid.UUID,
    users: Sequence[uuid.UUID],
    *,
    kind: str,
    title: str,
    body: str,
    link: str,
    data_space_id: uuid.UUID | None,
    source_ref: uuid.UUID,
) -> None:
    """In-app notifications (notify.notification), written as svc_notify."""
    async with scoped_session(NOTIFY_ROLE, org_id, principal) as session:
        for user in sorted(set(users)):
            session.add(
                notify.Notification(
                    id=uuid7(),
                    org_id=org_id,
                    user_id=user,
                    data_space_id=data_space_id,
                    kind=kind,
                    title=title,
                    body=body,
                    link=link,
                    source_ref=source_ref,
                )
            )


class Run:
    """One execution of a run: each method is its own transaction, so what is done stays done."""

    def __init__(self, run_id: uuid.UUID, org_id: uuid.UUID) -> None:
        self.id, self.org_id = run_id, org_id
        self.started = time.monotonic()
        # Who the run acts as: the person who started it, or the agent's own account for a
        # schedule or event (agent_def.account_user_id).
        self.principal: uuid.UUID = org_id
        self.owner: uuid.UUID = org_id
        self.agent_name = ""
        # agent_run.executor_epoch as this executor's claim set it; a step boundary that finds
        # another number stops it (Superseded).
        self.epoch: int | None = None

    def _session(self, principal: uuid.UUID | None = None) -> Any:
        return scoped_session(ROLE, self.org_id, principal)

    def _still_mine(self, run: agent.AgentRun) -> None:
        if run.executor_epoch != self.epoch:
            logger.info(
                "agent run %s: taken up by executor %s, this one (%s) stops",
                self.id,
                run.executor_epoch,
                self.epoch,
            )
            raise Superseded

    async def claim(self, previous: str | None, status: str | None = None) -> agent.AgentRun | None:
        """queued → planning, a resumed run carrying on, or a run whose executor is gone taken up
        again; anything else is not ours to run. `status`/`previous`: the event's transition."""
        async with self._session() as session:
            run: agent.AgentRun | None = await session.get(
                agent.AgentRun, self.id, with_for_update=True
            )
            if run is None:
                return None
            owner = await session.get(agent.AgentDef, run.agent_id)
            # A retired agent runs nothing; an Ask turn's run (turn_trace, AE-18) is the
            # question path's, written while it runs, never this executor's.
            if (
                owner is None
                or owner.status == "retired"
                or (run.trigger_ref or "").startswith("question:")
            ):
                return None
            self.principal = run.initiated_by or owner.account_user_id
            self.owner, self.agent_name = owner.owner_user_id, owner.name
            if run.status == "queued":
                run.status = "planning"
                run.started_at = run.started_at or _now()
                session.add(status_event(run, "queued"))
            elif run.status == "running" and previous in ("paused", "waiting_human", "retry"):
                pass
            elif run.status in ("planning", "running") and status == "queued":
                # The queued event comes back only once the handler that claimed it is gone
                # (it raised, the pod died, its claim's connection was lost): the run was left
                # planning or running with no one at it, and stayed so, holding a no_overlap
                # schedule shut (C1, 13/12/2026). It goes on from its last recorded step.
                logger.info("agent run %s: taken up again from step %s", run.id, run.current_step)
            else:
                return None
            # Whoever ran it before stops at its next step boundary (C2: a resume while the
            # first executor was inside a step ran the remaining steps twice).
            run.executor_epoch = (run.executor_epoch or 0) + 1
            self.epoch = run.executor_epoch
            await session.flush()
            session.expunge(run)
            return run

    async def steps(self) -> list[agent.AgentStep]:
        async with self._session() as session:
            return list(
                (
                    await session.scalars(
                        select(agent.AgentStep)
                        .where(agent.AgentStep.run_id == self.id)
                        .order_by(agent.AgentStep.seq)
                    )
                ).all()
            )

    async def record(
        self,
        *,
        kind: str,
        name: str,
        status: str,
        summary: str,
        told: str | None,
        told_state: str = "done",
        input: dict[str, Any] | None = None,
        output: dict[str, Any] | None = None,
        fingerprint: str | None = None,
        result_hash: str | None = None,
        tokens: int = 0,
        then: str | None = None,
        started: datetime.datetime,
        also: Callable[[Any, agent.AgentRun], None] | None = None,
    ) -> str:
        """Writes one step and what the run shows of it; returns the run's status after it, so a
        pause or cancel the api wrote meanwhile stops the run at this boundary."""
        async with self._session() as session:
            run = await session.get(agent.AgentRun, self.id, with_for_update=True)
            assert run is not None
            self._still_mine(run)
            seq = (
                int(
                    await session.scalar(
                        select(func.coalesce(func.max(agent.AgentStep.seq), 0)).where(
                            agent.AgentStep.run_id == self.id
                        )
                    )
                )
                + 1
            )
            now = _now()
            session.add(
                agent.AgentStep(
                    id=uuid7(),
                    org_id=self.org_id,
                    run_id=self.id,
                    seq=seq,
                    kind=kind,
                    name=name,
                    input=input,
                    output=output,
                    summary=summary,
                    status=status,
                    started_at=started,
                    duration_ms=int((now - started).total_seconds() * 1000),
                    call_fingerprint=fingerprint,
                    result_hash=result_hash,
                )
            )
            if told:
                run.narrative = _told(run.narrative, told, told_state, now)
            # The step the run has reached (agent_step.seq), what a resume carries on from.
            run.current_step = seq
            run.tokens = (run.tokens or 0) + tokens
            if run.status not in ("paused", *TERMINAL):
                if then is not None:
                    previous, run.status = run.status, then
                    session.add(status_event(run, previous))
                if also is not None:
                    # Written with the step, so a run never waits on a request or a timer that
                    # was not made.
                    also(session, run)
            return str(run.status)

    async def checkpoint_outcome(self, checkpoint: str) -> str:
        """The latest hit of this checkpoint: none, open, or its outcome."""
        async with self._session() as session:
            hit = await session.scalar(
                select(agent.AgentCheckpointHit)
                .where(
                    agent.AgentCheckpointHit.run_id == self.id,
                    agent.AgentCheckpointHit.checkpoint == checkpoint,
                )
                .order_by(agent.AgentCheckpointHit.created_at.desc())
                .limit(1)
            )
            if hit is None:
                return "none"
            return hit.outcome or ("open" if hit.resolved_at is None else "expired")

    async def budget_extensions(self) -> int:
        """How many +50% budget requests of this run were approved (AC-08-05-04)."""
        async with self._session() as session:
            return int(
                await session.scalar(
                    select(func.count()).where(
                        agent.AgentCheckpointHit.run_id == self.id,
                        agent.AgentCheckpointHit.checkpoint == BUDGET_CHECKPOINT,
                        agent.AgentCheckpointHit.outcome == "approved",
                    )
                )
                or 0
            )

    async def ask(
        self,
        checkpoint: str,
        owner: agent.AgentDef,
        *,
        title: str,
        preview: str,
        args: dict[str, Any],
        started: datetime.datetime,
        kind: str = "checkpoint",
        summary: str | None = None,
        told: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        """The run stops for a person: a checkpoint step, its hit and the HITL request in the inbox
        (hitl.requested, opened by hitl.py), all with the move to waiting_human."""
        request_id = uuid7()

        def open_request(session: Any, run: agent.AgentRun) -> None:
            run.waiting_since = _now()
            for timer, at in wait_timers(run.waiting_since):
                session.add(_timer(run, timer, at, hitl_request_id=str(request_id)))
            session.add(
                agent.AgentCheckpointHit(
                    id=uuid7(),
                    org_id=self.org_id,
                    run_id=self.id,
                    checkpoint=checkpoint,
                    hitl_request_id=request_id,
                )
            )
            session.add(
                agent.Outbox(
                    id=uuid7(),
                    org_id=self.org_id,
                    aggregate_type="agent_run",
                    aggregate_id=self.id,
                    event_type="hitl.requested",
                    # The inbox contract (api inbox/public.hitl_requested); the agent's owner decides.
                    payload={
                        "hitl_request_id": str(request_id),
                        "data_space_id": str(run.data_space_id),
                        "kind": kind,
                        "risk": "medium",
                        "title": title,
                        "context": {
                            "run_id": str(self.id),
                            "agent_id": str(run.agent_id),
                            "checkpoint": checkpoint,
                            "tool": NOTIFY_TOOL,
                            "preview": preview,
                            **(extra or {}),
                        },
                        "options": [],
                        "source_service": "agent",
                        "source_ref": str(self.id),
                        "subject": {"kind": "agent_run", "id": str(self.id)},
                        "created_by": str(self.principal),
                        "assignee_id": str(owner.owner_user_id),
                        "assignee_group": None,
                        "assignee_capability": None,
                        "approval_steps": [],
                        "excluded_approver_ids": [],
                        "due_at": (_now() + WAIT_LIMIT).isoformat(),
                        "parent_run_label": None,
                    },
                )
            )

        await self.record(
            kind="checkpoint",
            name=checkpoint,
            status="ok",
            summary=summary or f"Chờ duyệt trước khi chạy {NOTIFY_TOOL}.",
            told=told or "Chờ chủ sở hữu agent duyệt trong mục Chờ bạn trước khi gửi kết quả.",
            told_state="now",
            input=args,
            then="waiting_human",
            started=started,
            also=open_request,
        )

    async def wait_again(self) -> None:
        async with self._session() as session:
            run = await session.get(agent.AgentRun, self.id, with_for_update=True)
            if run is not None:
                self._still_mine(run)
            if run is not None and run.status == "running":
                run.status, run.waiting_since = "waiting_human", _now()
                session.add(status_event(run, "running"))

    async def end(
        self,
        status: Literal["succeeded", "failed"],
        stop_reason: str,
        *,
        told: str | None,
        error: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        async with self._session() as session:
            run = await session.get(agent.AgentRun, self.id, with_for_update=True)
            if run is None or run.status in TERMINAL or run.status == "paused":
                return
            self._still_mine(run)
            previous = run.status
            run.status, run.stop_reason, run.error = status, stop_reason, error
            run.finished_at = _now()
            run.stop_detail = detail or {}
            if told:
                run.narrative = _told(run.narrative, told, "done", run.finished_at)
            session.add(status_event(run, previous))
            task = background_tasks.task_of(run.trigger_ref)
        if task is not None:
            # UC-08-05: the task follows its run, its result lands, its requester is told.
            await background_tasks.finished(self.org_id, self.id)


async def _still_allowed(work: Run, run: agent.AgentRun) -> bool:
    """AC-08-05-05: a task's run stops at the step boundary where its requester may no longer ask
    in the Data Space; their tasks there are cancelled with it."""
    if background_tasks.task_of(run.trigger_ref) is None:
        return True
    async with work._session() as session:
        allowed = await can_ask_data_space(
            session, data_space_id=run.data_space_id, principal_id=work.principal
        )
    if not allowed:
        await background_tasks.cancel_for(
            run.org_id,
            work.principal,
            run.data_space_id,
            "Người giao việc không còn quyền hỏi dữ liệu trong Data Space.",
        )
    return allowed


def _over_budget(
    limits: Limits, used_steps: int, tokens: int, started: datetime.datetime | None
) -> tuple[str, dict[str, Any]] | None:
    """BR-170: the next step would go past a limit. Time paused is not taken out yet."""
    if used_steps >= limits.max_steps:
        return "budget_steps", {
            "used": used_steps,
            "limit": limits.max_steps,
            "budget": "max_steps",
        }
    if tokens >= limits.max_tokens:
        return "budget_tokens", {"used": tokens, "limit": limits.max_tokens, "budget": "max_tokens"}
    if started is not None:
        elapsed = int((_now() - started).total_seconds())
        if elapsed >= limits.max_duration_s:
            return "budget_duration", {
                "used": elapsed,
                "limit": limits.max_duration_s,
                "budget": "max_duration_s",
            }
    return None


def _stop_for_budget(
    limits: Limits, done: Sequence[agent.AgentStep], run: agent.AgentRun, tokens: int
) -> tuple[str, dict[str, Any]] | None:
    # A wait for a person (a checkpoint, a budget request) is not a step of work.
    worked = sum(1 for step in done if step.kind != "checkpoint")
    return _over_budget(limits, worked, int(run.tokens or 0) + tokens, run.started_at)


def extended(limits: Limits, approved: int) -> Limits:
    """The run's limits after `approved` +50% budget requests were granted (AC-08-05-04)."""
    if approved <= 0:
        return limits
    factor = BUDGET_STEP**approved
    # Rounded up: a limit of one step granted 50% more is two, not one again.
    return Limits(
        math.ceil(limits.max_steps * factor),
        math.ceil(limits.max_tokens * factor),
        math.ceil(limits.max_duration_s * factor),
    )


async def _ended_by_budget(
    work: Run,
    over: tuple[str, dict[str, Any]] | None,
    owner: agent.AgentDef | None = None,
) -> bool:
    """Whether the run stops here for its budget (BR-170). It does not end there: its owner is
    asked in the inbox for 50% more (a hitl_request of kind budget) and the run waits, past no step,
    until they answer. Granted, it goes on within the larger limits; refused or not answered in
    time, it ends as before."""
    if over is None:
        return False
    reason, detail = over
    outcome = await work.checkpoint_outcome(BUDGET_CHECKPOINT)
    if outcome == "open":
        await work.wait_again()
        return True
    if outcome in ("rejected", "expired") or owner is None:
        message = "Lượt chạy dừng vì đã chạm giới hạn của agent (BR-170)."
        if outcome in ("rejected", "expired"):
            message = "Lượt chạy dừng: chủ sở hữu không duyệt thêm ngân sách (BR-170)."
        await work.end("failed", reason, told=message, error=message, detail=detail)
        return True
    used, limit = detail.get("used"), detail.get("limit")
    await work.ask(
        BUDGET_CHECKPOINT,
        owner,
        title=f"{owner.name}: xin thêm 50% ngân sách để chạy tiếp",
        preview=f"Đã dùng {used}/{limit} ({detail.get('budget')}).",
        args={"budget": detail.get("budget"), "used": used, "limit": limit},
        started=_now(),
        kind="budget",
        summary=f"Chạm giới hạn {detail.get('budget')}: chờ duyệt thêm 50%.",
        told="Chờ chủ sở hữu duyệt thêm ngân sách trong mục Chờ bạn; lượt chạy chưa đi tiếp.",
        extra={"budget": detail.get("budget"), "used": used, "limit": limit},
    )
    return True


async def execute(event: Event) -> None:
    if not wants_execution(event.payload):
        return
    work = Run(event.aggregate_id, event.org_id)
    run = await work.claim(event.payload.get("previous_status"), event.payload.get("status"))
    if run is not None:
        await _go_on(work, run)


async def _go_on(work: Run, run: agent.AgentRun) -> None:
    try:
        await _carry_on(work, run)
    except Superseded:
        # Raised at a boundary, before this executor wrote anything there; the newer one runs.
        return


async def _carry_on(work: Run, run: agent.AgentRun) -> None:
    try:
        await _execute(work, run)
    except Superseded:
        raise
    except RunFailed as exc:
        await work.end(
            "failed", exc.stop_reason, told=str(exc), error=str(exc), detail=exc.detail()
        )
        if exc.tell_owner and not run.is_test:
            await _tell(
                run.org_id,
                work.principal,
                [work.owner],
                kind="alert",
                title=f"{work.agent_name}: lượt chạy không chạy được",
                body=str(exc),
                link=f"/agents/run/{run.id}",
                data_space_id=run.data_space_id,
                source_ref=run.id,
            )
    except DBAPIError:
        # The database went away mid-run: the event is retried and the run goes on from its
        # last recorded step.
        raise
    except Exception:
        logger.exception("agent run %s failed", work.id)
        message = "Lượt chạy dừng vì một lỗi nội bộ; người vận hành có thể xem nhật ký của worker."
        await work.end("failed", "error", told=message, error=message)


async def run_goal(session: AsyncSession, run: agent.AgentRun, config: agent.AgentConfig) -> str:
    """What the run works on: its own goal (a test run of an unsaved one), the task's wording
    (UC-08-05), or the agent's standing goal."""
    return run.goal or await background_tasks.goal_of(session, run) or config.goal


async def _execute(work: Run, run: agent.AgentRun) -> None:
    async with work._session() as session:
        config = await session.scalar(
            select(agent.AgentConfig).where(
                agent.AgentConfig.agent_id == run.agent_id,
                agent.AgentConfig.version == run.config_version,
            )
        )
        if config is None:
            raise RunFailed("Không tìm thấy phiên bản cấu hình của lượt chạy.")
        owner = await session.get(agent.AgentDef, run.agent_id)
        assert owner is not None
        # An agent sees its own Data Space only (R1-11): the api writes a run with the agent's
        # space, so a row naming another one is refused before anything of that space is read,
        # as is a run whose principal holds no ask grant there (the Q&A path's check).
        if run.data_space_id != owner.data_space_id:
            raise RunFailed("Lượt chạy ghi một Data Space khác với Data Space của agent.")
        if not await can_ask_data_space(
            session, data_space_id=run.data_space_id, principal_id=work.principal
        ):
            raise RunFailed(
                "Người chạy agent không thuộc Data Space hoặc chưa được cấp quyền hỏi dữ liệu."
            )
        tools = (
            await session.scalars(
                select(agent.AgentTool).where(agent.AgentTool.agent_config_id == config.id)
            )
        ).all()
        granted = {t.tool: t.permission_level for t in tools}
        requires = {t.tool: t.requires_checkpoint for t in tools}
        goal = await run_goal(session, run, config)
    limits = extended(effective_limits(config.limits or {}), await work.budget_extensions())
    done = await work.steps()
    if owner.kind == "data_quality":
        # A data-quality agent audits the table its goal names (audit/), it does not ask questions.
        await _audit_flow(work, run, config, goal, owner, granted, requires, limits, done)
        return

    # 1. Plan, once: the goal's questions; a resumed run asks those it saved.
    plan_row = next((s for s in done if s.kind == "plan"), None)
    asked = _questions(goal, (plan_row.output or {}) if plan_row else {})
    if plan_row is None:
        summary = "; ".join(asked)
        status = await work.record(
            kind="plan",
            name="plan",
            status="ok",
            summary=summary,
            told=(
                f"Lập kế hoạch: hỏi “{summary}”."
                if len(asked) == 1
                else f"Lập kế hoạch {len(asked)} phần: {summary}."
            ),
            input={"goal": goal},
            output={
                "questions": [{"text": text} for text in asked],
                "steps": [
                    {"id": f"s{i}", "tool": ASK_TOOL, "args": {"question": text}}
                    for i, text in enumerate(asked, start=1)
                ],
            },
            then="running",
            started=_now(),
        )
        async with work._session() as session:
            row = await session.get(agent.AgentRun, run.id)
            assert row is not None
            row.snapshot_refs = [{"config_version": run.config_version}]
        if status != "running":
            return
        done = await work.steps()

    # 2. Each question asked of the agent, from the first one not answered yet, within the
    # config's data scope and with the tools its grants open (as an agent version's eval run asks).
    payload = {
        "remember": False,
        "data_scope": {**dict(config.data_scope or {}), "tools": tools_granted(granted)},
    }
    answers = [s.summary or "" for s in done if s.kind == "query" and s.status == "ok"]
    tokens = 0
    for i in range(len(answers), len(asked)):
        if await _ended_by_budget(work, _stop_for_budget(limits, done, run, tokens), owner):
            return
        if not await _still_allowed(work, run):
            return
        ran = await _ask_step(work, run, asked[i], granted, payload, part=(i + 1, len(asked)))
        if ran is None:
            return
        said, spent = ran
        answers.append(said)
        tokens += spent
        done = await work.steps()
    answer = (
        answers[0]
        if len(asked) == 1
        else "\n".join(f"{i}. {a}" for i, a in enumerate(answers, start=1))
    )

    await _tell_and_end(work, run, config, owner, granted, requires, limits, done, tokens, answer)


async def _tell_and_end(
    work: Run,
    run: agent.AgentRun,
    config: agent.AgentConfig,
    owner: agent.AgentDef,
    granted: Mapping[str, str],
    requires: Mapping[str, bool],
    limits: Limits,
    done: Sequence[agent.AgentStep],
    tokens: int,
    answer: str,
) -> None:
    """Tell the result inside the organisation, when the agent was given that tool, then end."""
    if NOTIFY_TOOL in granted and not any(
        s.name == NOTIFY_TOOL and s.kind == "tool_call" for s in done
    ):
        if await _ended_by_budget(work, _stop_for_budget(limits, done, run, tokens), owner):
            return
        if not await _notify_step(work, run, config, owner, granted, requires, answer):
            return
    await work.end("succeeded", "completed", told=answer)


async def _audit_target(
    run: agent.AgentRun, goal: str, principal: uuid.UUID, dataset_id: str | None
) -> Target:
    """The table the goal names among the Data Space's datasets (its display or table name), with
    its catalogued columns and where to query it in place."""
    async with scoped_session(QA_ROLE, run.org_id, principal) as session:
        datasets = (
            await session.scalars(
                select(catalog.Dataset).where(
                    catalog.Dataset.data_space_id == run.data_space_id,
                    catalog.Dataset.enabled.is_(True),
                    catalog.Dataset.deleted_at.is_(None),
                )
            )
        ).all()
        if dataset_id is not None:
            chosen = next((d for d in datasets if str(d.id) == dataset_id), None)
        else:
            said = f" {norm(goal)} "
            named = [
                (len(name), d)
                for d in datasets
                for name in {norm(d.display_name or ""), norm(d.table_name)}
                if name and f" {name} " in said
            ]
            chosen = max(named, key=lambda x: x[0])[1] if named else None
        if chosen is None:
            listed = ", ".join(sorted(d.display_name or d.table_name for d in datasets)[:8])
            raise RunFailed(
                "Mục tiêu chưa gọi tên bảng nào của Data Space để kiểm toán"
                + (f"; các bảng có: {listed}." if listed else "; Data Space chưa có bảng nào.")
            )
        try:
            return await load_target(session, chosen, run.org_id, run.data_space_id)
        except AuditFailed as exc:
            raise RunFailed(str(exc)) from exc


async def _audit_flow(
    work: Run,
    run: agent.AgentRun,
    config: agent.AgentConfig,
    goal: str,
    owner: agent.AgentDef,
    granted: Mapping[str, str],
    requires: Mapping[str, bool],
    limits: Limits,
    done: list[agent.AgentStep],
) -> None:
    plan_row = next((s for s in done if s.kind == "plan"), None)
    started = _now()
    target = await _audit_target(
        run,
        goal,
        work.principal,
        (plan_row.output or {}).get("dataset_id") if plan_row else None,
    )
    name = target.dataset.display_name or target.dataset.table_name
    if plan_row is None:
        status = await work.record(
            kind="plan",
            name="plan",
            status="ok",
            summary=f"Kiểm toán {name}: {len(target.columns)} cột",
            told=f"Lập kế hoạch: kiểm toán bảng {name} ({len(target.columns)} cột).",
            input={"goal": goal},
            output={
                "dataset_id": str(target.dataset.id),
                "columns": [c.name for c in target.columns],
            },
            then="running",
            started=started,
        )
        if status != "running":
            return
        done = await work.steps()

    audited = next((s for s in done if s.name == AUDIT_TOOL and s.status == "ok"), None)
    if audited is not None:
        answer = audited.summary or ""
    else:
        if await _ended_by_budget(work, _stop_for_budget(limits, done, run, 0), owner):
            return
        started = _now()
        if authority(AUDIT_TOOL, granted, is_test=run.is_test) == "denied":
            message = "Agent chưa được cấp công cụ kiểm tra chất lượng dữ liệu (quality.status)."
            await work.record(
                kind="tool_call",
                name=AUDIT_TOOL,
                status="skipped",
                summary=message,
                told=None,
                input={"dataset_id": str(target.dataset.id)},
                started=started,
            )
            raise RunFailed(message)
        try:
            got = await gather(
                target,
                dialect=dialect_for_source(target.source.kind),
                org_id=run.org_id,
                space_id=run.data_space_id,
                principal=work.principal,
                run_id=run.id,
                secrets=secrets(),
            )
        except AuditFailed as exc:
            raise RunFailed(str(exc)) from exc
        result = audit(name, target.columns, got.aggregates)
        when = f", ảnh chụp {got.snapshot:%d/%m/%Y}" if got.snapshot else ""
        answer = result.summary.replace(
            f"({vn_rows(got.aggregates.rows)} dòng)",
            f"({vn_rows(got.aggregates.rows)} dòng{when})",
            1,
        )
        status = await work.record(
            kind="tool_call",
            name=AUDIT_TOOL,
            status="ok",
            summary=answer,
            told=f"Đã kiểm toán {name}: {len(got.query_run_ids)} truy vấn chỉ đọc.",
            input={
                "dataset_id": str(target.dataset.id),
                "snapshot": str(got.snapshot) if got.snapshot else None,
            },
            output={
                "dataset_id": str(target.dataset.id),
                "snapshot": got.snapshot.isoformat() if got.snapshot else None,
                "rows": got.aggregates.rows,
                "profiles": result.profiles,
                "findings": [f.__dict__ for f in result.findings],
                "parts": result.parts,
                # Rules a person may take (POST /v1/quality-rules); none is made here.
                "suggestions": result.suggestions,
                "query_run_ids": got.query_run_ids,
            },
            started=started,
        )
        if status != "running":
            return
        done = await work.steps()
    await _tell_and_end(work, run, config, owner, granted, requires, limits, done, 0, answer)


def vn_rows(n: int, locale: str | None = None) -> str:
    return language.number(n, 0, locale)


async def _ask_step(
    work: Run,
    run: agent.AgentRun,
    text: str,
    granted: Mapping[str, str],
    payload: dict[str, Any],
    *,
    part: tuple[int, int] = (1, 1),
) -> tuple[str, int] | None:
    """One question asked of the agent as the run's principal; (its answer, the tokens it
    spent), or None when the run stopped here."""
    started = _now()
    asked: dict[str, Any] = {"question": text}
    allowed = authority(ASK_TOOL, granted, is_test=run.is_test)
    if allowed == "denied":
        message = (
            "Agent chưa được cấp công cụ truy vấn chỉ số (query.semantic), nên không chạy truy vấn."
        )
        await work.record(
            kind="query",
            name=ASK_TOOL,
            status="skipped",
            summary=message,
            told=None,
            input=asked,
            started=started,
        )
        raise RunFailed(message)

    conversation = await asking.open_conversation(
        run.org_id, run.data_space_id, work.principal, title=text
    )
    question, trace = await asking.ask_in_run(
        run.org_id, conversation, work.principal, text, as_of=run.as_of, payload=payload
    )
    answer = await asking.answer_of(run.org_id, work.principal, question)
    asked["question_id"] = str(question)
    call = fingerprint(ASK_TOOL, {"question": text})
    runs = asking.answered_runs(answer)
    if answer is None or not runs:
        await _not_answered(work, answer, asked, call, trace.tokens, started, part=part)
        return None

    figures = [f for f in answer.figures or [] if isinstance(f, dict)]
    version = next(
        (str(f["metric_version_id"]) for f in figures if f.get("metric_version_id")), None
    )
    said = answer.text + await _against_threshold(run, work.principal, figures, version)
    async with scoped_session(QUERY_ROLE, run.org_id, work.principal) as session:
        first = uuid.UUID(runs[0])
        result = await session.scalar(
            select(q.QueryResult).where(q.QueryResult.query_run_id == first)
        )
        result_hash = await session.scalar(
            select(q.QueryRun.result_hash).where(q.QueryRun.id == first)
        )
    rows = list(result.rows or []) if result is not None else []
    status = await work.record(
        kind="query",
        name=ASK_TOOL,
        status="ok",
        summary=said,
        told=(
            f"Đã hỏi agent: {len(figures)} số liệu."
            if part[1] == 1
            else f"Phần {part[0]}/{part[1]}: đã hỏi agent, {len(figures)} số liệu."
        ),
        input=asked,
        output={
            **asked,
            "answer_id": str(answer.id),
            "query_run_id": runs[0],
            "query_run_ids": runs,
            "metric_version_id": version,
            "row_count": len(rows),
            "columns": list(result.columns or []) if result is not None else [],
            "rows": [[_plain(v) for v in row] for row in rows[:ROWS_KEPT]],
            "truncated": bool(result.truncated) if result is not None else False,
            # How the answer draws its result (the Ask screen's spec, AC-01-01-01).
            "chart_spec": answer.chart_spec,
            "models": trace.calls,
        },
        fingerprint=call,
        result_hash=result_hash,
        tokens=trace.tokens,
        started=started,
    )
    if status != "running":
        return None
    calls = [(s.call_fingerprint, s.result_hash) for s in await work.steps() if s.kind == "query"]
    if is_loop(calls):
        message = "Lượt chạy lặp lại cùng một truy vấn với cùng kết quả; đã dừng (AC-13-02-09)."
        await work.end("failed", "loop_detected", told=message, error=message)
        return None
    return said, trace.tokens


def _refused_as(answer: qa.Answer | None) -> failures.ErrorClass:
    if answer is not None and answer.kind == "clarification":
        return failures.ErrorClass.INTENT_MISMATCH
    return failures.of_refusal(asking.refusal_code(answer))


async def _not_answered(
    work: Run,
    answer: qa.Answer | None,
    asked: dict[str, Any],
    call: str,
    tokens: int,
    started: datetime.datetime,
    *,
    part: tuple[int, int],
) -> None:
    """A question the agent did not answer with data: a source or model that may come back is
    asked again on the run's timers (RETRY_DELAYS), anything else ends the run, saying why."""
    message = (answer.text if answer is not None else "") or "Agent chưa trả lời được câu hỏi."
    if part[1] > 1:
        message = f"Câu “{asked['question']}”: {message}"
    error_class = _refused_as(answer)
    steps = [s for s in await work.steps() if s.kind == "query"]
    tried = retries_in_a_row([s.status for s in steps])
    # The classes of the retries since the last question answered, then this one: the route
    # decides, and a class back more often than it allows stops the run (R0-11).
    seen = (
        [(s.output or {}).get("error_class") for s in steps[len(steps) - tried :]] if tried else []
    )
    output = {**asked, "error": message, "error_class": error_class.value}
    if not failures.stops([*seen, error_class]) and tried < len(RETRY_DELAYS):
        delay = RETRY_DELAYS[tried]
        minutes = int(delay.total_seconds() // 60)
        await work.record(
            kind="query",
            name=ASK_TOOL,
            status="retried",
            summary=f"{message} Thử lại sau {minutes} phút (lần {tried + 1}/{len(RETRY_DELAYS)}).",
            told=f"Lỗi tạm thời; thử lại sau {minutes} phút.",
            input=asked,
            output=output,
            fingerprint=call,
            tokens=tokens,
            started=started,
            also=lambda session, row: session.add(
                _timer(row, "retry", _now() + delay, attempt=tried + 1)
            ),
        )
        return
    await work.record(
        kind="query",
        name=ASK_TOOL,
        status="error",
        summary=message,
        told=None,
        input=asked,
        output=output,
        fingerprint=call,
        tokens=tokens,
        started=started,
    )
    if tried:
        raise RunFailed(
            f"{message} Đã thử lại {tried} lần.", tell_owner=True, error_class=error_class
        )
    raise RunFailed(message, error_class=error_class)


async def _against_threshold(
    run: agent.AgentRun, principal: uuid.UUID, figures: list[dict[str, Any]], version: str | None
) -> str:
    """Where the answer stands against its metric's threshold watch (answer/thresholds.py), as
    sentences to add; empty when the metric has none."""
    if version is None:
        return ""
    async with scoped_session(QA_ROLE, run.org_id, principal) as session:
        metric = await session.get(context.MetricVersion, uuid.UUID(version))
    if metric is None:
        return ""
    threshold = await load_threshold(run.org_id, run.data_space_id, metric.metric_id, principal)
    shown = [
        Figure(
            key=str(f.get("key")),
            label=str(f.get("label") or ""),
            value=decimal.Decimal(str(f["value"])) if f.get("value") is not None else None,
            unit=f.get("unit"),
            decimals=int(f.get("decimals") or 0),
            row=-1,
            column="value",
            dimensions=dict(f.get("dimensions") or {}),
            display_state=f.get("display_state") or "shown",
        )
        for f in figures
        if f.get("metric_version_id") == version
    ]
    if threshold is None or not shown:
        return ""
    name = metric.display_name
    against = judged(shown, threshold, metric_name=name, next_key=len(figures) + 1)
    return f" {written(against.sentences, shown + against.figures)}" if against.sentences else ""


async def _notify_step(
    work: Run,
    run: agent.AgentRun,
    config: agent.AgentConfig,
    owner: agent.AgentDef,
    granted: Mapping[str, str],
    requires: Mapping[str, bool],
    answer: str,
) -> bool:
    """notify.internal: the result goes to the agent's owner in the app (kind report). Returns
    False when the run stopped here (waiting for a person, paused, cancelled)."""
    level = granted[NOTIFY_TOOL]
    recipients = sorted({owner.owner_user_id, *([run.initiated_by] if run.initiated_by else [])})
    title = f"{owner.name}: kết quả lượt chạy"
    link = f"/agents/run/{run.id}"
    args = {"recipients": [str(r) for r in recipients], "title": title, "link": link}
    started = _now()
    if authority(NOTIFY_TOOL, granted, is_test=run.is_test) == "simulate":
        await work.record(
            kind="tool_call",
            name=NOTIFY_TOOL,
            status="simulated",
            summary="Lượt chạy thử: sẽ gửi kết quả tới chủ sở hữu agent trong ứng dụng; chưa gửi.",
            told="Lượt chạy thử: bỏ qua việc gửi thông báo (chỉ mô phỏng).",
            input=args,
            fingerprint=fingerprint(NOTIFY_TOOL, args),
            started=started,
        )
        return True
    if needs_checkpoint(
        level,
        autonomy=config.autonomy,
        checkpoints=[str(c) for c in (config.checkpoints or [])],
        requires_checkpoint=bool(requires.get(NOTIFY_TOOL)),
    ):
        name = "send_external" if level == "send_external" else "before_write_derived"
        outcome = await work.checkpoint_outcome(name)
        if outcome == "none":
            await work.ask(
                name,
                owner,
                title=f"{owner.name}: duyệt gửi kết quả",
                preview=answer,
                args=args,
                started=started,
            )
            return False
        if outcome == "open":
            # Resumed from a pause while its request is still open: it goes back to waiting.
            await work.wait_again()
            return False
        if outcome != "approved":
            await work.record(
                kind="tool_call",
                name=NOTIFY_TOOL,
                status="skipped",
                summary="Người duyệt không đồng ý gửi kết quả; bước gửi được bỏ qua.",
                told="Không gửi kết quả: người duyệt không đồng ý.",
                input=args,
                started=started,
            )
            return True
    await _tell(
        run.org_id,
        work.principal,
        recipients,
        kind="report",
        title=title,
        body=answer,
        link=link,
        data_space_id=run.data_space_id,
        source_ref=run.id,
    )
    status = await work.record(
        kind="tool_call",
        name=NOTIFY_TOOL,
        status="ok",
        summary=f"Đã gửi kết quả tới {len(recipients)} người trong ứng dụng.",
        told=f"Đã gửi kết quả tới {len(recipients)} người trong ứng dụng.",
        input=args,
        fingerprint=fingerprint(NOTIFY_TOOL, args),
        started=started,
    )
    return status == "running"


async def resume_after_checkpoint(event: Event) -> None:
    """hitl.resolved for an agent checkpoint (resolutions.ROUTES): records the decision on the
    hit and puts a waiting run back to running, which this executor picks up again."""
    p = event.payload
    request_id = uuid.UUID(str(p["hitl_request_id"]))
    decided = {"approved": "approved", "rejected": "rejected", "expired": "expired"}.get(
        str(p.get("status")), "rejected"
    )
    async with scoped_session(ROLE, event.org_id) as session:
        hit = await session.scalar(
            select(agent.AgentCheckpointHit)
            .where(agent.AgentCheckpointHit.hitl_request_id == request_id)
            .with_for_update()
        )
        if hit is None or hit.resolved_at is not None:
            return
        hit.resolved_at, hit.outcome = _now(), decided
        run = await session.get(agent.AgentRun, hit.run_id, with_for_update=True)
        if run is None or run.status != "waiting_human":
            # Paused or cancelled meanwhile: the decision waits on the hit for the resume.
            return
        run.status, run.waiting_since = "running", None
        session.add(status_event(run, "waiting_human"))


async def on_timer(event: Event) -> None:
    """A run's timer came due: a retry carries on from the failed step; a reminder tells the owner
    again; a timeout ends a run nobody answered (AC-13-06-04/05). A timer whose moment passed
    (the run moved on, the checkpoint was decided) does nothing."""
    p = event.payload
    if p.get("timer") == "retry":
        work = Run(event.aggregate_id, event.org_id)
        last = (await work.steps())[-1:]
        attempt = int(p.get("attempt") or 0)
        tried = retries_in_a_row([s.status for s in await work.steps() if s.kind == "query"])
        if not last or last[0].status != "retried" or tried != attempt:
            return
        run = await work.claim("retry")
        if run is not None:
            await _go_on(work, run)
        return
    if p.get("timer") in ("reminder", "timeout"):
        await _wait_timer(event, str(p["timer"]), uuid.UUID(str(p["hitl_request_id"])))


async def _wait_timer(event: Event, timer: str, request_id: uuid.UUID) -> None:
    now = _now()
    async with scoped_session(ROLE, event.org_id) as session:
        run = await session.get(agent.AgentRun, event.aggregate_id, with_for_update=True)
        hit = await session.scalar(
            select(agent.AgentCheckpointHit)
            .where(agent.AgentCheckpointHit.hitl_request_id == request_id)
            .with_for_update()
        )
        if run is None or hit is None or hit.resolved_at is not None:
            return
        if run.status != "waiting_human":
            return
        owner = await session.get(agent.AgentDef, run.agent_id)
        assert owner is not None
        principal = run.initiated_by or owner.account_user_id
        if timer == "reminder":
            # An event, not a sentence: the screen keeps showing what the run waits for.
            run.narrative = [*(run.narrative or []), {"event": "reminder", "at": now.isoformat()}]
            title = f"Nhắc: {owner.name} đang chờ bạn duyệt"
            body = "Lượt chạy đang chờ quyết định của bạn trong mục Chờ bạn của chuông thông báo."
            kind, link = "hitl", "/home?inbox=open"
        else:
            message = (
                "Không ai duyệt trong 7 ngày nên lượt chạy tự huỷ; ngữ cảnh của lượt mở lại được "
                "trong 30 ngày."
            )
            hit.resolved_at, hit.outcome = now, "expired"
            run.status, run.stop_reason, run.error = "cancelled", "waiting_timeout", message
            run.finished_at = now
            run.narrative = _told(run.narrative, message, "done", now)
            session.add(status_event(run, "waiting_human"))
            title, body = f"{owner.name}: lượt chạy tự huỷ vì không ai duyệt", message
            kind, link = "alert", f"/agents/run/{run.id}"
        org, space, owner_id = run.org_id, run.data_space_id, owner.owner_user_id
    await _tell(
        org,
        principal,
        [owner_id],
        kind=kind,
        title=title,
        body=body,
        link=link,
        data_space_id=space,
        source_ref=event.aggregate_id,
    )


HANDLERS: dict[str, Handler] = {EVENT_TYPE: execute, TIMER: on_timer}
