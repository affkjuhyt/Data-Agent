"""What an `audit.requested` event becomes in the audit log (audit_requests.py, PL-27)."""

from __future__ import annotations

import datetime
import uuid

import pytest

from libs.dataagent_db.outbox_relay import Event
from services.worker_agent.audit_requests import row

pytestmark = pytest.mark.unit

USER = uuid.uuid4()
OBJECT = uuid.uuid4()
AT = datetime.datetime(2026, 12, 19, 8, 30, tzinfo=datetime.UTC)


def _event(**payload: object) -> Event:
    return Event(
        event_id=uuid.uuid4(),
        org_id=uuid.uuid4(),
        event_type="audit.requested",
        aggregate_type="alert",
        aggregate_id=OBJECT,
        payload={
            "action": "alert.reopen",
            "object_kind": "alert",
            "object_id": str(OBJECT),
            **payload,
        },
        created_at=AT,
        outbox="monitor",
    )


@pytest.mark.parametrize(
    ("payload", "kind", "actor"),
    [
        ({"actor_id": str(USER), "client_id": None}, "user", USER),
        ({"actor_id": str(USER), "client_id": "mcp-client"}, "client", USER),
        ({}, "system", None),
    ],
    ids=["user", "client", "trigger"],
)
def test_the_actor_is_told_apart(payload, kind, actor):
    values = row(_event(**payload))
    assert (values["actor_kind"], values["actor_id"]) == (kind, actor)


def test_the_row_is_the_events_own():
    event = _event(actor_id=str(USER), before={"status": "closed"}, after={"status": "open"})
    values = row(event)
    assert values["id"] == event.event_id and values["org_id"] == event.org_id
    assert values["occurred_at"] == AT
    assert values["service"] == "monitor"
    assert values["object_id"] == OBJECT
    assert (values["before"], values["after"]) == ({"status": "closed"}, {"status": "open"})
    assert values["outcome"] == "ok"
