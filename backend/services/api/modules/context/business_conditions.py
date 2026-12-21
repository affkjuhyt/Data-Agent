"""Business conditions (DF-28): named, reusable, versioned filters a metric references by code.

CRUD + a lightweight review path (UC-07-03): a steward creates a condition (draft version), submits
it (pending_review), and a second person certifies it through the inbox (semantic_review opens the
proposal on `business_condition.submitted`, applies it on `proposal.decided`). The compiler reads
only the certified version (semantic/loader.py). A condition's definition lives in its versions; a
change of definition is a new version, so the certified one keeps scoping answers until the new one
is certified. OCC is ETag + updated_at + row lock like every context asset (kernel/etag.py, DF-18).
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Path, Query, Request, Response
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db import uuid7
from libs.dataagent_db.models import context
from services.api.catalogue import endpoint
from services.api.kernel.auth import CurrentDataSpace, CurrentPrincipal, Principal
from services.api.kernel.db import transaction
from services.api.kernel.etag import still_current
from services.api.kernel.pagination import Page
from services.api.kernel.problems import Problem
from services.api.modules.context.common import (
    ROLE,
    ContextPage,
    emit,
    field_error,
    keyset_page,
    now,
)
from services.api.modules.context.schemas import (
    BusinessConditionCreate,
    BusinessConditionDetail,
    BusinessConditionPatch,
    BusinessConditionVersionCreate,
    BusinessConditionVersionView,
    BusinessConditionView,
)
from services.api.modules.context.semantic_yaml import _condition_dims

router = APIRouter()


async def _condition(
    session: AsyncSession,
    condition_id: uuid.UUID,
    principal: Principal,
    data_space: uuid.UUID,
    *,
    lock: bool = False,
) -> context.BusinessCondition:
    query = select(context.BusinessCondition).where(
        context.BusinessCondition.id == condition_id,
        context.BusinessCondition.org_id == principal.org_id,
        context.BusinessCondition.data_space_id == data_space,
    )
    if lock:
        query = query.with_for_update()
    row = await session.scalar(query)
    if row is None:
        raise Problem(404, "not_found", "Business condition not found.")
    return row


async def _used_by(session: AsyncSession, data_space: uuid.UUID, code: str) -> list[uuid.UUID]:
    """Ids of metrics whose version in force references this condition code (dependency guard)."""
    rows = await session.scalars(
        select(context.Metric.id)
        .join(context.MetricVersion, context.MetricVersion.metric_id == context.Metric.id)
        .where(
            context.Metric.data_space_id == data_space,
            context.MetricVersion.version == context.Metric.current_version,
            func.array_position(context.MetricVersion.business_condition_codes, code).is_not(None),
        )
    )
    return list(rows.all())


async def _validate_tree(
    session: AsyncSession, data_space: uuid.UUID, tree: dict[str, Any]
) -> None:
    problems: list[str] = []
    used = _condition_dims(tree, "tree", problems)
    if problems:
        raise field_error("tree", "; ".join(problems))
    known = set(
        (
            await session.scalars(
                select(context.SemanticDimension.code).where(
                    context.SemanticDimension.data_space_id == data_space
                )
            )
        ).all()
    )
    missing = sorted(used - known)
    if missing:
        raise field_error(
            "tree", f"tree names a dimension outside this Data Space: {', '.join(missing)}"
        )


async def _versions(
    session: AsyncSession, condition_id: uuid.UUID
) -> list[context.BusinessConditionVersion]:
    return list(
        (
            await session.scalars(
                select(context.BusinessConditionVersion)
                .where(context.BusinessConditionVersion.business_condition_id == condition_id)
                .order_by(context.BusinessConditionVersion.version.desc())
            )
        ).all()
    )


async def _detail(
    session: AsyncSession, row: context.BusinessCondition, data_space: uuid.UUID
) -> BusinessConditionDetail:
    detail = BusinessConditionDetail.model_validate(row)
    detail.versions = [
        BusinessConditionVersionView.model_validate(v) for v in await _versions(session, row.id)
    ]
    detail.used_by_metric_ids = await _used_by(session, data_space, row.code)
    return detail


def _new_version(
    principal: Principal,
    condition_id: uuid.UUID,
    version: int,
    body: BusinessConditionVersionCreate,
) -> context.BusinessConditionVersion:
    return context.BusinessConditionVersion(
        id=uuid7(),
        org_id=principal.org_id,
        business_condition_id=condition_id,
        version=version,
        display_name=body.display_name,
        tree=body.tree,
        status="draft",
        created_by=principal.user_id,
    )


@router.get(
    "/v1/business-conditions",
    response_model=Page[BusinessConditionView],
    **endpoint("GET", "/v1/business-conditions", operation_id="listBusinessConditions"),
)
async def list_business_conditions(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: ContextPage,
    q: Annotated[str | None, Query(max_length=200)] = None,
    status: Annotated[str | None, Query(max_length=40)] = None,
) -> Page[BusinessConditionView]:
    model = context.BusinessCondition
    query = select(model).where(model.org_id == principal.org_id, model.data_space_id == data_space)
    if status:
        query = query.where(model.status == status)
    if q:
        query = query.where(
            or_(
                model.code.icontains(q, autoescape=True),
                model.display_name.icontains(q, autoescape=True),
            )
        )
    async with transaction(ROLE, principal) as session:
        items, token = await keyset_page(
            session, query, model, page, BusinessConditionView.model_validate
        )
    return Page[BusinessConditionView](items=items, next_page_token=token)


@router.post(
    "/v1/business-conditions",
    status_code=201,
    response_model=BusinessConditionDetail,
    **endpoint("POST", "/v1/business-conditions", operation_id="createBusinessCondition"),
)
async def create_business_condition(
    body: BusinessConditionCreate, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> BusinessConditionDetail:
    async with transaction(ROLE, principal) as session:
        if body.definition is not None:
            await _validate_tree(session, data_space, body.definition.tree)
        row = context.BusinessCondition(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=data_space,
            code=body.code,
            display_name=body.display_name,
            description=body.description,
            current_version=None,  # no version in force until one is certified
            status="active",
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(row)
        await session.flush()  # UNIQUE (data_space_id, code) -> 409 before the version
        version = None
        if body.definition is not None:
            version = _new_version(principal, row.id, 1, body.definition)
            session.add(version)
        emit(
            session,
            principal,
            "business_condition",
            row.id,
            "business_condition.created",
            business_condition_id=row.id,
            data_space_id=data_space,
            code=row.code,
            status=row.status,
            version_id=version.id if version else None,
            created_by=principal.user_id,
        )
        await session.flush()
        return await _detail(session, row, data_space)


@router.get(
    "/v1/business-conditions/{id}",
    response_model=BusinessConditionDetail,
    **endpoint("GET", "/v1/business-conditions/{id}", operation_id="getBusinessCondition"),
)
async def get_business_condition(
    condition_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> BusinessConditionDetail:
    async with transaction(ROLE, principal) as session:
        row = await _condition(session, condition_id, principal, data_space)
        return await _detail(session, row, data_space)


@router.post(
    "/v1/business-conditions/{id}/versions",
    status_code=201,
    response_model=BusinessConditionVersionView,
    **endpoint(
        "POST",
        "/v1/business-conditions/{id}/versions",
        operation_id="createBusinessConditionVersion",
    ),
)
async def create_version(
    body: BusinessConditionVersionCreate,
    condition_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> BusinessConditionVersionView:
    async with transaction(ROLE, principal) as session:
        row = await _condition(session, condition_id, principal, data_space, lock=True)
        await _validate_tree(session, data_space, body.tree)
        existing = await _versions(session, row.id)
        latest = existing[0] if existing else None
        version = _new_version(principal, row.id, (latest.version if latest else 0) + 1, body)
        session.add(version)
        row.updated_by, row.updated_at = principal.user_id, now()
        emit(
            session,
            principal,
            "business_condition_version",
            version.id,
            "business_condition_version.created",
            business_condition_id=row.id,
            version_id=version.id,
            version=version.version,
            data_space_id=data_space,
            status=version.status,
            created_by=principal.user_id,
        )
        await session.flush()
        return BusinessConditionVersionView.model_validate(version)


@router.patch(
    "/v1/business-conditions/{id}",
    response_model=BusinessConditionView,
    **endpoint("PATCH", "/v1/business-conditions/{id}", operation_id="updateBusinessCondition"),
)
async def update_business_condition(
    body: BusinessConditionPatch,
    condition_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    request: Request,
) -> BusinessConditionView:
    async with transaction(ROLE, principal) as session:
        row = await _condition(session, condition_id, principal, data_space, lock=True)
        still_current(request, row.updated_at)
        if body.display_name is not None:
            row.display_name = body.display_name
        if body.description is not None:
            row.description = body.description
        row.updated_by, row.updated_at = principal.user_id, now()
        emit(
            session,
            principal,
            "business_condition",
            row.id,
            "business_condition.updated",
            business_condition_id=row.id,
            data_space_id=data_space,
            changed=list(body.model_dump(exclude_unset=True)),
        )
        await session.flush()
        return BusinessConditionView.model_validate(row)


@router.post(
    "/v1/business-conditions/{id}/versions/{version}:submit",
    response_model=BusinessConditionVersionView,
    **endpoint(
        "POST",
        "/v1/business-conditions/{id}/versions/{version}:submit",
        operation_id="submitBusinessConditionVersion",
    ),
)
async def submit_version(
    condition_id: Annotated[uuid.UUID, Path(alias="id")],
    version_no: Annotated[int, Path(alias="version", ge=1)],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> BusinessConditionVersionView:
    async with transaction(ROLE, principal) as session:
        row = await _condition(session, condition_id, principal, data_space, lock=True)
        version = await session.scalar(
            select(context.BusinessConditionVersion)
            .where(
                context.BusinessConditionVersion.business_condition_id == row.id,
                context.BusinessConditionVersion.version == version_no,
            )
            .with_for_update()
        )
        if version is None:
            raise Problem(404, "not_found", "Version not found.")
        if version.status != "draft":
            raise Problem(409, "conflict", f"A {version.status} version cannot be submitted.")
        version.status = "pending_review"
        row.updated_by, row.updated_at = principal.user_id, now()
        emit(
            session,
            principal,
            "business_condition_version",
            version.id,
            "business_condition.submitted",
            business_condition_id=row.id,
            version_id=version.id,
            version=version.version,
            data_space_id=data_space,
            submitted_by=principal.user_id,
        )
        await session.flush()
        return BusinessConditionVersionView.model_validate(version)


@router.delete(
    "/v1/business-conditions/{id}",
    status_code=204,
    **endpoint("DELETE", "/v1/business-conditions/{id}", operation_id="retireBusinessCondition"),
)
async def retire_business_condition(
    condition_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> Response:
    async with transaction(ROLE, principal) as session:
        row = await _condition(session, condition_id, principal, data_space, lock=True)
        used = await _used_by(session, data_space, row.code)
        if used:
            raise Problem(
                409,
                "conflict",
                f"The condition is used by {len(used)} metric(s); change them first.",
            )
        row.status = "retired"
        row.updated_by, row.updated_at = principal.user_id, now()
        emit(
            session,
            principal,
            "business_condition",
            row.id,
            "business_condition.retired",
            business_condition_id=row.id,
            data_space_id=data_space,
        )
        await session.flush()
    return Response(status_code=204)
