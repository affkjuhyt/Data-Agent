from __future__ import annotations

import json
import uuid
from urllib.parse import urlsplit

import pytest

from services.worker_ingest import worker
from services.worker_ingest.events import Event
from services.worker_ingest.secrets import Credentials

from .conftest import Seed

pytestmark = pytest.mark.integration


async def test_created_job_materializes_rows_and_registers_a_local_dataset(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    source_table = f"source_{uuid.uuid4().hex[:8]}"
    dsn = ddl_server["dataagent"]
    parts = urlsplit(dsn)
    with seed.conn.cursor() as cur:
        cur.execute(
            f'CREATE TABLE public."{source_table}" (branch text, balance numeric, month text, '
            "as_of date, n int, open boolean, at timestamptz)"
        )
        cur.execute(
            f'INSERT INTO public."{source_table}" VALUES '
            "('HN', 10, '2026-09', '2026-09-30', 1, true, now()), "
            "('SG', 20, '2026-09', '2026-09-30', 2, false, now())"
        )

    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Ingest test")
    user = seed.row(
        "org.app_user",
        org_id=org,
        external_id="kc-ingest",
        username="ingest",
        display_name="Ingest",
    )
    space = seed.row("org.data_space", org_id=org, code="DS-ING", name="Ingest", steward_id=user)
    secret_ref = f"secret/tenants/{org}/sources/local"
    source = seed.row(
        "catalog.source",
        org_id=org,
        data_space_id=space,
        name="Local source",
        kind="postgresql",
        host=parts.hostname,
        port=parts.port,
        database_name=parts.path.lstrip("/"),
        conn_options=json.dumps({"schema": "public", "sslmode": "disable"}),
        secret_ref=secret_ref,
        mode="ingest",
        status="active",
    )
    job = seed.row(
        "ingest.ingestion_job",
        org_id=org,
        data_space_id=space,
        source_id=source,
        name="Branch balances",
        mode="full",
        source_object=source_table,
        created_by=user,
        updated_by=user,
    )

    def _credentials() -> Credentials:
        return Credentials(str(urlsplit(dsn).username), str(urlsplit(dsn).password))

    async def _read(_self: worker.Reader, _org: uuid.UUID, _ref: str) -> Credentials:
        return _credentials()

    monkeypatch.setattr(worker.Reader, "read", _read)
    # One row a batch (RES-16): the asyncpg cursor is read in batches, the first replacing the
    # table and the others appending to it.
    monkeypatch.setattr(worker, "BATCH_ROWS", 1)

    await worker.handle(
        Event(
            uuid.uuid4(),
            org,
            "ingestion_job.created",
            "ingestion_job",
            job,
            {"job_id": str(job), "principal_id": str(user)},
        )
    )

    assert seed.one("SELECT status FROM ingest.job_run WHERE job_id = %s", job) == "succeeded"
    # A loaded table is the source's (AUD-07: origin = 'source' exactly when source_id is set).
    dataset = seed.one(
        "SELECT table_name FROM catalog.dataset WHERE org_id = %s AND origin = 'source'"
        " AND source_id = %s",
        org,
        source,
    )
    assert dataset is not None
    assert seed.one(f'SELECT count(*) FROM workspace."{dataset}"') == 2
    # The source's types are kept where the workspace can hold them, and every column is in the
    # catalog: the semantic compiler reads a text month as text, a date as a date.
    assert seed.all(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_schema = 'workspace' AND table_name = %s ORDER BY ordinal_position",
        dataset,
    ) == [
        ("branch", "text"),
        ("balance", "numeric"),
        ("month", "text"),
        ("as_of", "date"),
        ("n", "numeric"),
        ("open", "boolean"),
        # DF-13: a timestamp keeps its type (it landed as text before).
        ("at", "timestamp with time zone"),
    ]
    assert seed.all(
        "SELECT c.name, c.normalized_type FROM catalog.column_meta c "
        "JOIN catalog.dataset d ON d.id = c.dataset_id WHERE d.table_name = %s ORDER BY c.ordinal",
        dataset,
    ) == [
        ("branch", "string"),
        ("balance", "decimal"),
        ("month", "string"),
        ("as_of", "date"),
        ("n", "decimal"),
        ("open", "boolean"),
        ("at", "timestamp"),
    ]


async def test_an_incremental_job_reads_only_what_is_above_its_cursor(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    """RES-17: the upper bound is fixed when a run starts, the rows above the last one appended,
    the cursor kept with the data; a run with nothing new writes nothing."""
    source_table = f"orders_{uuid.uuid4().hex[:8]}"
    dsn = ddl_server["dataagent"]
    parts = urlsplit(dsn)
    with seed.conn.cursor() as cur:
        cur.execute(
            f'CREATE TABLE public."{source_table}" (id int, amount numeric, at timestamptz)'
        )
        cur.execute(
            f'INSERT INTO public."{source_table}" VALUES '
            "(1, 10, '2026-10-01 08:00+07'), (2, 20, '2026-10-02 08:00+07'),"
            " (3, 30, '2026-10-03 08:00+07')"
        )
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Incremental")
    user = seed.row(
        "org.app_user", org_id=org, external_id="kc-inc", username="inc", display_name="Inc"
    )
    space = seed.row("org.data_space", org_id=org, code="DS-INC", name="Inc", steward_id=user)
    source = seed.row(
        "catalog.source",
        org_id=org,
        data_space_id=space,
        name="Local source",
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
        name="Orders",
        mode="incremental",
        cursor_column="at",
        source_object=source_table,
        created_by=user,
        updated_by=user,
    )

    async def _read(_self: worker.Reader, _org: uuid.UUID, _ref: str) -> Credentials:
        return Credentials(str(parts.username), str(parts.password))

    monkeypatch.setattr(worker.Reader, "read", _read)
    monkeypatch.setattr(worker, "BATCH_ROWS", 2)

    async def run() -> None:
        await worker.handle(
            Event(
                uuid.uuid4(),
                org,
                "ingestion_job.created",
                "ingestion_job",
                job,
                {"job_id": str(job), "principal_id": str(user)},
            )
        )

    await run()
    table = seed.one("SELECT table_name FROM catalog.dataset WHERE org_id = %s", org)
    assert seed.one(f'SELECT count(*) FROM workspace."{table}"') == 3
    first = seed.one("SELECT cursor_value FROM ingest.ingestion_job WHERE id = %s", job)
    assert first is not None and first.startswith("2026-10-03")

    with seed.conn.cursor() as cur:
        cur.execute(f"INSERT INTO public.\"{source_table}\" VALUES (4, 40, '2026-10-04 08:00+07')")
    await run()
    assert seed.one(f'SELECT count(*) FROM workspace."{table}"') == 4
    assert (
        seed.one(
            "SELECT rows_read FROM ingest.job_run WHERE job_id = %s AND cursor_from = %s",
            job,
            first,
        )
        == 1
    )

    await run()
    assert seed.one(f'SELECT count(*) FROM workspace."{table}"') == 4
    assert (
        seed.one(
            "SELECT count(*) FROM ingest.job_run WHERE job_id = %s AND status = 'succeeded'", job
        )
        == 3
    )


async def test_an_incremental_job_takes_new_columns_and_stops_on_a_retyped_one(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    """RES-18: a cursor that is not a column fails as configuration before reading; a column the
    source gained is added to the table and the catalogue; a retyped one stops the job as drift,
    leaving the table and the cursor as they were."""
    source_table = f"events_{uuid.uuid4().hex[:8]}"
    parts = urlsplit(ddl_server["dataagent"])
    with seed.conn.cursor() as cur:
        cur.execute(f'CREATE TABLE public."{source_table}" (id int, amount numeric)')
        cur.execute(f'INSERT INTO public."{source_table}" VALUES (1, 10), (2, 20)')
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Drift")
    user = seed.row(
        "org.app_user", org_id=org, external_id="kc-drift", username="drift", display_name="D"
    )
    space = seed.row("org.data_space", org_id=org, code="DS-DR", name="Drift", steward_id=user)
    source = seed.row(
        "catalog.source",
        org_id=org,
        data_space_id=space,
        name="Local source",
        kind="postgresql",
        host=parts.hostname,
        port=parts.port,
        database_name=parts.path.lstrip("/"),
        conn_options=json.dumps({"schema": "public", "sslmode": "disable"}),
        secret_ref=f"secret/tenants/{org}/sources/local",
        mode="ingest",
        status="active",
    )

    def make_job(cursor: str) -> object:
        return seed.row(
            "ingest.ingestion_job",
            org_id=org,
            data_space_id=space,
            source_id=source,
            name=f"Events {cursor}",
            mode="incremental",
            cursor_column=cursor,
            source_object=source_table,
            status="active",
            # A job that chose to take new columns as they come (the default asks, AC-04-06-03).
            on_schema_change="accept_new_columns",
            created_by=user,
            updated_by=user,
        )

    async def _read(_self: worker.Reader, _org: uuid.UUID, _ref: str) -> Credentials:
        return Credentials(str(parts.username), str(parts.password))

    monkeypatch.setattr(worker.Reader, "read", _read)

    async def run(job: object) -> None:
        await worker.handle(
            Event(
                uuid.uuid4(),
                org,
                "ingestion_job.created",
                "ingestion_job",
                job,
                {"job_id": str(job), "principal_id": str(user)},
            )
        )

    missing = make_job("created_at")
    await run(missing)
    assert seed.one(
        "SELECT status || ' ' || failure_kind || ' ' || error FROM ingest.job_run WHERE job_id = %s",
        missing,
    ).startswith("failed config cursor column created_at is not a column")

    job = make_job("id")
    await run(job)
    table = seed.one(
        "SELECT d.table_name FROM catalog.dataset d JOIN ingest.ingestion_job j"
        " ON j.target_dataset_id = d.id WHERE j.id = %s",
        job,
    )
    with seed.conn.cursor() as cur:
        cur.execute(f'ALTER TABLE public."{source_table}" ADD COLUMN note text')
        cur.execute(f"INSERT INTO public.\"{source_table}\" VALUES (3, 30, 'late')")
    await run(job)
    assert seed.one(f'SELECT note FROM workspace."{table}" WHERE id = 3') == "late"
    assert seed.one(f'SELECT count(*) FROM workspace."{table}" WHERE note IS NULL') == 2
    assert (
        seed.one(
            "SELECT string_agg(c.name, ',' ORDER BY c.ordinal) FROM catalog.column_meta c"
            " JOIN ingest.ingestion_job j ON j.target_dataset_id = c.dataset_id WHERE j.id = %s",
            job,
        )
        == "id,amount,note"
    )

    with seed.conn.cursor() as cur:
        cur.execute(f'ALTER TABLE public."{source_table}" ALTER COLUMN amount TYPE text')
        cur.execute(f"INSERT INTO public.\"{source_table}\" VALUES (4, 'forty', 'x')")
    await run(job)
    assert seed.one("SELECT status FROM ingest.ingestion_job WHERE id = %s", job) == "schema_drift"
    assert seed.one("SELECT cursor_value FROM ingest.ingestion_job WHERE id = %s", job) == "3"
    assert seed.one(
        "SELECT error FROM ingest.job_run WHERE job_id = %s AND status = 'schema_drift'", job
    ) == ("source columns changed type: amount numeric → text")
    assert seed.one(f'SELECT count(*) FROM workspace."{table}"') == 3


@pytest.mark.req("AC-04-06-03")
async def test_by_default_a_new_source_column_stops_writing_holds_the_rows_and_asks_the_owner(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    from services.worker_ingest import dlq

    source_table = f"rates_{uuid.uuid4().hex[:8]}"
    parts = urlsplit(ddl_server["dataagent"])
    with seed.conn.cursor() as cur:
        cur.execute(f'CREATE TABLE public."{source_table}" (id int, rate numeric)')
        cur.execute(f'INSERT INTO public."{source_table}" VALUES (1, 5.1), (2, 5.3)')
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Rates")
    owner = seed.row(
        "org.app_user", org_id=org, external_id="kc-own", username="own", display_name="Own"
    )
    space = seed.row("org.data_space", org_id=org, code="DS-RT", name="Rates", steward_id=owner)
    source = seed.row(
        "catalog.source",
        org_id=org,
        data_space_id=space,
        name="Lãi suất",
        kind="postgresql",
        host=parts.hostname,
        port=parts.port,
        database_name=parts.path.lstrip("/"),
        conn_options=json.dumps({"schema": "public", "sslmode": "disable"}),
        secret_ref=f"secret/tenants/{org}/sources/rates",
        mode="ingest",
        status="active",
        created_by=owner,
    )
    # No on_schema_change: the default.
    job = seed.row(
        "ingest.ingestion_job",
        org_id=org,
        data_space_id=space,
        source_id=source,
        name="Lãi suất ngày",
        mode="incremental",
        cursor_column="id",
        source_object=source_table,
        status="active",
        created_by=owner,
        updated_by=owner,
    )
    assert seed.one("SELECT on_schema_change FROM ingest.ingestion_job WHERE id = %s", job) == (
        "pause_and_ask"
    )

    async def _read(_self: worker.Reader, _org: uuid.UUID, _ref: str) -> Credentials:
        return Credentials(str(parts.username), str(parts.password))

    held: list[dict[str, object]] = []

    async def _stored(_org: uuid.UUID, _job: uuid.UUID, row: dict[str, object]) -> str:
        held.append(row)
        return f"dlq/{uuid.uuid4()}.json"

    monkeypatch.setattr(worker.Reader, "read", _read)
    monkeypatch.setattr(dlq, "store_payload", _stored)

    async def run() -> None:
        await worker.handle(
            Event(
                uuid.uuid4(),
                org,
                "ingestion_job.created",
                "ingestion_job",
                job,
                {"job_id": str(job), "principal_id": str(owner)},
            )
        )

    await run()
    table = seed.one(
        "SELECT d.table_name FROM catalog.dataset d JOIN ingest.ingestion_job j"
        " ON j.target_dataset_id = d.id WHERE j.id = %s",
        job,
    )
    with seed.conn.cursor() as cur:
        cur.execute(f'ALTER TABLE public."{source_table}" ADD COLUMN tenor text')
        cur.execute(f"INSERT INTO public.\"{source_table}\" VALUES (3, 5.6, '12m')")
    await run()
    # Writing stopped: the table and the cursor are as they were.
    assert seed.one(f'SELECT count(*) FROM workspace."{table}"') == 2
    assert seed.one("SELECT cursor_value FROM ingest.ingestion_job WHERE id = %s", job) == "2"
    assert seed.one("SELECT status FROM ingest.ingestion_job WHERE id = %s", job) == "paused"
    # The rows read wait in the DLQ.
    assert held == [{"id": 3, "rate": "5.6", "tenor": "12m"}]
    assert (
        seed.one("SELECT error_kind || ': ' || error FROM ingest.dlq_record WHERE job_id = %s", job)
        == "schema_mismatch: nguồn thêm cột tenor"
    )
    # The source's owner is asked.
    ask = seed.one(
        "SELECT payload FROM ingest.outbox WHERE event_type = 'hitl.requested' AND aggregate_id = %s",
        job,
    )
    assert ask["kind"] == "schema_drift" and ask["assignee_id"] == str(owner)  # type: ignore[index]
    assert ask["context"]["new_columns"] == ["tenor"]  # type: ignore[index]
