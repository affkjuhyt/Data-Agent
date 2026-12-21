"""The outbox relay every worker runs until Debezium publishes the outboxes (ADR-06).

A claim is a lease, not a held transaction: it commits `attempts + 1` and `next_attempt_at = now()
+ lease` at once, the handler runs outside any relay transaction, and each event is then acked or
failed on its own. A heartbeat moves the lease while the batch runs. A worker that dies mid-event
lets the lease expire; the event comes back already counted, so one that kills the process reaches
DEAD_AFTER and is buried instead of crashing the worker forever.

- handled: `published_at`;
- raised: `last_error`, not due again before the backoff (BACKOFF_MINUTES after try n);
- the DEAD_AFTER-th try failed or never returned: `dead_at`, and an `outbox.dead_letter` on
  integration.outbox, which worker-agent turns into a notice to the organisation's admins
  (worker_agent/dead_letter.py). The audit database has no integration.outbox: there the dead
  event is logged only.

Delivery stays at least once: a handler commits its own work before the ack. A payload naming
`not_before` is a durable timer: not claimed before then.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime
import json
import logging
import os
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db.base import uuid7
from libs.dataagent_db.session import unscoped_session

logger = logging.getLogger(__name__)

BACKOFF_MINUTES = (5, 15, 60, 180)
DEAD_AFTER = 5
LEASE_SECONDS = float(os.environ.get("OUTBOX_LEASE_SECONDS", "300"))
DUE = (
    "published_at IS NULL AND dead_at IS NULL "
    "AND (next_attempt_at IS NULL OR next_attempt_at <= now())"
)
# The error a row keeps: enough to read the cause, never a whole traceback in a table.
ERROR_CHARS = 2_000
DIED_WHILE_HANDLING = "the worker stopped while handling it (its lease expired)"
_EPOCH = datetime.datetime.min.replace(tzinfo=datetime.UTC)


@dataclass(frozen=True)
class Event:
    event_id: uuid.UUID
    org_id: uuid.UUID
    event_type: str
    aggregate_type: str
    aggregate_id: uuid.UUID
    payload: dict[str, Any]
    # When the outbox row was written, and the schema whose outbox held it.
    created_at: datetime.datetime | None = None
    outbox: str = ""


Handler = Callable[[Event], Awaitable[None]]
H = TypeVar("H")


class EventSource(Protocol):
    lease_seconds: float

    async def claim(self, batch: int) -> list[Event]: ...

    async def extend(self, event_ids: list[uuid.UUID]) -> None: ...

    async def ack(self, event_id: uuid.UUID) -> None: ...

    async def fail(self, event_id: uuid.UUID, error: BaseException) -> None: ...


def _backoff_minutes() -> str:
    whens = " ".join(f"WHEN {n + 1} THEN {m}" for n, m in enumerate(BACKOFF_MINUTES))
    return f"CASE attempts {whens} ELSE {BACKOFF_MINUTES[-1]} END"


class OutboxTableSource:
    """`<schema>.outbox` claimed as `role`; `schema` is ours (a constant), never input."""

    def __init__(
        self,
        *,
        schema: str,
        event_types: frozenset[str],
        role: str = "svc_outbox_relay",
        lease_seconds: float = LEASE_SECONDS,
    ) -> None:
        self.schema = schema
        self.event_types = event_types
        self.lease_seconds = lease_seconds
        self._types = sorted(event_types)
        self.role = role
        self._dead_letter = schema != "audit"
        due = (
            f"FROM {schema}.outbox WHERE {DUE} AND event_type = ANY(:types) "
            "AND (payload->>'not_before' IS NULL "
            "OR (payload->>'not_before')::timestamptz <= now())"
        )
        self._bury_sql = text(
            f"UPDATE {schema}.outbox SET dead_at = now(), last_error = :error WHERE id IN ("
            f"SELECT id {due} AND attempts >= :dead_after LIMIT :batch FOR UPDATE SKIP LOCKED) "
            "RETURNING id, org_id, event_type, aggregate_type, aggregate_id, attempts"
        )
        self._claim_sql = text(
            f"UPDATE {schema}.outbox SET attempts = attempts + 1, "
            "next_attempt_at = now() + make_interval(secs => :lease) WHERE id IN ("
            f"SELECT id {due} AND attempts < :dead_after "
            "ORDER BY created_at LIMIT :batch FOR UPDATE SKIP LOCKED) "
            "RETURNING id, org_id, event_type, aggregate_type, aggregate_id, payload, created_at"
        )
        self._extend_sql = text(
            f"UPDATE {schema}.outbox SET next_attempt_at = now() + make_interval(secs => :lease) "
            "WHERE id = ANY(:ids) AND published_at IS NULL AND dead_at IS NULL"
        )
        self._ack_sql = text(f"UPDATE {schema}.outbox SET published_at = now() WHERE id = :id")
        self._fail_sql = text(
            f"UPDATE {schema}.outbox SET last_error = :error, "
            f"next_attempt_at = now() + make_interval(mins => {_backoff_minutes()}), "
            f"dead_at = CASE WHEN attempts >= {DEAD_AFTER} THEN now() END "
            "WHERE id = :id AND published_at IS NULL AND dead_at IS NULL "
            "RETURNING id, org_id, event_type, aggregate_type, aggregate_id, attempts, dead_at"
        )

    async def claim(self, batch: int) -> list[Event]:
        """Lease up to `batch` due events, committed before any handler runs."""
        params = {"types": self._types, "batch": batch, "dead_after": DEAD_AFTER}
        async with unscoped_session(self.role) as session:
            buried = await session.execute(self._bury_sql, {**params, "error": DIED_WHILE_HANDLING})
            for row in buried.all():
                await self._died(session, row, DIED_WHILE_HANDLING)
            rows = (
                await session.execute(self._claim_sql, {**params, "lease": self.lease_seconds})
            ).all()
        events = [
            Event(
                event_id=r.id,
                org_id=r.org_id,
                event_type=r.event_type,
                aggregate_type=r.aggregate_type,
                aggregate_id=r.aggregate_id,
                payload=dict(r.payload or {}),
                created_at=r.created_at,
                outbox=self.schema,
            )
            for r in rows
        ]
        return sorted(events, key=lambda e: e.created_at or _EPOCH)

    async def extend(self, event_ids: list[uuid.UUID]) -> None:
        async with unscoped_session(self.role) as session:
            await session.execute(self._extend_sql, {"ids": event_ids, "lease": self.lease_seconds})

    async def ack(self, event_id: uuid.UUID) -> None:
        async with unscoped_session(self.role) as session:
            await session.execute(self._ack_sql, {"id": event_id})

    async def fail(self, event_id: uuid.UUID, error: BaseException) -> None:
        message = f"{type(error).__name__}: {error}"[:ERROR_CHARS]
        async with unscoped_session(self.role) as session:
            row = (
                await session.execute(self._fail_sql, {"id": event_id, "error": message})
            ).one_or_none()
            if row is None:
                return
            if row.dead_at is None:
                logger.warning(
                    "outbox | %s.%s %s failed (try %s), retried later: %s",
                    self.schema,
                    row.event_type,
                    event_id,
                    row.attempts,
                    message,
                )
                return
            await self._died(session, row, message)

    async def _died(self, session: AsyncSession, row: Any, error: str) -> None:
        logger.error(
            "outbox | %s.%s %s is dead after %s tries: %s",
            self.schema,
            row.event_type,
            row.id,
            row.attempts,
            error,
        )
        if not self._dead_letter:
            return
        dead = {
            "schema": self.schema,
            "event_id": str(row.id),
            "event_type": row.event_type,
            "aggregate_type": row.aggregate_type,
            "aggregate_id": str(row.aggregate_id),
            "attempts": row.attempts,
            "last_error": error,
        }
        await session.execute(
            text(
                "INSERT INTO integration.outbox (id, org_id, aggregate_type, aggregate_id,"
                " event_type, payload) VALUES (:id, :org_id, 'outbox_event', :event_id,"
                " 'outbox.dead_letter', CAST(:payload AS jsonb))"
            ),
            {"id": uuid7(), "org_id": row.org_id, "event_id": row.id, "payload": json.dumps(dead)},
        )


async def _call(event: Event, handler: Any) -> None:
    await handler(event)


async def relay(
    source: EventSource,
    handlers: Mapping[str, H],
    *,
    batch: int,
    run: Callable[[Event, H], Awaitable[Any]] = _call,
) -> int:
    """Claim one batch and handle it event by event; returns how many were claimed.

    `run(event, handler)` calls the handler, so a worker can wrap it (metrics, locale) or pass
    what its handlers take besides the event."""
    events = await source.claim(batch)
    if not events:
        return 0
    pending = [e.event_id for e in events]

    async def keep_leased() -> None:
        while True:
            await asyncio.sleep(source.lease_seconds / 3)
            try:
                await source.extend(list(pending))
            except Exception:
                logger.exception("outbox | lease of %s events not extended", len(pending))

    heartbeat = asyncio.create_task(keep_leased())
    try:
        for event in events:
            try:
                await run(event, handlers[event.event_type])
            except Exception as error:
                logger.exception("outbox | %s %s failed", event.event_type, event.event_id)
                await source.fail(event.event_id, error)
            else:
                await source.ack(event.event_id)
            pending.remove(event.event_id)
    finally:
        heartbeat.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await heartbeat
    return len(events)
