"""Connections: how a database is reached and with which account, shared by the sources that use it
(UC-04-01).

A connection belongs to the Data Space that made it and is changed only there; `shared` lets the
other Data Spaces of the organisation use it. It is the one place an address or an account is
written: triggers copy it to its sources (schema/csdl/routines/catalog.sql). A route that touches
both locks the connection first, then its sources by id.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Sequence
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import Select, func, null, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db import uuid7
from libs.dataagent_db.models import catalog
from libs.source_drivers import registry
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
from services.api.modules.catalog.common import (
    POLL_AFTER_MS,
    ROLE,
    PathId,
    credentials_path,
    event,
    refs_in_use,
    refuse_tls,
    source_test_requested,
    utc_now,
)
from services.api.modules.catalog.schemas import (
    Accepted,
    ConnectionCreate,
    ConnectionDetail,
    ConnectionPatch,
    ConnectionSource,
    ConnectionView,
    SecretReference,
)

logger = logging.getLogger(__name__)
router = APIRouter()

# Sources that were in use: tested again by themselves once their connection changed.
RETESTED = ("active", "needs_fix", "testing")


def _readable(principal: Principal, space: uuid.UUID) -> Select[tuple[catalog.Connection]]:
    row = catalog.Connection
    return select(row).where(
        row.org_id == principal.org_id,
        row.deleted_at.is_(None),
        or_(row.data_space_id == space, row.shared),
    )


async def readable_connection(
    session: AsyncSession,
    principal: Principal,
    space: uuid.UUID,
    connection_id: uuid.UUID,
    *,
    keep: bool = False,
) -> catalog.Connection:
    """A connection the Data Space may use; `keep` holds it from being deleted until the
    transaction ends."""
    query = _readable(principal, space).where(catalog.Connection.id == connection_id)
    row = await session.scalar(query.with_for_update(read=True) if keep else query)
    if row is None:
        raise Problem(404, "not_found", "Connection not found.")
    return row


async def _owned(
    session: AsyncSession, principal: Principal, space: uuid.UUID, connection_id: uuid.UUID
) -> catalog.Connection:
    row = await session.scalar(
        _readable(principal, space).where(catalog.Connection.id == connection_id).with_for_update()
    )
    if row is None:
        raise Problem(404, "not_found", "Connection not found.")
    if row.data_space_id != space:
        raise Problem(
            403, "forbidden", "A shared connection is changed in the Data Space that owns it."
        )
    return row


async def sources_of(
    session: AsyncSession, connection_id: uuid.UUID, *, lock: bool = False
) -> Sequence[catalog.Source]:
    query = (
        select(catalog.Source)
        .where(catalog.Source.connection_id == connection_id, catalog.Source.deleted_at.is_(None))
        .order_by(catalog.Source.id)
    )
    return (await session.scalars(query.with_for_update() if lock else query)).all()


async def _free_name(session: AsyncSession, space: uuid.UUID, name: str) -> str:
    taken = set(
        await session.scalars(
            select(catalog.Connection.name).where(
                catalog.Connection.data_space_id == space, catalog.Connection.deleted_at.is_(None)
            )
        )
    )
    free, suffix = name, 2
    while free in taken:
        free, suffix = f"{name} ({suffix})", suffix + 1
    return free


async def new_connection(
    session: AsyncSession,
    principal: Principal,
    space: uuid.UUID,
    *,
    name: str,
    kind: str,
    host: str | None,
    port: int | None,
    database_name: str | None,
    sslmode: str | None,
    credentials: SecretReference | None,
    shared: bool = False,
    unique_name: bool = False,
) -> catalog.Connection:
    """`unique_name`: made along with a source, so a taken name gets a number, not a 409."""
    refuse_tls(kind, sslmode)
    connection_id = uuid7()
    row = catalog.Connection(
        id=connection_id,
        org_id=principal.org_id,
        data_space_id=space,
        shared=shared,
        name=await _free_name(session, space, name) if unique_name else name,
        kind=kind,
        host=host,
        port=port,
        database_name=database_name,
        config={"sslmode": sslmode} if sslmode else {},
        secret_ref=(
            await credentials_path(
                session, credentials, principal, space, connection_id, "credentials", host
            )
            if credentials
            else ""
        ),
        status="untested",
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(row)
    session.add(_changed(principal, row, "connection.created", kind=kind))
    await session.flush()
    return row


def _changed(
    principal: Principal, row: catalog.Connection, event_type: str, **payload: Any
) -> catalog.Outbox:
    return event(
        principal,
        "connection",
        row.id,
        event_type,
        connection_id=row.id,
        data_space_id=row.data_space_id,
        **payload,
    )


def _ask_test(session: AsyncSession, principal: Principal, row: catalog.Connection) -> None:
    row.status = "testing"
    row.updated_at, row.updated_by = utc_now(), principal.user_id
    session.add(
        _changed(principal, row, "connection.test_requested", requested_by=principal.user_id)
    )


def write_endpoint(
    session: AsyncSession, principal: Principal, row: catalog.Connection, values: dict[str, Any]
) -> list[str]:
    """Write the address or account values that differ; what the last test found no longer holds,
    so another is asked for. The names of the fields that changed."""
    changed = sorted(name for name, value in values.items() if getattr(row, name) != value)
    if not changed:
        return []
    for name in changed:
        setattr(row, name, values[name])
    row.status_reason = row.last_checked_at = row.db_version = None
    row.last_test = null()  # None would be stored as JSON null
    _ask_test(session, principal, row)
    # Field names only: the account's path stays out of the event.
    session.add(_changed(principal, row, "connection.updated", fields=changed))
    return changed


def _refuse_kept_account(
    row: catalog.Connection, body: ConnectionPatch, sources: Sequence[catalog.Source]
) -> None:
    """A stored account goes only to the server it was typed for, never to a new one."""
    if row.secret_ref and body.credentials is None:
        raise Problem(
            422,
            "validation_failed",
            "Another host or port needs the account again.",
            errors=[
                FieldError(field="credentials", code="required", message="send the account again")
            ],
        )
    writing = sum(1 for s in sources if s.writeback_secret_ref)
    if writing:
        raise Problem(
            409,
            "invalid_state",
            f"{writing} source(s) keep a write-back account for this server.",
            errors=[
                FieldError(field="host", code="writeback_account", message="write-back account")
            ],
        )


async def _retest_sources(
    session: AsyncSession, principal: Principal, sources: Sequence[catalog.Source]
) -> None:
    """Nothing is read through a new address before a test passes: `draft`, not `testing`, which
    the agent still queries. An archived source is tested when it is restored."""
    for source in sources:
        if source.status == "archived":
            continue
        previous = source.status
        source.status, source.status_reason = "draft", "connection_changed"
        source.last_checked_at = source.db_version = None
        source.updated_at, source.updated_by = utc_now(), principal.user_id
        if previous in RETESTED:
            session.add(source_test_requested(principal, source, previous))


async def _detail(
    session: AsyncSession, row: catalog.Connection, space: uuid.UUID
) -> ConnectionDetail:
    await session.flush()
    await session.refresh(row)
    sources = await sources_of(session, row.id)
    return ConnectionDetail(
        **ConnectionView.of(row, len(sources)).model_dump(),
        # A source of another Data Space is counted, never named.
        sources=[
            ConnectionSource(id=s.id, name=s.name, status=s.status)
            for s in sources
            if s.data_space_id == space
        ],
    )


@router.get(
    "/v1/connections",
    response_model=Page[ConnectionView],
    **endpoint("GET", "/v1/connections", operation_id="listConnections"),
)
async def list_connections(
    principal: CurrentPrincipal,
    space: CurrentDataSpace,
    page: Annotated[PageRequest, Depends(page_request)],
    order: Annotated[
        Order,
        Depends(
            order_by(
                "created_at", "updated_at", "name", "kind", "status", default="created_at desc"
            )
        ),
    ],
    status: str | None = None,
    kind: str | None = None,
) -> Page[ConnectionView]:
    row = catalog.Connection
    query = _readable(principal, space)
    if status:
        query = query.where(row.status == status)
    if kind:
        query = query.where(row.kind == kind)
    query = keyset(
        query,
        columns={
            "created_at": row.created_at,
            "updated_at": row.updated_at,
            "name": row.name,
            "kind": row.kind,
            "status": row.status,
        },
        tiebreak=row.id,
        order=order,
        page=page,
    )
    async with transaction(ROLE, principal) as session:
        rows, token = next_page(list((await session.scalars(query)).all()), order=order, page=page)
        used = (
            await session.execute(
                select(catalog.Source.connection_id, func.count())
                .where(
                    catalog.Source.connection_id.in_([r.id for r in rows]),
                    catalog.Source.deleted_at.is_(None),
                )
                .group_by(catalog.Source.connection_id)
            )
        ).all()
    counts = {row[0]: int(row[1]) for row in used}
    return Page(
        items=[ConnectionView.of(r, counts.get(r.id, 0)) for r in rows], next_page_token=token
    )


@router.post(
    "/v1/connections",
    status_code=201,
    response_model=ConnectionDetail,
    **endpoint("POST", "/v1/connections", operation_id="createConnection"),
)
async def create_connection(
    body: ConnectionCreate, principal: CurrentPrincipal, space: CurrentDataSpace
) -> ConnectionDetail:
    if body.kind not in registry.REGISTRY:
        raise Problem(
            422,
            "validation_failed",
            f"No driver reads a {body.kind} connection.",
            errors=[
                FieldError(field="kind", code="unsupported", message="no driver for this kind")
            ],
        )
    async with transaction(ROLE, principal) as session:
        row = await new_connection(session, principal, space, **dict(body))
        return await _detail(session, row, space)


@router.get(
    "/v1/connections/{id}",
    response_model=ConnectionDetail,
    **endpoint("GET", "/v1/connections/{id}", operation_id="getConnection"),
)
async def get_connection(
    connection_id: PathId, principal: CurrentPrincipal, space: CurrentDataSpace
) -> ConnectionDetail:
    async with transaction(ROLE, principal) as session:
        row = await readable_connection(session, principal, space, connection_id)
        return await _detail(session, row, space)


@router.patch(
    "/v1/connections/{id}",
    response_model=ConnectionDetail,
    **endpoint("PATCH", "/v1/connections/{id}", operation_id="updateConnection"),
)
async def update_connection(
    body: ConnectionPatch,
    connection_id: PathId,
    principal: CurrentPrincipal,
    space: CurrentDataSpace,
    request: Request,
) -> ConnectionDetail:
    sent = body.model_dump(exclude_unset=True, exclude={"credentials", "sslmode"})
    async with transaction(ROLE, principal) as session:
        row = await _owned(session, principal, space, connection_id)
        still_current(request, row.updated_at)
        sources = await sources_of(session, row.id, lock=True)
        if body.shared is False and any(s.data_space_id != space for s in sources):
            raise Problem(
                409,
                "invalid_state",
                "Sources of another Data Space still use this connection.",
                errors=[FieldError(field="shared", code="in_use", message="used elsewhere")],
            )
        if any(k in sent and sent[k] != getattr(row, k) for k in ("host", "port")):
            _refuse_kept_account(row, body, sources)
        labels = {k: sent.pop(k) for k in ("name", "shared") if k in sent}
        relabelled = sorted(k for k, value in labels.items() if getattr(row, k) != value)
        for name in relabelled:
            setattr(row, name, labels[name])
        if relabelled:
            row.updated_at, row.updated_by = utc_now(), principal.user_id
            session.add(_changed(principal, row, "connection.updated", fields=relabelled))
        if body.sslmode is not None:
            refuse_tls(row.kind, body.sslmode)
            sent["config"] = {**row.config, "sslmode": body.sslmode}
        if body.credentials is not None:
            sent["secret_ref"] = await credentials_path(
                session,
                body.credentials,
                principal,
                row.data_space_id,
                row.id,
                "credentials",
                sent.get("host", row.host),
            )
        if write_endpoint(session, principal, row, sent):
            await _retest_sources(session, principal, sources)
        return await _detail(session, row, space)


@router.delete(
    "/v1/connections/{id}",
    status_code=204,
    **endpoint("DELETE", "/v1/connections/{id}", operation_id="deleteConnection"),
)
async def delete_connection(
    connection_id: PathId, principal: CurrentPrincipal, space: CurrentDataSpace
) -> Response:
    """A soft delete, of a connection no source uses (an archived one can be restored, so it
    counts); its stored accounts are purged after the commit."""
    async with transaction(ROLE, principal) as session:
        row = await _owned(session, principal, space, connection_id)
        sources = await sources_of(session, row.id)
        if sources:
            raise Problem(
                409,
                "invalid_state",
                f"{len(sources)} source(s) still use this connection.",
                errors=[
                    FieldError(field="sources", code="in_use", message=s.name)
                    for s in sources
                    if s.data_space_id == space
                ],
            )
        row.deleted_at = row.updated_at = utc_now()
        row.updated_by = principal.user_id
        session.add(_changed(principal, row, "connection.deleted"))
        await session.flush()
        used = await refs_in_use(session, principal.org_id)
    from services.api.modules.catalog.vault import ACCOUNT, SecretStoreError, purge_accounts

    try:
        await asyncio.to_thread(
            purge_accounts, principal.org_id, connection_id, only=ACCOUNT, keep=used
        )
    except SecretStoreError as exc:
        logger.warning("connection %s deleted; its accounts stay: %s", connection_id, exc)
    return Response(status_code=204)


@router.post(
    "/v1/connections/{id}:test",
    status_code=202,
    response_model=Accepted,
    **endpoint("POST", "/v1/connections/{id}:test", operation_id="testConnection"),
)
async def test_connection(
    connection_id: PathId, principal: CurrentPrincipal, space: CurrentDataSpace, response: Response
) -> Accepted:
    async with transaction(ROLE, principal) as session:
        row = await _owned(session, principal, space, connection_id)
        _ask_test(session, principal, row)
    response.headers["Location"] = f"/v1/connections/{connection_id}"
    return Accepted(id=connection_id, status="testing", poll_after_ms=POLL_AFTER_MS)
