"""Nạp dữ liệu against PostgreSQL: ingestion jobs and their runs, the DLQ, CSV/Excel uploads and
data quality rules (UC-04-06 to UC-04-09, UC-06-07).

Each test builds its own organisation with two Data Spaces. The data engineer is a member of
both, so a row of space A read with X-Data-Space B proves the space filter rather than the
membership check. Workers are not running: the tests assert the outbox event, not its effect.
Uploads go to an in-memory object store injected over the module's port.
"""

from __future__ import annotations

import datetime
import io
import json
import unicodedata
import uuid
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, BinaryIO

import httpx
import pytest

from libs.tabular.inputs import FIELDS, upload_inputs
from services.api.app import create_app
from services.api.config import Settings
from services.api.modules.ingest import routes as ingest_routes
from services.api.modules.ingest.storage import BUCKET, object_store

from .conftest import Seed

pytestmark = [pytest.mark.integration, pytest.mark.contract]


class FakeStore:
    """The da-ingest bucket in memory; refuses a second write of a key (raw is immutable)."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], tuple[bytes, str]] = {}

    async def put(
        self, bucket: str, key: str, data: BinaryIO, size: int, content_type: str
    ) -> None:
        assert (bucket, key) not in self.objects, "an original was rewritten"
        body = data.read()
        assert len(body) == size
        self.objects[(bucket, key)] = (body, content_type)

    async def get(self, bucket: str, key: str) -> bytes:
        return self.objects[(bucket, key)][0]


@dataclass
class Space:
    org: uuid.UUID
    space: uuid.UUID
    other: uuid.UUID
    users: dict[str, uuid.UUID]
    source: uuid.UUID
    federated: uuid.UUID
    other_source: uuid.UUID
    # An ingest-mode REST API source, its request and mapping not saved yet.
    rest_source: uuid.UUID
    dataset: uuid.UUID
    upload_dataset: uuid.UUID
    other_dataset: uuid.UUID
    seed: Seed
    store: FakeStore = field(default_factory=FakeStore)

    def headers(self, who: str, space: uuid.UUID | None = None) -> dict[str, str]:
        return {"Authorization": f"Bearer kc-{who}", "X-Data-Space": str(space or self.space)}

    def events(self, aggregate_id: object) -> list[tuple[str, dict[str, Any]]]:
        with self.seed.conn.cursor() as cur:
            cur.execute(
                "SELECT event_type, payload FROM ingest.outbox WHERE aggregate_id = %s"
                " ORDER BY created_at, id",
                (str(aggregate_id),),
            )
            return list(cur.fetchall())

    def one(self, sql: str, *params: object) -> Any:
        with self.seed.conn.cursor() as cur:
            cur.execute(sql, [str(p) if isinstance(p, uuid.UUID) else p for p in params])
            row = cur.fetchone()
            return row[0] if row else None

    def job(self, space: uuid.UUID | None = None, **values: Any) -> uuid.UUID:
        values.setdefault("name", "Lãi suất huy động")
        values.setdefault("mode", "full")
        values.setdefault("source_object", "public.lai_suat")
        return self.seed.row(
            "ingest.ingestion_job",
            org_id=self.org,
            data_space_id=space or self.space,
            source_id=self.source if space in (None, self.space) else self.other_source,
            **values,
        )

    def run(self, job: uuid.UUID, **values: Any) -> uuid.UUID:
        return self.seed.row("ingest.job_run", org_id=self.org, job_id=job, **values)

    def dlq(self, job: uuid.UUID, run: uuid.UUID, **values: Any) -> uuid.UUID:
        values.setdefault("payload_ref", "da-ingest/dlq/x.json")
        values.setdefault("error_kind", "source_data")
        values.setdefault("error", "ngày sai định dạng")
        return self.seed.row(
            "ingest.dlq_record", org_id=self.org, job_id=job, job_run_id=run, **values
        )

    def upload(self, space: uuid.UUID | None = None, **values: Any) -> uuid.UUID:
        values.setdefault("status", "analyzed")
        return self.seed.row(
            "ingest.file_upload",
            org_id=self.org,
            data_space_id=space or self.space,
            uploader_id=self.users["uploader"],
            file_name="du_no.xlsx",
            object_key=f"{self.org}/{space or self.space}/{uuid.uuid4()}.xlsx",
            size_bytes=2048,
            **values,
        )


def _user(seed: Seed, org: uuid.UUID, name: str, role: uuid.UUID, *spaces: uuid.UUID) -> uuid.UUID:
    user = seed.row(
        "org.app_user",
        org_id=org,
        external_id=f"kc-{name}",
        username=name,
        display_name=name,
        status="active",
    )
    seed.row("org.user_role", org_id=org, user_id=user, role_id=role, source="manual")
    for space in spaces:
        seed.row(
            "org.data_space_member",
            org_id=org,
            data_space_id=space,
            principal_type="user",
            principal_id=user,
            role_id=role,
        )
    return user


def _dataset(seed: Seed, org: uuid.UUID, space: uuid.UUID, table: str, **values: Any) -> uuid.UUID:
    values.setdefault("origin", "consolidated")
    return seed.row(
        "catalog.dataset",
        org_id=org,
        data_space_id=space,
        schema_name="silver",
        table_name=table,
        enabled=True,
        **values,
    )


@pytest.fixture
def ds(seed: Seed) -> Space:
    org = seed.org()

    def role(code: str, *caps: str) -> uuid.UUID:
        return seed.row("org.role", org_id=org, code=code, name=code, capabilities=list(caps))

    keeper = seed.row(
        "org.app_user",
        org_id=org,
        external_id=f"kc-keeper-{org.hex[:6]}",
        username="keeper",
        display_name="Keeper",
    )
    space = seed.row("org.data_space", org_id=org, code="DS-ING", name="Ingest", steward_id=keeper)
    other = seed.row("org.data_space", org_id=org, code="DS-ING-B", name="B", steward_id=keeper)
    users = {
        "engineer": _user(seed, org, "engineer", role("AC04", "ask", "admin_data"), space, other),
        "owner": _user(seed, org, "owner", role("OWNER", "ask", "admin_data", "approve"), space),
        "uploader": _user(seed, org, "uploader", role("AC01", "ask", "upload"), space, other),
        "analyst": _user(seed, org, "analyst", role("ASK", "ask"), space),
    }

    def source(target: uuid.UUID, name: str, mode: str, kind: str) -> uuid.UUID:
        return seed.row(
            "catalog.source",
            org_id=org,
            data_space_id=target,
            name=name,
            kind=kind,
            secret_ref=f"bao://source/{name}",
            mode=mode,
            freshness_sla="1 hour",
        )

    return Space(
        org=org,
        space=space,
        other=other,
        users=users,
        # Worker-ingest loads tables over SQL (25b5482e): the loaded source is a database.
        source=source(space, "lai-suat-db", "ingest", "postgresql"),
        federated=source(space, "core-banking", "federated", "postgresql"),
        other_source=source(other, "lai-suat-b", "ingest", "postgresql"),
        rest_source=source(space, "lai-suat-api", "ingest", "rest_api"),
        dataset=_dataset(seed, org, space, "lai_suat_huy_dong"),
        upload_dataset=_dataset(
            seed,
            org,
            space,
            "du_no_tai_tay",
            origin="upload",
            expires_at="2027-01-01T00:00:00Z",
            display_name="Dư nợ tải tay",
        ),
        other_dataset=_dataset(seed, org, other, "lai_suat_b"),
        seed=seed,
    )


class Tokens:
    def __init__(self, ds: Space) -> None:
        self.ds = ds

    def claims(self, token: str) -> dict[str, Any]:
        return {"sub": token, "org_id": str(self.ds.org)}


def client(ds: Space) -> httpx.AsyncClient:
    app = create_app(Settings(), token_verifier=Tokens(ds))
    app.dependency_overrides[object_store] = lambda: ds.store
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api")


JOB = {"name": "Lãi suất huy động", "mode": "full", "source_object": "public.lai_suat"}


# --- jobs ---------------------------------------------------------------------------------------


async def test_engineer_creates_a_job_on_an_ingest_source(ds: Space) -> None:
    url = f"/v1/sources/{ds.source}/jobs"
    async with client(ds) as api:
        made = await api.post(
            url,
            json={
                **JOB,
                "mode": "incremental",
                "cursor_column": "updated_since",
                "schedule_cron": "*/15 * * * *",
                "target_dataset_id": str(ds.dataset),
            },
            headers=ds.headers("engineer"),
        )
        assert made.status_code == 201, made.text
        job = made.json()
        assert job["status"] == "active" and job["mode"] == "incremental"
        assert job["source_id"] == str(ds.source) and job["data_space_id"] == str(ds.space)
        # BR-56: the job inherits the source's freshness deadline.
        assert job["freshness_sla"] == "PT1H"
        assert job["dlq_retention_days"] == 30
        assert (
            ds.one("SELECT created_by FROM ingest.ingestion_job WHERE id = %s", job["id"])
            == (ds.users["engineer"])
        )
        [(kind, payload)] = ds.events(job["id"])
        assert kind == "ingestion_job.created"
        assert payload["job_id"] == job["id"] and payload["source_id"] == str(ds.source)
        assert payload["data_space_id"] == str(ds.space)

        own_sla = await api.post(
            url,
            json={**JOB, "freshness_sla": "PT30M", "dlq_retention_days": 7},
            headers=ds.headers("engineer"),
        )
        assert own_sla.json()["freshness_sla"] == "PT30M"
        assert own_sla.json()["dlq_retention_days"] == 7

        # Poll-CDC defaults to a one-minute cron when schedule_cron is omitted.
        cdc = await api.post(
            url,
            json={
                **JOB,
                "name": "Poll CDC rates",
                "mode": "cdc",
                "cursor_column": "updated_since",
            },
            headers=ds.headers("engineer"),
        )
        assert cdc.status_code == 201, cdc.text
        assert cdc.json()["mode"] == "cdc"
        assert cdc.json()["schedule_cron"] == "*/1 * * * *"
        assert cdc.json()["cursor_column"] == "updated_since"


async def test_job_creation_refusals(ds: Space) -> None:
    url = f"/v1/sources/{ds.source}/jobs"
    async with client(ds) as api:
        # A3: an incremental job without a cursor column.
        no_cursor = await api.post(
            url, json={**JOB, "mode": "incremental"}, headers=ds.headers("engineer")
        )
        assert no_cursor.status_code == 422
        assert no_cursor.json()["code"] == "validation_failed"
        # Poll-CDC needs a cursor too (same window as incremental).
        no_cdc_cursor = await api.post(
            url, json={**JOB, "mode": "cdc"}, headers=ds.headers("engineer")
        )
        assert no_cdc_cursor.status_code == 422
        assert no_cdc_cursor.json()["code"] == "validation_failed"
        # Invariant 15: a federated source is queried in place, never loaded.
        federated = await api.post(
            f"/v1/sources/{ds.federated}/jobs", json=JOB, headers=ds.headers("engineer")
        )
        assert federated.status_code == 422
        assert federated.json()["code"] == "business_rule_violated"
        # A REST source whose request and field mapping were never saved has nothing to load.
        rest = await api.post(
            f"/v1/sources/{ds.rest_source}/jobs", json=JOB, headers=ds.headers("engineer")
        )
        assert rest.status_code == 422
        assert rest.json()["code"] == "business_rule_violated"
        foreign_target = await api.post(
            url,
            json={**JOB, "target_dataset_id": str(ds.other_dataset)},
            headers=ds.headers("engineer"),
        )
        assert foreign_target.status_code == 422
        # The source of space A does not exist when the engineer works in space B.
        other_space = await api.post(url, json=JOB, headers=ds.headers("engineer", ds.other))
        assert other_space.status_code == 404
        unknown = await api.post(
            f"/v1/sources/{uuid.uuid4()}/jobs", json=JOB, headers=ds.headers("engineer")
        )
        assert unknown.status_code == 404
        no_capability = await api.post(url, json=JOB, headers=ds.headers("analyst"))
        assert no_capability.status_code == 403
        # The analyst is not a member of space B: the header names no Data Space for them.
        not_member = await api.post(url, json=JOB, headers=ds.headers("analyst", ds.other))
        assert not_member.status_code == 404
    assert ds.one("SELECT count(*) FROM ingest.ingestion_job WHERE org_id = %s", ds.org) == 0


async def test_a_table_assigned_to_another_data_space_is_loaded_there(ds: Space) -> None:
    """UC-04-04 E1: space A's source table, assigned to space B, gets B's job and B's copy."""
    url = f"/v1/sources/{ds.source}/jobs"
    assigned = ds.seed.row(
        "catalog.dataset",
        org_id=ds.org,
        data_space_id=ds.other,
        source_id=ds.source,
        origin="source",
        schema_name="public",
        table_name="lai_suat",
        enabled=True,
    )
    async with client(ds) as api:
        wrong_table = await api.post(
            url,
            json={**JOB, "source_object": "public.ty_gia"},
            headers=ds.headers("engineer", ds.other),
        )
        assert wrong_table.status_code == 404
        made = await api.post(url, json=JOB, headers=ds.headers("engineer", ds.other))
        assert made.status_code == 201, made.text
        assert made.json()["data_space_id"] == str(ds.other)
        assert made.json()["source_id"] == str(ds.source)
        with ds.seed.conn.cursor() as cur:
            cur.execute(
                "UPDATE catalog.dataset SET enabled = false WHERE id = %s", (str(assigned),)
            )
        disabled = await api.post(url, json=JOB, headers=ds.headers("engineer", ds.other))
        assert disabled.status_code == 404


