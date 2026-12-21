"""UC-04-06 (AC-04-06-01): a REST API source loaded by worker-ingest with the request and mapping
its owner saved: a dry run reads 1,000 records and counts what it would write and what it would
not; the job's first run makes its run and its table in the Data Space's schema; the next one
asks only for what changed since (updated_since={{last_run}})."""

from __future__ import annotations

import json
import uuid
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from libs.dataagent_db.outbox_relay import Event
from services.worker_ingest import dlq, worker

from .conftest import Seed, located

pytestmark = pytest.mark.integration

PAGE = 500
TOTAL = 1_200


def _record(n: int) -> dict[str, Any]:
    # Record 7 has a rate that is no number: not written, held.
    return {
        "ma": f"KH{n:04d}",
        "lai_suat": "abc" if n == 7 else 5 + n / 1000,
        "cap_nhat": "2026-12-01T08:00:00Z",
    }


class Api:
    """The bank's rates API: pages of PAGE records under data, TOTAL in all."""

    def __init__(self) -> None:
        self.asked: list[dict[str, list[str]]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        query = parse_qs(urlsplit(str(request.url)).query)
        self.asked.append(query)
        assert request.headers["authorization"] == "Bearer khoa-thu"
        page = int(query.get("page", ["1"])[0])
        start = (page - 1) * PAGE
        rows = [_record(n) for n in range(start, min(start + PAGE, TOTAL))]
        return httpx.Response(200, json={"data": rows})


def _source(seed: Seed, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, ...]:
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Rates")
    user = seed.row("org.app_user", org_id=org, external_id="kc-r", username="r", display_name="R")
    space = seed.row("org.data_space", org_id=org, code="DS-HD", name="Huy động", steward_id=user)
    ref = f"secret/tenants/{org}/rest/{space}/lai_suat"
    api_config = {
        "request": {
            "url": "https://api.nganhang.example/v1/lai-suat",
            "query": "updated_since={{last_run}}",
            "auth": "bearer",
            "secret_ref": ref,
            "records_path": "data",
            "page_param": "page",
        },
        "mapping": [
            {"path": "data[].ma", "column": "ma", "type": "text"},
            {"path": "data[].lai_suat", "column": "lai_suat", "type": "number"},
            {"path": "data[].cap_nhat", "column": "cap_nhat", "type": "date"},
        ],
    }
    source = seed.row(
        "catalog.source",
        org_id=org,
        data_space_id=space,
        name="Lãi suất huy động",
        kind="rest_api",
        secret_ref=ref,
        conn_options=json.dumps({"api": api_config}),
        mode="ingest",
        status="active",
    )
    answers = Api()

    async def fields(_self: Any, _org: uuid.UUID, asked: str) -> dict[str, str]:
        assert asked == ref
        return {"token": "khoa-thu"}

    async def resolve(_host: str, _port: int) -> list[str]:
        return ["93.184.216.34"]

    held: list[dict[str, Any]] = []

    async def stored(_org: uuid.UUID, _job: uuid.UUID, row: dict[str, Any]) -> str:
        held.append(row)
        return f"dlq/{uuid.uuid4()}.json"

    monkeypatch.setattr(worker.Reader, "fields", fields)
    monkeypatch.setattr(worker, "_rest_resolve", resolve)
    monkeypatch.setattr(worker, "_rest_transport", lambda: httpx.MockTransport(answers))
    monkeypatch.setattr(dlq, "store_payload", stored)
    return org, user, space, source, answers, held


@pytest.mark.req("AC-04-06-01")
async def test_a_rest_source_is_tried_then_loaded_from_what_changed_since_its_last_run(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    org, user, space, source, answers, held = _source(seed, monkeypatch)
    # The dry run: 1,000 records read, the one that does not fit counted, nothing written.
    sample = seed.row(
        "ingest.job_sample",
        org_id=org,
        data_space_id=space,
        source_id=source,
        principal_id=user,
        name="Lãi suất",
        mode="incremental",
        source_object="lai-suat",
        cursor_column="updated_since",
    )
    await worker.handle_sample(
        Event(
            uuid.uuid4(),
            org,
            worker.SAMPLE,
            "job_sample",
            sample,
            {"sample_id": str(sample), "principal_id": str(user)},
        )
    )
    status, note, errors = seed.one(  # type: ignore[misc]
        "SELECT status, note, errors FROM ingest.job_sample WHERE id = %s", sample
    )
    assert status == "succeeded", note
    assert note.startswith("Đọc 1000 bản ghi, ghi được 999, lỗi 1"), note
    assert errors == [{"row": 8, "column": "lai_suat", "reason": "sai kiểu dữ liệu"}]
    # The job, then its first run: its run, and its table in the Data Space's schema.
    job = seed.row(
        "ingest.ingestion_job",
        org_id=org,
        data_space_id=space,
        source_id=source,
        name="Lãi suất",
        mode="incremental",
        source_object="lai-suat",
        cursor_column="updated_since",
        status="active",
        created_by=user,
        updated_by=user,
    )
    answers.asked.clear()

    async def run() -> None:
        await worker.handle(
            Event(
                uuid.uuid4(),
                org,
                worker.CREATED,
                "ingestion_job",
                job,
                {"job_id": str(job), "principal_id": str(user)},
            )
        )

    await run()
    assert seed.one("SELECT status FROM ingest.job_run WHERE job_id = %s", job) == "succeeded"
    table = seed.one(
        "SELECT d.table_name FROM catalog.dataset d JOIN ingest.ingestion_job j"
        " ON j.target_dataset_id = d.id WHERE j.id = %s",
        job,
    )
    assert located(seed, str(table)) == f'"ws_{space.hex}"."{table}"'
    assert seed.one(f"SELECT count(*) FROM {located(seed, str(table))}") == TOTAL - 1
    assert len(held) == 1 and held[0]["lai_suat"] == "abc"
    # The first run asked for everything, page by page.
    assert [a["page"] for a in answers.asked] == [["1"], ["2"], ["3"], ["4"]]
    assert answers.asked[0]["updated_since"] == ["1970-01-01T00:00:00+00:00"]
    reached = seed.one("SELECT cursor_value FROM ingest.ingestion_job WHERE id = %s", job)
    assert reached and str(reached) > "2026"
    # The next run asks only for what changed since the last one that loaded (the cursor is moved
    # back: within the same second there is nothing new to ask for).
    last = "2026-12-01T00:00:00+00:00"
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE ingest.ingestion_job SET cursor_value = %s WHERE id = %s", (last, str(job))
        )
    answers.asked.clear()
    await run()
    assert answers.asked[0]["updated_since"] == [last]
    assert seed.one("SELECT cursor_value FROM ingest.ingestion_job WHERE id = %s", job) > last
