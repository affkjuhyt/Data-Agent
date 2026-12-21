"""Data elements: reusable business value-domain standards (DF-36b, UC-07-01).

A steward declares a value-domain once (base type, unit, decimals, format, range, length, allowed
values, a validation pattern, an example); dimensions and measures may name it, and the agent's
planner reads it. Written as read, like a dimension or a measure (no review of its own); a retire is
refused while a measure or a dimension still names it (the reference guard, after qOntology).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Path, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db import uuid7
from libs.dataagent_db.models import context
from services.api.catalogue import endpoint
from services.api.kernel.auth import CurrentDataSpace, CurrentPrincipal, Principal
from services.api.kernel.db import transaction
from services.api.kernel.pagination import Page
from services.api.kernel.problems import Problem
from services.api.modules.context.common import ROLE, ContextPage, keyset_page, now
from services.api.modules.context.schemas import (
    DataElementCreate,
    DataElementPatch,
    DataElementView,
)

router = APIRouter()

PathId = Annotated[uuid.UUID, Path(alias="id")]


@router.get(
    "/v1/data-elements",
    response_model=Page[DataElementView],
    **endpoint("GET", "/v1/data-elements", operation_id="listDataElements"),
)
async def list_data_elements(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: ContextPage,
    status: str | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
) -> Page[DataElementView]:
    de = context.DataElement
    query = select(de).where(de.org_id == principal.org_id, de.data_space_id == data_space)
    if status:
        query = query.where(de.status == status)
    if q:
        query = query.where(
            or_(de.code.icontains(q, autoescape=True), de.name.icontains(q, autoescape=True))
        )
    async with transaction(ROLE, principal) as session:
        rows, token = await keyset_page(session, query, de, page, lambda r: r)
        items = [DataElementView.model_validate(r) for r in rows]
    return Page(items=items, next_page_token=token)


@router.post(
    "/v1/data-elements",
    status_code=201,
    response_model=DataElementView,
    **endpoint("POST", "/v1/data-elements", operation_id="createDataElement"),
)
async def create_data_element(
    body: DataElementCreate, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> DataElementView:
    async with transaction(ROLE, principal) as session:
        row = context.DataElement(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=data_space,
            status="active",
            created_by=principal.user_id,
            updated_by=principal.user_id,
            **body.model_dump(),
        )
        session.add(row)
        # The partial unique (data_space_id, code) answers 409 conflict here.
        await session.flush()
        await session.refresh(row)
        return DataElementView.model_validate(row)


async def _get(
    session: AsyncSession, principal: Principal, data_space: uuid.UUID, de_id: uuid.UUID
) -> context.DataElement:
    row = await session.scalar(
        select(context.DataElement).where(
            context.DataElement.id == de_id,
            context.DataElement.org_id == principal.org_id,
            context.DataElement.data_space_id == data_space,
        )
    )
    if row is None:
        raise Problem(404, "not_found", "No data element with this id in this Data Space.")
    return row


@router.get(
    "/v1/data-elements/{id}",
    response_model=DataElementView,
    **endpoint("GET", "/v1/data-elements/{id}", operation_id="getDataElement"),
)
async def get_data_element(
    de_id: PathId, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> DataElementView:
    async with transaction(ROLE, principal) as session:
        return DataElementView.model_validate(await _get(session, principal, data_space, de_id))


@router.patch(
    "/v1/data-elements/{id}",
    response_model=DataElementView,
    **endpoint("PATCH", "/v1/data-elements/{id}", operation_id="updateDataElement"),
)
async def update_data_element(
    de_id: PathId, body: DataElementPatch, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> DataElementView:
    async with transaction(ROLE, principal) as session:
        row = await _get(session, principal, data_space, de_id)
        if row.status == "retired":
            raise Problem(409, "invalid_state", "A retired data element is not edited.")
        for key, value in body.model_dump(exclude_unset=True).items():
            setattr(row, key, value)
        row.updated_by, row.updated_at = principal.user_id, now()
        await session.flush()
        await session.refresh(row)
        return DataElementView.model_validate(row)


@router.post(
    "/v1/data-elements/{id}:retire",
    response_model=DataElementView,
    **endpoint("POST", "/v1/data-elements/{id}:retire", operation_id="retireDataElement"),
)
async def retire_data_element(
    de_id: PathId, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> DataElementView:
    async with transaction(ROLE, principal) as session:
        row = await _get(session, principal, data_space, de_id)
        # Reference guard (after qOntology's ConstraintReferenceGuard): a value-domain still named by
        # a measure or a dimension is not retired, or their definition would point at nothing.
        used = (
            await session.scalar(
                select(func.count()).where(
                    context.SemanticMeasure.data_element_id == de_id,
                )
            )
            or 0
        )
        used += (
            await session.scalar(
                select(func.count()).where(
                    context.SemanticDimension.data_element_id == de_id,
                )
            )
            or 0
        )
        if used:
            raise Problem(
                409, "in_use", f"{used} measure(s)/dimension(s) still name this data element."
            )
        row.status = "retired"
        row.updated_by, row.updated_at = principal.user_id, now()
        await session.flush()
        await session.refresh(row)
        return DataElementView.model_validate(row)