@pytest.mark.req("AC-04-06-01")
async def test_a_rest_source_with_its_request_and_mapping_takes_an_incremental_job(
    ds: Space,
) -> None:
    def configure(query: str) -> None:
        api = {
            "request": {
                "url": "https://api.nganhang.example/v1/lai-suat",
                "query": query,
                "auth": "bearer",
                "secret_ref": f"secret/tenants/{ds.org}/rest/{ds.space}/lai_suat",
                "records_path": "data",
            },
            "mapping": [{"path": "data[].lai_suat", "column": "lai_suat", "type": "number"}],
        }
        with ds.seed.conn.cursor() as cur:
            cur.execute(
                "UPDATE catalog.source SET conn_options = %s WHERE id = %s",
                (json.dumps({"api": api}), str(ds.rest_source)),
            )

    url = f"/v1/sources/{ds.rest_source}/jobs"
    job = {
        **JOB,
        "source_object": "lai-suat",
        "mode": "incremental",
        "cursor_column": "updated_since",
    }
    async with client(ds) as api:
        # Incremental without {{last_run}} in the request would read everything every time.
        configure("loai=tiet_kiem")
        everything = await api.post(url, json=job, headers=ds.headers("engineer"))
        assert everything.status_code == 422, everything.text
        assert "{{last_run}}" in everything.json()["detail"]
        assert (
            await api.post(
                url, json={**JOB, "source_object": "lai-suat"}, headers=ds.headers("engineer")
            )
        ).status_code == 201
        configure("loai=tiet_kiem&updated_since={{last_run}}")
        made = await api.post(url, json=job, headers=ds.headers("engineer"))
        assert made.status_code == 201, made.text
        assert made.json()["status"] == "active" and made.json()["cursor_column"] == "updated_since"
        [(kind, _)] = ds.events(made.json()["id"])
        assert kind == "ingestion_job.created"


# AC-04-09-01
async def test_job_list_carries_the_last_run_lag_and_pending_dlq(ds: Space) -> None:
    healthy = ds.job(name="Tỷ giá")
    failing = ds.job(name="Lãi suất", status="failing", consecutive_failures=2)
    ds.run(healthy, rows_read=10, started_at="2026-10-10T01:00:00Z", status="succeeded")
    latest = ds.run(
        healthy, rows_read=20, lag_seconds=42, started_at="2026-10-11T01:00:00Z", status="running"
    )
    bad_run = ds.run(failing, status="failed", error="connection refused")
    ds.dlq(failing, bad_run)
    ds.dlq(failing, bad_run)
    ds.dlq(failing, bad_run, status="discarded", discard_reason="nguồn sai")
    ds.job(ds.other)
    async with client(ds) as api:
        listed = await api.get("/v1/jobs", headers=ds.headers("engineer"))
        assert listed.status_code == 200, listed.text
        jobs = {j["id"]: j for j in listed.json()["items"]}
        assert set(jobs) == {str(healthy), str(failing)}
        assert jobs[str(healthy)]["last_run"]["id"] == str(latest)
        assert jobs[str(healthy)]["lag_seconds"] == 42
        assert jobs[str(healthy)]["dlq_pending"] == 0
        assert jobs[str(failing)]["dlq_pending"] == 2
        assert jobs[str(failing)]["last_run"]["error"] == "connection refused"

        only_failing = await api.get(
            "/v1/jobs", params={"status": "failing"}, headers=ds.headers("engineer")
        )
        assert [j["id"] for j in only_failing.json()["items"]] == [str(failing)]
        by_source = await api.get(
            "/v1/jobs", params={"source_id": str(ds.federated)}, headers=ds.headers("engineer")
        )
        assert by_source.json()["items"] == []
        paged = await api.get("/v1/jobs", params={"page_size": 1}, headers=ds.headers("engineer"))
        assert len(paged.json()["items"]) == 1 and paged.json()["next_page_token"]
        rest = await api.get(
            "/v1/jobs",
            params={"page_size": 1, "page_token": paged.json()["next_page_token"]},
            headers=ds.headers("engineer"),
        )
        assert {paged.json()["items"][0]["id"], rest.json()["items"][0]["id"]} == set(jobs)

        other = await api.get("/v1/jobs", headers=ds.headers("engineer", ds.other))
        assert len(other.json()["items"]) == 1
        assert str(healthy) not in {j["id"] for j in other.json()["items"]}
        refused = await api.get("/v1/jobs", headers=ds.headers("analyst"))
        assert refused.status_code == 403
        bogus = await api.get(
            "/v1/jobs", params={"status": "sleeping"}, headers=ds.headers("engineer")
        )
        assert bogus.status_code == 422


async def test_a_job_waiting_for_its_retry_shows_the_failure_and_when_it_tries_again(
    ds: Space,
) -> None:
    job = ds.job()
    failed = ds.run(job, status="failed", failure_kind="transient")
    retry = ds.run(job)

    def queue(at: str) -> None:
        ds.seed.row(
            "ingest.outbox",
            org_id=ds.org,
            aggregate_type="job_run",
            aggregate_id=retry,
            event_type="job_run.backfill_requested",
            payload=json.dumps({"job_id": str(job), "retry_of": "x"}),
            next_attempt_at=at,
        )

    async def listed(api: httpx.AsyncClient) -> dict[str, Any]:
        [item] = (await api.get("/v1/jobs", headers=ds.headers("engineer"))).json()["items"]
        return item

    async with client(ds) as api:
        queue("2999-01-01T00:00:00Z")
        waiting = await listed(api)
        assert waiting["last_run"]["id"] == str(failed)
        assert waiting["retry_at"].startswith("2999-01-01")
        ds.one(
            "UPDATE ingest.outbox SET next_attempt_at = now() WHERE org_id = %s RETURNING id",
            ds.org,
        )
        started = await listed(api)
        assert (started["last_run"]["id"], started["retry_at"]) == (str(retry), None)


