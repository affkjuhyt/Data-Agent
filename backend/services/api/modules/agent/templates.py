"""Agent templates (UI-14): three built in code, the organisation's own in agent.agent_template.

A template is a snapshot of an agent's config without its data scope, so it never reaches into
a Data Space the person using it cannot see. The built-in ones have no row: their ids are uuid5
of their code, and their `use_count` is counted from the agents made from them.

Public interface for the agent module and org/me.py: `BUILTIN`, `Template`, `resolve`,
`visible_skills`, `skill_names`, `instantiate` and `count_use`."""

from __future__ import annotations

import dataclasses
import datetime
import uuid
from collections.abc import Sequence
from typing import Annotated, Any, cast

from fastapi import APIRouter, Body, Depends, Path, Query, Request, Response
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db import uuid7
from libs.dataagent_db.models import agent, skill
from services.api.catalogue import endpoint
from services.api.kernel.auth import CurrentDataSpace, CurrentPrincipal, Principal
from services.api.kernel.db import transaction
from services.api.kernel.etag import still_current
from services.api.kernel.pagination import Order, PageRequest, keyset, next_page, page_request
from services.api.kernel.problems import FieldError, Problem
from services.api.modules.agent.routes import (
    ROLE,
    AgentId,
    _emit,
    _now,
    _owned_agent,
    _serving_config,
)
from services.api.modules.agent.schemas import (
    AgentKind,
    ConfigCreate,
    TemplateConfig,
    TemplatePage,
    TemplatePatch,
    TemplateSave,
    TemplateSkill,
    TemplateSource,
    TemplateSummary,
    TemplateView,
    ToolIn,
)
from services.api.modules.audit import append

router = APIRouter()

NAMESPACE = uuid.UUID("5d0c7b0e-3f1a-4f3e-9a52-6b1f0e8d2c47")
TemplateId = Annotated[uuid.UUID, Path(alias="id")]


@dataclasses.dataclass(frozen=True)
class Template:
    id: uuid.UUID
    name: str
    description: str | None
    kind: AgentKind
    config: TemplateConfig
    source: TemplateSource
    created_by: uuid.UUID | None = None
    from_agent_id: uuid.UUID | None = None
    use_count: int = 0
    created_at: datetime.datetime | None = None
    updated_at: datetime.datetime | None = None


def _builtin(code: AgentKind, name: str, description: str) -> Template:
    return Template(
        id=uuid.uuid5(NAMESPACE, code),
        name=name,
        description=description,
        kind=code,
        config=TemplateConfig(
            goal=description,
            autonomy="propose_approve",
            checkpoints=["before_write_derived", "send_external"],
            denied_actions=["modify_source_data", "send_external"],
            tools=[ToolIn(tool="query", permission_level="read")],
        ),
        source="builtin",
    )


BUILTIN = (
    _builtin(
        "analysis",
        "Phân tích biến động",
        "Tìm nguyên nhân và bằng chứng cho các thay đổi đáng chú ý.",
    ),
    _builtin(
        "reconcile",
        "Đối soát số liệu",
        "So sánh các nguồn và đưa ra danh sách chênh lệch cần xem.",
    ),
    _builtin(
        "report",
        "Báo cáo định kỳ",
        "Tóm tắt chỉ số và điểm cần chú ý cho nhóm của bạn.",
    ),
)
_BUILTIN_IDS = frozenset(t.id for t in BUILTIN)


