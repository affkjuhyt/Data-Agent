"""The hourly housekeeping of ingested data (worker_agent/housekeeping.py): dead-letter records
past 30 days, hand-uploaded tables at 83, 90 and 120 days, sources past their freshness SLA."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest

from services.worker_agent import housekeeping
from services.worker_agent.agentic import signals
from services.worker_agent.schedules import targets

from .conftest import Seed

pytestmark = [pytest.mark.integration]

NOW = dt.datetime(2026, 12, 12, 9, 0, tzinfo=dt.UTC)


def _org(seed: Seed) -> dict[str, Any]:
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Ngân hàng")
    owner = seed.row("org.app_user", org_id=org, external_id="kc-o", username="o", display_name="O")
    space = seed.row("org.data_space", org_id=org, code="DS-TD", name="Tín dụng", steward_id=owner)
    source = seed.row(
        "catalog.source",
        org_id=org,
        data_space_id=space,
        name="Lãi suất",
        kind="postgresql",
        secret_ref=f"secret/tenants/{org}/sources/rates",
        mode="ingest",
        status="active",
        created_by=owner,
    )
    job = seed.row(
        "ingest.ingestion_job",
        org_id=org,
        data_space_id=space,
        source_id=source,
        name="Lãi suất ngày",
        mode="full",
        source_object="rates",
        created_by=owner,
    )
    return {"org": org, "owner": owner, "space": space, "source": source, "job": job}


def _run(seed: Seed, o: dict[str, Any], finished: dt.datetime, status: str = "succeeded") -> Any:
    return seed.row(
        "ingest.job_run",
        org_id=o["org"],
        job_id=o["job"],
        status=status,
        started_at=finished - dt.timedelta(minutes=5),
        finished_at=finished,
    )


@pytest.mark.req("AC-04-07-04")
async def test_a_dead_letter_record_31_days_old_is_deleted_and_counted_one_29_days_old_stays(
    seed: Seed,
) -> None:
    o = _org(seed)
    run = _run(seed, o, NOW - dt.timedelta(days=40), status="failed")

    def record(days: int) -> uuid.UUID:
        created = NOW - dt.timedelta(days=days)
        return seed.row(
            "ingest.dlq_record",
            org_id=o["org"],
            job_id=o["job"],
            job_run_id=run,
            payload_ref=f"dlq/{o['org']}/{o['job']}/{uuid.uuid4()}.json",
            error_kind="type_error",
            error="balance: không phải số",
            created_at=created,
            expires_at=created + dt.timedelta(days=30),
        )

    old, young = record(31), record(29)
    assert await housekeeping.expire_dlq(o["org"], NOW) == 1
    left = {r[0] for r in seed.all("SELECT id FROM ingest.dlq_record WHERE job_id = %s", o["job"])}
    assert left == {young} and old not in left
    assert (
        seed.one(
            "SELECT payload FROM ingest.outbox WHERE event_type = 'dlq.expired' AND aggregate_id = %s",
            o["job"],
        )["records"]
        == 1
    )  # type: ignore[index]
    assert await housekeeping.expire_dlq(o["org"], NOW) == 0


@pytest.mark.req("AC-04-08-07")
async def test_an_uploaded_table_is_reminded_at_83_days_hidden_at_90_and_deleted_at_120(
    seed: Seed,
) -> None:
    o = _org(seed)
    uploaded = NOW - dt.timedelta(days=83)
    table = seed.row(
        "catalog.dataset",
        org_id=o["org"],
        data_space_id=o["space"],
        origin="upload",
        schema_name="workspace",
        table_name="lai_suat_tai_tay",
        display_name="lai-suat.xlsx",
        enabled=True,
        expires_at=uploaded + dt.timedelta(days=90),
        created_by=o["owner"],
    )

    def state() -> tuple[Any, ...]:
        return seed.one(  # type: ignore[return-value]
            "SELECT enabled, deleted_at IS NOT NULL FROM catalog.dataset WHERE id = %s", table
        )

    # Day 83: the owner is told, once; the table stays.
    assert (await housekeeping.expire_uploads(o["org"], NOW))["uploads_reminded"] == 1
    assert (await housekeeping.expire_uploads(o["org"], NOW))["uploads_reminded"] == 0
    assert state() == (True, False)
    [(title,)] = seed.all("SELECT title FROM notify.notification WHERE user_id = %s", o["owner"])
    assert "lai-suat.xlsx" in title and "sẽ bị ẩn" in title
    # Day 90: out of the context layer and of every query.
    day90 = uploaded + dt.timedelta(days=90)
    assert (await housekeeping.expire_uploads(o["org"], day90))["uploads_hidden"] == 1
    assert state() == (False, False)
    # Day 120: deleted.
    day120 = uploaded + dt.timedelta(days=120)
    assert (await housekeeping.expire_uploads(o["org"], day120))["uploads_deleted"] == 1
    assert state() == (False, True)


@pytest.mark.req("AC-04-06-06")
async def test_a_job_past_its_one_hour_freshness_puts_its_source_in_needs_fix_until_it_loads(
    seed: Seed,
) -> None:
    o = _org(seed)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE ingest.ingestion_job SET freshness_sla = interval '1 hour' WHERE id = %s",
            (str(o["job"]),),
        )
    _run(seed, o, NOW - dt.timedelta(hours=2))
    assert await housekeeping.check_freshness(o["org"], NOW) == 1
    status, reason = seed.one(  # type: ignore[misc]
        "SELECT status, status_reason FROM catalog.source WHERE id = %s", o["source"]
    )
    assert status == "needs_fix" and reason.startswith(housekeeping.LATE)
    assert "07:00 12/12/2026" in reason and "1 giờ" in reason
    # An answer reading the table the job loads says how far its data goes.
    table = seed.row(
        "catalog.dataset",
        org_id=o["org"],
        data_space_id=o["space"],
        origin="derived",
        schema_name="workspace",
        table_name="lai_suat",
        display_name="Lãi suất huy động",
    )
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE ingest.ingestion_job SET target_dataset_id = %s WHERE id = %s",
            (str(table), str(o["job"])),
        )
    [caveat] = await signals.late_data(o["org"], [table], {table: "Lãi suất huy động"})
    assert "Lãi suất huy động chỉ tới 07:00 12/12/2026" in caveat and "quá hạn độ mới" in caveat
    # Loaded again: active.
    _run(seed, o, NOW - dt.timedelta(minutes=10))
    assert await housekeeping.check_freshness(o["org"], NOW) == 0
    assert seed.one("SELECT status FROM catalog.source WHERE id = %s", o["source"]) == "active"
    assert await signals.late_data(o["org"], [table], {}) == []
    # The organisation's schedules include the hourly housekeeping.
    assert any(t.kind == "housekeeping" for t in await targets.wanted(o["org"]))


@pytest.mark.req("AC-07-03-07")
async def test_a_proposal_waiting_31_days_expires_and_its_lead_is_told_one_of_29_stays(
    seed: Seed,
) -> None:
    import json

    o = _org(seed)

    def proposal(days: int) -> uuid.UUID:
        opened = NOW - dt.timedelta(days=days)
        return seed.row(
            "inbox.proposal",
            org_id=o["org"],
            data_space_id=o["space"],
            kind="synonym",
            target_service="context",
            target_ref=uuid.uuid4(),
            title=f"Từ đồng nghĩa {days} ngày",
            diff=json.dumps({}),
            proposed_by=o["owner"],
            status="pending_review",
            created_at=opened,
            expires_at=opened + dt.timedelta(days=30),
        )

    old, young = proposal(31), proposal(29)
    card = seed.row(
        "inbox.hitl_request",
        org_id=o["org"],
        data_space_id=o["space"],
        kind="approve_proposal",
        title="Duyệt đề xuất",
        source_service="inbox",
        source_ref=old,
        assignee_capability="approve",
    )
    assert await housekeeping.expire_proposals(o["org"], NOW) == 1
    assert seed.one("SELECT status FROM inbox.proposal WHERE id = %s", old) == "expired"
    assert seed.one("SELECT status FROM inbox.proposal WHERE id = %s", young) == "pending_review"
    assert seed.one("SELECT status FROM inbox.hitl_request WHERE id = %s", card) == "expired"
    # The Data Space's steward (its lead) is told, once.
    [(title,)] = seed.all(
        "SELECT title FROM notify.notification WHERE source_ref = %s AND user_id = %s",
        old,
        o["owner"],
    )
    assert "hết hạn" in title and "31 ngày" in title
    assert await housekeeping.expire_proposals(o["org"], NOW) == 0


@pytest.mark.req("AC-07-07-05")
async def test_an_overdue_request_reminds_then_goes_to_the_backup_and_nothing_answers_it(
    seed: Seed,
) -> None:
    o = _org(seed)
    backup = seed.row(
        "org.app_user", org_id=o["org"], external_id="kc-b", username="b", display_name="B"
    )
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE org.data_space SET backup_steward_id = %s WHERE id = %s",
            (str(backup), str(o["space"])),
        )
    due = NOW - dt.timedelta(minutes=10)
    request = seed.row(
        "inbox.hitl_request",
        org_id=o["org"],
        data_space_id=o["space"],
        kind="clarification",
        risk="low",
        title="Làm rõ kỳ báo cáo",
        source_service="agent",
        source_ref=uuid.uuid4(),
        assignee_id=o["owner"],
        due_at=due,
    )
    # Past due: its assignee is reminded; it stays theirs.
    assert await housekeeping.overdue_requests(o["org"], NOW) == {
        "requests_reminded": 1,
        "requests_handed_over": 0,
    }
    assert (
        seed.one("SELECT assignee_id FROM inbox.hitl_request WHERE id = %s", request) == o["owner"]
    )
    assert "quá hạn" in seed.one(
        "SELECT title FROM notify.notification WHERE user_id = %s", o["owner"]
    )
    # An hour on, still unanswered: handed to the backup steward.
    later = due + housekeeping.HAND_OVER_AFTER + dt.timedelta(minutes=1)
    assert await housekeeping.overdue_requests(o["org"], later) == {
        "requests_reminded": 0,
        "requests_handed_over": 1,
    }
    status, assignee, response = seed.one(  # type: ignore[misc]
        "SELECT status, assignee_id, response FROM inbox.hitl_request WHERE id = %s", request
    )
    # Nobody chose for them: the request waits, now for the backup.
    assert (status, assignee, response) == ("reassigned", backup, None)
    assert seed.one(
        "SELECT payload->>'assignee_id' FROM inbox.outbox WHERE aggregate_id = %s"
        " AND event_type = 'hitl.reassigned'",
        request,
    ) == str(backup)