async def test_engineer_edits_a_job(ds: Space) -> None:
    job = ds.job()
    async with client(ds) as api:
        patched = await api.patch(
            f"/v1/jobs/{job}",
            json={"schedule_cron": "0 2 * * *", "freshness_sla": "P1D", "name": "Lãi suất mới"},
            headers=ds.headers("engineer"),
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["schedule_cron"] == "0 2 * * *"
        assert patched.json()["freshness_sla"] == "P1D"
        assert ds.one("SELECT name FROM ingest.ingestion_job WHERE id = %s", job) == "Lãi suất mới"
        [(kind, payload)] = ds.events(job)
        assert kind == "ingestion_job.updated"
        assert payload["fields"] == ["freshness_sla", "name", "schedule_cron"]

        cleared = await api.patch(
            f"/v1/jobs/{job}", json={"name": None}, headers=ds.headers("engineer")
        )
        assert cleared.status_code == 422
        other = await api.patch(
            f"/v1/jobs/{job}", json={"name": "x"}, headers=ds.headers("engineer", ds.other)
        )
        assert other.status_code == 404
        refused = await api.patch(
            f"/v1/jobs/{job}", json={"name": "x"}, headers=ds.headers("analyst")
        )
        assert refused.status_code == 403


async def test_another_load_method_clears_the_cursor_and_loads_the_table_again(ds: Space) -> None:
    job = ds.job(cursor_value="2026-10-10")
    paused = ds.job(
        mode="incremental",
        cursor_column="ngay",
        cursor_value="2026-10-10",
        status="paused",
        paused_reason="x",
    )
    headers = ds.headers("engineer")

    def cursor(of: uuid.UUID) -> Any:
        return ds.one("SELECT cursor_value FROM ingest.ingestion_job WHERE id = %s", of)

    def runs(of: uuid.UUID) -> Any:
        return ds.one("SELECT count(*) FROM ingest.job_run WHERE job_id = %s", of)

    async with client(ds) as api:
        url = f"/v1/jobs/{job}"
        for body in ({"mode": "incremental"}, {"mode": None}):
            refused = await api.patch(url, json=body, headers=headers)
            assert (refused.status_code, refused.json()["code"]) == (422, "validation_failed")
        same = await api.patch(url, json={"mode": "full"}, headers=headers)
        assert same.status_code == 200, same.text
        assert (cursor(job), runs(job)) == ("2026-10-10", 0)

        to_ngay = {"mode": "incremental", "cursor_column": " ngay "}
        changed = await api.patch(url, json=to_ngay, headers=headers)
        assert changed.status_code == 200, changed.text
        assert (changed.json()["mode"], changed.json()["cursor_column"]) == ("incremental", "ngay")
        assert (cursor(job), runs(job)) == (None, 1)
        run = ds.one("SELECT id FROM ingest.job_run WHERE job_id = %s", job)
        assert [kind for kind, _ in ds.events(run)] == ["job_run.backfill_requested"]

        # That run is under way: it would write its own column's cursor.
        busy = await api.patch(url, json={"cursor_column": "id"}, headers=headers)
        assert (busy.status_code, busy.json()["code"]) == (409, "invalid_state")

        # A paused job loads again once resumed, not before.
        later = await api.patch(f"/v1/jobs/{paused}", json={"cursor_column": "id"}, headers=headers)
        assert later.status_code == 200, later.text
        assert (cursor(paused), runs(paused)) == (None, 0)

        # A REST source must say where the last run's date goes, as when the job is made.
        rest = ds.job()
        with ds.seed.conn.cursor() as cur:
            cur.execute(
                "UPDATE ingest.ingestion_job SET source_id = %s WHERE id = %s",
                (str(ds.rest_source), str(rest)),
            )
        refused = await api.patch(f"/v1/jobs/{rest}", json=to_ngay, headers=headers)
        assert (refused.status_code, refused.json()["code"]) == (422, "business_rule_violated")


# AC-04-09-04
async def test_pause_needs_a_reason_and_resume_carries_on(ds: Space) -> None:
    job = ds.job(cursor_value="2026-10-10")
    async with client(ds) as api:
        url = f"/v1/jobs/{job}"
        no_reason = await api.post(f"{url}:pause", json={}, headers=ds.headers("engineer"))
        assert no_reason.status_code == 422
        blank = await api.post(
            f"{url}:pause", json={"reason": "  "}, headers=ds.headers("engineer")
        )
        assert blank.status_code == 422
        assert ds.one("SELECT status FROM ingest.ingestion_job WHERE id = %s", job) == "active"

        paused = await api.post(
            f"{url}:pause", json={"reason": "nguồn bảo trì"}, headers=ds.headers("engineer")
        )
        assert paused.status_code == 200, paused.text
        assert paused.json()["status"] == "paused"
        assert paused.json()["paused_reason"] == "nguồn bảo trì" and paused.json()["paused_at"]
        twice = await api.post(
            f"{url}:pause", json={"reason": "lại"}, headers=ds.headers("engineer")
        )
        assert twice.status_code == 409
        assert twice.json()["code"] == "invalid_state"

        resumed = await api.post(f"{url}:resume", headers=ds.headers("engineer"))
        assert resumed.status_code == 200, resumed.text
        assert resumed.json()["status"] == "active"
        assert resumed.json()["paused_reason"] is None and resumed.json()["paused_at"] is None
        # UC-04-07 step 5: the cursor carries on from where it stopped.
        assert resumed.json()["cursor_value"] == "2026-10-10"
        again = await api.post(f"{url}:resume", headers=ds.headers("engineer"))
        assert again.status_code == 409
        assert [e for e, _ in ds.events(job)] == ["ingestion_job.paused", "ingestion_job.resumed"]

        refused = await api.post(
            f"{url}:pause", json={"reason": "x"}, headers=ds.headers("analyst")
        )
        assert refused.status_code == 403
        other = await api.post(f"{url}:resume", headers=ds.headers("engineer", ds.other))
        assert other.status_code == 404


@pytest.mark.parametrize("gone", ["untested", "paused", "archived", "deleted"])
async def test_a_job_of_a_source_not_in_use_says_so_runs_nothing_and_can_be_deleted(
    ds: Space, gone: str
) -> None:
    job, drifted = ds.job(), ds.job(status="schema_drift")
    paused = ds.job(status="paused", paused_reason="bảo trì", paused_at="2026-10-10T01:00:00Z")
    connection = ds.seed.row(
        "catalog.connection", org_id=ds.org, data_space_id=ds.space, name="DB", kind="postgresql"
    )
    ds.one(
        "UPDATE catalog.source SET connection_id = %s, status = %s,"
        " deleted_at = CASE WHEN %s = 'deleted' THEN now() END WHERE id = %s RETURNING id",
        connection,
        {"untested": "draft", "deleted": "archived"}.get(gone, gone),
        gone,
        ds.source,
    )
    days = {"from": "2026-09-01", "to": "2026-09-30"}
    async with client(ds) as api:
        headers = ds.headers("engineer")
        listed = (await api.get("/v1/jobs", headers=headers)).json()["items"]
        assert {(j["source_name"], j["source_state"]) for j in listed} == {("lai-suat-db", gone)}
        for url, body in (
            (f"/v1/jobs/{job}:backfill", days),
            (f"/v1/jobs/{paused}:resume", None),
            (f"/v1/jobs/{drifted}:resolve-drift", {"action": "rebuild_full"}),
        ):
            refused = await api.post(url, json=body, headers=headers)
            assert (refused.status_code, refused.json()["code"]) == (409, "invalid_state"), url
        assert ds.one("SELECT count(*) FROM ingest.job_run WHERE org_id = %s", ds.org) == 0
        assert (await api.delete(f"/v1/jobs/{job}", headers=headers)).status_code == 204


async def test_only_a_job_that_no_longer_runs_is_deleted_and_its_history_stays(ds: Space) -> None:
    job = ds.job()
    ds.run(job, status="succeeded")
    url = f"/v1/jobs/{job}"
    async with client(ds) as api:
        headers = ds.headers("engineer")
        running = await api.delete(url, headers=headers)
        assert (running.status_code, running.json()["code"]) == (409, "invalid_state")
        await api.post(f"{url}:pause", json={"reason": "thôi dùng"}, headers=headers)
        backfill = await api.post(
            f"{url}:backfill", json={"from": "2026-09-01", "to": "2026-09-30"}, headers=headers
        )
        assert backfill.status_code == 409
        assert (await api.delete(url, headers=ds.headers("analyst"))).status_code == 403
        elsewhere = await api.delete(url, headers=ds.headers("engineer", ds.other))
        assert elsewhere.status_code == 404
        assert (await api.delete(url, headers=headers)).status_code == 204
        assert (await api.get("/v1/jobs", headers=headers)).json()["items"] == []
        assert (await api.delete(url, headers=headers)).status_code == 404
    assert ds.one("SELECT count(*) FROM ingest.job_run WHERE job_id = %s", job) == 1
    assert [kind for kind, _ in ds.events(job)] == ["ingestion_job.paused", "ingestion_job.deleted"]


async def test_deleted_jobs_are_listed_only_when_asked_for(ds: Space) -> None:
    live, gone = str(ds.job()), str(ds.job(status="paused", paused_reason="thôi dùng"))
    async with client(ds) as api:
        headers = ds.headers("engineer")
        assert (await api.delete(f"/v1/jobs/{gone}", headers=headers)).status_code == 204

        async def listed(query: str, space: Any = None) -> list[str]:
            who = ds.headers("engineer", space) if space else headers
            answer = await api.get(f"/v1/jobs{query}", headers=who)
            return [j["id"] for j in answer.json()["items"]]

        assert await listed("") == [live]
        assert await listed("?deleted=true") == [gone]
        assert await listed("?deleted=true", ds.other) == []


async def test_a_drifted_job_resumes_only_once_the_drift_is_resolved(ds: Space) -> None:
    drifted = ds.job(status="schema_drift")
    draft = ds.job(status="draft")
    async with client(ds) as api:
        refused = await api.post(f"/v1/jobs/{drifted}:resume", headers=ds.headers("engineer"))
        assert refused.status_code == 409
        assert refused.json()["code"] == "invalid_state"
        not_running = await api.post(
            f"/v1/jobs/{draft}:pause", json={"reason": "x"}, headers=ds.headers("engineer")
        )
        assert not_running.status_code == 409
        # A drifted job can be paused while someone looks at it.
        paused = await api.post(
            f"/v1/jobs/{drifted}:pause",
            json={"reason": "chờ duyệt"},
            headers=ds.headers("engineer"),
        )
        assert paused.status_code == 200


@pytest.mark.req("AC-04-07-01")
async def test_a_rename_mapping_is_accepted_for_a_job_held_by_new_columns(ds: Space) -> None:
    table = _dataset(ds.seed, ds.org, ds.space, "ingest_du_no")
    held = ds.job(
        status="paused",
        paused_reason="schema change: new columns du_no_goc",
        target_dataset_id=table,
    )
    running = ds.job(status="active")
    # A mask on the column the source renamed.
    policy = ds.seed.row(
        "governance.access_policy",
        org_id=ds.org,
        data_space_id=ds.space,
        dataset_id=table,
        name="Che dư nợ",
        kind="mask",
        columns=["du_no"],
        mask_method="last4",
        status="active",
        simulated_at="2026-12-01T00:00:00Z",
    )
    async with client(ds) as api:
        url = f"/v1/jobs/{held}:resolve-drift"
        missing = await api.post(
            url, json={"action": "accept_mapping"}, headers=ds.headers("engineer")
        )
        assert missing.status_code == 422
        bad = await api.post(
            url,
            json={"action": "accept_mapping", "mapping": {"du_no": "Dư nợ"}},
            headers=ds.headers("engineer"),
        )
        assert bad.status_code == 422
        not_held = await api.post(
            f"/v1/jobs/{running}:resolve-drift",
            json={"action": "accept_mapping", "mapping": {"du_no": "du_no_goc"}},
            headers=ds.headers("engineer"),
        )
        assert not_held.status_code == 409
        ok = await api.post(
            url,
            json={"action": "accept_mapping", "mapping": {"du_no": "du_no_goc"}},
            headers=ds.headers("engineer"),
        )
        assert ok.status_code == 200, ok.text
        # worker-ingest makes the version and loads the rows; until then the job stays held.
        assert ok.json()["status"] == "paused"
        event = dict(ds.events(held))["ingestion_job.mapping_accepted"]
        assert event["mapping"] == {"du_no": "du_no_goc"} and event["job_id"] == str(held)
        # The mask covers the new name before any row is read under it; the old one stays.
        assert ds.one("SELECT columns FROM governance.access_policy WHERE id = %s", policy) == [
            "du_no",
            "du_no_goc",
        ]


# AC-04-06-02
async def test_backfill_runs_a_range_without_moving_the_cursor(ds: Space) -> None:
    job = ds.job(mode="incremental", cursor_column="updated_since", cursor_value="2026-10-10")
    async with client(ds) as api:
        url = f"/v1/jobs/{job}:backfill"
        accepted = await api.post(
            url, json={"from": "2026-09-01", "to": "2026-09-30"}, headers=ds.headers("engineer")
        )
        assert accepted.status_code == 202, accepted.text
        run = accepted.json()["id"]
        assert accepted.json()["poll_after_ms"] > 0
        assert accepted.headers["Location"] == f"/v1/job-runs?job_id={job}"
        assert ds.one("SELECT cursor_from FROM ingest.job_run WHERE id = %s", run) == "2026-09-01"
        assert ds.one("SELECT cursor_to FROM ingest.job_run WHERE id = %s", run) == "2026-09-30"
        assert (
            ds.one("SELECT cursor_value FROM ingest.ingestion_job WHERE id = %s", job)
            == "2026-10-10"
        )
        [(kind, payload)] = ds.events(run)
        assert kind == "job_run.backfill_requested"
        assert payload["job_id"] == str(job) and payload["cursor_from"] == "2026-09-01"

        tomorrow = (datetime.date.today() + datetime.timedelta(days=2)).isoformat()
        future = await api.post(
            url, json={"from": "2026-09-01", "to": tomorrow}, headers=ds.headers("engineer")
        )
        assert future.status_code == 422
        assert future.json()["code"] == "business_rule_violated"
        backwards = await api.post(
            url, json={"from": "2026-09-30", "to": "2026-09-01"}, headers=ds.headers("engineer")
        )
        assert backwards.status_code == 422
        draft = ds.job(status="draft")
        refused = await api.post(
            f"/v1/jobs/{draft}:backfill",
            json={"from": "2026-09-01", "to": "2026-09-30"},
            headers=ds.headers("engineer"),
        )
        assert refused.status_code == 409
        other = await api.post(
            url,
            json={"from": "2026-09-01", "to": "2026-09-30"},
            headers=ds.headers("engineer", ds.other),
        )
        assert other.status_code == 404
        forbidden = await api.post(
            url, json={"from": "2026-09-01", "to": "2026-09-30"}, headers=ds.headers("analyst")
        )
        assert forbidden.status_code == 403
    assert ds.one("SELECT count(*) FROM ingest.job_run WHERE job_id = %s", job) == 1


async def test_job_runs_are_listed_per_job_and_data_space(ds: Space) -> None:
    job = ds.job()
    old = ds.run(job, status="succeeded", started_at="2026-10-01T00:00:00Z")
    new = ds.run(job, status="failed", started_at="2026-10-05T00:00:00Z")
    other_run = ds.run(ds.job(ds.other), status="succeeded")
    async with client(ds) as api:
        everything = await api.get("/v1/job-runs", headers=ds.headers("engineer"))
        assert everything.status_code == 200, everything.text
        assert [r["id"] for r in everything.json()["items"]] == [str(new), str(old)]
        failed = await api.get(
            "/v1/job-runs", params={"status": "failed"}, headers=ds.headers("engineer")
        )
        assert [r["id"] for r in failed.json()["items"]] == [str(new)]
        window = await api.get(
            "/v1/job-runs",
            params={"from": "2026-09-30T00:00:00Z", "to": "2026-10-02T00:00:00Z"},
            headers=ds.headers("engineer"),
        )
        assert [r["id"] for r in window.json()["items"]] == [str(old)]
        by_job = await api.get(
            "/v1/job-runs", params={"job_id": str(job)}, headers=ds.headers("engineer", ds.other)
        )
        assert by_job.json()["items"] == []
        other = await api.get("/v1/job-runs", headers=ds.headers("engineer", ds.other))
        assert [r["id"] for r in other.json()["items"]] == [str(other_run)]
        refused = await api.get("/v1/job-runs", headers=ds.headers("analyst"))
        assert refused.status_code == 403


# --- DLQ ----------------------------------------------------------------------------------------


# AC-04-07-03
async def test_dlq_lists_and_replays_a_pending_record_but_not_a_locked_one(ds: Space) -> None:
    job = ds.job(status="schema_drift")
    run = ds.run(job, status="schema_drift", rows_read=500)
    pending = ds.dlq(job, run, error_kind="schema_mismatch", replay_count=1)
    locked = ds.dlq(job, run, status="locked", replay_count=4)
    replayed = ds.dlq(job, run, status="replayed")
    async with client(ds) as api:
        listed = await api.get(f"/v1/jobs/{job}/dlq", headers=ds.headers("engineer"))
        assert listed.status_code == 200, listed.text
        assert {r["id"] for r in listed.json()["items"]} == {
            str(pending),
            str(locked),
            str(replayed),
        }
        mismatch = await api.get(
            f"/v1/jobs/{job}/dlq",
            params={"status": "pending", "error_kind": "schema_mismatch"},
            headers=ds.headers("engineer"),
        )
        assert [r["id"] for r in mismatch.json()["items"]] == [str(pending)]
        hidden = await api.get(f"/v1/jobs/{job}/dlq", headers=ds.headers("engineer", ds.other))
        assert hidden.status_code == 404

        # Replay asks worker-ingest via outbox; the record stays pending until the worker finishes.
        accepted = await api.post(f"/v1/dlq/{pending}:replay", headers=ds.headers("engineer"))
        assert accepted.status_code == 202, accepted.text
        assert accepted.json()["id"] == str(pending)
        [(kind, payload)] = ds.events(pending)
        assert kind == "dlq_record.replay_requested"
        assert payload["dlq_record_id"] == str(pending)
        assert ds.one("SELECT status FROM ingest.dlq_record WHERE id = %s", pending) == "pending"

        # A3: locked after three failed replays is 409; a replayed record is done.
        for done in (locked, replayed):
            refused = await api.post(f"/v1/dlq/{done}:replay", headers=ds.headers("engineer"))
            assert refused.status_code == 409
            assert refused.json()["code"] == "invalid_state"
        other = await api.post(
            f"/v1/dlq/{pending}:replay", headers=ds.headers("engineer", ds.other)
        )
        assert other.status_code == 404
        forbidden = await api.post(f"/v1/dlq/{pending}:replay", headers=ds.headers("analyst"))
        assert forbidden.status_code == 403


# AC-04-07-02
async def test_discarding_needs_a_reason(ds: Space) -> None:
    job = ds.job()
    run = ds.run(job, rows_read=10_000)
    record = ds.dlq(job, run)
    locked = ds.dlq(job, run, status="locked", replay_count=4)
    async with client(ds) as api:
        for body in ({}, {"reason": " "}):
            refused = await api.post(
                f"/v1/dlq/{record}:discard", json=body, headers=ds.headers("engineer")
            )
            assert refused.status_code == 422
        assert ds.one("SELECT status FROM ingest.dlq_record WHERE id = %s", record) == "pending"

        discarded = await api.post(
            f"/v1/dlq/{record}:discard",
            json={"reason": "dữ liệu nguồn sai, đã báo hệ thống nguồn"},
            headers=ds.headers("engineer"),
        )
        assert discarded.status_code == 200, discarded.text
        assert discarded.json()["status"] == "discarded"
        assert discarded.json()["discard_reason"] == "dữ liệu nguồn sai, đã báo hệ thống nguồn"
        [(kind, payload)] = ds.events(record)
        assert kind == "dlq_record.discarded"
        assert payload["discarded_by"] == str(ds.users["engineer"])
        again = await api.post(
            f"/v1/dlq/{record}:discard", json={"reason": "x"}, headers=ds.headers("engineer")
        )
        assert again.status_code == 409
        # UC-04-07 E1: a locked record is only handled by hand, and discarding is by hand.
        by_hand = await api.post(
            f"/v1/dlq/{locked}:discard", json={"reason": "khoá"}, headers=ds.headers("engineer")
        )
        assert by_hand.status_code == 200
        other = await api.post(
            f"/v1/dlq/{ds.dlq(job, run)}:discard",
            json={"reason": "x"},
            headers=ds.headers("engineer", ds.other),
        )
        assert other.status_code == 404


# AC-04-07-05
async def test_discarding_past_one_percent_of_a_run_needs_the_owner(ds: Space) -> None:
    job = ds.job()
    big = ds.run(job, rows_read=10_000)
    small = ds.run(job, rows_read=10_000)
    for _ in range(100):
        ds.dlq(job, big, status="discarded", discard_reason="nguồn sai")
    for _ in range(79):
        ds.dlq(job, small, status="discarded", discard_reason="nguồn sai")
    over, under = ds.dlq(job, big), ds.dlq(job, small)
    async with client(ds) as api:
        # The 101st of 10,000 is past 1%: the engineer cannot, the Data Space owner can.
        refused = await api.post(
            f"/v1/dlq/{over}:discard", json={"reason": "nguồn sai"}, headers=ds.headers("engineer")
        )
        assert refused.status_code == 422
        assert refused.json()["code"] == "business_rule_violated"
        approved = await api.post(
            f"/v1/dlq/{over}:discard", json={"reason": "nguồn sai"}, headers=ds.headers("owner")
        )
        assert approved.status_code == 200, approved.text
        # The 80th (0.8%) needs nobody.
        within = await api.post(
            f"/v1/dlq/{under}:discard", json={"reason": "nguồn sai"}, headers=ds.headers("engineer")
        )
        assert within.status_code == 200, within.text


# A job may hold 10,000 pending records: the screen acts on a job's records in one call, not one
# per record (the api allows a person 120 calls a minute).
@pytest.mark.req("AC-04-07-03")
async def test_bulk_replay_queues_the_records_in_their_time_order(ds: Space) -> None:
    """worker-ingest claims replay events by created_at, which is now() for every row of one
    transaction: the bulk call must give each event its own instant, in the records' order of
    arrival, or a later version of a row could be loaded before an earlier one."""
    import datetime

    job = ds.job()
    run = ds.run(job, rows_read=500)
    start = datetime.datetime(2026, 12, 1, tzinfo=datetime.UTC)
    # Ids drawn in an order unrelated to the records' times.
    records = [
        ds.dlq(job, run, created_at=start + datetime.timedelta(minutes=minute))
        for minute in (5, 1, 9, 3, 7)
    ]
    async with client(ds) as api:
        accepted = await api.post(
            f"/v1/jobs/{job}/dlq:replay",
            json={"record_ids": [str(r) for r in records]},
            headers=ds.headers("engineer"),
        )
        assert accepted.status_code == 202, accepted.text
    with ds.seed.conn.cursor() as cur:
        cur.execute(
            "SELECT o.aggregate_id, o.created_at FROM ingest.outbox o"
            " WHERE o.aggregate_id = ANY(%s::uuid[]) ORDER BY o.created_at",
            ([str(r) for r in records],),
        )
        claimed = cur.fetchall()
        cur.execute(
            "SELECT id FROM ingest.dlq_record WHERE id = ANY(%s::uuid[]) ORDER BY created_at",
            ([str(r) for r in records],),
        )
        arrived = [row[0] for row in cur.fetchall()]
    assert len({at for _, at in claimed}) == len(records)
    assert [str(i) for i, _ in claimed] == [str(i) for i in arrived]


async def test_bulk_replay_queues_each_pending_record_once(ds: Space) -> None:
    job = ds.job()
    other_job = ds.job(name="Khác")
    run, other_run = ds.run(job, rows_read=500), ds.run(other_job, rows_read=500)
    first, second = ds.dlq(job, run), ds.dlq(job, run, error_kind="type_error")
    locked = ds.dlq(job, run, status="locked", replay_count=4)
    replayed = ds.dlq(job, run, status="replayed")
    discarded = ds.dlq(job, run, status="discarded", discard_reason="nguồn sai")
    elsewhere, unknown = ds.dlq(other_job, other_run), uuid.uuid4()
    ids = [first, second, locked, replayed, discarded, elsewhere, unknown]
    url = f"/v1/jobs/{job}/dlq:replay"
    body = {"record_ids": [str(i) for i in ids]}
    async with client(ds) as api:
        accepted = await api.post(url, json=body, headers=ds.headers("engineer"))
        assert accepted.status_code == 202, accepted.text
        assert accepted.headers["location"] == f"/v1/jobs/{job}/dlq"
        answer = accepted.json()
        assert answer["id"] == str(job) and answer["poll_after_ms"] > 0
        assert (answer["queued"], answer["skipped"]) == (2, 1)
        refused = {r["code"]: set(r["record_ids"]) for r in answer["refused"]}
        assert refused == {
            "invalid_state": {str(locked), str(discarded)},
            "not_found": {str(elsewhere), str(unknown)},
        }
        assert all(r["detail"] for r in answer["refused"])
        for record in (first, second):
            [(kind, payload)] = ds.events(record)
            assert kind == "dlq_record.replay_requested"
            assert payload["dlq_record_id"] == str(record) and payload["job_id"] == str(job)
            assert payload["principal_id"] == str(ds.users["engineer"])
        assert ds.events(locked) == ds.events(elsewhere) == []

        # A second click, the bulk or the record's own route, queues nothing again: the records
        # stay pending until worker-ingest loads them, but their replay is already on its way.
        again = await api.post(url, json=body, headers=ds.headers("engineer"))
        assert again.status_code == 202, again.text
        assert (again.json()["queued"], again.json()["skipped"]) == (0, 3)
        one = await api.post(f"/v1/dlq/{first}:replay", headers=ds.headers("engineer"))
        assert one.status_code == 202, one.text
        assert len(ds.events(first)) == len(ds.events(second)) == 1

        # The list says which records are on their way and leaves them out on request.
        listed = await api.get(
            f"/v1/jobs/{job}/dlq", params={"status": "pending"}, headers=ds.headers("engineer")
        )
        assert {(r["id"], r["replay_queued"]) for r in listed.json()["items"]} == {
            (str(first), True),
            (str(second), True),
        }
        waiting = await api.get(
            f"/v1/jobs/{job}/dlq",
            params={"status": "pending", "replay_queued": "false"},
            headers=ds.headers("engineer"),
        )
        assert waiting.status_code == 200, waiting.text
        assert waiting.json()["items"] == []
        # The job's counts tell the two apart, so a screen that hides the queued records does
        # not count them as waiting for a decision.
        jobs = await api.get("/v1/jobs", headers=ds.headers("engineer"))
        [mine] = [j for j in jobs.json()["items"] if j["id"] == str(job)]
        assert (mine["dlq_pending"], mine["dlq_queued"]) == (2, 2)

        # Once worker-ingest has handled the event (the relay stamps it), a record that is still
        # pending (its replay failed) can be queued again.
        with ds.seed.conn.cursor() as cur:
            cur.execute(
                "UPDATE ingest.outbox SET published_at = now() WHERE aggregate_id = %s",
                (str(second),),
            )
        retry = await api.post(
            url, json={"record_ids": [str(second)]}, headers=ds.headers("engineer")
        )
        assert retry.json()["queued"] == 1 and len(ds.events(second)) == 2

        for wrong in ({}, {"record_ids": []}, {"record_ids": [str(uuid.uuid4())] * 10_001}):
            invalid = await api.post(url, json=wrong, headers=ds.headers("engineer"))
            assert invalid.status_code == 422, invalid.text
        hidden = await api.post(url, json=body, headers=ds.headers("engineer", ds.other))
        assert hidden.status_code == 404
        forbidden = await api.post(url, json=body, headers=ds.headers("analyst"))
        assert forbidden.status_code == 403


async def test_racing_bulk_replays_queue_each_record_once(ds: Space) -> None:
    import asyncio

    job = ds.job()
    run = ds.run(job, rows_read=5_000)
    records = [ds.dlq(job, run) for _ in range(40)]
    url = f"/v1/jobs/{job}/dlq:replay"
    async with client(ds) as api:
        # A double click, and a second tab sending half of them, at the same moment.
        answers = await asyncio.gather(
            api.post(
                url, json={"record_ids": [str(r) for r in records]}, headers=ds.headers("engineer")
            ),
            api.post(
                url, json={"record_ids": [str(r) for r in records]}, headers=ds.headers("engineer")
            ),
            api.post(
                url,
                json={"record_ids": [str(r) for r in records[::2]]},
                headers=ds.headers("owner"),
            ),
        )
        assert [a.status_code for a in answers] == [202, 202, 202], [a.text for a in answers]
    assert sum(a.json()["queued"] for a in answers) == len(records)
    # Every other answer found the record already on its way.
    assert sum(a.json()["skipped"] for a in answers) == len(records) + len(records[::2])
    assert ds.one(
        "SELECT count(*) FROM ingest.outbox WHERE event_type = 'dlq_record.replay_requested'"
        " AND payload->>'job_id' = %s",
        str(job),
    ) == len(records)
    assert all(len(ds.events(r)) == 1 for r in records)


@pytest.mark.req("AC-04-07-02")
async def test_bulk_discard_drops_each_record_once_with_its_reason(ds: Space) -> None:
    import asyncio

    job = ds.job()
    run = ds.run(job, rows_read=100_000)
    pending = [ds.dlq(job, run) for _ in range(30)]
    locked = ds.dlq(job, run, status="locked", replay_count=4)
    done = ds.dlq(job, run, status="discarded", discard_reason="trước đó")
    replayed = ds.dlq(job, run, status="replayed")
    url = f"/v1/jobs/{job}/dlq:discard"
    ids = [str(r) for r in [*pending, locked, done, replayed]]
    async with client(ds) as api:
        for reason in (None, " "):
            body = {"record_ids": ids} if reason is None else {"record_ids": ids, "reason": reason}
            refused = await api.post(url, json=body, headers=ds.headers("engineer"))
            assert refused.status_code == 422
        assert (
            ds.one(
                "SELECT count(*) FROM ingest.dlq_record WHERE job_id = %s AND status = 'discarded'",
                job,
            )
            == 1
        )
        body = {"record_ids": ids, "reason": "giao dịch thử của nguồn"}
        answers = await asyncio.gather(
            api.post(url, json=body, headers=ds.headers("engineer")),
            api.post(url, json=body, headers=ds.headers("engineer")),
        )
        assert [a.status_code for a in answers] == [200, 200], [a.text for a in answers]
    # Whichever came first discarded the pending and locked records; the other found them done.
    assert sorted(a.json()["discarded"] for a in answers) == [0, len(pending) + 1]
    assert sorted(a.json()["skipped"] for a in answers) == [1, len(pending) + 2]
    for answer in answers:
        assert [(r["code"], r["record_ids"]) for r in answer.json()["refused"]] == [
            ("invalid_state", [str(replayed)])
        ]
    for record in [*pending, locked]:
        [(kind, payload)] = ds.events(record)
        assert kind == "dlq_record.discarded"
        assert payload["discarded_by"] == str(ds.users["engineer"])
        assert ds.one("SELECT discard_reason FROM ingest.dlq_record WHERE id = %s", record) == (
            "giao dịch thử của nguồn"
        )
    assert ds.events(done) == ds.events(replayed) == []


@pytest.mark.req("AC-04-07-05")
async def test_bulk_discarding_past_one_percent_of_a_run_needs_the_owner(ds: Space) -> None:
    job = ds.job()
    big, small = ds.run(job, rows_read=10_000), ds.run(job, rows_read=10_000)
    over = [ds.dlq(job, big) for _ in range(150)]
    under = [ds.dlq(job, small) for _ in range(80)]
    url = f"/v1/jobs/{job}/dlq:discard"
    reason = "nguồn sai"
    async with client(ds) as api:
        # 150 of a run of 10,000 is 1.5%: the engineer's call drops none of that run's records
        # and still drops the 80 (0.8%) of the other run, which need nobody.
        mixed = await api.post(
            url,
            json={"record_ids": [str(r) for r in [*over, *under]], "reason": reason},
            headers=ds.headers("engineer"),
        )
        assert mixed.status_code == 200, mixed.text
        assert (mixed.json()["discarded"], mixed.json()["skipped"]) == (80, 0)
        [refusal] = mixed.json()["refused"]
        assert refusal["code"] == "business_rule_violated" and "BR-104" in refusal["detail"]
        assert set(refusal["record_ids"]) == {str(r) for r in over}
        assert (
            ds.one(
                "SELECT count(*) FROM ingest.dlq_record WHERE job_run_id = %s AND status = 'pending'",
                big,
            )
            == 150
        )
        approved = await api.post(
            url,
            json={"record_ids": [str(r) for r in over], "reason": reason},
            headers=ds.headers("owner"),
        )
        assert approved.status_code == 200, approved.text
        assert approved.json()["discarded"] == 150 and approved.json()["refused"] == []


# --- uploads ------------------------------------------------------------------------------------


CSV = b"ma_chi_nhanh,du_no_trieu_dong\nCN01,1250.5\nCN02,980\n"


# AC-04-08-01, AC-04-08-03
async def test_upload_keeps_the_original_and_asks_the_worker_to_analyse(ds: Space) -> None:
    async with client(ds) as api:
        made = await api.post(
            "/v1/uploads",
            files={"file": ("du_no_chi_nhanh.csv", CSV, "text/csv")},
            data={"sheet": "Sheet1"},
            headers=ds.headers("uploader"),
        )
        assert made.status_code == 201, made.text
        upload = made.json()
        assert upload["status"] == "uploaded" and upload["size_bytes"] == len(CSV)
        assert upload["file_name"] == "du_no_chi_nhanh.csv" and upload["sheet"] == "Sheet1"
        assert upload["uploader_id"] == str(ds.users["uploader"])
        key = upload["object_key"]
        # The key carries the upload's own id, so an original is written once and never reused.
        assert key == f"{ds.org}/{ds.space}/{upload['id']}.csv"
        assert ds.store.objects[(BUCKET, key)] == (CSV, "text/csv")
        [(kind, payload)] = ds.events(upload["id"])
        assert kind == "file_upload.uploaded"
        assert payload["object_key"] == key and payload["data_space_id"] == str(ds.space)

        # UC-04-08 E1: a workbook with macros is accepted; the reader takes values only.
        macro = await api.post(
            "/v1/uploads",
            files={"file": ("bao_cao.xlsm", b"PK\x03\x04macro", "application/octet-stream")},
            headers=ds.headers("uploader"),
        )
        assert macro.status_code == 201, macro.text
        assert len(ds.store.objects) == 2


def _report_xlsx() -> bytes:
    """A report sheet as people make them: a title, a header on two rows under a merged
    "Doanh thu", a region written once per group, subtotals, a grand total, a note."""
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    for row in [
        ["BÁO CÁO DOANH THU QUÝ 1/2024"],
        ["Đơn vị: triệu đồng"],
        [],
        ["Vùng", "Sản phẩm", "Doanh thu", None, None, "Cả quý"],
        [None, None, "T1", "T2", "T3"],
        ["Miền Bắc", "Xe đạp", 10, 20, 30, 60],
        [None, "Phụ kiện", 1, 2, 3, 6],
        ["Cộng Miền Bắc", None, 11, 22, 33, 66],
        ["Miền Nam", "Xe đạp", 40, 50, 60, 150],
        [None, "Phụ kiện", 4, 5, 6, 15],
        ["Cộng Miền Nam", None, 44, 55, 66, 165],
        ["TỔNG CỘNG", None, 55, 77, 99, 231],
        ["Nguồn: phòng kinh doanh"],
    ]:
        sheet.append(row)
    sheet.merge_cells("C4:E4")
    sheet.merge_cells("A1:F1")
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


@pytest.mark.req("DA-06")
async def test_a_report_sheet_is_read_as_its_table_and_its_operations_can_be_turned_off(
    ds: Space,
) -> None:
    async with client(ds) as api:
        made = await api.post(
            "/v1/uploads",
            files={"file": ("doanh_thu_q1.xlsx", _report_xlsx(), "application/octet-stream")},
            headers=ds.headers("uploader"),
        )
        assert made.status_code == 201, made.text
        upload = made.json()
        # The table's header is row 5 (rows 1-3 a title, 4-5 a header on two rows).
        assert upload["header_row"] == 5
        assert [c["header"] for c in upload["column_map"]] == [
            "Vùng",
            "Sản phẩm",
            "Kỳ",
            "Doanh thu",
        ]
        layout = upload["validation"]["layout"]
        assert layout["totals"] == [8, 11, 12] and layout["fill_down"] == ["Vùng"]
        assert layout["periods"] == {"Doanh thu": ["T1", "T2", "T3"]}
        assert layout["sum_columns"] == ["Cả quý"]
        assert layout["apply"] == {
            "drop_totals": True,
            "fill_down": True,
            "unpivot": True,
            "table": None,
        }

        url = f"/v1/uploads/{upload['id']}"
        preview = (await api.get(f"{url}/preview", headers=ds.headers("uploader"))).json()
        assert preview["columns"] == ["Vùng", "Sản phẩm", "Kỳ", "Doanh thu"]
        assert preview["rows"][:2] == [
            ["Miền Bắc", "Xe đạp", "T1", 10],
            ["Miền Bắc", "Xe đạp", "T2", 20],
        ]
        assert len(preview["rows"]) == 12

        # A column the person renamed keeps its name when the layout is chosen again.
        columns = upload["column_map"]
        columns[0]["name"] = "vung_ban_hang"
        renamed = await api.patch(url, json={"column_map": columns}, headers=ds.headers("uploader"))
        assert renamed.status_code == 200, renamed.text
        wide = await api.patch(
            url, json={"layout": {"unpivot": False}}, headers=ds.headers("uploader")
        )
        assert wide.status_code == 200, wide.text
        body = wide.json()
        assert [c["header"] for c in body["column_map"]] == [
            "Vùng",
            "Sản phẩm",
            "Doanh thu - T1",
            "Doanh thu - T2",
            "Doanh thu - T3",
            "Cả quý",
        ]
        assert body["column_map"][0]["name"] == "vung_ban_hang"
        assert body["validation"]["layout"]["apply"] == {
            "drop_totals": True,
            "fill_down": True,
            "unpivot": False,
            "table": None,
        }
        preview = (await api.get(f"{url}/preview", headers=ds.headers("uploader"))).json()
        assert preview["rows"][0] == ["Miền Bắc", "Xe đạp", 10, 20, 30, 60]
        assert len(preview["rows"]) == 4

        # A plain CSV has no layout to show.
        plain = await api.post(
            "/v1/uploads",
            files={"file": ("du_no.csv", CSV, "text/csv")},
            headers=ds.headers("uploader"),
        )
        assert "layout" not in plain.json()["validation"] and plain.json()["header_row"] == 1


@pytest.mark.req("DA-14")
async def test_a_sheet_of_two_tables_lists_them_and_reads_the_one_chosen(ds: Space) -> None:
    from openpyxl import Workbook

    book = Workbook()
    for row in [
        ["DOANH THU THEO VÙNG"],
        ["Vùng", "Doanh thu"],
        ["Bắc", 10],
        ["Nam", 20],
        [],
        ["SỐ ĐƠN THEO KÊNH"],
        ["Kênh", "Số đơn", "Ghi chú"],
        ["Online", 5, "web"],
        ["Cửa hàng", 7, "HN"],
        ["Đại lý", 9, "SG"],
    ]:
        book.active.append(row)
    out = io.BytesIO()
    book.save(out)
    async with client(ds) as api:
        made = await api.post(
            "/v1/uploads",
            files={"file": ("hai_bang.xlsx", out.getvalue(), "application/octet-stream")},
            headers=ds.headers("uploader"),
        )
        assert made.status_code == 201, made.text
        upload = made.json()
        layout = upload["validation"]["layout"]
        assert [t["title"] for t in layout["tables"]] == ["DOANH THU THEO VÙNG", "SỐ ĐƠN THEO KÊNH"]
        assert layout["table"] == 1 and layout["apply"]["table"] == 1
        # The largest first; its header is row 7 of the sheet.
        assert upload["header_row"] == 7
        assert [c["header"] for c in upload["column_map"]] == ["Kênh", "Số đơn", "Ghi chú"]
        url = f"/v1/uploads/{upload['id']}"
        first = await api.patch(url, json={"layout": {"table": 0}}, headers=ds.headers("uploader"))
        assert first.status_code == 200, first.text
        assert [c["header"] for c in first.json()["column_map"]] == ["Vùng", "Doanh thu"]
        preview = (await api.get(f"{url}/preview", headers=ds.headers("uploader"))).json()
        assert preview["rows"] == [["Bắc", 10], ["Nam", 20]]


ORDERS_JSON = (
    b'{"data": [{"so_don": "DH-1", "khach_hang": {"ten": "Cty A"},'
    b' "dong_hang": [{"sp": "Xe", "sl": 2}, {"sp": "Mu", "sl": 1}]},'
    b' {"so_don": "DH-2", "khach_hang": {"ten": "Cty B"}, "dong_hang": [{"sp": "Binh", "sl": 5}]}]}'
)


@pytest.mark.req("DA-13")
async def test_a_json_file_is_read_as_its_records_and_a_child_list_can_be_chosen(ds: Space) -> None:
    async with client(ds) as api:
        made = await api.post(
            "/v1/uploads",
            files={"file": ("don_hang.json", ORDERS_JSON, "application/json")},
            headers=ds.headers("uploader"),
        )
        assert made.status_code == 201, made.text
        upload = made.json()
        assert [c["header"] for c in upload["column_map"]] == ["dong", "so_don", "khach_hang.ten"]
        layout = upload["validation"]["layout"]
        assert [t["title"] for t in layout["tables"]] == ["data", "dong_hang"]
        assert layout["markup"] is True and layout["totals"] == []
        url = f"/v1/uploads/{upload['id']}"
        lines = await api.patch(url, json={"layout": {"table": 1}}, headers=ds.headers("uploader"))
        assert lines.status_code == 200, lines.text
        assert [c["header"] for c in lines.json()["column_map"]] == ["dong_cha", "sp", "sl"]
        preview = (await api.get(f"{url}/preview", headers=ds.headers("uploader"))).json()
        assert preview["rows"] == [[1, "Xe", 2], [1, "Mu", 1], [2, "Binh", 5]]

        bomb = await api.post(
            "/v1/uploads",
            files={
                "file": ("x.xml", b'<!DOCTYPE x [<!ENTITY a "a">]><x>&a;</x>', "application/xml")
            },
            headers=ds.headers("uploader"),
        )
        assert bomb.status_code == 422 and "DOCTYPE" in bomb.text


def _cp1258(text: str) -> bytes:
    """Text as Windows-1258 writes it: â ă ê ô ơ ư đ precomposed, the tone marks combining."""
    out: list[str] = []
    base = -1
    for ch in unicodedata.normalize("NFD", text):
        if ch in "\u0302\u0306\u031b" and base >= 0:
            out[base] = unicodedata.normalize("NFC", out[base] + ch)
        else:
            if not unicodedata.combining(ch):
                base = len(out)
            out.append(ch)
    return "".join(out).encode("cp1258")


VIETNAMESE_CSV = "Mã chi nhánh,Dư nợ triệu đồng\nCN01,1250.5\nCN02,980\n"


@pytest.mark.parametrize(
    ("raw", "encoding"),
    [
        # Excel's "Unicode text" and its plain "CSV" on a Vietnamese Windows: both used to be 422.
        (VIETNAMESE_CSV.encode("utf-16"), "utf-16"),
        (_cp1258(VIETNAMESE_CSV), "cp1258"),
    ],
)
async def test_a_csv_saved_by_excel_is_read_in_its_own_encoding(
    ds: Space, raw: bytes, encoding: str
) -> None:
    async with client(ds) as api:
        made = await api.post(
            "/v1/uploads",
            files={"file": ("du_no.csv", raw, "text/csv")},
            headers=ds.headers("uploader"),
        )
        assert made.status_code == 201, made.text
        upload = made.json()
        assert upload["encoding"] == encoding
        assert [c["header"] for c in upload["column_map"]] == ["Mã chi nhánh", "Dư nợ triệu đồng"]

        wrong = await api.patch(
            f"/v1/uploads/{upload['id']}",
            json={"encoding": "no-such-codec"},
            headers=ds.headers("uploader"),
        )
        assert wrong.status_code == 422, wrong.text


async def test_upload_refusals(ds: Space) -> None:
    async with client(ds) as api:
        pdf = await api.post(
            "/v1/uploads",
            files={"file": ("bao_cao.pdf", b"%PDF-1.7", "application/pdf")},
            headers=ds.headers("uploader"),
        )
        assert pdf.status_code == 422
        assert pdf.json()["code"] == "validation_failed"
        empty = await api.post(
            "/v1/uploads",
            files={"file": ("rong.csv", b"", "text/csv")},
            headers=ds.headers("uploader"),
        )
        assert empty.status_code == 422
        missing = await api.post("/v1/uploads", data={"sheet": "x"}, headers=ds.headers("uploader"))
        assert missing.status_code == 422
        forbidden = await api.post(
            "/v1/uploads", files={"file": ("a.csv", CSV, "text/csv")}, headers=ds.headers("analyst")
        )
        assert forbidden.status_code == 403
    assert ds.store.objects == {}
    assert ds.one("SELECT count(*) FROM ingest.file_upload WHERE org_id = %s", ds.org) == 0


# AC-04-08-05
async def test_a_file_over_the_limit_is_refused(ds: Space, monkeypatch: pytest.MonkeyPatch) -> None:
    # The 200 MB check without allocating 200 MB: lower the limit, send one byte more.
    monkeypatch.setattr(ingest_routes, "MAX_UPLOAD_BYTES", 1024)
    async with client(ds) as api:
        too_big = await api.post(
            "/v1/uploads",
            files={"file": ("lon.csv", b"x" * 1025, "text/csv")},
            headers=ds.headers("uploader"),
        )
        assert too_big.status_code == 413
        assert too_big.json()["code"] == "payload_too_large"
        at_limit = await api.post(
            "/v1/uploads",
            files={"file": ("vua.csv", b"x" * 1024, "text/csv")},
            headers=ds.headers("uploader"),
        )
        assert at_limit.status_code == 201
    assert len(ds.store.objects) == 1


async def test_without_object_storage_an_upload_is_unavailable(ds: Space) -> None:
    app = create_app(Settings(), token_verifier=Tokens(ds))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://api"
    ) as api:
        refused = await api.post(
            "/v1/uploads",
            files={"file": ("a.csv", CSV, "text/csv")},
            headers=ds.headers("uploader"),
        )
    assert refused.status_code == 503
    assert ds.one("SELECT count(*) FROM ingest.file_upload WHERE org_id = %s", ds.org) == 0


