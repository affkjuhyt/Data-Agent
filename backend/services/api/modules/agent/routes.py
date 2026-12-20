"""API-05 Agent group (P13, UC-13-01..08): agents, configurations, triggers, deployments, runs and
memories, as tab 4 A3 describes them.

Runs are executed by worker-agent: the endpoints that start, pause, resume, cancel or re-plan a
run record the request, check the state machine and write `run.status_changed` (tab 1 §9.3) to
agent.outbox in the same transaction; the worker acts on the event at the next step boundary.
Writes that belong to another schema (the agent's org.app_user account, the approval request in
inbox, the eval run, the new qa.plan version) are events too (D1.2).
"""

from __future__ import annotations

import datetime
import decimal
import re
import uuid
from collections.abc import AsyncIterator, Iterable
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Path, Query, Request, Response
from sqlalchemy import Select, String, cast, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from libs import cron
from libs.dataagent_db import uuid7
from libs.dataagent_db.models import agent, catalog, context, org, qa
from services.api.catalogue import endpoint
from services.api.kernel.auth import CurrentDataSpace, CurrentPrincipal, Principal
from services.api.kernel.db import transaction
from services.api.kernel.etag import still_current
from services.api.kernel.pagination import (
    Order,
    Page,
    PageRequest,
    keyset,
    next_page,
    order_by,
    page_request,
)
from services.api.kernel.problems import FieldError, Problem
from services.api.kernel.sse import Event, event_stream, last_event_id
from services.api.modules.agent import rules
from services.api.modules.agent.display import permission_text, runs_window, trigger_text
from services.api.modules.agent.public import spent_this_month
from services.api.modules.agent.schemas import (
    AgentCopy,
    AgentCreate,
    AgentCreated,
    AgentKind,
    AgentLock,
    AgentPatch,
    AgentRetire,
    AgentSummary,
    AgentView,
    BusinessNoteCreate,
    ConfigCreate,
    ConfigDraft,
    ConfigView,
    DeploymentCreate,
    DeploymentPatch,
    DeploymentRollback,
    DeploymentStatus,
    DeploymentView,
    DraftRequest,
    EvalRunCreate,
    MemoryCreate,
    MemoryKind,
    MemoryPatch,
    MemoryScope,
    MemoryStatus,
    MemoryView,
    PlanPut,
    PlanView,
    RunAccepted,
    RunCancel,
    RunStatus,
    RunSummary,
    RunsWindow,
    RunView,
    StepView,
    ToolIn,
    ToolView,
    TrialRunCreate,
    TriggersPut,
    TriggerView,
)
from services.api.modules.audit import append
from services.api.modules.org.public import open_agent_account

router = APIRouter()
# The trigger_ref of an Ask turn's run (worker_agent/turn_trace.py).
QUESTION_TRIGGER = "question:"
ROLE = "svc_agent"
POLL_AFTER_MS = 1_000

AgentId = Annotated[uuid.UUID, Path(alias="id")]

# The bodies whose fields are all optional may be left out; these stand in for them.
_NO_TRIAL = TrialRunCreate()
_NO_EVAL = EvalRunCreate()
_NO_CANCEL = RunCancel()


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def _emit(
    session: AsyncSession,
    principal: Principal,
    table: str,
    row_id: uuid.UUID,
    event_type: str,
    **payload: Any,
) -> None:
    """One agent.outbox row in the caller's transaction (D1 rule 8): ids and states only."""
    session.add(
        agent.Outbox(
            id=uuid7(),
            org_id=principal.org_id,
            aggregate_type=table,
            aggregate_id=row_id,
            event_type=event_type,
            payload={
                k: str(v) if isinstance(v, uuid.UUID | datetime.date) else v
                for k, v in payload.items()
            },
        )
    )


async def _agent(
    session: AsyncSession,
    agent_id: uuid.UUID,
    principal: Principal,
    data_space: uuid.UUID,
    *,
    lock: bool = False,
) -> agent.AgentDef:
    query = select(agent.AgentDef).where(
        agent.AgentDef.id == agent_id,
        agent.AgentDef.org_id == principal.org_id,
        agent.AgentDef.data_space_id == data_space,
        agent.AgentDef.deleted_at.is_(None),
    )
    row = await session.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise Problem(404, "not_found", "Agent not found.")
    return row


async def _is_steward(session: AsyncSession, principal: Principal, data_space: uuid.UUID) -> bool:
    """The person in charge of the Data Space: its steward or the backup steward (org, read-only)."""
    row = (
        await session.execute(
            select(org.DataSpace.steward_id, org.DataSpace.backup_steward_id).where(
                org.DataSpace.id == data_space, org.DataSpace.org_id == principal.org_id
            )
        )
    ).first()
    return row is not None and principal.user_id in (row[0], row[1])


async def _owned_agent(
    session: AsyncSession, agent_id: uuid.UUID, principal: Principal, data_space: uuid.UUID
) -> agent.AgentDef:
    """An agent the caller may change: BR-147 makes its owner answerable for it, and the Data Space
    steward decides for it (UC-13-01); create_agent alone does not open someone else's agent."""
    row = await _agent(session, agent_id, principal, data_space, lock=True)
    await _require_owner(session, row, principal, data_space)
    return row


async def _require_owner(
    session: AsyncSession, row: agent.AgentDef, principal: Principal, data_space: uuid.UUID
) -> None:
    if row.owner_user_id != principal.user_id and not await _is_steward(
        session, principal, data_space
    ):
        raise Problem(
            403,
            "forbidden",
            "Only the agent owner or the Data Space steward can change this agent.",
        )


# An Ask turn's run (trigger_ref "question:<id>", worker turn_trace.py) carries the question's
# reading and SQL in its steps: only the person who asked reads it, as only they read /steps.
ASK_TURN = "question:"


def _visible_run(principal: Principal) -> Any:
    return or_(
        agent.AgentRun.trigger_ref.is_(None),
        ~agent.AgentRun.trigger_ref.startswith(ASK_TURN),
        agent.AgentRun.initiated_by == principal.user_id,
    )


async def _run(
    session: AsyncSession,
    run_id: uuid.UUID,
    principal: Principal,
    data_space: uuid.UUID,
    *,
    lock: bool = False,
) -> agent.AgentRun:
    query = select(agent.AgentRun).where(
        agent.AgentRun.id == run_id,
        agent.AgentRun.org_id == principal.org_id,
        agent.AgentRun.data_space_id == data_space,
        _visible_run(principal),
    )
    row = await session.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise Problem(404, "not_found", "Agent run not found.")
    return row


async def _config(
    session: AsyncSession, agent_id: uuid.UUID, version: int | None
) -> agent.AgentConfig | None:
    query = select(agent.AgentConfig).where(agent.AgentConfig.agent_id == agent_id)
    if version is not None:
        query = query.where(agent.AgentConfig.version == version)
    row: agent.AgentConfig | None = await session.scalar(
        query.order_by(agent.AgentConfig.version.desc()).limit(1)
    )
    return row


async def _config_view(session: AsyncSession, row: agent.AgentConfig) -> ConfigView:
    tools = (
        await session.scalars(
            select(agent.AgentTool)
            .where(agent.AgentTool.agent_config_id == row.id)
            .order_by(agent.AgentTool.tool)
        )
    ).all()
    view = ConfigView.model_validate(row)
    view.tools = [ToolView.model_validate(t) for t in tools]
    return view


_SCOPE_KEYS = ("metrics", "tables", "sources")


async def _check_scope(session: AsyncSession, owner: agent.AgentDef, body: ConfigCreate) -> None:
    """What the config lets the agent read lives in the agent's own Data Space (R1-11): its
    metrics (code or id), tables (schema.table or id), sources (name or id) and skills (the
    space's, the organisation's, or the owner's own). The worker narrows a run to them."""
    space = owner.data_space_id
    unknown_keys = set(body.data_scope) - set(_SCOPE_KEYS)
    if unknown_keys:
        raise Problem(
            422,
            "validation_failed",
            f"data_scope takes {', '.join(_SCOPE_KEYS)}; not {', '.join(sorted(unknown_keys))}.",
        )
    targets = {
        "metrics": (
            context.Metric.data_space_id,
            (context.Metric.code, cast(context.Metric.id, String)),
            context.Metric.status != "retired",
        ),
        "tables": (
            catalog.Dataset.data_space_id,
            (
                catalog.Dataset.schema_name + "." + catalog.Dataset.table_name,
                cast(catalog.Dataset.id, String),
            ),
            catalog.Dataset.deleted_at.is_(None),
        ),
        "sources": (
            catalog.Source.data_space_id,
            (catalog.Source.name, cast(catalog.Source.id, String)),
            catalog.Source.deleted_at.is_(None),
        ),
    }
    for key, (in_space, names, live) in targets.items():
        wanted = body.data_scope.get(key) or []
        if not isinstance(wanted, list) or not all(isinstance(v, str) for v in wanted):
            raise Problem(422, "validation_failed", f"data_scope.{key} is a list of names.")
        if not wanted:
            continue
        found: set[str] = set()
        for name in names:
            found |= set(
                (
                    await session.scalars(
                        select(name).where(in_space == space, live, name.in_(wanted))
                    )
                ).all()
            )
        missing = sorted(set(wanted) - found)
        if missing:
            raise Problem(
                422,
                "validation_failed",
                f"data_scope.{key} names what the agent's Data Space does not have: "
                f"{', '.join(missing)}.",
            )
    if body.skill_ids:
        # Imported here: templates.py imports this module for the agent helpers.
        from services.api.modules.agent.templates import visible_skills

        kept = await visible_skills(session, body.skill_ids, space, owner.owner_user_id)
        if set(body.skill_ids) - set(kept):
            raise Problem(
                422,
                "validation_failed",
                "skill_ids names a skill outside the agent's Data Space.",
            )


