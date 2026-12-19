"""How events reach the worker.

ADR-06/32: each module writes its events to <schema>.outbox in the transaction
that changes the data; Debezium publishes them to Kafka (topic = event_type,
event id = outbox.id) and consumers dedupe on that id. The dev cluster has no
Kafka Connect yet, so `OutboxTableSource` reads qa.outbox directly: it claims
unpublished rows of the event types the worker handles, FOR UPDATE SKIP LOCKED
so several replicas never take the same row, and stamps published_at in the
same transaction once the handler has committed its own work.

The handlers see only `Event`, so swapping this source for a Kafka consumer is
local to this file. Claiming needs a role that sees every organisation's
outbox rows: svc_outbox_relay may read every outbox row and stamp published_at, nothing else
(its policies are in the DDL); the module roles are scoped to one org by RLS.
"""

from __future__ import annotations

import datetime
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import text

from libs.dataagent_db import outbox_relay, unscoped_session


@dataclass(frozen=True)
class Event:
    event_id: uuid.UUID
    org_id: uuid.UUID
    event_type: str
    aggregate_type: str
    aggregate_id: uuid.UUID
    payload: dict[str, Any]
    # When the outbox row was written, and the schema whose outbox held it (the audit copy's).
    created_at: datetime.datetime | None = None
    outbox: str = ""


Handler = Callable[[Event], Awaitable[None]]


class EventSource(Protocol):
    def claim(self, batch: int) -> Any:
        """An async context manager yielding the claimed events; leaving it without an error
        acknowledges every one of them, an error leaves them for the next claim."""
        ...


class OutboxTableSource:
    def __init__(
        self, *, schema: str, event_types: frozenset[str], role: str = "svc_outbox_relay"
    ) -> None:
        self._schema = schema
        self._types = sorted(event_types)
        self._role = role

    @asynccontextmanager
    async def claim(self, batch: int) -> AsyncIterator[outbox_relay.Claimed[Event]]:
        # The schema name is ours, never input: it is formatted, the rest is bound.
        # A row whose payload names `not_before` is a durable timer (runs.py: reminders, the
        # waiting timeout, retries): it stays unclaimed until then (tab 5 G1.1, until Temporal).
        claim_sql = text(
            f"SELECT id, org_id, event_type, aggregate_type, aggregate_id, payload, created_at "
            f"FROM {self._schema}.outbox "
            f"WHERE {outbox_relay.DUE} AND event_type = ANY(:types) "
            f"AND (payload->>'not_before' IS NULL "
            f"OR (payload->>'not_before')::timestamptz <= now()) "
            f"ORDER BY created_at LIMIT :batch FOR UPDATE SKIP LOCKED"
        )
        async with unscoped_session(self._role) as session:
            rows = (await session.execute(claim_sql, {"types": self._types, "batch": batch})).all()
            events = outbox_relay.Claimed(
                Event(
                    event_id=r.id,
                    org_id=r.org_id,
                    event_type=r.event_type,
                    aggregate_type=r.aggregate_type,
                    aggregate_id=r.aggregate_id,
                    payload=dict(r.payload or {}),
                    created_at=r.created_at,
                    outbox=self._schema,
                )
                for r in rows
            )
            yield events
            if events:
                # PL-02: each event on its own; the audit database has no integration.outbox.
                await outbox_relay.settle(
                    session,
                    self._schema,
                    [e.event_id for e in events],
                    events.failures,
                    dead_letter=self._schema != "audit",
                )