async def test_the_uploader_maps_columns_and_picks_a_manual_table(ds: Space) -> None:
    upload = ds.upload(error_ratio=0.01)
    column_map = [{"source": "du_no_trieu_dong", "target": "du_no", "unit": "triệu đồng"}]
    async with client(ds) as api:
        url = f"/v1/uploads/{upload}"
        mapped = await api.patch(
            url,
            json={"column_map": column_map, "header_row": 2, "decimal_sep": ","},
            headers=ds.headers("uploader"),
        )
        assert mapped.status_code == 200, mapped.text
        assert mapped.json()["status"] == "mapped"
        assert mapped.json()["column_map"] == column_map
        [(kind, payload)] = ds.events(upload)
        assert kind == "file_upload.mapped"
        assert payload["fields"] == ["column_map", "decimal_sep", "header_row"]

        # UC-04-08 4a: only a manual table that already exists takes a merge.
        not_manual = await api.patch(
            url, json={"target_dataset_id": str(ds.dataset)}, headers=ds.headers("uploader")
        )
        assert not_manual.status_code == 422
        foreign = await api.patch(
            url, json={"target_dataset_id": str(ds.other_dataset)}, headers=ds.headers("uploader")
        )
        assert foreign.status_code == 422
        merge = await api.patch(
            url,
            json={"target_dataset_id": str(ds.upload_dataset), "replace_mode": "replace"},
            headers=ds.headers("uploader"),
        )
        assert merge.status_code == 200, merge.text
        assert merge.json()["target_dataset_id"] == str(ds.upload_dataset)
        bad_mode = await api.patch(
            url, json={"replace_mode": "merge"}, headers=ds.headers("uploader")
        )
        assert bad_mode.status_code == 422

        committed = ds.upload(
            status="committed", error_ratio=0.0, target_dataset_id=ds.upload_dataset
        )
        frozen = await api.patch(
            f"/v1/uploads/{committed}", json={"header_row": 1}, headers=ds.headers("uploader")
        )
        assert frozen.status_code == 409
        other = await api.patch(
            url, json={"header_row": 1}, headers=ds.headers("uploader", ds.other)
        )
        assert other.status_code == 404
        forbidden = await api.patch(url, json={"header_row": 1}, headers=ds.headers("analyst"))
        assert forbidden.status_code == 403


