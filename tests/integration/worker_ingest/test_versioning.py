"""DF-02: a full run builds workspace.<name>__v<n> and points the view workspace.<name> at it in its
own transaction; the version before stays readable, a run that fails changes nothing a reader
sees, and a table written before versioning becomes the version it held instead of being dropped."""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import asyncpg
import pytest
from sqlalchemy.exc import DBAPIError

from libs.dataagent_db import versioning
from libs.dataagent_db.outbox_relay import Event
from services.worker_ingest import worker
from services.worker_ingest.secrets import Credentials

from .conftest import Seed, located

pytestmark = pytest.mark.integration


@dataclass
class Job:
    org: uuid.UUID
    user: uuid.UUID
    id: uuid.UUID
    source_table: str


def _job(seed: Seed, dsn: str, monkeypatch: pytest.MonkeyPatch, mode: str = "full") -> Job:
    source_table = f"source_{uuid.uuid4().hex[:8]}"
    parts = urlsplit(dsn)
    with seed.conn.cursor() as cur:
        cur.execute(f'CREATE TABLE public."{source_table}" (branch text, n int)')
        cur.execute(f"INSERT INTO public.\"{source_table}\" VALUES ('HN', 1), ('SG', 2)")
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Versions")
    user = seed.row("org.app_user", org_id=org, external_id="kc-v", username="v", display_name="V")
    space = seed.row("org.data_space", org_id=org, code="DS-V", name="V", steward_id=user)
    source = seed.row(
        "catalog.source",
        org_id=org,
        data_space_id=space,
        name="Local",
        kind="postgresql",
        host=parts.hostname,
        port=parts.port,
        database_name=parts.path.lstrip("/"),
        conn_options=json.dumps({"schema": "public", "sslmode": "disable"}),
        secret_ref=f"secret/tenants/{org}/sources/local",
        mode="ingest",
        status="active",
    )
    job = seed.row(
        "ingest.ingestion_job",
        org_id=org,
        data_space_id=space,
        source_id=source,
        name="Branches",
        mode=mode,
        source_object=source_table,
        # These jobs take a source's new columns as they come (the default asks, AC-04-06-03).
        on_schema_change="accept_new_columns",
        created_by=user,
        updated_by=user,
        **({"cursor_column": "n"} if mode == "incremental" else {}),
    )

    async def _read(_self: worker.Reader, _org: uuid.UUID, _ref: str) -> Credentials:
        return Credentials(str(parts.username), str(parts.password))

    monkeypatch.setattr(worker.Reader, "read", _read)
    monkeypatch.setattr(worker, "BATCH_ROWS", 1)
    return Job(org, user, job, source_table)


async def _run(job: Job, **payload: Any) -> None:
    await worker.handle(
        Event(
            uuid.uuid4(),
            job.org,
            "ingestion_job.created",
            "ingestion_job",
            job.id,
            {"job_id": str(job.id), "principal_id": str(job.user), **payload},
        )
    )


def _dataset(seed: Seed, job: Job) -> tuple[str, int]:
    return seed.all(
        "SELECT table_name, current_version FROM catalog.dataset WHERE org_id = %s", job.org
    )[0]


def _relkind(seed: Seed, name: str) -> Any:
    return seed.one(
        "SELECT c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
        " WHERE c.relname = %s",
        name,
    )


def _versions(seed: Seed, job: Job) -> list[tuple[Any, ...]]:
    return seed.all(
        "SELECT v.version, v.change_kind, v.physical_table, v.valid_to IS NOT NULL"
        " FROM catalog.dataset_version v JOIN catalog.dataset d ON d.id = v.dataset_id"
        " WHERE d.org_id = %s ORDER BY v.version",
        job.org,
    )