async def _add_config(
    session: AsyncSession,
    principal: Principal,
    owner: agent.AgentDef,
    body: ConfigCreate,
) -> agent.AgentConfig:
    """BR-69: every save is a new version; the caller holds the agent row locked, so two saves
    cannot take the same number."""
    rules.check_limits(body.limits)
    rules.check_tools(body.autonomy, [t.model_dump() for t in body.tools])
    await _check_scope(session, owner, body)
    version = (
        int(
            await session.scalar(
                select(func.coalesce(func.max(agent.AgentConfig.version), 0)).where(
                    agent.AgentConfig.agent_id == owner.id
                )
            )
        )
        + 1
    )
    row = agent.AgentConfig(
        id=uuid7(),
        org_id=principal.org_id,
        agent_id=owner.id,
        version=version,
        **body.model_dump(exclude={"tools"}),
    )
    session.add(row)
    await session.flush()
    session.add_all(
        agent.AgentTool(
            id=uuid7(), org_id=principal.org_id, agent_config_id=row.id, **t.model_dump()
        )
        for t in body.tools
    )
    # A draft agent serves its newest version; one already running moves to a new version only
    # through a deployment (UC-13-02 step 4, AC-13-02-01).
    if owner.status in ("draft", "testing"):
        owner.current_config_version = version
    await session.flush()
    await session.refresh(row)
    _emit(
        session,
        principal,
        "agent_config",
        row.id,
        "agent_config.created",
        agent_id=owner.id,
        config_version=version,
        status=row.status,
    )
    return row


async def _active_deployment(
    session: AsyncSession, agent_id: uuid.UUID
) -> agent.AgentDeployment | None:
    row: agent.AgentDeployment | None = await session.scalar(
        select(agent.AgentDeployment).where(
            agent.AgentDeployment.agent_id == agent_id,
            agent.AgentDeployment.status.in_(("pending_approval", "rolling")),
        )
    )
    return row


def _deployment_view(row: agent.AgentDeployment, agent_name: str) -> DeploymentView:
    fields = DeploymentView.model_fields.keys() - {"agent_name"}
    return DeploymentView.model_validate(
        {name: getattr(row, name) for name in fields} | {"agent_name": agent_name}
    )


async def _agent_view(
    session: AsyncSession, row: agent.AgentDef, principal: Principal
) -> AgentView:
    view = AgentView.model_validate(row)
    counts = await _run_counts(session, [row.id])
    view.active_runs, view.waiting_runs = counts.get(row.id, (0, 0))
    if row.current_config_version is not None:
        current = await _config(session, row.id, row.current_config_version)
        view.current_config = await _config_view(session, current) if current else None
    deployment = await _active_deployment(session, row.id)
    view.active_deployment = _deployment_view(deployment, row.name) if deployment else None
    triggers = await session.scalars(
        select(agent.AgentTrigger)
        .where(agent.AgentTrigger.agent_id == row.id)
        .order_by(agent.AgentTrigger.created_at, agent.AgentTrigger.id)
    )
    now = _now()
    view.triggers = [_trigger_view(t, now) for t in triggers]
    await _screen_agents(session, [view], principal)
    return view


_RUNNING = ("queued", "planning", "running")


async def _run_counts(
    session: AsyncSession, agent_ids: list[uuid.UUID]
) -> dict[uuid.UUID, tuple[int, int]]:
    """Per agent: runs in progress and runs waiting for a person (A3 of GET /v1/agents)."""
    rows = (
        await session.execute(
            select(
                agent.AgentRun.agent_id,
                func.count().filter(agent.AgentRun.status.in_(_RUNNING)),
                func.count().filter(agent.AgentRun.status == "waiting_human"),
            )
            .where(agent.AgentRun.agent_id.in_(agent_ids))
            .group_by(agent.AgentRun.agent_id)
        )
    ).all()
    return {r[0]: (int(r[1]), int(r[2])) for r in rows}


async def _screen_agents(
    session: AsyncSession, items: list[AgentSummary], principal: Principal
) -> None:
    """Goal, trigger, permission, the last 7 days and whether the viewer manages the agent, from
    the rows the team table names."""
    if not items:
        return
    ids = [item.id for item in items]
    configs = (
        await session.execute(
            select(
                agent.AgentConfig.agent_id,
                agent.AgentConfig.version,
                agent.AgentConfig.goal,
                agent.AgentConfig.id,
            ).where(agent.AgentConfig.agent_id.in_(ids))
        )
    ).all()
    by_version = {(row.agent_id, row.version): row for row in configs}
    config_ids = [
        by_version[(item.id, item.current_config_version)].id
        for item in items
        if item.current_config_version is not None
        and (item.id, item.current_config_version) in by_version
    ]
    levels: dict[uuid.UUID, list[str]] = {}
    if config_ids:
        for config_id, level in (
            await session.execute(
                select(agent.AgentTool.agent_config_id, agent.AgentTool.permission_level).where(
                    agent.AgentTool.agent_config_id.in_(config_ids)
                )
            )
        ).all():
            levels.setdefault(config_id, []).append(level)
    triggers: dict[uuid.UUID, list[tuple[str, str | None, str | None]]] = {}
    for agent_id, kind, schedule, event_type in (
        await session.execute(
            select(
                agent.AgentTrigger.agent_id,
                agent.AgentTrigger.kind,
                agent.AgentTrigger.cron,
                agent.AgentTrigger.event_type,
            ).where(
                agent.AgentTrigger.agent_id.in_(ids),
                agent.AgentTrigger.enabled.is_(True),
            )
        )
    ).all():
        triggers.setdefault(agent_id, []).append((kind, schedule, event_type))
    since = _now() - datetime.timedelta(days=7)
    recent = (
        await session.execute(
            select(agent.AgentRun.agent_id, agent.AgentRun.id, agent.AgentRun.status).where(
                agent.AgentRun.agent_id.in_(ids),
                agent.AgentRun.is_test.is_(False),
                agent.AgentRun.created_at >= since,
            )
        )
    ).all()
    stopped: set[uuid.UUID] = set()
    run_ids = [row.id for row in recent]
    if run_ids:
        stopped = set(
            (
                await session.scalars(
                    select(agent.AgentCheckpointHit.run_id).where(
                        agent.AgentCheckpointHit.run_id.in_(run_ids)
                    )
                )
            ).all()
        )
    window: dict[uuid.UUID, list[tuple[uuid.UUID, str]]] = {}
    for agent_id, run_id, status in recent:
        window.setdefault(agent_id, []).append((run_id, status))
    live = {
        row.agent_id: row.id
        for row in (
            await session.scalars(
                select(agent.AgentDeployment).where(
                    agent.AgentDeployment.agent_id.in_(ids),
                    agent.AgentDeployment.status.in_(("pending_approval", "rolling")),
                )
            )
        ).all()
    }
    spent = await spent_this_month(session, ids)
    steward_of = {
        space_id
        for space_id, steward_id, backup_id in (
            await session.execute(
                select(
                    org.DataSpace.id, org.DataSpace.steward_id, org.DataSpace.backup_steward_id
                ).where(
                    org.DataSpace.id.in_({item.data_space_id for item in items}),
                    org.DataSpace.org_id == principal.org_id,
                )
            )
        ).tuples()
        if principal.user_id in (steward_id, backup_id)
    }
    last_status = dict(
        (
            await session.execute(
                select(agent.AgentRun.agent_id, agent.AgentRun.status)
                .where(agent.AgentRun.agent_id.in_(ids), agent.AgentRun.is_test.is_(False))
                .distinct(agent.AgentRun.agent_id)
                .order_by(agent.AgentRun.agent_id, agent.AgentRun.created_at.desc())
            )
        )
        .tuples()
        .all()
    )
    for item in items:
        current = (
            by_version.get((item.id, item.current_config_version))
            if item.current_config_version is not None
            else None
        )
        item.goal = current.goal if current else None
        item.permission_text = permission_text(levels.get(current.id, []) if current else [])
        item.trigger_text = trigger_text(triggers.get(item.id, []))
        rows = window.get(item.id, [])
        counted = runs_window(
            len(rows),
            sum(1 for run_id, status in rows if status == "waiting_human" or run_id in stopped),
            sum(1 for _, status in rows if status == "failed"),
        )
        item.runs_7d = RunsWindow.model_validate(counted) if counted else None
        item.active_deployment_id = live.get(item.id)
        item.spent_this_month = spent.get(item.id, decimal.Decimal(0))
        item.last_run_status = last_status.get(item.id)
        item.can_manage = (
            item.owner_user_id == principal.user_id or item.data_space_id in steward_of
        )


async def _screen_runs(session: AsyncSession, items: list[RunSummary]) -> None:
    """The run's title is the goal of the config it used; hitl_count is its checkpoint hits."""
    if not items:
        return
    agent_ids = {item.agent_id for item in items}
    goals = {
        (row.agent_id, row.version): row.goal
        for row in (
            await session.execute(
                select(
                    agent.AgentConfig.agent_id, agent.AgentConfig.version, agent.AgentConfig.goal
                ).where(agent.AgentConfig.agent_id.in_(agent_ids))
            )
        ).all()
    }
    hitl: dict[uuid.UUID, int] = {}
    for row in (
        await session.execute(
            select(agent.AgentCheckpointHit.run_id, func.count())
            .where(agent.AgentCheckpointHit.run_id.in_([item.id for item in items]))
            .group_by(agent.AgentCheckpointHit.run_id)
        )
    ).all():
        hitl[row[0]] = int(row[1])
    for item in items:
        item.title = goals.get((item.agent_id, item.config_version))
        item.hitl_count = hitl.get(item.id, 0)


def _accepted(response: Response, location: str, row_id: uuid.UUID, status: str) -> RunAccepted:
    response.headers["Location"] = location
    return RunAccepted(id=row_id, status=status, poll_after_ms=POLL_AFTER_MS)


# ---------------------------------------------------------------- agents (UC-13-01)


@router.get(
    "/v1/agents",
    response_model=Page[AgentSummary],
    **endpoint("GET", "/v1/agents", operation_id="listAgents"),
)
async def list_agents(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: Annotated[PageRequest, Depends(page_request)],
    order: Annotated[
        Order,
        Depends(
            order_by(
                "created_at",
                "updated_at",
                "name",
                "code",
                "kind",
                "status",
                default="created_at desc",
            )
        ),
    ],
    status: Annotated[str | None, Query(max_length=50)] = None,
    kind: Annotated[AgentKind | None, Query()] = None,
    owner: Annotated[uuid.UUID | None, Query()] = None,
) -> Page[AgentSummary]:
    query = select(agent.AgentDef).where(
        agent.AgentDef.org_id == principal.org_id,
        agent.AgentDef.data_space_id == data_space,
        agent.AgentDef.deleted_at.is_(None),
    )
    if status:
        query = query.where(agent.AgentDef.status == status)
    if kind:
        query = query.where(agent.AgentDef.kind == kind)
    if owner:
        query = query.where(agent.AgentDef.owner_user_id == owner)
    query = keyset(
        query,
        columns={
            "created_at": agent.AgentDef.created_at,
            "updated_at": agent.AgentDef.updated_at,
            "name": agent.AgentDef.name,
            "code": agent.AgentDef.code,
            "kind": agent.AgentDef.kind,
            "status": agent.AgentDef.status,
        },
        tiebreak=agent.AgentDef.id,
        order=order,
        page=page,
    )
    async with transaction(ROLE, principal) as session:
        served, token = next_page(
            list((await session.scalars(query)).all()), order=order, page=page
        )
        items = [AgentSummary.model_validate(r) for r in served]
        counts = await _run_counts(session, [r.id for r in served])
        for item in items:
            item.active_runs, item.waiting_runs = counts.get(item.id, (0, 0))
        await _screen_agents(session, items, principal)
    return Page(items=items, next_page_token=token)


