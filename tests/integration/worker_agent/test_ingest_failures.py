"""AC-04-09-03: a job's third failure in a row tells the source's owner, once, and the source
shows "Cần sửa" with how to fix it (worker_agent/ingest_failures.py)."""

from __future__ import annotations

import uuid

import pytest

from libs.dataagent_db import uuid7
from services.worker_agent import ingest_failures
from services.worker_agent.events import Event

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
        ingest_failures.EVENT_TYPE,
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
    await ingest_failures.job_failed(event)
    await ingest_failures.job_failed(event)  # redelivered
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
        ingest_failures.EVENT_TYPE,
        "ingestion_job",
        job,
        {**event.payload, "consecutive_failures": 4, "retries_exhausted": True},
    )
    await ingest_failures.job_failed(exhausted)
    titles = [
        r[0] for r in seed.all("SELECT title FROM notify.notification WHERE user_id = %s", owner)
    ]
    assert any("đã thử lại 3 lần" in t for t in titles)