async def test_two_full_runs_leave_two_versions_and_the_view_on_the_second(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    job = _job(seed, ddl_server["dataagent"], monkeypatch)
    await _run(job)
    name, current = _dataset(seed, job)
    v1, v2 = versioning.physical_name(name, 1), versioning.physical_name(name, 2)
    assert current == 1 and _relkind(seed, name) == "v"
    assert seed.one(f"SELECT count(*) FROM {located(seed, name)}") == 2

    with seed.conn.cursor() as cur:
        cur.execute(f"INSERT INTO public.\"{job.source_table}\" VALUES ('DN', 3)")
    await _run(job)
    assert _dataset(seed, job) == (name, 2)
    assert seed.one(f"SELECT count(*) FROM {located(seed, name)}") == 3
    # The version before is still there, as it was.
    assert seed.one(f"SELECT count(*) FROM {located(seed, v1)}") == 2
    assert _versions(seed, job) == [(1, "initial", v1, True), (2, "reload", v2, False)]
    # DF-05: each version is announced for its snapshot, with the run that wrote it.
    announced = seed.all(
        "SELECT payload FROM catalog.outbox WHERE org_id = %s AND event_type = %s"
        " ORDER BY created_at",
        job.org,
        versioning.VERSION_CREATED,
    )
    assert [
        (a[0]["version"], a[0]["physical_table"], a[0]["created_by_kind"]) for a in announced
    ] == [
        (1, v1, "job_run"),
        (2, v2, "job_run"),
    ]
    # Readers of the workspace read the view as they read the table.
    assert seed.one("SELECT has_table_privilege('svc_query', %s, 'SELECT')", located(seed, name))


async def test_a_run_that_fails_changes_nothing_a_reader_sees(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    job = _job(seed, ddl_server["dataagent"], monkeypatch)
    await _run(job)
    name, _ = _dataset(seed, job)

    real = worker._source_batches

    async def broken(*args: Any, **kwargs: Any):  # type: ignore[no-untyped-def]
        sent = 0
        async for columns, batch in real(*args, **kwargs):
            if sent:
                raise ValueError("the source went away mid-run")
            sent += 1
            yield columns, batch

    monkeypatch.setattr(worker, "_source_batches", broken)
    await _run(job)
    assert (
        seed.one(
            "SELECT status FROM ingest.job_run WHERE job_id = %s ORDER BY started_at DESC LIMIT 1",
            job.id,
        )
        == "failed"
    )
    assert _dataset(seed, job) == (name, 1)
    assert seed.one(f"SELECT count(*) FROM {located(seed, name)}") == 2
    assert _relkind(seed, versioning.physical_name(name, 2)) is None
    assert [v[:2] for v in _versions(seed, job)] == [(1, "initial")]


async def test_a_table_written_before_versioning_becomes_its_version(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    job = _job(seed, ddl_server["dataagent"], monkeypatch)
    monkeypatch.setattr(versioning, "ENABLED", False)
    await _run(job)
    name, _ = _dataset(seed, job)
    assert _relkind(seed, name) == "r"
    assert _versions(seed, job) == [(1, "initial", None, False)]

    monkeypatch.setattr(versioning, "ENABLED", True)
    await _run(job)
    v1 = versioning.physical_name(name, 1)
    assert _relkind(seed, name) == "v" and _relkind(seed, v1) == "r"
    assert seed.one(f"SELECT count(*) FROM {located(seed, v1)}") == 2
    assert _versions(seed, job) == [
        (1, "initial", v1, True),
        (2, "reload", versioning.physical_name(name, 2), False),
    ]


def _columns(seed: Seed, job: Job) -> set[str]:
    return {
        name
        for (name,) in seed.all(
            "SELECT c.name FROM catalog.column_meta c JOIN ingest.ingestion_job j"
            " ON j.target_dataset_id = c.dataset_id"
            " WHERE j.id = %s AND c.removed_in_version IS NULL",
            job.id,
        )
    }


async def test_an_incremental_run_appends_to_the_current_version_and_shows_new_columns(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    job = _job(seed, ddl_server["dataagent"], monkeypatch)
    await _run(job)  # full: version 1
    name, _ = _dataset(seed, job)
    v1 = versioning.physical_name(name, 1)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE ingest.ingestion_job SET mode = 'incremental', cursor_column = 'n',"
            " cursor_value = '2' WHERE id = %s",
            (str(job.id),),
        )
        cur.execute(f'ALTER TABLE public."{job.source_table}" ADD COLUMN region text')
        cur.execute(f"INSERT INTO public.\"{job.source_table}\" VALUES ('DN', 3, 'Trung')")
    await _run(job)
    assert seed.one(f"SELECT count(*) FROM {located(seed, v1)}") == 3
    assert seed.one(f"SELECT region FROM {located(seed, name)} WHERE n = 3") == "Trung"
    versions = _versions(seed, job)
    assert versions[-1][:3] == (2, "additive", v1)
    assert _dataset(seed, job) == (name, 2)


async def test_a_full_run_catalogues_the_columns_its_table_has(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    job = _job(seed, ddl_server["dataagent"], monkeypatch)
    await _run(job)
    first = _columns(seed, job)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE catalog.column_meta SET pii_label = 'phone' WHERE name = 'n' AND dataset_id ="
            " (SELECT target_dataset_id FROM ingest.ingestion_job WHERE id = %s)",
            (str(job.id),),
        )
    for old, new in (("n", "so"), ("so", "n")):  # a dropped column, then the same one back
        with seed.conn.cursor() as cur:
            cur.execute(f'ALTER TABLE public."{job.source_table}" RENAME COLUMN {old} TO {new}')
        await _run(job)
        assert _columns(seed, job) == first - {"n"} | {new}
    labelled = seed.all(
        "SELECT c.pii_label FROM catalog.column_meta c JOIN ingest.ingestion_job j"
        " ON j.target_dataset_id = c.dataset_id"
        " WHERE j.id = %s AND c.name = 'n' AND c.removed_in_version IS NULL",
        job.id,
    )
    assert labelled == [("phone",)]


async def test_a_job_without_a_cursor_or_rebuilt_replaces_its_table_and_reads_on_from_there(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    job = _job(seed, ddl_server["dataagent"], monkeypatch)
    await _run(job)  # full: version 1
    name, _ = _dataset(seed, job)

    def add(n: int) -> None:
        with seed.conn.cursor() as cur:
            cur.execute(f"INSERT INTO public.\"{job.source_table}\" VALUES ('DN', %s)", (n,))

    def loaded() -> tuple[Any, Any]:
        return (
            seed.one(f"SELECT string_agg(n::text, ',' ORDER BY n) FROM {located(seed, name)}"),
            seed.one("SELECT cursor_value FROM ingest.ingestion_job WHERE id = %s", job.id),
        )

    # As PATCH /v1/jobs/{id} leaves a job whose load method changed.
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE ingest.ingestion_job SET mode = 'incremental', cursor_column = 'n'"
            " WHERE id = %s",
            (str(job.id),),
        )
    add(3)
    await _run(job)
    assert loaded() == ("1,2,3", "3")
    assert _versions(seed, job)[-1][:2] == (2, "reload")
    add(4)
    await _run(job)
    assert loaded() == ("1,2,3,4", "4")
    assert _dataset(seed, job) == (name, 2)

    add(5)
    await _run(job, rebuild_full=True)
    assert loaded() == ("1,2,3,4,5", "5")
    await _run(job)
    assert loaded() == ("1,2,3,4,5", "5")


async def test_a_load_from_the_start_merges_on_its_keys_and_keeps_rows_without_a_cursor_value(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    job = _job(seed, ddl_server["dataagent"], monkeypatch, mode="incremental")

    def source(sql: str) -> None:
        with seed.conn.cursor() as cur:
            cur.execute(sql.format(f'public."{job.source_table}"'))

    source("UPDATE ingest.ingestion_job SET merge_key_columns = '{{branch}}'")
    source("INSERT INTO {} VALUES ('HN', 1), ('DN', NULL)")
    await _run(job)
    name, _ = _dataset(seed, job)
    rows = f"SELECT branch, n FROM {located(seed, name)} ORDER BY branch"
    assert seed.all(rows) == [("DN", None), ("HN", 1), ("SG", 2)]
    source("INSERT INTO {} VALUES ('HN', 3)")
    await _run(job)
    assert seed.all(rows) == [("DN", None), ("HN", 3), ("SG", 2)]

    # No cursor value left at the source: the table made before is still replaced.
    source("UPDATE {} SET n = NULL")
    source(f"UPDATE ingest.ingestion_job SET cursor_value = NULL WHERE id = '{job.id}'")
    await _run(job)
    assert seed.all(rows) == [("DN", None), ("HN", None), ("SG", None)]


async def test_a_worker_that_dies_before_cataloguing_a_reload_starts_it_over(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    job = _job(seed, ddl_server["dataagent"], monkeypatch, mode="incremental")
    await _run(job)
    name, _ = _dataset(seed, job)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE ingest.ingestion_job SET cursor_value = NULL WHERE id = %s", (str(job.id),)
        )
    run = seed.row("ingest.job_run", org_id=job.org, job_id=job.id)
    asked = Event(
        uuid.uuid4(),
        job.org,
        worker.BACKFILL,
        "job_run",
        run,
        {"job_id": str(job.id), "job_run_id": str(run), "principal_id": str(job.user)},
    )

    async def dies(*_args: Any) -> None:
        raise asyncio.CancelledError

    with monkeypatch.context() as patched, pytest.raises(asyncio.CancelledError):
        patched.setattr(worker, "_scanned_table", dies)
        await worker.handle(asked)
    cursor = "SELECT cursor_value FROM ingest.ingestion_job WHERE id = %s"
    assert seed.one(cursor, job.id) is None

    await worker.handle(asked)
    assert seed.one(f"SELECT count(*) FROM {located(seed, name)}") == 2
    assert seed.one(cursor, job.id) == "2"


@pytest.mark.parametrize(
    ("cause", "kind", "retries"),
    [(asyncpg.DeadlockDetectedError, "transient", 1), (asyncpg.DataError, "system", 0)],
)
async def test_an_error_of_the_platforms_database_ends_the_run_without_the_rows_in_its_message(
    seed: Seed,
    monkeypatch: pytest.MonkeyPatch,
    ddl_server: dict[str, str],
    cause: type[Exception],
    kind: str,
    retries: int,
) -> None:
    job = _job(seed, ddl_server["dataagent"], monkeypatch)

    async def refuses(*_args: Any, **_kwargs: Any) -> None:
        orig = Exception("the database refused\nDETAIL: secret row")
        orig.__cause__ = cause()
        raise DBAPIError("INSERT ...", {"rows": "secret row"}, orig)

    monkeypatch.setattr(worker, "_materialize", refuses)
    await _run(job)
    ended = "SELECT status, failure_kind, error FROM ingest.job_run WHERE finished_at IS NOT NULL"
    assert seed.all(f"{ended} AND job_id = %s", job.id) == [
        ("failed", kind, "the database refused")
    ]
    assert seed.one("SELECT count(*) - 1 FROM ingest.job_run WHERE job_id = %s", job.id) == retries


async def test_a_reload_lets_go_of_the_rows_held_before_it(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    from services.worker_ingest import dlq

    job = _job(seed, ddl_server["dataagent"], monkeypatch, mode="incremental")

    def source(sql: str) -> None:
        with seed.conn.cursor() as cur:
            cur.execute(sql.format(f'public."{job.source_table}"'))

    def held() -> list[tuple[Any, ...]]:
        return seed.all(
            "SELECT status, discard_reason IS NOT NULL FROM ingest.dlq_record WHERE job_id = %s"
            " ORDER BY created_at",
            job.id,
        )

    async def _stored(*_args: Any) -> str:
        return "dlq/fake"

    monkeypatch.setattr(dlq, "store_payload", _stored)
    source("ALTER TABLE {} ADD COLUMN amount numeric")
    source("INSERT INTO {} VALUES ('DN', 3, 'NaN')")
    await _run(job)
    source("INSERT INTO {} VALUES ('HP', 4, 1)")
    await _run(job)  # goes on from the cursor: the held row is still only in the DLQ
    assert held() == [("pending", False)]
    await _run(job, rebuild_full=True)
    assert held() == [("discarded", True), ("pending", False)]


def test_a_version_name_fits_postgres() -> None:
    long = "ingest_" + "x" * 45 + "_abcdef12"
    assert len(versioning.physical_name(long, versioning.MAX_VERSION)) == 63
    with pytest.raises(ValueError):
        versioning.physical_name(long, versioning.MAX_VERSION + 1)


def test_long_names_alike_in_55_characters_keep_their_own_versions(seed: Seed) -> None:
    # Two ingest tables of two jobs whose stems start alike differ only in the job id at the end:
    # their versions must not share a table (security reviews of 5d59b877 and ba8fee4c).
    one, two = ("ingest_" + "s" * 45 + f"_{job}" for job in ("0a1b2c3d", "0a1b2c3e"))
    assert one[:55] == two[:55]
    assert versioning.version_base(one) != versioning.version_base(two)
    # A plain stem has 54 characters at most and a hashed one 55: one never equals the other.
    assert versioning.version_base("a" * 54) == "a" * 54
    assert len(versioning.version_base("a" * 55)) == 55 != len("a" * 54)
    # The routine derives the same base: it takes the worker's name and refuses the other job's.
    physical = versioning.physical_name(one, 1)
    with seed.conn.cursor() as cur:
        cur.execute("SET ROLE da_owner")
        cur.execute(f'CREATE TABLE workspace."{physical}" (n int)')
        cur.execute(f'CREATE TABLE workspace."{versioning.physical_name(two, 1)}" (n int)')
        cur.execute("RESET ROLE")
        cur.execute("SELECT set_config('app.org_id', %s, false)", (str(uuid.uuid4()),))
        cur.execute("SELECT public.da_swap_version(%s, %s)", (one, physical))
    assert _relkind(seed, one) == "v"
    with pytest.raises(Exception, match="version"), seed.conn.cursor() as cur:
        cur.execute(
            "SELECT public.da_swap_version(%s, %s)", (one, versioning.physical_name(two, 1))
        )


async def test_only_the_organisation_of_a_dataset_swaps_its_view(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    # A loaded table is in its Data Space's schema (AC-04-06-05): another organisation reaches
    # neither that schema nor the dataset's view in it.
    job = _job(seed, ddl_server["dataagent"], monkeypatch)
    await _run(job)
    name, _ = _dataset(seed, job)
    schema = seed.one(
        "SELECT schema_name FROM catalog.dataset WHERE org_id = %s AND table_name = %s",
        job.org,
        name,
    )
    assert str(schema).startswith("ws_")
    with seed.conn.cursor() as cur:
        cur.execute("SET ROLE da_owner")
        cur.execute(f'CREATE TABLE "{schema}"."{versioning.physical_name(name, 9)}" (n int)')
        cur.execute("RESET ROLE")
        cur.execute("SELECT set_config('app.org_id', %s, false)", (str(uuid.uuid4()),))
    with (
        pytest.raises(Exception, match="no Data Space of this organisation"),
        seed.conn.cursor() as cur,
    ):
        cur.execute(
            "SELECT public.da_swap_version(%s, %s, NULL, %s)",
            (name, versioning.physical_name(name, 9), schema),
        )
    # Nor any schema but the shared one and a Data Space's.
    with pytest.raises(Exception, match="invalid data schema"), seed.conn.cursor() as cur:
        cur.execute(
            'SELECT public.da_materialize_upload(\'t\', \'[{"name": "a", "type": "text"}]\', \'[]\','
            " false, 'workspace_other')"
        )
    assert seed.one(f"SELECT count(*) FROM {located(seed, name)}") == 2


@pytest.mark.req("DF-13")
async def test_a_postgres_timestamp_and_json_keep_their_types(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    job = _job(seed, ddl_server["dataagent"], monkeypatch)
    with seed.conn.cursor() as cur:
        cur.execute(
            f'ALTER TABLE public."{job.source_table}" ADD COLUMN at timestamptz, ADD COLUMN meta jsonb'
        )
        cur.execute(
            f"UPDATE public.\"{job.source_table}\" SET at = '2026-09-30 08:00+07', meta = '{{\"k\": 1}}'"
        )
    await _run(job)
    name, _ = _dataset(seed, job)
    assert seed.all(
        "SELECT a.attname, format_type(a.atttypid, a.atttypmod) FROM pg_attribute a"
        " WHERE a.attrelid = %s::regclass AND a.attname IN ('at', 'meta') ORDER BY a.attnum",
        located(seed, name),
    ) == [("at", "timestamp with time zone"), ("meta", "jsonb")]
    assert seed.one(f"SELECT meta->>'k' FROM {located(seed, name)} LIMIT 1") == "1"


@pytest.mark.req("DF-14")
async def test_a_run_counts_what_it_wrote_apart_from_its_dlq(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    from prometheus_client import REGISTRY

    from services.worker_ingest import dlq

    job = _job(seed, ddl_server["dataagent"], monkeypatch)
    with seed.conn.cursor() as cur:
        cur.execute(f'ALTER TABLE public."{job.source_table}" ADD COLUMN amount numeric')
        cur.execute(f'UPDATE public."{job.source_table}" SET amount = 1')
        cur.execute(f"INSERT INTO public.\"{job.source_table}\" VALUES ('DN', 3, 'NaN')")

    async def _stored(*_args: Any) -> str:
        return "dlq/fake"

    monkeypatch.setattr(dlq, "store_payload", _stored)

    def sample(name: str, **labels: str) -> float:
        return REGISTRY.get_sample_value(name, labels) or 0.0

    written = sample("dataagent_ingest_rows_total", outcome="written")
    held = sample("dataagent_ingest_rows_total", outcome="dlq")
    runs = sample("dataagent_ingest_run_seconds_count", mode="full", status="succeeded")
    await _run(job)
    # The NaN amount is set aside: 3 read, 1 in the DLQ, 2 written (it said 3 before).
    assert seed.all(
        "SELECT rows_read, rows_dlq, rows_written FROM ingest.job_run WHERE job_id = %s",
        job.id,
    ) == [(3, 1, 2)]
    assert sample("dataagent_ingest_rows_total", outcome="written") - written == 2
    assert sample("dataagent_ingest_rows_total", outcome="dlq") - held == 1
    assert sample("dataagent_ingest_run_seconds_count", mode="full", status="succeeded") - runs == 1