# AC-04-08-04
async def test_commit_refuses_more_than_five_percent_of_rows_in_error(ds: Space) -> None:
    bad = ds.upload(error_ratio=0.06)
    good = ds.upload(error_ratio=0.04)
    async with client(ds) as api:
        refused = await api.post(f"/v1/uploads/{bad}:commit", headers=ds.headers("uploader"))
        assert refused.status_code == 422
        assert refused.json()["code"] == "business_rule_violated"
        assert ds.one("SELECT status FROM ingest.file_upload WHERE id = %s", bad) == "analyzed"
        assert ds.events(bad) == []

        written = await api.post(f"/v1/uploads/{good}:commit", headers=ds.headers("uploader"))
        assert written.status_code == 200, written.text
        table = written.json()
        assert table["origin"] == "upload" and table["registered"] is False
        assert table["display_name"] == "du_no.xlsx"
        # BR-105: a manual table expires after 90 days.
        expires = datetime.datetime.fromisoformat(table["expires_at"])
        days = (expires - datetime.datetime.now(datetime.UTC)).days
        assert 89 <= days <= 90
        assert ds.one("SELECT status FROM ingest.file_upload WHERE id = %s", good) == "committed"
        assert (
            str(ds.one("SELECT target_dataset_id FROM ingest.file_upload WHERE id = %s", good))
            == (table["id"])
        )
        [(kind, payload)] = ds.events(good)
        assert kind == "file_upload.committed"
        assert payload["target_dataset_id"] == table["id"] and payload["new_table"] is True

        twice = await api.post(f"/v1/uploads/{good}:commit", headers=ds.headers("uploader"))
        assert twice.status_code == 409
        # The worker has not analysed the file yet.
        fresh = ds.upload(status="uploaded")
        early = await api.post(f"/v1/uploads/{fresh}:commit", headers=ds.headers("uploader"))
        assert early.status_code == 409


