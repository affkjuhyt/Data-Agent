"""`audit.requested` into the audit log (BR-47).

The api, the worker and a few triggers (routines/governance.sql, qa.sql) write this event to their
outbox in the transaction that changes the data; this copies it into audit.audit_log of the audit
database as svc_audit_worker, which may only insert there. The row takes the event's id, so a
second delivery (the outbox is stamped in the other database, after this commits) adds nothing:
the claim holds the outbox row's lock, so no other worker checks the same id meanwhile.
"""

from __future__ import annotations

import datetime
import uuid
from typing import Any

from sqlalchemy import exists, select

from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import audit
from libs.dataagent_db.outbox_relay import Event, Handler

ROLE = "svc_audit_worker"
EVENT_TYPE = "audit.requested"


def _uuid(value: Any) -> uuid.UUID | None:
    return uuid.UUID(str(value)) if value else None


def row(event: Event) -> dict[str, Any]:
    """The audit_log columns of one event; seq, prev_hash and hash are the chain trigger's."""
    payload = event.payload
    user = _uuid(payload.get("actor_id"))
    # As the access log files a client's call: actor_id is the user it acts for.
    actor_kind = "client" if payload.get("client_id") else "user" if user else "system"
    return {
        "id": event.event_id,
        "org_id": event.org_id,
        "occurred_at": event.created_at or datetime.datetime.now(datetime.UTC),
        "actor_kind": actor_kind,
        "actor_id": user,
        "data_space_id": _uuid(payload.get("data_space_id")),
        "service": event.outbox or "worker-agent",
        "action": payload["action"],
        "object_kind": payload.get("object_kind"),
        "object_id": _uuid(payload.get("object_id")),
        "outcome": "ok",
        "before": payload.get("before"),
        "after": payload.get("after"),
        "seq": 0,
        "prev_hash": "",
        "hash": "",
    }


async def record(event: Event) -> None:
    values = row(event)
    async with scoped_session(ROLE, event.org_id, values["actor_id"]) as session:
        if not await session.scalar(select(exists().where(audit.AuditLog.id == event.event_id))):
            session.add(audit.AuditLog(**values))


HANDLERS: dict[str, Handler] = {EVENT_TYPE: record}