def _from_row(row: agent.AgentTemplate) -> Template:
    return Template(
        id=row.id,
        name=row.name,
        description=row.description,
        kind=cast(AgentKind, row.kind),
        config=TemplateConfig.model_validate(row.config),
        source="org",
        created_by=row.created_by,
        from_agent_id=row.from_agent_id,
        use_count=row.use_count,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def _builtin_use_counts(session: AsyncSession, principal: Principal) -> dict[uuid.UUID, int]:
    rows = await session.execute(
        select(agent.AgentDef.template_ref, func.count())
        .where(
            agent.AgentDef.org_id == principal.org_id,
            agent.AgentDef.template_ref.in_(_BUILTIN_IDS),
        )
        .group_by(agent.AgentDef.template_ref)
    )
    return {ref: int(count) for ref, count in rows.tuples() if ref is not None}


async def _builtins(session: AsyncSession, principal: Principal) -> list[Template]:
    counts = await _builtin_use_counts(session, principal)
    return [dataclasses.replace(t, use_count=counts.get(t.id, 0)) for t in BUILTIN]


async def resolve(
    session: AsyncSession, principal: Principal, template_id: uuid.UUID
) -> Template | None:
    """A built-in template, or a live one of the caller's organisation."""
    if template_id in _BUILTIN_IDS:
        return next(t for t in await _builtins(session, principal) if t.id == template_id)
    row = await session.scalar(
        select(agent.AgentTemplate).where(
            agent.AgentTemplate.id == template_id,
            agent.AgentTemplate.org_id == principal.org_id,
            agent.AgentTemplate.deleted_at.is_(None),
        )
    )
    return None if row is None else _from_row(row)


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


@dataclasses.dataclass(frozen=True)
class Instance:
    kind: str
    config: ConfigCreate
    skipped_skills: list[str]
    template: Template


def _refuse(field: str, code: str, message: str) -> Problem:
    return Problem(
        422,
        "validation_failed",
        message,
        errors=[FieldError(field=field, code=code, message=message)],
    )


async def instantiate(
    session: AsyncSession,
    principal: Principal,
    template_id: uuid.UUID,
    data_space: uuid.UUID,
    owner_user_id: uuid.UUID,
    kind: str | None,
) -> Instance:
    """The template as a config for an agent of `data_space`: no data scope, and only the skills
    that Data Space lets the owner use; the others are named in `skipped_skills`."""
    template = await resolve(session, principal, template_id)
    if template is None:
        raise _refuse("template_ref", "not_found", "No such agent template.")
    if kind is not None and kind != template.kind:
        raise _refuse("kind", "mismatch", f"This template makes {template.kind} agents.")
    wanted = template.config.skill_ids
    kept = await visible_skills(session, wanted, data_space, owner_user_id)
    dropped = [i for i in wanted if i not in set(kept)]
    names = await skill_names(session, dropped)
    config = ConfigCreate(
        **template.config.model_dump(exclude={"skill_ids"}), skill_ids=kept, data_scope={}
    )
    return Instance(template.kind, config, [names.get(i, str(i)) for i in dropped], template)


async def count_use(session: AsyncSession, template: Template) -> None:
    """A built-in template is counted from the agents made from it, so only a row is bumped."""
    if template.source == "org":
        await session.execute(
            update(agent.AgentTemplate)
            .where(agent.AgentTemplate.id == template.id)
            .values(use_count=agent.AgentTemplate.use_count + 1)
        )


def _summary(template: Template, principal: Principal) -> TemplateSummary:
    org_owned = template.source == "org"
    creator = org_owned and template.created_by == principal.user_id
    return TemplateSummary(
        id=template.id,
        name=template.name,
        description=template.description,
        source=template.source,
        kind=template.kind,
        skill_count=len(template.config.skill_ids),
        use_count=template.use_count,
        created_by=template.created_by,
        created_at=template.created_at,
        updated_at=template.updated_at,
        can_edit=creator,
        can_delete=creator or (org_owned and "admin" in principal.capabilities),
    )


async def _view(
    session: AsyncSession, template: Template, principal: Principal, data_space: uuid.UUID
) -> TemplateView:
    ids = template.config.skill_ids
    visible = set(await visible_skills(session, ids, data_space, principal.user_id))
    names = await skill_names(session, [i for i in ids if i in visible])
    return TemplateView(
        **_summary(template, principal).model_dump(),
        config=template.config,
        skills=[TemplateSkill(id=i, name=names.get(i), visible=i in visible) for i in ids],
        from_agent_id=template.from_agent_id,
    )


def _matches(template: Template, q: str | None) -> bool:
    return not q or q.casefold() in f"{template.name} {template.description or ''}".casefold()


_NEWEST_FIRST = Order("created_at", True)
_NO_SAVE = TemplateSave()


@router.get(
    "/v1/agent-templates",
    response_model=TemplatePage,
    **endpoint("GET", "/v1/agent-templates", operation_id="listAgentTemplates"),
)
async def list_templates(
    principal: CurrentPrincipal,
    page: Annotated[PageRequest, Depends(page_request)],
    q: Annotated[str | None, Query(max_length=200)] = None,
    source: Annotated[TemplateSource | None, Query()] = None,
) -> TemplatePage:
    """The built-in templates lead the first page and do not count in page_size."""
    query = select(agent.AgentTemplate).where(
        agent.AgentTemplate.org_id == principal.org_id, agent.AgentTemplate.deleted_at.is_(None)
    )
    if q:
        query = query.where(
            or_(
                agent.AgentTemplate.name.icontains(q, autoescape=True),
                agent.AgentTemplate.description.icontains(q, autoescape=True),
            )
        )
    async with transaction(ROLE, principal) as session:
        builtins = [t for t in await _builtins(session, principal) if _matches(t, q)]
        org_count = int(
            await session.scalar(select(func.count()).select_from(query.subquery())) or 0
        )
        items: list[TemplateSummary] = []
        token = ""
        if source != "builtin":
            rows, token = next_page(
                list(
                    (
                        await session.scalars(
                            keyset(
                                query,
                                columns={"created_at": agent.AgentTemplate.created_at},
                                tiebreak=agent.AgentTemplate.id,
                                order=_NEWEST_FIRST,
                                page=page,
                            )
                        )
                    ).all()
                ),
                order=_NEWEST_FIRST,
                page=page,
            )
            items = [_summary(_from_row(row), principal) for row in rows]
        if source != "org" and page.cursor is None:
            items = [_summary(t, principal) for t in builtins] + items
    return TemplatePage(
        items=items,
        next_page_token=token or None,
        counts={"builtin": len(builtins), "org": org_count},
    )


async def _found(session: AsyncSession, principal: Principal, template_id: uuid.UUID) -> Template:
    template = await resolve(session, principal, template_id)
    if template is None:
        raise Problem(404, "not_found", "Template not found.")
    return template


@router.get(
    "/v1/agent-templates/{id}",
    response_model=TemplateView,
    **endpoint("GET", "/v1/agent-templates/{id}", operation_id="getAgentTemplate"),
)
async def get_template(
    template_id: TemplateId, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> TemplateView:
    async with transaction(ROLE, principal) as session:
        return await _view(
            session, await _found(session, principal, template_id), principal, data_space
        )


@router.post(
    "/v1/agents/{id}:save-as-template",
    status_code=201,
    response_model=TemplateView,
    **endpoint("POST", "/v1/agents/{id}:save-as-template", operation_id="saveAgentAsTemplate"),
)
async def save_as_template(
    agent_id: AgentId,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    body: Annotated[TemplateSave, Body()] = _NO_SAVE,
) -> TemplateView:
    async with transaction(ROLE, principal) as session:
        owner = await _owned_agent(session, agent_id, principal, data_space)
        config = await _serving_config(session, owner, body.config_version)
        tools = (
            await session.scalars(
                select(agent.AgentTool)
                .where(agent.AgentTool.agent_config_id == config.id)
                .order_by(agent.AgentTool.tool)
            )
        ).all()
        snapshot = TemplateConfig.model_validate(
            {
                "goal": config.goal,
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
        )
        row = agent.AgentTemplate(
            id=uuid7(),
            org_id=principal.org_id,
            name=body.name or owner.name,
            description=body.description,
            kind=owner.kind,
            config=snapshot.model_dump(mode="json"),
            from_agent_id=owner.id,
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(row)
        await session.flush()
        await session.refresh(row)
        _emit(
            session,
            principal,
            "agent_template",
            row.id,
            "agent_template.saved",
            template_id=row.id,
            agent_id=owner.id,
            config_version=config.version,
            data_space_id=data_space,
        )
        view = await _view(session, _from_row(row), principal, data_space)
        await append(
            principal.org_id,
            actor_kind="user",
            actor_id=principal.user_id,
            data_space_id=data_space,
            action="agent_template.saved",
            object_kind="agent_template",
            object_id=row.id,
            after={"name": row.name, "kind": row.kind, "from_agent_id": str(owner.id)},
        )
        return view


async def _locked(
    session: AsyncSession, principal: Principal, template_id: uuid.UUID
) -> agent.AgentTemplate:
    row = await session.scalar(
        select(agent.AgentTemplate)
        .where(
            agent.AgentTemplate.id == template_id,
            agent.AgentTemplate.org_id == principal.org_id,
            agent.AgentTemplate.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if row is None:
        raise Problem(404, "not_found", "Template not found.")
    return row


def _refuse_builtin(template_id: uuid.UUID) -> None:
    if template_id in _BUILTIN_IDS:
        raise Problem(409, "invalid_state", "A built-in template cannot be changed or deleted.")


@router.patch(
    "/v1/agent-templates/{id}",
    response_model=TemplateView,
    **endpoint("PATCH", "/v1/agent-templates/{id}", operation_id="patchAgentTemplate"),
)
async def patch_template(
    template_id: TemplateId,
    body: TemplatePatch,
    request: Request,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> TemplateView:
    _refuse_builtin(template_id)
    async with transaction(ROLE, principal) as session:
        row = await _locked(session, principal, template_id)
        if row.created_by != principal.user_id:
            raise Problem(403, "forbidden", "Only the person who saved a template renames it.")
        still_current(request, row.updated_at)
        before: dict[str, Any] = {"name": row.name, "description": row.description}
        if body.name is not None:
            row.name = body.name
        if "description" in body.model_fields_set:
            row.description = body.description
        row.updated_at, row.updated_by = _now(), principal.user_id
        await session.flush()
        _emit(
            session,
            principal,
            "agent_template",
            row.id,
            "agent_template.updated",
            template_id=row.id,
            data_space_id=data_space,
        )
        await session.refresh(row)
        view = await _view(session, _from_row(row), principal, data_space)
        await append(
            principal.org_id,
            actor_kind="user",
            actor_id=principal.user_id,
            data_space_id=data_space,
            action="agent_template.updated",
            object_kind="agent_template",
            object_id=row.id,
            before=before,
            after={"name": row.name, "description": row.description},
        )
        return view


@router.delete(
    "/v1/agent-templates/{id}",
    status_code=204,
    response_class=Response,
    **endpoint("DELETE", "/v1/agent-templates/{id}", operation_id="deleteAgentTemplate"),
)
async def delete_template(
    template_id: TemplateId, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> Response:
    _refuse_builtin(template_id)
    async with transaction(ROLE, principal) as session:
        row = await _locked(session, principal, template_id)
        if row.created_by != principal.user_id and "admin" not in principal.capabilities:
            raise Problem(
                403, "forbidden", "Only the person who saved a template, or an admin, deletes it."
            )
        row.deleted_at = row.updated_at = _now()
        row.updated_by = principal.user_id
        _emit(
            session,
            principal,
            "agent_template",
            row.id,
            "agent_template.deleted",
            template_id=row.id,
            data_space_id=data_space,
        )
        await session.flush()
        await append(
            principal.org_id,
            actor_kind="user",
            actor_id=principal.user_id,
            data_space_id=data_space,
            action="agent_template.deleted",
            object_kind="agent_template",
            object_id=row.id,
            before={"name": row.name},
        )
    return Response(status_code=204)