def _checked(ds: Space, upload: uuid.UUID) -> None:
    """What the worker's check stamps: the choices it was made for."""
    columns = ", ".join(FIELDS)
    with ds.seed.conn.cursor() as cur:
        cur.execute(
            f"SELECT {columns}, validation FROM ingest.file_upload WHERE id = %s", (str(upload),)
        )
        *values, validation = cur.fetchone()
    row = SimpleNamespace(**dict(zip(FIELDS, values, strict=True)), validation=validation)
    ds.one(
        "UPDATE ingest.file_upload SET validation = coalesce(validation, '{}')"
        " || jsonb_build_object('inputs', %s::text) WHERE id = %s RETURNING id",
        upload_inputs(row),
        upload,
    )


async def test_commit_waits_for_the_check_of_the_mapping_it_writes(ds: Space) -> None:
    upload = ds.upload(error_ratio=0.0)
    _checked(ds, upload)
    async with client(ds) as api:
        remapped = await api.patch(
            f"/v1/uploads/{upload}", json={"header_row": 2}, headers=ds.headers("uploader")
        )
        assert remapped.json()["status"] == "mapped"
        # Its error_ratio is still the old mapping's: the 5% rule cannot be judged on it.
        early = await api.post(f"/v1/uploads/{upload}:commit", headers=ds.headers("uploader"))
        assert early.status_code == 409 and "checked again" in early.json()["detail"]
        _checked(ds, upload)
        written = await api.post(f"/v1/uploads/{upload}:commit", headers=ds.headers("uploader"))
        assert written.status_code == 200, written.text


