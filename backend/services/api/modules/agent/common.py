"""What the agent routes and the template routes both use: the role, the outbox, who may change
an agent, its configuration versions and the skills a Data Space lets it use."""

from __future__ import annotations

import datetime
import uuid
from collections.abc import Sequence
from typing import Annotated, Any

from fastapi import Path
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db import uuid7
from libs.dataagent_db.models import agent, org, skill
from services.api.kernel.auth import Principal
from services.api.kernel.problems import FieldError, Problem

ROLE = "svc_agent"
AgentId = Annotated[uuid.UUID, Path(alias="id")]


def utc_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def emit(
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


async def space_agent(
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


async def is_steward(session: AsyncSession, principal: Principal, data_space: uuid.UUID) -> bool:
    """The person in charge of the Data Space: its steward or the backup steward (org, read-only)."""
    row = (
        await session.execute(
            select(org.DataSpace.steward_id, org.DataSpace.backup_steward_id).where(
                org.DataSpace.id == data_space, org.DataSpace.org_id == principal.org_id
            )
        )
    ).first()
    return row is not None and principal.user_id in (row[0], row[1])


async def require_owner(
    session: AsyncSession, row: agent.AgentDef, principal: Principal, data_space: uuid.UUID
) -> None:
    if row.owner_user_id != principal.user_id and not await is_steward(
        session, principal, data_space
    ):
        raise Problem(
            403,
            "forbidden",
            "Only the agent owner or the Data Space steward can change this agent.",
        )


async def owned_agent(
    session: AsyncSession, agent_id: uuid.UUID, principal: Principal, data_space: uuid.UUID
) -> agent.AgentDef:
    """An agent the caller may change: BR-147 makes its owner answerable for it, and the Data Space
    steward decides for it (UC-13-01); create_agent alone does not open someone else's agent."""
    row = await space_agent(session, agent_id, principal, data_space, lock=True)
    await require_owner(session, row, principal, data_space)
    return row


async def config_row(
    session: AsyncSession, agent_id: uuid.UUID, version: int | None
) -> agent.AgentConfig | None:
    query = select(agent.AgentConfig).where(agent.AgentConfig.agent_id == agent_id)
    if version is not None:
        query = query.where(agent.AgentConfig.version == version)
    row: agent.AgentConfig | None = await session.scalar(
        query.order_by(agent.AgentConfig.version.desc()).limit(1)
    )
    return row


async def serving_config(
    session: AsyncSession, owner: agent.AgentDef, version: int | None
) -> agent.AgentConfig:
    if owner.status == "retired":
        raise Problem(409, "invalid_state", "The agent is retired.")
    wanted = version if version is not None else owner.current_config_version
    row = await config_row(session, owner.id, wanted)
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


async def config_fields(session: AsyncSession, config: agent.AgentConfig) -> dict[str, Any]:
    """A configuration version as the fields of ConfigCreate, its tools included."""
    tools = (
        await session.scalars(
            select(agent.AgentTool)
            .where(agent.AgentTool.agent_config_id == config.id)
            .order_by(agent.AgentTool.tool)
        )
    ).all()
    return {
        "goal": config.goal,
        "data_scope": config.data_scope or {},
        "skill_ids": config.skill_ids,
        "autonomy": config.autonomy,
        "checkpoints": config.checkpoints,
        "denied_actions": config.denied_actions,
        "limits": config.limits,
        "model_by_task": config.model_by_task,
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


async def visible_skills(
    session: AsyncSession,
    skill_ids: Sequence[uuid.UUID],
    data_space: uuid.UUID,
    owner_user_id: uuid.UUID,
) -> list[uuid.UUID]:
    """The skills a Data Space's agent may use, in the order asked: the organisation's, the
    space's, and the owner's own personal ones in this space."""
    if not skill_ids:
        return []
    found = set(
        (
            await session.scalars(
                select(skill.Skill.id).where(
                    skill.Skill.id.in_(skill_ids),
                    skill.Skill.deleted_at.is_(None),
                    or_(
                        skill.Skill.scope == "org",
                        (skill.Skill.scope == "data_space")
                        & (skill.Skill.data_space_id == data_space),
                        (skill.Skill.scope == "personal")
                        & (skill.Skill.data_space_id == data_space)
                        & (skill.Skill.owner_id == owner_user_id),
                    ),
                )
            )
        ).all()
    )
    return [skill_id for skill_id in skill_ids if skill_id in found]


async def skill_names(session: AsyncSession, ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    rows = await session.execute(
        select(skill.Skill.id, skill.Skill.name).where(skill.Skill.id.in_(ids))
    )
    return dict(rows.tuples().all())
