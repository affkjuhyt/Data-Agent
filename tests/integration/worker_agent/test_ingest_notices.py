"""What the owner of a job's source is told (worker_agent/ingest_notices.py): a job's third failure
in a row, once, with the source showing "Cần sửa" and how to fix it (AC-04-09-03); new source
columns a continue_and_notify job took."""

from __future__ import annotations

import uuid

import pytest

from libs.dataagent_db import uuid7
from libs.dataagent_db.outbox_relay import Event
from services.worker_agent import ingest_notices

from .conftest import Seed

pytestmark = [pytest.mark.integration]


@pytest.mark.req("AC-04-09-03", "AC-04-06-04")
async def test_the_third_failure_tells_the_owner_once_and_the_source_needs_fixing(
    seed: Seed,
) -> None:
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Ngân hàng")
    owner = seed.row("org.app_user", org_id=org, external_id="kc-o", username="o", display_name="O")
    space = seed.row("org.data_space", org_id=org, code="DS-TD", name="Tín dụng", steward_id=owner)
    source = seed.row(
        "catalog.source",
        org_id=org,
        data_space_id=space,
        name="Lãi suất huy động",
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
        name="Lãi suất",
        mode="full",
        source_object="rates",
        consecutive_failures=3,
    )
    event = Event(
        uuid7(),
        org,
        ingest_notices.EVENT_TYPE,
        "ingestion_job",
        job,
        {
            "job_id": str(job),
            "source_id": str(source),
            "data_space_id": str(space),
            "consecutive_failures": 3,
            "failure_kind": "transient",
            "retries_exhausted": False,
        },
    )
    await ingest_notices.job_failed(event)
    await ingest_notices.job_failed(event)  # redelivered
    status, reason = seed.one(  # type: ignore[misc]
        "SELECT status, status_reason FROM catalog.source WHERE id = %s", source
    )
    assert status == "needs_fix" and "lỗi 3 lần liên tiếp" in reason and "Chạy lại" in reason
    alerts = seed.all(
        "SELECT kind, priority, title, body FROM notify.notification WHERE user_id = %s", owner
    )
    assert len(alerts) == 1
    kind, priority, title, body = alerts[0]
    assert (kind, priority) == ("alert", "high") and "Lãi suất" in title
    assert body.startswith("Cách sửa:")
    # When the retries ran out, the owner is told that too.
    exhausted = Event(
        uuid7(),
        org,
        ingest_notices.EVENT_TYPE,
        "ingestion_job",
        job,
        {**event.payload, "consecutive_failures": 4, "retries_exhausted": True},
    )
    await ingest_notices.job_failed(exhausted)
    titles = [
        r[0] for r in seed.all("SELECT title FROM notify.notification WHERE user_id = %s", owner)
    ]
    assert any("đã thử lại 3 lần" in t for t in titles)


@pytest.mark.parametrize("registered", [True, False], ids=["owner", "steward"])
async def test_new_columns_a_job_went_on_with_are_told_once(seed: Seed, registered: bool) -> None:
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Ngân hàng")
    owner = seed.row("org.app_user", org_id=org, external_id="kc-o", username="o", display_name="O")
    steward = seed.row(
        "org.app_user", org_id=org, external_id="kc-s", username="s", display_name="S"
    )
    space = seed.row(
        "org.data_space", org_id=org, code="DS-TD", name="Tín dụng", steward_id=steward
    )
    source = seed.row(
        "catalog.source",
        org_id=org,
        data_space_id=space,
        name="Lãi suất huy động",
        kind="postgresql",
        secret_ref=f"secret/tenants/{org}/sources/rates",
        mode="ingest",
        status="active",
        created_by=owner if registered else None,
    )
    job = seed.row(
        "ingest.ingestion_job",
        org_id=org,
        data_space_id=space,
        source_id=source,
        name="Lãi suất",
        mode="full",
        source_object="rates",
        on_schema_change="continue_and_notify",
    )
    event = Event(
        uuid7(),
        org,
        ingest_notices.COLUMNS_ADDED,
        "ingestion_job",
        job,
        {
            "job_id": str(job),
            "source_id": str(source),
            "data_space_id": str(space),
            "dataset_id": str(uuid.uuid4()),
            "job_run_id": str(uuid.uuid4()),
            "columns": ["tenor", "channel"],
        },
    )
    await ingest_notices.columns_added(event)
    await ingest_notices.columns_added(event)  # redelivered
    told = steward if not registered else owner
    alerts = seed.all(
        "SELECT user_id, kind, priority, title FROM notify.notification WHERE org_id = %s", org
    )
    assert len(alerts) == 1
    user, kind, priority, title = alerts[0]
    assert (str(user), kind, priority) == (str(told), "alert", "normal")
    assert "tenor, channel" in title and "Lãi suất" in title
    # The source is not marked as needing a fix: nothing failed.
    assert seed.one("SELECT status FROM catalog.source WHERE id = %s", source) == "active"