# AC-04-08-02
async def test_commit_into_an_existing_manual_table(ds: Space) -> None:
    upload = ds.upload(
        status="mapped",
        error_ratio=0.0,
        target_dataset_id=ds.upload_dataset,
        replace_mode="replace",
    )
    gone = ds.upload(status="mapped", error_ratio=0.0, target_dataset_id=uuid.uuid4())
    async with client(ds) as api:
        other = await api.post(
            f"/v1/uploads/{upload}:commit", headers=ds.headers("uploader", ds.other)
        )
        assert other.status_code == 404
        forbidden = await api.post(f"/v1/uploads/{upload}:commit", headers=ds.headers("analyst"))
        assert forbidden.status_code == 403
        written = await api.post(f"/v1/uploads/{upload}:commit", headers=ds.headers("uploader"))
        assert written.status_code == 200, written.text
        assert written.json()["id"] == str(ds.upload_dataset)
        assert written.json()["registered"] is True
        assert written.json()["table_name"] == "du_no_tai_tay"
        [(_, payload)] = ds.events(upload)
        assert payload["new_table"] is False and payload["replace_mode"] == "replace"
        missing = await api.post(f"/v1/uploads/{gone}:commit", headers=ds.headers("uploader"))
        assert missing.status_code == 422


# --- quality ------------------------------------------------------------------------------------


