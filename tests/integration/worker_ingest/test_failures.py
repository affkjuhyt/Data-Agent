"""UC-04-06 E2 and UC-04-09 E1: a job's transient failures are retried 5, 15 and 60 minutes later,
the third failure in a row writes job.failed once, and when the retries ran out the job is failing
and job.failed says so (worker_ingest.worker._fail, _maybe_retry)."""

from __future__ import annotations

import datetime
import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import Event
from services.worker_ingest import worker

from .conftest import Seed

pytestmark = pytest.mark.integration


def _job(seed: Seed) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Ingest test")
    user = seed.row("org.app_user", org_id=org, external_id="kc-i", username="i", display_name="I")
    space = seed.row("org.data_space", org_id=org, code="DS-ING", name="Ingest", steward_id=user)
    source = seed.row(
        "catalog.source",
        org_id=org,
        data_space_id=space,
        name="Core",
        kind="postgresql",
        secret_ref=f"secret/tenants/{org}/sources/core",
        mode="ingest",
        status="active",
    )
    job = seed.row(
        "ingest.ingestion_job",
        org_id=org,
        data_space_id=space,
        source_id=source,
        name="Lãi suất",
        mode="full",
        source_object="rates",
        retry_policy="backoff_3",
        created_by=user,
        updated_by=user,
    )
    return org, user, job


def _failed(seed: Seed, job: uuid.UUID) -> list[dict[str, Any]]:
    return [
        r[0]
        for r in seed.all(
            "SELECT payload FROM ingest.outbox WHERE event_type = 'job.failed'"
            " AND aggregate_id = %s ORDER BY created_at",
            job,
        )
    ]


@pytest.mark.req("AC-04-06-04", "AC-04-09-03")
async def test_retries_wait_5_15_60_minutes_the_third_failure_alerts_and_then_they_stop(
    seed: Seed,
) -> None:
    org, user, job = _job(seed)
    event = Event(
        uuid.uuid4(),
        org,
        worker.BACKFILL,
        "job_run",
        uuid.uuid4(),
        {"job_id": str(job), "principal_id": str(user)},
    )
    waits = []
    for failure in range(1, 5):
        before = datetime.datetime.now(datetime.UTC)
        await worker._fail(event, uuid.uuid4(), "connection refused", "transient")
        assert (
            seed.one("SELECT consecutive_failures FROM ingest.ingestion_job WHERE id = %s", job)
            == failure
        )
        # Two failures tell no one; the third does, once.
        assert len(_failed(seed, job)) == (0 if failure < 3 else 1)
        await worker._maybe_retry(event, job, user)
        if failure <= 3:
            at = seed.one(
                "SELECT next_attempt_at FROM ingest.outbox WHERE event_type = %s"
                " AND payload->>'job_id' = %s ORDER BY created_at DESC LIMIT 1",
                worker.BACKFILL,
                str(job),
            )
            waits.append(round((at - before).total_seconds() / 60))  # type: ignore[operator]
    assert waits == [5, 15, 60]
    # The fourth failure: no fourth retry, the job is failing and the owner told why.
    assert seed.one("SELECT status FROM ingest.ingestion_job WHERE id = %s", job) == "failing"
    assert (
        seed.one(
            "SELECT count(*) FROM ingest.outbox WHERE event_type = %s AND payload->>'job_id' = %s",
            worker.BACKFILL,
            str(job),
        )
        == 3
    )
    alert, exhausted = _failed(seed, job)
    assert alert["consecutive_failures"] == 3 and alert["retries_exhausted"] is False
    assert exhausted["retries_exhausted"] is True
