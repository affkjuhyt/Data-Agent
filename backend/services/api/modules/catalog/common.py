"""What the routes of sources and of connections share: the event of a change, an account's
OpenBao path, the refused TLS modes."""

from __future__ import annotations

import asyncio
import datetime
import uuid
from typing import Annotated, Any

from fastapi import Path
from sqlalchemy import and_, or_, select, union
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db import uuid7
from libs.dataagent_db.models import catalog
from services.api.kernel.auth import Principal
from services.api.kernel.problems import FieldError, Problem
from services.api.modules.catalog import rules
from services.api.modules.catalog.schemas import SecretReference

ROLE = "svc_catalog"
PathId = Annotated[uuid.UUID, Path(alias="id")]
POLL_AFTER_MS = 2_000


def utc_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def event(
    principal: Principal,
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    event_type: str,
    **payload: Any,
) -> catalog.Outbox:
    return catalog.Outbox(
        id=uuid7(),
        org_id=principal.org_id,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        event_type=event_type,
        payload={k: str(v) if isinstance(v, uuid.UUID) else v for k, v in payload.items()},
    )


def source_test_requested(
    principal: Principal, source: catalog.Source, previous_status: str
) -> catalog.Outbox:
    return event(
        principal,
        "source",
        source.id,
        "source.test_requested",
        source_id=source.id,
        data_space_id=source.data_space_id,
        kind=source.kind,
        status=source.status,
        previous_status=previous_status,
        requested_by=principal.user_id,
    )


async def refs_in_use(session: AsyncSession, org_id: uuid.UUID) -> frozenset[str]:
    """The account paths live sources and connections name: a path may be another one's, so a
    purge keeps these."""
    source, connection = catalog.Source, catalog.Connection
    refs = await session.scalars(
        union(
            select(source.secret_ref).where(source.org_id == org_id, source.deleted_at.is_(None)),
            select(source.writeback_secret_ref).where(
                source.org_id == org_id, source.deleted_at.is_(None)
            ),
            select(connection.secret_ref).where(
                connection.org_id == org_id, connection.deleted_at.is_(None)
            ),
        )
    )
    return frozenset(ref for ref in refs if ref)


def checked_ref(ref: str, principal: Principal, field: str) -> str:
    try:
        return rules.check_secret_ref(ref, principal.org_id)
    except rules.SecretRefOutsideOrg as exc:
        raise Problem(
            422,
            "validation_failed",
            "The secret reference is not a path of your organisation in OpenBao (BR-14).",
            errors=[FieldError(field=f"{field}.secret_ref", code="secret_ref", message=str(exc))],
        ) from exc


def _refused(field: str, code: str, message: str, detail: str) -> Problem:
    return Problem(
        422,
        "validation_failed",
        message,
        errors=[FieldError(field=f"{field}.secret_ref", code=code, message=detail)],
    )


async def _allowed_ref(
    session: AsyncSession,
    principal: Principal,
    space: uuid.UUID,
    ref: str,
    host: str | None,
    field: str,
) -> None:
    """A named account is the caller's Data Space's: every source and connection that used it,
    deleted ones too, is there and at the same server. One nobody uses yet (put in OpenBao by hand) only an
    organisation admin may name, and it then goes to the first server it names."""
    source, connection = catalog.Source, catalog.Connection
    users = (
        await session.execute(
            union(
                select(connection.data_space_id, connection.host).where(
                    connection.org_id == principal.org_id, connection.secret_ref == ref
                ),
                # A source on a connection holds the connection's account, not its own.
                select(source.data_space_id, source.host).where(
                    source.org_id == principal.org_id,
                    or_(
                        and_(source.connection_id.is_(None), source.secret_ref == ref),
                        source.writeback_secret_ref == ref,
                    ),
                ),
            )
        )
    ).all()
    if not users:
        if "admin" not in principal.capabilities:
            raise _refused(
                field,
                "secret_ref_unbound",
                "Only an organisation admin may name an account no source uses yet; "
                "type the account instead.",
                "not used by any source",
            )
        return
    if any(used_space != space for used_space, _ in users):
        raise _refused(
            field,
            "secret_ref_other_space",
            "This account belongs to another Data Space.",
            "another Data Space's",
        )
    if host and any(used and used.lower() != host.lower() for _, used in users):
        raise _refused(
            field,
            "other_server",
            "This account belongs to another server; use a path made for this one.",
            "another server's",
        )


async def credentials_path(
    session: AsyncSession,
    cred: SecretReference,
    principal: Principal,
    space: uuid.UUID,
    owner_id: uuid.UUID,
    field: str,
    host: str | None,
) -> str:
    """The OpenBao path to store, in the folder of `owner_id` (a connection, or a source for its
    write-back account), sent to `host`. A typed account is written first; a path is only
    checked."""
    if cred.secret_ref is not None:
        ref = checked_ref(cred.secret_ref, principal, field)
        await _allowed_ref(session, principal, space, ref, host, field)
        return ref
    from services.api.modules.catalog.vault import SecretStoreError, put_account

    try:
        return await asyncio.to_thread(
            put_account,
            principal.org_id,
            owner_id,
            cred.username or "",
            cred.password or "",
            writeback=field == "writeback_credentials",
        )
    except SecretStoreError as exc:
        raise Problem(503, "source_unavailable", "The secret store is unavailable.") from exc


def refuse_tls(kind: str, sslmode: str | None) -> None:
    if refused := rules.tls_refused(kind, sslmode):
        raise Problem(
            422,
            "validation_failed",
            refused,
            errors=[FieldError(field="sslmode", code="unsupported", message=refused)],
        )