# AC-06-07-01
async def test_quality_rules_are_declared_on_a_catalogued_table(ds: Space) -> None:
    body = {
        "dataset_id": str(ds.dataset),
        "column_name": "du_no",
        "kind": "not_null",
        "severity": "high",
    }
    async with client(ds) as api:
        made = await api.post("/v1/quality-rules", json=body, headers=ds.headers("engineer"))
        assert made.status_code == 201, made.text
        rule = made.json()
        assert rule["status"] == "active" and rule["origin"] == "manual"
        assert rule["severity"] == "high" and rule["params"] == {}
        [(kind, payload)] = ds.events(rule["id"])
        assert kind == "quality_rule.created" and payload["dataset_id"] == str(ds.dataset)

        default = await api.post(
            "/v1/quality-rules",
            json={"dataset_id": str(ds.dataset), "kind": "range", "params": {"min": 0}},
            headers=ds.headers("engineer"),
        )
        assert default.json()["severity"] == "medium"

        foreign = await api.post(
            "/v1/quality-rules",
            json={**body, "dataset_id": str(ds.other_dataset)},
            headers=ds.headers("engineer"),
        )
        assert foreign.status_code == 422
        bad_kind = await api.post(
            "/v1/quality-rules", json={**body, "kind": "regex"}, headers=ds.headers("engineer")
        )
        assert bad_kind.status_code == 422
        forbidden = await api.post("/v1/quality-rules", json=body, headers=ds.headers("analyst"))
        assert forbidden.status_code == 403
        # DF-07: the new expectations and the parameters every counting rule takes.
        compound = await api.post(
            "/v1/quality-rules",
            json={
                "dataset_id": str(ds.dataset),
                "kind": "compound_unique",
                "params": {"columns": ["ma_kh", "ky"], "mostly": 0.99},
            },
            headers=ds.headers("engineer"),
        )
        assert compound.status_code == 201, compound.text
        for params in (
            {"mostly": 1.5},
            {"row_condition": "du_no > 0 OR 1 = 1"},
            {"row_condition": "du_no > (SELECT 1)"},
        ):
            refused = await api.post(
                "/v1/quality-rules",
                json={**body, "params": params},
                headers=ds.headers("engineer"),
            )
            assert refused.status_code == 422, params
            assert refused.json()["errors"][0]["field"] == "params"
        regex = await api.post(
            "/v1/quality-rules",
            json={**body, "kind": "match_regex", "params": {"regex": "("}},
            headers=ds.headers("engineer"),
        )
        assert regex.status_code == 422
        # An edit is held to the same.
        bad_edit = await api.patch(
            f"/v1/quality-rules/{rule['id']}",
            json={"params": {"mostly": 0}},
            headers=ds.headers("engineer"),
        )
        assert bad_edit.status_code == 422

        # Reading the rules needs only `ask`.
        listed = await api.get(
            "/v1/quality-rules", params={"severity": "high"}, headers=ds.headers("analyst")
        )
        assert listed.status_code == 200, listed.text
        assert [r["id"] for r in listed.json()["items"]] == [rule["id"]]
        by_dataset = await api.get(
            "/v1/quality-rules",
            params={"dataset_id": str(ds.dataset)},
            headers=ds.headers("analyst"),
        )
        assert len(by_dataset.json()["items"]) == 3
        other = await api.get("/v1/quality-rules", headers=ds.headers("engineer", ds.other))
        assert other.json()["items"] == []

        patched = await api.patch(
            f"/v1/quality-rules/{rule['id']}",
            json={"severity": "medium", "status": "disabled", "params": {"allow_blank": False}},
            headers=ds.headers("engineer"),
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["severity"] == "medium" and patched.json()["status"] == "disabled"
        assert ds.events(rule["id"])[-1][0] == "quality_rule.updated"
        assert ds.events(rule["id"])[-1][1]["fields"] == ["params", "severity", "status"]
        hidden = await api.patch(
            f"/v1/quality-rules/{rule['id']}",
            json={"severity": "low"},
            headers=ds.headers("engineer", ds.other),
        )
        assert hidden.status_code == 404
        refused = await api.patch(
            f"/v1/quality-rules/{rule['id']}",
            json={"severity": "low"},
            headers=ds.headers("analyst"),
        )
        assert refused.status_code == 403


async def test_quality_rules_carry_their_last_result_and_week(ds: Space) -> None:
    """Each listed rule brings its latest result, however old, and its checks of the last seven
    UTC days counted per day: the screen no longer reads every result of the week to find them."""

    def rule(kind: str) -> uuid.UUID:
        return ds.seed.row(
            "ingest.quality_rule",
            org_id=ds.org,
            data_space_id=ds.space,
            dataset_id=ds.dataset,
            kind=kind,
            severity="high",
        )

    old, busy, never = rule("not_null"), rule("range"), rule("unique")
    now = datetime.datetime.now(datetime.UTC)

    def result(rule_id: uuid.UUID, passed: bool, ago: datetime.timedelta) -> uuid.UUID:
        return ds.seed.row(
            "ingest.quality_result",
            org_id=ds.org,
            rule_id=rule_id,
            run_kind="scheduled",
            passed=passed,
            violations=0 if passed else 5,
            checked_at=(now - ago).isoformat(),
        )

    hour = datetime.timedelta(hours=1)
    in_week = ((datetime.timedelta(days=2), True), (2 * hour, True), (hour, False))
    stale = result(old, False, datetime.timedelta(days=20))
    # Outside the week: counted in no day, and not the last result.
    result(busy, False, datetime.timedelta(days=9))
    latest = [result(busy, passed, ago) for ago, passed in in_week][-1]
    async with client(ds) as api:
        listed = await api.get("/v1/quality-rules", headers=ds.headers("analyst"))
    assert listed.status_code == 200, listed.text
    by_id = {r["id"]: r for r in listed.json()["items"]}

    # A rule last run twenty days ago still has a last result, and no day in the week.
    assert by_id[str(old)]["last_result"]["id"] == str(stale)
    assert by_id[str(old)]["last_result"]["passed"] is False
    assert by_id[str(old)]["last_result"]["violations"] == 5
    assert by_id[str(old)]["recent_days"] == []

    assert by_id[str(busy)]["last_result"]["id"] == str(latest)
    assert by_id[str(busy)]["last_result"]["run_kind"] == "scheduled"
    days: dict[str, list[int]] = {}
    for ago, passed in in_week:
        counts = days.setdefault((now - ago).date().isoformat(), [0, 0])
        counts[0] += 1
        counts[1] += 0 if passed else 1
    assert by_id[str(busy)]["recent_days"] == [
        {"day": day, "checks": checks, "failed": failed}
        for day, (checks, failed) in sorted(days.items())
    ]

    assert by_id[str(never)]["last_result"] is None
    assert by_id[str(never)]["recent_days"] == []


# AC-06-07-04
async def test_only_a_failed_high_check_is_acknowledged_by_an_approver(ds: Space) -> None:
    high = ds.seed.row(
        "ingest.quality_rule",
        org_id=ds.org,
        data_space_id=ds.space,
        dataset_id=ds.dataset,
        kind="not_null",
        severity="high",
    )
    medium = ds.seed.row(
        "ingest.quality_rule",
        org_id=ds.org,
        data_space_id=ds.space,
        dataset_id=ds.dataset,
        kind="range",
        severity="medium",
    )
    other_rule = ds.seed.row(
        "ingest.quality_rule",
        org_id=ds.org,
        data_space_id=ds.other,
        dataset_id=ds.other_dataset,
        kind="not_null",
        severity="high",
    )

    def result(rule: uuid.UUID, passed: bool, at: str) -> uuid.UUID:
        return ds.seed.row(
            "ingest.quality_result",
            org_id=ds.org,
            rule_id=rule,
            run_kind="job_run",
            passed=passed,
            violations=0 if passed else 14,
            checked_at=at,
        )

    blocking = result(high, False, "2026-10-11T00:00:00Z")
    fine = result(high, True, "2026-10-10T00:00:00Z")
    labelled = result(medium, False, "2026-10-09T00:00:00Z")
    foreign = result(other_rule, False, "2026-10-11T00:00:00Z")
    async with client(ds) as api:
        listed = await api.get("/v1/quality-results", headers=ds.headers("analyst"))
        assert listed.status_code == 200, listed.text
        assert [r["id"] for r in listed.json()["items"]] == [
            str(blocking),
            str(fine),
            str(labelled),
        ]
        assert listed.json()["items"][0]["severity"] == "high"
        assert listed.json()["items"][0]["dataset_id"] == str(ds.dataset)
        failed = await api.get(
            "/v1/quality-results", params={"passed": "false"}, headers=ds.headers("analyst")
        )
        assert {r["id"] for r in failed.json()["items"]} == {str(blocking), str(labelled)}
        window = await api.get(
            "/v1/quality-results",
            params={"from": "2026-10-10T00:00:00Z", "to": "2026-10-11T00:00:00Z"},
            headers=ds.headers("analyst"),
        )
        assert [r["id"] for r in window.json()["items"]] == [str(fine)]

        url = f"/v1/quality-results/{blocking}:acknowledge"
        no_note = await api.post(url, json={}, headers=ds.headers("owner"))
        assert no_note.status_code == 422
        forbidden = await api.post(url, json={"note": "đã kiểm"}, headers=ds.headers("engineer"))
        assert forbidden.status_code == 403
        done = await api.post(
            url, json={"note": "đã đối chiếu Core, dùng tiếp"}, headers=ds.headers("owner")
        )
        assert done.status_code == 200, done.text
        assert done.json()["acknowledged_by"] == str(ds.users["owner"])
        # BR-116: the reason is kept with the acknowledgement (12/10/2026), not in the event.
        assert done.json()["acknowledged_note"] == "đã đối chiếu Core, dùng tiếp"
        assert done.json()["acknowledged_at"] is not None
        [(kind, payload)] = ds.events(blocking)
        assert "note" not in payload
        assert kind == "quality_result.acknowledged"
        assert payload["quality_rule_id"] == str(high)
        twice = await api.post(url, json={"note": "lại"}, headers=ds.headers("owner"))
        assert twice.status_code == 409
        # BR-116: a medium violation only labels the table, nothing to acknowledge.
        for result_id in (labelled, fine):
            refused = await api.post(
                f"/v1/quality-results/{result_id}:acknowledge",
                json={"note": "x"},
                headers=ds.headers("owner"),
            )
            assert refused.status_code == 409
        hidden = await api.post(
            f"/v1/quality-results/{foreign}:acknowledge",
            json={"note": "x"},
            headers=ds.headers("owner"),
        )
        assert hidden.status_code == 404


async def test_upload_reads_stay_in_the_organisation(ds: Space, seed: Seed) -> None:
    """A row of another organisation is invisible even by id (RLS plus the org filter)."""
    stranger = ds.upload(error_ratio=0.0)
    other_org = seed.org()
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE ingest.file_upload SET org_id = %s WHERE id = %s",
            (str(other_org), str(stranger)),
        )
    job = ds.job()
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE ingest.ingestion_job SET org_id = %s WHERE id = %s", (str(other_org), str(job))
        )
    async with client(ds) as api:
        commit = await api.post(f"/v1/uploads/{stranger}:commit", headers=ds.headers("uploader"))
        assert commit.status_code == 404
        pause = await api.post(
            f"/v1/jobs/{job}:pause", json={"reason": "x"}, headers=ds.headers("engineer")
        )
        assert pause.status_code == 404


@pytest.mark.req("DF-19")
async def test_deleting_an_upload_keeps_its_file(ds: Space) -> None:
    # AUD-08: the raw file stays in da-ingest, which the bucket's lock keeps for its retention.
    async with client(ds) as api:
        made = await api.post(
            "/v1/uploads",
            files={"file": ("a.csv", CSV, "text/csv")},
            headers=ds.headers("uploader"),
        )
        upload = made.json()["id"]
        files = dict(ds.store.objects)
        gone = await api.delete(f"/v1/uploads/{upload}", headers=ds.headers("uploader"))
        assert gone.status_code == 204, gone.text
        assert ds.store.objects == files
        assert (
            await api.get(f"/v1/uploads/{upload}", headers=ds.headers("uploader"))
        ).status_code == 404
        listed = await api.get("/v1/uploads", headers=ds.headers("uploader"))
        assert upload not in [u["id"] for u in listed.json()["items"]]
        again = await api.delete(f"/v1/uploads/{upload}", headers=ds.headers("uploader"))
        assert again.status_code == 404
    assert ds.one("SELECT deleted_at IS NOT NULL FROM ingest.file_upload WHERE id = %s", upload)
    assert [k for k, _ in ds.events(upload)][-1] == "file_upload.deleted"