_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n")


@router.post(
    "/v1/agents:draft-from-text",
    response_model=ConfigDraft,
    **endpoint("POST", "/v1/agents:draft-from-text", operation_id="draftAgentFromText"),
)
async def draft_agent(
    body: DraftRequest, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> ConfigDraft:
    """A proposal to edit, nothing saved (UC-13-01 step 2). The model-written proposal (scope,
    skills, clarifying questions of E1) belongs to Agent runtime; until it serves this, the draft
    is the safe skeleton: the description's first sentence as goal, read-only tools, approval
    before any write and the BR-170 ceilings."""
    # Imported here: templates.py imports this module for the agent helpers.
    from services.api.modules.agent.templates import instantiate

    if body.template_ref is not None:
        async with transaction(ROLE, principal) as session:
            instance = await instantiate(
                session, principal, body.template_ref, data_space, principal.user_id, None
            )
        return ConfigDraft(
            **instance.config.model_dump(exclude={"change_note"}),
            template_ref=body.template_ref,
            out_of_scope=instance.skipped_skills,
        )
    goal = _SENTENCE_END.split(body.description.strip(), maxsplit=1)[0][:500]
    return ConfigDraft(
        goal=goal,
        data_scope={},
        skill_ids=[],
        autonomy="propose_approve",
        checkpoints=["before_write_derived", "send_external"],
        denied_actions=["modify_source_data", "send_external"],
        limits=dict(rules.LIMIT_CEILINGS),
        model_by_task={},
        tools=[ToolIn(tool="query", permission_level="read")],
        template_ref=None,
        out_of_scope=[],
    )


@router.post(
    "/v1/agents",
    status_code=201,
    response_model=AgentCreated,
    **endpoint("POST", "/v1/agents", operation_id="createAgent"),
)
async def create_agent(
    body: AgentCreate, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> AgentCreated:
    # Imported here: templates.py imports this module for the agent helpers.
    from services.api.modules.agent.templates import count_use, instantiate

    async with transaction(ROLE, principal) as session:
        instance = None
        if body.template_ref is not None:
            instance = await instantiate(
                session, principal, body.template_ref, data_space, principal.user_id, body.kind
            )
        row = agent.AgentDef(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=data_space,
            code=body.code,
            name=body.name,
            kind=body.kind,
            # BR-147: the owner is always the real person who creates the agent.
            owner_user_id=principal.user_id,
            # The agent's own account (org.app_user kind = agent) is org's to create: the id is
            # reserved here and org.public.open_agent_account creates it once the agent is.
            account_user_id=uuid7(),
            template_ref=body.template_ref,
            monthly_budget=body.monthly_budget,
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(row)
        await session.flush()
        await session.refresh(row)
        config = body.config or (instance.config if instance else None)
        if config is not None:
            await _add_config(session, principal, row, config)
        if instance is not None:
            await count_use(session, instance.template)
        # code and name label the account org creates; they are not free text.
        _emit(
            session,
            principal,
            "agent_def",
            row.id,
            "agent.created",
            agent_id=row.id,
            account_user_id=row.account_user_id,
            owner_user_id=row.owner_user_id,
            data_space_id=data_space,
            code=row.code,
            name=row.name,
            status=row.status,
        )
        await session.flush()
        skipped = instance.skipped_skills if instance and body.config is None else []
        created = AgentCreated(
            **(await _agent_view(session, row, principal)).model_dump(), skipped_skills=skipped
        )
    # After the commit: a refused agent (a code already taken) leaves no account behind.
    await open_agent_account(
        principal,
        account_id=row.account_user_id,
        agent_id=row.id,
        data_space_id=data_space,
        code=row.code,
        name=row.name,
    )
    return created


@router.post(
    "/v1/agents/{id}:copy",
    status_code=201,
    response_model=AgentCreated,
    **endpoint("POST", "/v1/agents/{id}:copy", operation_id="copyAgent"),
)
async def copy_agent(
    agent_id: AgentId, body: AgentCopy, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> AgentCreated:
    """A draft of the serving version for the person copying; triggers, memory, budget and runs
    stay with the source."""
    # Imported here: templates.py imports this module for the agent helpers.
    from services.api.modules.agent.templates import skill_names, visible_skills

    async with transaction(ROLE, principal) as session:
        source = await _agent(session, agent_id, principal, data_space)
        serving = await _serving_config(session, source, None)
        tools = (
            await session.scalars(
                select(agent.AgentTool)
                .where(agent.AgentTool.agent_config_id == serving.id)
                .order_by(agent.AgentTool.tool)
            )
        ).all()
        kept = await visible_skills(session, serving.skill_ids, data_space, principal.user_id)
        dropped = [i for i in serving.skill_ids if i not in set(kept)]
        names = await skill_names(session, dropped)
        row = agent.AgentDef(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=data_space,
            code=body.code,
            name=body.name,
            kind=source.kind,
            owner_user_id=principal.user_id,
            account_user_id=uuid7(),
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(row)
        await session.flush()
        await session.refresh(row)
        await _add_config(
            session,
            principal,
            row,
            ConfigCreate.model_validate(
                {
                    "goal": serving.goal,
                    "data_scope": serving.data_scope or {},
                    "skill_ids": kept,
                    "autonomy": serving.autonomy,
                    "checkpoints": serving.checkpoints,
                    "denied_actions": serving.denied_actions,
                    "limits": serving.limits,
                    "model_by_task": serving.model_by_task,
                    "tools": [
                        {
                            "tool": t.tool,
                            "permission_level": t.permission_level,
                            "requires_checkpoint": t.requires_checkpoint,
                            "allowed_targets": t.allowed_targets,
                        }
                        for t in tools
                    ],
                }
            ),
        )
        _emit(
            session,
            principal,
            "agent_def",
            row.id,
            "agent.copied",
            agent_id=row.id,
            from_agent_id=source.id,
            account_user_id=row.account_user_id,
            owner_user_id=row.owner_user_id,
            data_space_id=data_space,
            code=row.code,
            name=row.name,
            status=row.status,
        )
        await session.flush()
        created = AgentCreated(
            **(await _agent_view(session, row, principal)).model_dump(),
            skipped_skills=[names.get(i, str(i)) for i in dropped],
        )
        await append(
            principal.org_id,
            actor_kind="user",
            actor_id=principal.user_id,
            data_space_id=data_space,
            action="agent.copied",
            object_kind="agent",
            object_id=row.id,
            after={"code": row.code, "from_agent_id": str(source.id)},
        )
    await open_agent_account(
        principal,
        account_id=row.account_user_id,
        agent_id=row.id,
        data_space_id=data_space,
        code=row.code,
        name=row.name,
    )
    return created


@router.get(
    "/v1/agents/{id}",
    response_model=AgentView,
    **endpoint("GET", "/v1/agents/{id}", operation_id="getAgent"),
)
async def get_agent(
    agent_id: AgentId, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> AgentView:
    async with transaction(ROLE, principal) as session:
        return await _agent_view(
            session, await _agent(session, agent_id, principal, data_space), principal
        )


@router.patch(
    "/v1/agents/{id}",
    response_model=AgentView,
    **endpoint("PATCH", "/v1/agents/{id}", operation_id="patchAgent"),
)
async def patch_agent(
    agent_id: AgentId,
    body: AgentPatch,
    request: Request,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> AgentView:
    async with transaction(ROLE, principal) as session:
        owner = await _owned_agent(session, agent_id, principal, data_space)
        still_current(request, owner.updated_at)
        if body.name is not None:
            owner.name = body.name
        if "monthly_budget" in body.model_fields_set:
            owner.monthly_budget = body.monthly_budget
        owner.updated_at, owner.updated_by = _now(), principal.user_id
        await session.flush()
        _emit(
            session,
            principal,
            "agent_def",
            owner.id,
            "agent.updated",
            agent_id=owner.id,
            name=owner.name,
            monthly_budget=None if owner.monthly_budget is None else str(owner.monthly_budget),
        )
        await session.refresh(owner)
        return await _agent_view(session, owner, principal)


# ---------------------------------------------------------------- configs (UC-13-02)


@router.get(
    "/v1/agents/{id}/configs",
    response_model=Page[ConfigView],
    **endpoint("GET", "/v1/agents/{id}/configs", operation_id="listAgentConfigs"),
)
async def list_configs(
    agent_id: AgentId,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: Annotated[PageRequest, Depends(page_request)],
    order: Annotated[
        Order,
        Depends(order_by("created_at", "version", "status", default="created_at desc")),
    ],
) -> Page[ConfigView]:
    query = keyset(
        select(agent.AgentConfig).where(agent.AgentConfig.agent_id == agent_id),
        columns={
            "created_at": agent.AgentConfig.created_at,
            "version": agent.AgentConfig.version,
            "status": agent.AgentConfig.status,
        },
        tiebreak=agent.AgentConfig.id,
        order=order,
        page=page,
    )
    async with transaction(ROLE, principal) as session:
        await _agent(session, agent_id, principal, data_space)
        rows, token = next_page(list((await session.scalars(query)).all()), order=order, page=page)
        items = [await _config_view(session, r) for r in rows]
    return Page(items=items, next_page_token=token)


@router.post(
    "/v1/agents/{id}/configs",
    status_code=201,
    response_model=ConfigView,
    **endpoint("POST", "/v1/agents/{id}/configs", operation_id="createAgentConfig"),
)
async def create_config(
    body: ConfigCreate, agent_id: AgentId, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> ConfigView:
    async with transaction(ROLE, principal) as session:
        owner = await _owned_agent(session, agent_id, principal, data_space)
        if owner.status == "retired":
            raise Problem(409, "invalid_state", "A retired agent takes no new configuration.")
        row = await _add_config(session, principal, owner, body)
        return await _config_view(session, row)


# ---------------------------------------------------------------- triggers (UC-13-03)


def _trigger_view(row: agent.AgentTrigger, now: datetime.datetime) -> TriggerView:
    view = TriggerView.model_validate(row)
    if row.kind == "schedule" and row.cron:
        # UC-13-03 step 3: the next five fire times, in UTC.
        view.next_runs = cron.next_runs(row.cron, now, 5)
        fires = cron.fires_per_day(row.cron)
        if fires > rules.DAILY_FIRE_WARNING:
            view.warning = (
                f"Fires up to {fires} times a day; check the monthly budget (UC-13-03 E1)."
            )
    return view


@router.put(
    "/v1/agents/{id}/triggers",
    response_model=Page[TriggerView],
    **endpoint("PUT", "/v1/agents/{id}/triggers", operation_id="setAgentTriggers"),
)
async def set_triggers(
    body: TriggersPut, agent_id: AgentId, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> Page[TriggerView]:
    for i, trigger in enumerate(body.triggers):
        if trigger.cron is None:
            continue
        try:
            cron.check(trigger.cron)
        except cron.CronError as exc:
            raise Problem(
                422,
                "validation_failed",
                "cron is not a five-field cron expression.",
                errors=[
                    FieldError(field=f"triggers.{i}.cron", code="invalid", message="Bad cron.")
                ],
            ) from exc
    async with transaction(ROLE, principal) as session:
        owner = await _owned_agent(session, agent_id, principal, data_space)
        if owner.status == "retired":
            raise Problem(409, "invalid_state", "A retired agent takes no triggers.")
        called = {
            str(t.condition["agent_id"])
            for t in body.triggers
            if t.kind == "agent_call" and t.condition.get("agent_id") is not None
        }
        # FOR SHARE orders this against :retire of a called agent, which locks it FOR UPDATE.
        in_scope = (
            select(agent.AgentDef.code, agent.AgentDef.status)
            .where(
                cast(agent.AgentDef.id, String).in_(called),
                agent.AgentDef.org_id == principal.org_id,
                agent.AgentDef.data_space_id == data_space,
                agent.AgentDef.deleted_at.is_(None),
            )
            .order_by(agent.AgentDef.id)
            .with_for_update(read=True)
        )
        targets = (await session.execute(in_scope)).tuples().all()
        # Unknown and out of this Data Space read alike, so the answer says nothing about either.
        if len(targets) < len(called):
            raise Problem(
                422,
                "validation_failed",
                "An agent_call trigger names no agent of this Data Space.",
                errors=[
                    FieldError(
                        field="triggers.condition.agent_id",
                        code="not_found",
                        message="No such agent.",
                    )
                ],
            )
        retired = [code for code, status in targets if status == "retired"]
        if retired:
            raise Problem(
                409, "invalid_state", f"Retired agents cannot be called: {', '.join(retired)}."
            )
        # PUT replaces the whole set; the trigger worker re-registers schedules and consumers
        # from the event.
        await session.execute(
            delete(agent.AgentTrigger).where(agent.AgentTrigger.agent_id == owner.id)
        )
        rows = [
            agent.AgentTrigger(
                id=uuid7(),
                org_id=principal.org_id,
                agent_id=owner.id,
                created_by=principal.user_id,
                updated_by=principal.user_id,
                **t.model_dump(),
            )
            for t in body.triggers
        ]
        session.add_all(rows)
        await session.flush()
        for row in rows:
            await session.refresh(row)
        _emit(
            session,
            principal,
            "agent_def",
            owner.id,
            "agent_trigger.replaced",
            agent_id=owner.id,
            trigger_ids=[str(r.id) for r in rows],
            kinds=[r.kind for r in rows],
        )
        now = _now()
        return Page(items=[_trigger_view(r, now) for r in rows])


# ---------------------------------------------------------------- test and eval runs (UC-13-04)


async def _serving_config(
    session: AsyncSession, owner: agent.AgentDef, version: int | None
) -> agent.AgentConfig:
    if owner.status == "retired":
        raise Problem(409, "invalid_state", "The agent is retired.")
    wanted = version if version is not None else owner.current_config_version
    row = await _config(session, owner.id, wanted)
    if row is None and version is not None:
        raise Problem(
            422,
            "validation_failed",
            f"The agent has no configuration version {version}.",
            errors=[
                FieldError(field="config_version", code="not_found", message="No such version.")
            ],
        )
    if row is None:
        raise Problem(409, "invalid_state", "The agent has no configuration yet.")
    return row


@router.post(
    "/v1/agents/{id}/test-runs",
    status_code=202,
    response_model=RunAccepted,
    **endpoint("POST", "/v1/agents/{id}/test-runs", operation_id="createAgentTestRun"),
)
async def create_test_run(
    agent_id: AgentId,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    response: Response,
    # Both fields are optional, so is the body.
    body: Annotated[TrialRunCreate, Body()] = _NO_TRIAL,
) -> RunAccepted:
    async with transaction(ROLE, principal) as session:
        owner = await _owned_agent(session, agent_id, principal, data_space)
        config = await _serving_config(session, owner, body.config_version)
        blocking = await session.scalar(
            select(agent.AgentRun.id)
            .where(
                agent.AgentRun.agent_id == owner.id,
                agent.AgentRun.is_test.is_(True),
                agent.AgentRun.status.in_(rules.TRIAL_BLOCKING),
            )
            .limit(1)
        )
        if blocking:
            raise Problem(
                409,
                "invalid_state",
                "The agent already has a test run in progress.",
                errors=[FieldError(field="run_id", code="active_test_run", message=str(blocking))],
            )
        # is_test: worker-agent runs every write and send tool simulated (UC-13-04 step 1).
        run = agent.AgentRun(
            id=uuid7(),
            org_id=principal.org_id,
            agent_id=owner.id,
            config_version=config.version,
            data_space_id=data_space,
            trigger_kind="test",
            initiated_by=principal.user_id,
            is_test=True,
            goal=body.goal,
            as_of=body.as_of,
        )
        session.add(run)
        await session.flush()
        await session.refresh(run)
        _emit(
            session,
            principal,
            "agent_run",
            run.id,
            "run.status_changed",
            run_id=run.id,
            agent_id=owner.id,
            config_version=run.config_version,
            is_test=True,
            previous_status=None,
            status=run.status,
        )
        return _accepted(response, f"/v1/runs/{run.id}", run.id, run.status)


@router.post(
    "/v1/agents/{id}/eval-runs",
    status_code=202,
    response_model=RunAccepted,
    **endpoint("POST", "/v1/agents/{id}/eval-runs", operation_id="createAgentEvalRun"),
)
async def create_eval_run(
    agent_id: AgentId,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    response: Response,
    body: Annotated[EvalRunCreate, Body()] = _NO_EVAL,
) -> RunAccepted:
    async with transaction(ROLE, principal) as session:
        owner = await _owned_agent(session, agent_id, principal, data_space)
        config = await _serving_config(session, owner, body.config_version)
        # eval.eval_run is the eval module's: its id is reserved here, recorded on the config, and
        # eval creates and scores the run from the event.
        eval_run_id = uuid7()
        previous = config.status
        config.eval_run_id = eval_run_id
        if config.status == "draft":
            config.status = "testing"
        _emit(
            session,
            principal,
            "agent_config",
            config.id,
            "agent_config.eval_requested",
            agent_id=owner.id,
            config_version=config.version,
            eval_run_id=eval_run_id,
            # The eval worker answers the set's items as the one who asked for the run.
            requested_by=principal.user_id,
            previous_status=previous,
            status=config.status,
        )
        return _accepted(response, f"/v1/eval-runs/{eval_run_id}", eval_run_id, "queued")


# ---------------------------------------------------------------- deployments (UC-13-05)


async def _serve_version(session: AsyncSession, owner: agent.AgentDef, version: int) -> None:
    """New runs use `version`; runs already going keep theirs (BR-69, UC-13-05 E1)."""
    owner.current_config_version = version
    if owner.status in ("draft", "testing"):
        owner.status = "running"
    configs = (
        await session.scalars(
            select(agent.AgentConfig).where(agent.AgentConfig.agent_id == owner.id)
        )
    ).all()
    for config in configs:
        # "deployed" needs the eval run that passed it (CHECK); a version never evaluated is
        # served all the same, it just keeps its status.
        if config.version == version and config.eval_run_id is not None:
            config.status = "deployed"
        elif config.version != version and config.status == "deployed":
            config.status = "superseded"


async def _deployment(
    session: AsyncSession, deployment_id: uuid.UUID, principal: Principal, data_space: uuid.UUID
) -> tuple[agent.AgentDeployment, agent.AgentDef]:
    row = await session.scalar(
        select(agent.AgentDeployment)
        .where(
            agent.AgentDeployment.id == deployment_id,
            agent.AgentDeployment.org_id == principal.org_id,
        )
        .with_for_update()
    )
    if row is None:
        raise Problem(404, "not_found", "Deployment not found.")
    try:
        owner = await _agent(session, row.agent_id, principal, data_space, lock=True)
    except Problem as exc:
        raise Problem(404, "not_found", "Deployment not found.") from exc
    await _require_owner(session, owner, principal, data_space)
    return row, owner


@router.post(
    "/v1/agents/{id}/deployments",
    status_code=201,
    response_model=DeploymentView,
    **endpoint("POST", "/v1/agents/{id}/deployments", operation_id="createDeployment"),
)
async def create_deployment(
    body: DeploymentCreate,
    agent_id: AgentId,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> DeploymentView:
    async with transaction(ROLE, principal) as session:
        owner = await _owned_agent(session, agent_id, principal, data_space)
        if owner.status == "retired":
            raise Problem(409, "invalid_state", "The agent is retired.")
        config = await _config(session, owner.id, body.config_version)
        if config is None:
            raise Problem(
                422,
                "validation_failed",
                f"The agent has no configuration version {body.config_version}.",
                errors=[
                    FieldError(field="config_version", code="not_found", message="No such version.")
                ],
            )
        # UC-13-05 precondition: only a version that passed its eval set goes live.
        if config.status != "passed":
            raise Problem(
                409,
                "invalid_state",
                f"Configuration version {config.version} is {config.status}, not passed.",
            )
        # The partial unique index (one deployment in progress per agent) answers 409 conflict.
        row = agent.AgentDeployment(
            id=uuid7(),
            org_id=principal.org_id,
            agent_id=owner.id,
            config_version=config.version,
            previous_version=owner.current_config_version,
            traffic_pct=body.traffic_pct,
            gates={**rules.DEFAULT_GATES, **body.gates},
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(row)
        await session.flush()
        await session.refresh(row)
        # Inbox opens the approval request of UC-13-05 step 2 from this event.
        _emit(
            session,
            principal,
            "agent_deployment",
            row.id,
            "agent_deployment.created",
            deployment_id=row.id,
            agent_id=owner.id,
            config_version=row.config_version,
            previous_version=row.previous_version,
            traffic_pct=row.traffic_pct,
            status=row.status,
        )
        return _deployment_view(row, owner.name)


def _space_deployments(principal: Principal, data_space: uuid.UUID) -> Select[Any]:
    """The deployments of the agents GET /v1/agents lists, each with its agent's name."""
    return (
        select(agent.AgentDeployment, agent.AgentDef.name)
        .join(agent.AgentDef, agent.AgentDef.id == agent.AgentDeployment.agent_id)
        .where(
            agent.AgentDeployment.org_id == principal.org_id,
            agent.AgentDef.data_space_id == data_space,
            agent.AgentDef.deleted_at.is_(None),
        )
    )


@router.get(
    "/v1/deployments",
    response_model=Page[DeploymentView],
    **endpoint("GET", "/v1/deployments", operation_id="listDeployments"),
)
async def list_deployments(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: Annotated[PageRequest, Depends(page_request)],
    order: Annotated[
        Order,
        Depends(
            order_by("created_at", "updated_at", "finished_at", "status", default="created_at desc")
        ),
    ],
    agent_id: Annotated[uuid.UUID | None, Query()] = None,
    status: Annotated[DeploymentStatus | None, Query()] = None,
    finished_from: Annotated[datetime.datetime | None, Query()] = None,
) -> Page[DeploymentView]:
    deployment = agent.AgentDeployment
    query = _space_deployments(principal, data_space)
    if agent_id:
        query = query.where(deployment.agent_id == agent_id)
    if status:
        query = query.where(deployment.status == status)
    if finished_from:
        query = query.where(deployment.finished_at >= finished_from)
    if order.field == "finished_at":
        # Keyset paging cannot step over NULLs: an unfinished deployment has no place here.
        query = query.where(deployment.finished_at.is_not(None))
    query = keyset(
        query,
        columns={
            "created_at": deployment.created_at,
            "updated_at": deployment.updated_at,
            "finished_at": deployment.finished_at,
            "status": deployment.status,
        },
        tiebreak=deployment.id,
        order=order,
        page=page,
    )
    async with transaction(ROLE, principal) as session:
        found = (await session.execute(query)).tuples().all()
        rows, token = next_page([row for row, _ in found], order=order, page=page)
    names = {row.id: name for row, name in found}
    return Page(items=[_deployment_view(row, names[row.id]) for row in rows], next_page_token=token)


@router.get(
    "/v1/deployments/{id}",
    response_model=DeploymentView,
    **endpoint("GET", "/v1/deployments/{id}", operation_id="getDeployment"),
)
async def get_deployment(
    deployment_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> DeploymentView:
    query = _space_deployments(principal, data_space).where(
        agent.AgentDeployment.id == deployment_id
    )
    async with transaction(ROLE, principal) as session:
        found = (await session.execute(query)).tuples().first()
    if found is None:
        raise Problem(404, "not_found", "Deployment not found.")
    return _deployment_view(*found)


@router.patch(
    "/v1/deployments/{id}",
    response_model=DeploymentView,
    **endpoint("PATCH", "/v1/deployments/{id}", operation_id="patchDeployment"),
)
async def patch_deployment(
    body: DeploymentPatch,
    deployment_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> DeploymentView:
    async with transaction(ROLE, principal) as session:
        row, owner = await _deployment(session, deployment_id, principal, data_space)
        # Traffic moves only once the deployment is approved and rolling (UC-13-05 steps 3-4).
        if row.status != "rolling":
            raise Problem(
                409,
                "invalid_state",
                f"A deployment in status {row.status} takes no traffic change.",
            )
        previous = row.traffic_pct
        row.traffic_pct = body.traffic_pct
        row.updated_by, row.updated_at = principal.user_id, _now()
        if body.traffic_pct == 100:
            row.status, row.finished_at = "completed", _now()
            await _serve_version(session, owner, row.config_version)
            _emit(
                session,
                principal,
                "agent_deployment",
                row.id,
                "agent.deployed",
                deployment_id=row.id,
                agent_id=owner.id,
                config_version=row.config_version,
                previous_version=row.previous_version,
                status=row.status,
            )
        else:
            _emit(
                session,
                principal,
                "agent_deployment",
                row.id,
                "agent_deployment.traffic_changed",
                deployment_id=row.id,
                agent_id=owner.id,
                config_version=row.config_version,
                previous_traffic_pct=previous,
                traffic_pct=row.traffic_pct,
                status=row.status,
            )
        await session.flush()
        return _deployment_view(row, owner.name)


@router.post(
    "/v1/deployments/{id}:rollback",
    response_model=DeploymentView,
    **endpoint("POST", "/v1/deployments/{id}:rollback", operation_id="rollbackDeployment"),
)
async def rollback_deployment(
    body: DeploymentRollback,
    deployment_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> DeploymentView:
    async with transaction(ROLE, principal) as session:
        row, owner = await _deployment(session, deployment_id, principal, data_space)
        if row.status not in ("rolling", "completed"):
            raise Problem(
                409, "invalid_state", f"A deployment in status {row.status} cannot be rolled back."
            )
        serving = await session.scalar(
            select(agent.AgentDeployment.id)
            .where(
                agent.AgentDeployment.agent_id == owner.id,
                agent.AgentDeployment.status.in_(("rolling", "completed")),
            )
            .order_by(agent.AgentDeployment.created_at.desc())
            .limit(1)
        )
        if serving != row.id:
            raise Problem(
                409, "invalid_state", "Only the deployment serving now can be rolled back."
            )
        # 5a: any older version the owner picks, else the one this deployment replaced.
        target = body.to_version if body.to_version is not None else row.previous_version
        if target is None:
            raise Problem(409, "invalid_state", "There is no earlier version to roll back to.")
        # Only a version that served before may come back: one that went through its eval and
        # approval (deployed, then superseded) or the one this deployment replaced. A draft or a
        # failed version would otherwise go live without the UC-13-05 gates.
        config = await _config(session, owner.id, target)
        served_before = config is not None and (
            config.status in ("deployed", "superseded") or target == row.previous_version
        )
        if target >= row.config_version or not served_before:
            raise Problem(
                422,
                "business_rule_violated",
                f"Version {target} is not an earlier version that served this agent (UC-13-05 5a).",
                errors=[FieldError(field="to_version", code="invalid", message="Bad version.")],
            )
        row.status, row.rollback_reason, row.finished_at = "rolled_back", body.reason, _now()
        row.updated_by, row.updated_at = principal.user_id, _now()
        await _serve_version(session, owner, target)
        _emit(
            session,
            principal,
            "agent_deployment",
            row.id,
            "agent.rolled_back",
            deployment_id=row.id,
            agent_id=owner.id,
            config_version=row.config_version,
            to_version=target,
            status=row.status,
        )
        await session.flush()
        return _deployment_view(row, owner.name)


# ---------------------------------------------------------------- runs (UC-13-06, UC-13-08)


# /v1/runs and /v1/runs/{id}/children list the same rows, so they sort on the same fields.
_RUN_ORDER = ("created_at", "status", "cost", "tokens")


def _run_keyset(query: Select[Any], order: Order, page: PageRequest) -> Select[Any]:
    run = agent.AgentRun
    return keyset(
        query,
        columns={
            "created_at": run.created_at,
            "status": run.status,
            "cost": run.cost,
            "tokens": run.tokens,
        },
        tiebreak=run.id,
        order=order,
        page=page,
    )


@router.get(
    "/v1/runs",
    response_model=Page[RunSummary],
    **endpoint("GET", "/v1/runs", operation_id="listRuns"),
)
async def list_runs(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: Annotated[PageRequest, Depends(page_request)],
    order: Annotated[
        Order,
        Depends(order_by(*_RUN_ORDER, default="created_at desc")),
    ],
    agent_id: Annotated[uuid.UUID | None, Query()] = None,
    status: Annotated[RunStatus | None, Query()] = None,
    from_: Annotated[datetime.datetime | None, Query(alias="from")] = None,
    to: Annotated[datetime.datetime | None, Query()] = None,
    parent_run_id: Annotated[uuid.UUID | None, Query()] = None,
    has_children: Annotated[bool | None, Query()] = None,
    is_test: Annotated[bool | None, Query()] = None,
) -> Page[RunSummary]:
    query = select(agent.AgentRun).where(
        agent.AgentRun.org_id == principal.org_id,
        agent.AgentRun.data_space_id == data_space,
        _visible_run(principal),
    )
    if agent_id:
        query = query.where(agent.AgentRun.agent_id == agent_id)
    if status:
        query = query.where(agent.AgentRun.status == status)
    if from_:
        query = query.where(agent.AgentRun.created_at >= from_)
    if to:
        query = query.where(agent.AgentRun.created_at < to)
    if parent_run_id:
        query = query.where(agent.AgentRun.parent_run_id == parent_run_id)
    if is_test is not None:
        query = query.where(agent.AgentRun.is_test == is_test)
    if has_children is not None:
        child = aliased(agent.AgentRun)
        # Children in the run's own Data Space, as GET /v1/runs/{id}/children lists them.
        spawned = (
            select(child.id)
            .where(child.parent_run_id == agent.AgentRun.id, child.data_space_id == data_space)
            .exists()
        )
        query = query.where(spawned if has_children else ~spawned)
    query = _run_keyset(query, order, page)
    async with transaction(ROLE, principal) as session:
        rows, token = next_page(list((await session.scalars(query)).all()), order=order, page=page)
        items = [RunSummary.model_validate(r) for r in rows]
        await _screen_runs(session, items)
    return Page(items=items, next_page_token=token)


async def _steps(session: AsyncSession, run_id: uuid.UUID) -> list[agent.AgentStep]:
    return list(
        (
            await session.scalars(
                select(agent.AgentStep)
                .where(agent.AgentStep.run_id == run_id)
                .order_by(agent.AgentStep.seq, agent.AgentStep.attempt)
            )
        ).all()
    )


@router.get(
    "/v1/runs/{id}",
    response_model=RunView,
    **endpoint("GET", "/v1/runs/{id}", operation_id="getRun"),
)
async def get_run(
    run_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    view: Annotated[str, Query(pattern="^(simple|technical)$")] = "simple",
) -> RunView:
    async with transaction(ROLE, principal) as session:
        row = await _run(session, run_id, principal, data_space)
        out = RunView.model_validate(row)
        await _screen_runs(session, [out])
        # simple: the narrative only; technical: the steps as well (SCR-21 "Xem ky thuat").
        if view == "technical":
            out.steps = [StepView.model_validate(s) for s in await _steps(session, row.id)]
    return out


def _run_events(row: agent.AgentRun, steps: Iterable[agent.AgentStep]) -> list[Event]:
    """The run so far as A1.6 events: one id per event, in order, so Last-Event-ID resumes."""
    events: list[tuple[str, dict[str, Any]]] = []
    for step in steps:
        ref = {"run_id": str(row.id), "seq": step.seq, "kind": step.kind, "name": step.name}
        events.append(("step_started", {**ref, "started_at": step.started_at.isoformat()}))
        if step.kind == "checkpoint":
            events.append(("checkpoint", {**ref, "status": step.status}))
        events.append(("step_finished", {**ref, "status": step.status, "summary": step.summary}))
    for entry in row.narrative or []:
        events.append(("narrative", {"run_id": str(row.id), "entry": entry}))
    events.append(("cost", {"run_id": str(row.id), "cost": str(row.cost), "tokens": row.tokens}))
    if row.status in rules.TERMINAL_RUN:
        events.append(
            ("done", {"run_id": str(row.id), "status": row.status, "stop_reason": row.stop_reason})
        )
    return [Event(str(i), name, data) for i, (name, data) in enumerate(events, start=1)]


@router.get(
    "/v1/runs/{id}/events",
    **endpoint("GET", "/v1/runs/{id}/events", operation_id="streamRunEvents"),
)
async def stream_run_events(
    run_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    last_id: Annotated[str | None, Depends(last_event_id)],
) -> Response:
    async with transaction(ROLE, principal) as session:
        row = await _run(session, run_id, principal, data_space)
        events = _run_events(row, await _steps(session, row.id))
    if last_id:
        try:
            after = int(last_id)
        except ValueError as exc:
            raise Problem(400, "invalid_request", "Last-Event-ID must be numeric.") from exc
        events = [e for e in events if int(e.id) > after]

    async def produce() -> AsyncIterator[Event]:
        for event in events:
            yield event

    return event_stream(produce())


@router.get(
    "/v1/runs/{id}/children",
    response_model=Page[RunSummary],
    **endpoint("GET", "/v1/runs/{id}/children", operation_id="listRunChildren"),
)
async def list_children(
    run_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: Annotated[PageRequest, Depends(page_request)],
    order: Annotated[
        Order,
        Depends(order_by(*_RUN_ORDER, default="created_at desc")),
    ],
) -> Page[RunSummary]:
    query = _run_keyset(
        select(agent.AgentRun).where(
            agent.AgentRun.parent_run_id == run_id,
            agent.AgentRun.org_id == principal.org_id,
            agent.AgentRun.data_space_id == data_space,
            _visible_run(principal),
        ),
        order,
        page,
    )
    async with transaction(ROLE, principal) as session:
        await _run(session, run_id, principal, data_space)
        rows, token = next_page(list((await session.scalars(query)).all()), order=order, page=page)
        items = [RunSummary.model_validate(r) for r in rows]
        await _screen_runs(session, items)
    return Page(items=items, next_page_token=token)


async def _intervene(
    session: AsyncSession, run_id: uuid.UUID, principal: Principal, data_space: uuid.UUID
) -> agent.AgentRun:
    """UC-13-06 precondition (AC-13-06-07): only the agent's owner, the run's initiator or the
    Data Space steward steers a run; anyone else gets 403 and the run is untouched."""
    run = await _run(session, run_id, principal, data_space, lock=True)
    # AE-18: an Ask turn's run is written while the turn runs; it is the question's (cancelled
    # with POST /v1/questions/{id}:cancel), never paused, resumed or edited here, where a resume
    # would hand the retired Ask agent to the run executor.
    if (run.trigger_ref or "").startswith(QUESTION_TRIGGER):
        raise Problem(
            409, "invalid_state", "An Ask turn's run is steered from its question, not here."
        )
    if run.initiated_by == principal.user_id:
        return run
    owner = await session.scalar(
        select(agent.AgentDef.owner_user_id).where(agent.AgentDef.id == run.agent_id)
    )
    if owner == principal.user_id:
        return run
    if await _is_steward(session, principal, data_space):
        return run
    raise Problem(
        403,
        "forbidden",
        "Only the agent owner, the run's initiator or the Data Space steward can steer this run.",
    )


def _status_changed(
    session: AsyncSession, principal: Principal, run: agent.AgentRun, previous: str
) -> None:
    _emit(
        session,
        principal,
        "agent_run",
        run.id,
        "run.status_changed",
        run_id=run.id,
        agent_id=run.agent_id,
        config_version=run.config_version,
        is_test=run.is_test,
        previous_status=previous,
        status=run.status,
        stop_reason=run.stop_reason,
    )


async def _set_status(
    run_id: uuid.UUID,
    principal: Principal,
    data_space: uuid.UUID,
    allowed: frozenset[str],
    action: str,
    status: str | None = None,
    reason: str | None = None,
) -> RunView:
    async with transaction(ROLE, principal) as session:
        run = await _intervene(session, run_id, principal, data_space)
        rules.transition(run.status, allowed, action)
        previous = run.status
        run.status = status or rules.resume_status(run.started_at is not None)
        if run.status == "cancelled":
            # BR-170: a finished run carries its stop reason; the intermediate results stay for
            # 30 days (UC-13-06 3a), which is the retention job's, not a delete here.
            run.stop_reason, run.finished_at = "user_cancelled", _now()
            run.stop_detail = {**(run.stop_detail or {}), "cancelled_by": str(principal.user_id)}
            if reason:
                run.stop_detail["reason"] = reason
        _status_changed(session, principal, run, previous)
        await session.flush()
        return RunView.model_validate(run)


@router.post(
    "/v1/runs/{id}:pause",
    response_model=RunView,
    **endpoint("POST", "/v1/runs/{id}:pause", operation_id="pauseRun"),
)
async def pause_run(
    run_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> RunView:
    # The worker stops at the next step boundary when it sees the run paused.
    return await _set_status(run_id, principal, data_space, rules.PAUSABLE, "pause", "paused")


@router.post(
    "/v1/runs/{id}:resume",
    response_model=RunView,
    **endpoint("POST", "/v1/runs/{id}:resume", operation_id="resumeRun"),
)
async def resume_run(
    run_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> RunView:
    return await _set_status(run_id, principal, data_space, frozenset({"paused"}), "resume")


@router.post(
    "/v1/runs/{id}:cancel",
    response_model=RunView,
    **endpoint("POST", "/v1/runs/{id}:cancel", operation_id="cancelRun"),
)
async def cancel_run(
    run_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    body: Annotated[RunCancel, Body()] = _NO_CANCEL,
) -> RunView:
    reason = body.reason
    return await _set_status(
        run_id, principal, data_space, rules.ACTIVE_RUN, "be cancelled", "cancelled", reason
    )


@router.put(
    "/v1/runs/{id}/plan",
    response_model=PlanView,
    **endpoint("PUT", "/v1/runs/{id}/plan", operation_id="editRunPlan"),
)
async def edit_run_plan(
    body: PlanPut,
    run_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> PlanView:
    async with transaction(ROLE, principal) as session:
        run = await _intervene(session, run_id, principal, data_space)
        rules.transition(run.status, rules.PLAN_EDITABLE, "have its plan edited")
        # qa.plan (read-only to svc_agent) holds the run's plan versions; the next number is taken
        # from there and from the edits already requested, so two edits never share one.
        stored = await session.scalar(
            select(func.max(qa.Plan.version)).where(qa.Plan.agent_run_id == run.id)
        )
        requested = [
            e.get("plan_version", 0)
            for e in run.narrative or []
            if isinstance(e, dict) and e.get("event") == "plan.edited"
        ]
        version = max([stored or 0, *requested]) + 1
        # The narrative keeps the edit for the run screen and for the worker, which restarts from
        # the first changed step on resume; qa writes the plan version from the event.
        run.narrative = [
            *(run.narrative or []),
            {
                "event": "plan.edited",
                "plan_version": version,
                "steps": body.steps,
                "edit_note": body.edit_note,
                "edited_by": str(principal.user_id),
                "at": _now().isoformat(),
            },
        ]
        _emit(
            session,
            principal,
            "agent_run",
            run.id,
            "run.plan_edited",
            run_id=run.id,
            agent_id=run.agent_id,
            plan_version=version,
            status=run.status,
        )
        await session.flush()
    return PlanView(
        run_id=run.id,
        version=version,
        steps=body.steps,
        edit_note=body.edit_note,
        edited_by_user=True,
    )


# ---------------------------------------------------------------- memories (UC-13-07)
#
# Who sees and changes a memory: a user-scoped one only its user, an agent-scoped one only the
# agent's owner, a Data Space one everybody in it (anyone may propose a change, which goes back to
# review; only the steward approves, disables or deletes it), and the steward everything. A memory
# outside the caller's rights is answered 404 like a missing one (A1.7).


async def _agent_owner(session: AsyncSession, agent_id: uuid.UUID | None) -> uuid.UUID | None:
    if agent_id is None:
        return None
    owner: uuid.UUID | None = await session.scalar(
        select(agent.AgentDef.owner_user_id).where(agent.AgentDef.id == agent_id)
    )
    return owner


def _visible(row: agent.AgentMemory, principal: Principal, agent_owner: uuid.UUID | None) -> bool:
    if row.scope == "user":
        return row.user_id == principal.user_id
    if row.scope == "agent":
        return agent_owner == principal.user_id
    return True


@router.get(
    "/v1/agents/{id}/memories",
    response_model=Page[MemoryView],
    **endpoint("GET", "/v1/agents/{id}/memories", operation_id="listAgentMemories"),
)
async def list_memories(
    agent_id: AgentId,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: Annotated[PageRequest, Depends(page_request)],
    order: Annotated[
        Order,
        Depends(
            order_by(
                "created_at",
                "updated_at",
                "kind",
                "scope",
                "status",
                "use_count",
                default="created_at desc",
            )
        ),
    ],
    kind: Annotated[MemoryKind | None, Query()] = None,
    scope: Annotated[MemoryScope | None, Query()] = None,
    status: Annotated[MemoryStatus | None, Query()] = None,
) -> Page[MemoryView]:
    # The agent's own memories and the ones shared by the whole Data Space (agent_id null).
    query = select(agent.AgentMemory).where(
        agent.AgentMemory.org_id == principal.org_id,
        agent.AgentMemory.data_space_id == data_space,
        (agent.AgentMemory.agent_id == agent_id) | agent.AgentMemory.agent_id.is_(None),
    )
    if kind:
        query = query.where(agent.AgentMemory.kind == kind)
    if scope:
        query = query.where(agent.AgentMemory.scope == scope)
    if status:
        query = query.where(agent.AgentMemory.status == status)
    async with transaction(ROLE, principal) as session:
        owner = await _agent(session, agent_id, principal, data_space)
        if not await _is_steward(session, principal, data_space):
            mine = (agent.AgentMemory.scope == "user") & (
                agent.AgentMemory.user_id == principal.user_id
            )
            visible = (agent.AgentMemory.scope == "data_space") | mine
            if owner.owner_user_id == principal.user_id:
                visible = visible | (agent.AgentMemory.scope == "agent")
            query = query.where(visible)
        query = keyset(
            query,
            columns={
                "created_at": agent.AgentMemory.created_at,
                "updated_at": agent.AgentMemory.updated_at,
                "kind": agent.AgentMemory.kind,
                "scope": agent.AgentMemory.scope,
                "status": agent.AgentMemory.status,
                "use_count": agent.AgentMemory.use_count,
            },
            tiebreak=agent.AgentMemory.id,
            order=order,
            page=page,
        )
        rows, token = next_page(list((await session.scalars(query)).all()), order=order, page=page)
    return Page(items=[MemoryView.model_validate(r) for r in rows], next_page_token=token)


@router.post(
    "/v1/agents/{id}/memories",
    status_code=201,
    response_model=MemoryView,
    **endpoint("POST", "/v1/agents/{id}/memories", operation_id="createAgentMemory"),
)
async def create_memory(
    body: MemoryCreate, agent_id: AgentId, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> MemoryView:
    rules.check_memory_content(body.content)
    async with transaction(ROLE, principal) as session:
        owner = await _agent(session, agent_id, principal, data_space)
        in_charge = owner.owner_user_id == principal.user_id or await _is_steward(
            session, principal, data_space
        )
        if body.scope == "agent" and not in_charge:
            raise Problem(
                403,
                "forbidden",
                "Only the agent owner or the Data Space steward adds memories to this agent.",
            )
        shared = body.scope == "data_space"
        user_id = None
        if body.scope == "user":
            # A preference is the caller's own; only the people in charge record one for another.
            user_id = body.user_id if body.user_id and in_charge else principal.user_id
        row = agent.AgentMemory(
            id=uuid7(),
            org_id=principal.org_id,
            # A memory for the whole Data Space belongs to no single agent.
            agent_id=None if shared else owner.id,
            data_space_id=data_space,
            scope=body.scope,
            user_id=user_id,
            kind=body.kind,
            content=body.content,
            source_kind="manual",
            expires_at=body.expires_at,
            # BR-76: a shared memory waits for the Data Space owner's review (inbox, from the event).
            status="pending_review" if shared else "active",
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(row)
        await session.flush()
        await session.refresh(row)
        _emit(
            session,
            principal,
            "agent_memory",
            row.id,
            "agent_memory.created",
            memory_id=row.id,
            agent_id=owner.id,
            data_space_id=data_space,
            scope=row.scope,
            status=row.status,
        )
        return MemoryView.model_validate(row)


# ---------------------------------------------------------------- business notes (AN-07)
#
# The same rows seen from the Data Space instead of one agent: what every question of the space
# reads to judge a number (a target, a season, an internal rule; worker_agent/agentic/notes.py).
# Anyone who may ask proposes a note for the whole space, which waits for the steward as an agent's
# shared memory does (BR-76); the steward's own note needs no second look from themselves. A person's
# own note is theirs and active at once. Edits, approval and deletion are /v1/memories/{id}.


@router.get(
    "/v1/business-notes",
    response_model=Page[MemoryView],
    **endpoint("GET", "/v1/business-notes", operation_id="listBusinessNotes"),
)
async def list_business_notes(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: Annotated[PageRequest, Depends(page_request)],
    order: Annotated[
        Order,
        Depends(order_by("updated_at", "created_at", "kind", "status", default="updated_at desc")),
    ],
    status: Annotated[MemoryStatus | None, Query()] = None,
) -> Page[MemoryView]:
    mine = (agent.AgentMemory.scope == "user") & (agent.AgentMemory.user_id == principal.user_id)
    query = select(agent.AgentMemory).where(
        agent.AgentMemory.org_id == principal.org_id,
        agent.AgentMemory.data_space_id == data_space,
        (agent.AgentMemory.scope == "data_space") | mine,
    )
    if status:
        query = query.where(agent.AgentMemory.status == status)
    async with transaction(ROLE, principal) as session:
        if not await _is_steward(session, principal, data_space):
            # A note the steward set aside is not shown to the others; one waiting is, so a
            # second person does not propose it again.
            query = query.where(mine | (agent.AgentMemory.status.in_(("active", "pending_review"))))
        query = keyset(
            query,
            columns={
                "updated_at": agent.AgentMemory.updated_at,
                "created_at": agent.AgentMemory.created_at,
                "kind": agent.AgentMemory.kind,
                "status": agent.AgentMemory.status,
            },
            tiebreak=agent.AgentMemory.id,
            order=order,
            page=page,
        )
        rows, token = next_page(list((await session.scalars(query)).all()), order=order, page=page)
    return Page(items=[MemoryView.model_validate(r) for r in rows], next_page_token=token)


@router.post(
    "/v1/business-notes",
    status_code=201,
    response_model=MemoryView,
    **endpoint("POST", "/v1/business-notes", operation_id="createBusinessNote"),
)
async def create_business_note(
    body: BusinessNoteCreate, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> MemoryView:
    rules.check_note_content(body.content)
    async with transaction(ROLE, principal) as session:
        shared = body.scope == "data_space"
        steward = shared and await _is_steward(session, principal, data_space)
        row = agent.AgentMemory(
            id=uuid7(),
            org_id=principal.org_id,
            agent_id=None,
            data_space_id=data_space,
            scope=body.scope,
            user_id=None if shared else principal.user_id,
            kind=body.kind,
            content=body.content,
            source_kind="manual",
            expires_at=body.expires_at,
            status="pending_review" if shared and not steward else "active",
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(row)
        await session.flush()
        await session.refresh(row)
        _emit(
            session,
            principal,
            "agent_memory",
            row.id,
            "agent_memory.created",
            memory_id=row.id,
            agent_id=None,
            data_space_id=data_space,
            scope=row.scope,
            status=row.status,
        )
        return MemoryView.model_validate(row)


async def _memory(
    session: AsyncSession, memory_id: uuid.UUID, principal: Principal, data_space: uuid.UUID
) -> tuple[agent.AgentMemory, bool]:
    """The memory if the caller may see it, and whether the caller is the Data Space steward."""
    row = await session.scalar(
        select(agent.AgentMemory)
        .where(
            agent.AgentMemory.id == memory_id,
            agent.AgentMemory.org_id == principal.org_id,
            agent.AgentMemory.data_space_id == data_space,
        )
        .with_for_update()
    )
    if row is None:
        raise Problem(404, "not_found", "Memory not found.")
    steward = await _is_steward(session, principal, data_space)
    if not steward and not _visible(row, principal, await _agent_owner(session, row.agent_id)):
        raise Problem(404, "not_found", "Memory not found.")
    return row, steward


@router.patch(
    "/v1/memories/{id}",
    response_model=MemoryView,
    **endpoint("PATCH", "/v1/memories/{id}", operation_id="patchMemory"),
)
async def patch_memory(
    body: MemoryPatch,
    memory_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> MemoryView:
    changes = body.model_dump(exclude_unset=True)
    async with transaction(ROLE, principal) as session:
        row, steward = await _memory(session, memory_id, principal, data_space)
        if changes.get("content") is not None:
            # A note shared by the space is a business note: its target may be an amount (AN-07).
            if row.scope == "data_space":
                rules.check_note_content(changes["content"])
            else:
                rules.check_memory_content(changes["content"])
        previous = row.status
        shared = row.scope == "data_space"
        # BR-76 / AC-13-07-03: only the Data Space owner approves, disables or expires a shared
        # memory; anyone else may only propose new content.
        if shared and not steward and ({"status", "expires_at"} & changes.keys()):
            raise Problem(
                403,
                "forbidden",
                "Only the Data Space owner decides on a memory shared by all agents.",
            )
        for key in ("content", "expires_at", "status"):
            if key in changes and (key != "status" or changes[key] is not None):
                setattr(row, key, changes[key])
        # An edit of a shared memory by anyone but its approver goes back to review.
        if shared and "content" in changes and not steward:
            row.status = "pending_review"
        row.updated_by, row.updated_at = principal.user_id, _now()
        if row.status != previous:
            _emit(
                session,
                principal,
                "agent_memory",
                row.id,
                "agent_memory.status_changed",
                memory_id=row.id,
                agent_id=row.agent_id,
                data_space_id=data_space,
                scope=row.scope,
                previous_status=previous,
                status=row.status,
            )
        await session.flush()
        return MemoryView.model_validate(row)


@router.delete(
    "/v1/memories/{id}",
    status_code=204,
    response_class=Response,
    **endpoint("DELETE", "/v1/memories/{id}", operation_id="deleteMemory"),
)
async def delete_memory(
    memory_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> Response:
    async with transaction(ROLE, principal) as session:
        row, steward = await _memory(session, memory_id, principal, data_space)
        if row.scope == "data_space" and not steward:
            raise Problem(
                403, "forbidden", "Only the Data Space owner deletes a memory shared by all agents."
            )
        _emit(
            session,
            principal,
            "agent_memory",
            row.id,
            "agent_memory.deleted",
            memory_id=row.id,
            agent_id=row.agent_id,
            data_space_id=data_space,
            scope=row.scope,
            previous_status=row.status,
        )
        await session.delete(row)
    return Response(status_code=204)


# ---------------------------------------------------------------- lock and retry (UC-13-06, 12/10/2026)

LOCKED = "locked"
# Runs a lock stops. A run waiting for a person is already holding still: its request goes to the
# owner instead (A2), who decides it or cancels the run.
_STOPPED_BY_LOCK = frozenset({"queued", "planning", "running", "paused"})


async def _disable_triggers(
    session: AsyncSession, principal: Principal, owner: agent.AgentDef, stamp: datetime.datetime
) -> list[agent.AgentTrigger]:
    """Turns the agent's triggers off; returns the ones that were on."""
    triggers = (
        await session.scalars(
            select(agent.AgentTrigger)
            .where(agent.AgentTrigger.agent_id == owner.id)
            .order_by(agent.AgentTrigger.id)
        )
    ).all()
    disabled = [t for t in triggers if t.enabled]
    for trigger in disabled:
        trigger.enabled = False
        trigger.updated_at, trigger.updated_by = stamp, principal.user_id
    if disabled:
        # The trigger worker re-registers schedules and consumers from this event (PUT triggers
        # emits the same); disabled ones are dropped.
        _emit(
            session,
            principal,
            "agent_def",
            owner.id,
            "agent_trigger.replaced",
            agent_id=owner.id,
            trigger_ids=[str(t.id) for t in triggers],
            kinds=[t.kind for t in triggers],
        )
    return disabled


@router.post(
    "/v1/agents/{id}:lock",
    response_model=AgentView,
    **endpoint("POST", "/v1/agents/{id}:lock", operation_id="lockAgent"),
)
async def lock_agent(
    agent_id: AgentId, body: AgentLock, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> AgentView:
    stamp = _now()
    async with transaction(ROLE, principal) as session:
        owner = await _owned_agent(session, agent_id, principal, data_space)
        if owner.status == LOCKED:
            raise Problem(409, "invalid_state", "The agent is already locked.")
        if owner.status == "retired":
            raise Problem(409, "invalid_state", "A retired agent is not locked.")
        previous = owner.status
        # In id order, so two requests that lock several runs never wait on each other in a cycle.
        runs = (
            await session.scalars(
                select(agent.AgentRun)
                .where(
                    agent.AgentRun.agent_id == owner.id,
                    agent.AgentRun.status.in_(_STOPPED_BY_LOCK | {"waiting_human"}),
                )
                .order_by(agent.AgentRun.id)
                .with_for_update()
            )
        ).all()
        stopped = [r for r in runs if r.status in _STOPPED_BY_LOCK]
        for run in stopped:
            before = run.status
            run.status, run.stop_reason, run.finished_at = "cancelled", "user_cancelled", stamp
            run.stop_detail = {
                **(run.stop_detail or {}),
                "cancelled_by": str(principal.user_id),
                "reason": "agent_locked",
            }
            _status_changed(session, principal, run, before)
        waiting = [r.id for r in runs if r.status == "waiting_human"]
        open_requests = (
            list(
                (
                    await session.scalars(
                        select(agent.AgentCheckpointHit.hitl_request_id)
                        .where(
                            agent.AgentCheckpointHit.run_id.in_(waiting),
                            agent.AgentCheckpointHit.resolved_at.is_(None),
                        )
                        .order_by(agent.AgentCheckpointHit.hitl_request_id)
                    )
                ).all()
            )
            if waiting
            else []
        )
        disabled = await _disable_triggers(session, principal, owner, stamp)
        # status_before_lock is what unlock restores; the CHECK ties it to status = 'locked'.
        owner.status, owner.status_before_lock, owner.paused_reason = LOCKED, previous, body.reason
        owner.updated_at, owner.updated_by = stamp, principal.user_id
        await session.flush()
        # The inbox hands the open requests to the owner from this event: the agent module never
        # writes inbox.* (D1.2), and modules/inbox/public.py has no reassignment payload yet.
        _emit(
            session,
            principal,
            "agent_def",
            owner.id,
            "agent.locked",
            agent_id=owner.id,
            data_space_id=data_space,
            previous_status=previous,
            reason=body.reason,
            locked_by=principal.user_id,
            owner_user_id=owner.owner_user_id,
            cancelled_run_ids=[str(r.id) for r in stopped],
            disabled_trigger_ids=[str(t.id) for t in disabled],
            hitl_request_ids=[str(i) for i in open_requests],
            reassign_to=owner.owner_user_id,
        )
        await session.refresh(owner)
        return await _agent_view(session, owner, principal)


@router.post(
    "/v1/agents/{id}:unlock",
    response_model=AgentView,
    **endpoint("POST", "/v1/agents/{id}:unlock", operation_id="unlockAgent"),
)
async def unlock_agent(
    agent_id: AgentId, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> AgentView:
    async with transaction(ROLE, principal) as session:
        owner = await _owned_agent(session, agent_id, principal, data_space)
        if owner.status != LOCKED:
            raise Problem(409, "invalid_state", "The agent is not locked.")
        # A3: the status from before the lock; triggers stay off until the owner turns them on.
        owner.status = owner.status_before_lock or "paused"
        owner.status_before_lock = None
        owner.paused_reason = None
        owner.updated_at, owner.updated_by = _now(), principal.user_id
        await session.flush()
        _emit(
            session,
            principal,
            "agent_def",
            owner.id,
            "agent.unlocked",
            agent_id=owner.id,
            data_space_id=data_space,
            status=owner.status,
            unlocked_by=principal.user_id,
        )
        await session.refresh(owner)
        return await _agent_view(session, owner, principal)


_NO_RETIRE = AgentRetire()


async def _callers(session: AsyncSession, target: agent.AgentDef) -> list[str]:
    """The other agents with an enabled agent_call trigger naming `target` (condition.agent_id)."""
    rows = await session.execute(
        select(agent.AgentDef.code, agent.AgentDef.name)
        .join(agent.AgentTrigger, agent.AgentTrigger.agent_id == agent.AgentDef.id)
        .where(
            agent.AgentTrigger.kind == "agent_call",
            agent.AgentTrigger.enabled.is_(True),
            agent.AgentTrigger.condition["agent_id"].astext == str(target.id),
            agent.AgentDef.id != target.id,
            agent.AgentDef.org_id == target.org_id,
            agent.AgentDef.data_space_id == target.data_space_id,
            agent.AgentDef.deleted_at.is_(None),
            agent.AgentDef.status != "retired",
        )
        .distinct()
        .order_by(agent.AgentDef.code)
    )
    return [f"{name} ({code})" for code, name in rows.tuples()]


@router.post(
    "/v1/agents/{id}:retire",
    response_model=AgentView,
    **endpoint("POST", "/v1/agents/{id}:retire", operation_id="retireAgent"),
)
async def retire_agent(
    agent_id: AgentId,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    body: Annotated[AgentRetire, Body()] = _NO_RETIRE,
) -> AgentView:
    """Nothing is deleted: runs, memories and the agent's account stay; only its triggers stop."""
    stamp = _now()
    async with transaction(ROLE, principal) as session:
        # The agent row lock orders this against a new run or deployment, which take it too.
        owner = await _owned_agent(session, agent_id, principal, data_space)
        if owner.status == "retired":
            raise Problem(409, "invalid_state", "The agent is already retired.")
        unfinished = await session.scalar(
            select(func.count()).where(
                agent.AgentRun.agent_id == owner.id, agent.AgentRun.status.in_(rules.ACTIVE_RUN)
            )
        )
        if unfinished:
            raise Problem(409, "invalid_state", f"The agent has {unfinished} unfinished run(s).")
        if await _active_deployment(session, owner.id) is not None:
            raise Problem(409, "invalid_state", "The agent has a deployment in progress.")
        if callers := await _callers(session, owner):
            raise Problem(
                409,
                "invalid_state",
                f"Other agents call this agent: {', '.join(callers)}.",
            )
        previous = owner.status
        disabled = await _disable_triggers(session, principal, owner, stamp)
        owner.status, owner.status_before_lock, owner.paused_reason = "retired", None, body.reason
        owner.updated_at, owner.updated_by = stamp, principal.user_id
        await session.flush()
        _emit(
            session,
            principal,
            "agent_def",
            owner.id,
            "agent.retired",
            agent_id=owner.id,
            data_space_id=data_space,
            previous_status=previous,
            disabled_trigger_ids=[str(t.id) for t in disabled],
        )
        await session.refresh(owner)
        view = await _agent_view(session, owner, principal)
        # Last before the commit, so a failed audit write leaves the agent as it was.
        await append(
            principal.org_id,
            actor_kind="user",
            actor_id=principal.user_id,
            data_space_id=data_space,
            action="agent.retired",
            object_kind="agent",
            object_id=owner.id,
            before={"status": previous},
            after={"status": "retired", "reason": body.reason},
        )
        return view


@router.post(
    "/v1/runs/{id}:retry",
    status_code=202,
    response_model=RunAccepted,
    **endpoint("POST", "/v1/runs/{id}:retry", operation_id="retryRun"),
)
async def retry_run(
    run_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    response: Response,
) -> RunAccepted:
    async with transaction(ROLE, principal) as session:
        old = await _intervene(session, run_id, principal, data_space)
        if old.status != "failed":
            raise Problem(409, "invalid_state", f"A run in status {old.status} is not retried.")
        owner = await _agent(session, old.agent_id, principal, data_space, lock=True)
        if owner.status in (LOCKED, "retired"):
            raise Problem(409, "invalid_state", f"The agent is {owner.status}.")
        # BR-75: the same input and configuration version, so the retry reproduces the run; the
        # person who asked for it is its initiator.
        run = agent.AgentRun(
            id=uuid7(),
            org_id=principal.org_id,
            agent_id=old.agent_id,
            config_version=old.config_version,
            data_space_id=old.data_space_id,
            trigger_kind=old.trigger_kind,
            trigger_ref=old.trigger_ref,
            initiated_by=principal.user_id,
            parent_run_id=old.parent_run_id,
            depth=old.depth,
            is_test=old.is_test,
            goal=old.goal,
            as_of=old.as_of,
            snapshot_refs=old.snapshot_refs,
            retry_of=old.id,
        )
        session.add(run)
        await session.flush()
        await session.refresh(run)
        _emit(
            session,
            principal,
            "agent_run",
            run.id,
            "run.status_changed",
            run_id=run.id,
            agent_id=run.agent_id,
            config_version=run.config_version,
            is_test=run.is_test,
            previous_status=None,
            status=run.status,
            retry_of=old.id,
        )
        return _accepted(response, f"/v1/runs/{run.id}", run.id, run.status)
