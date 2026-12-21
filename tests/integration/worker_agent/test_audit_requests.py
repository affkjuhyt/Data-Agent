"""`audit.requested` from any outbox lands once in the audit log, chained (PL-27, BR-47)."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator

import psycopg2
import pytest

from libs.dataagent_db.outbox_relay import Event
from services.worker_agent import audit_requests
from services.worker_agent.main import HANDLERS, run_once, sources

from .conftest import Seed

pytestmark = [pytest.mark.integration]


@pytest.fixture
def audit_db(ddl_server: dict[str, str]) -> Iterator[psycopg2.extensions.connection]:
    conn = psycopg2.connect(ddl_server["dataagent_audit"])
    conn.autocommit = True
    yield conn
    conn.close()


def _org(seed: Seed) -> uuid.UUID:
    return seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Tổ chức thử")


def _requested(seed: Seed, schema: str, org: uuid.UUID, **payload: object) -> uuid.UUID:
    event = uuid.uuid4()
    with seed.conn.cursor() as cur:
        cur.execute(
            f"INSERT INTO {schema}.outbox (id, org_id, aggregate_type, aggregate_id, event_type,"
            " payload) VALUES (%s, %s, 'model_provider', %s, 'audit.requested', %s)",
            (str(event), str(org), str(uuid.uuid4()), json.dumps(payload)),
        )
    return event


async def _drain() -> None:
    for source in await sources():
        while await run_once(source, HANDLERS, batch=50):
            pass


def _log(audit_db, org: uuid.UUID) -> list[tuple]:
    with audit_db.cursor() as cur:
        cur.execute(
            "SELECT id, seq, actor_kind, actor_id, service, action, after, occurred_at"
            " FROM audit.audit_log WHERE org_id = %s ORDER BY seq",
            (str(org),),
        )
        return cur.fetchall()


def _intact(audit_db, org: uuid.UUID) -> bool:
    with audit_db.cursor() as cur:
        cur.execute("SELECT audit.verify_chain(%s)", (str(org),))
        return cur.fetchone()[0] is None


async def test_an_event_of_any_outbox_is_recorded_once_and_chained(
    worker_database: str, audit_db
) -> None:
    seed = Seed(worker_database)
    org, user = _org(seed), uuid.uuid4()
    first = _requested(
        seed,
        "governance",
        org,
        action="policy.disable",
        object_kind="policy",
        object_id=str(uuid.uuid4()),
        actor_id=str(user),
        client_id=None,
        after={"status": "off"},
    )
    second = _requested(seed, "query", org, action="receipt.replay", object_kind="answer_receipt")
    await _drain()
    await _drain()
    rows = _log(audit_db, org)
    assert [
        (uuid.UUID(str(r[0])), r[2], r[3] and uuid.UUID(str(r[3])), r[4], r[5]) for r in rows
    ] == [
        (first, "user", user, "governance", "policy.disable"),
        (second, "system", None, "query", "receipt.replay"),
    ]
    assert rows[0][6] == {"status": "off"}
    created = seed.one("SELECT created_at FROM governance.outbox WHERE id = %s", first)
    assert rows[0][7] == created
    assert _intact(audit_db, org)


async def test_a_second_delivery_adds_nothing(worker_database: str, audit_db) -> None:
    seed = Seed(worker_database)
    org = _org(seed)
    event = Event(
        event_id=uuid.uuid4(),
        org_id=org,
        event_type="audit.requested",
        aggregate_type="alert",
        aggregate_id=uuid.uuid4(),
        payload={"action": "alert.reopen", "actor_id": str(uuid.uuid4())},
        outbox="monitor",
    )
    await audit_requests.record(event)
    await audit_requests.record(event)
    assert [r[1] for r in _log(audit_db, org)] == [1]
    assert _intact(audit_db, org)


async def test_a_trigger_records_a_provider_change(worker_database: str, audit_db) -> None:
    seed = Seed(worker_database)
    org = _org(seed)
    seed.row(
        "governance.model_provider",
        org_id=org,
        code=f"p-{uuid.uuid4().hex[:6]}",
        display_name="Máy chủ nội bộ",
        kind="on_prem",
        endpoint="http://llm.invalid/v1",
    )
    await _drain()
    assert [(r[2], r[4], r[5]) for r in _log(audit_db, org)] == [
        ("system", "governance", "model_provider.changed")
    ]
