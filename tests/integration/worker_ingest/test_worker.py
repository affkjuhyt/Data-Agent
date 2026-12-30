from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from urllib.parse import urlsplit

import pytest

from libs.dataagent_db.outbox_relay import Event
from services.worker_ingest import worker
from services.worker_ingest.secrets import Credentials

from .conftest import Seed, located

pytestmark = pytest.mark.integration


@pytest.mark.req("AC-04-06-05")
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
    assert seed.one(f"SELECT count(*) FROM {located(seed, dataset)}") == 2
    # AC-04-06-05: the copy is in its Data Space's schema, not in the schema every organisation
    # shares, and the catalog says so; the source is only read.
    schema = f"ws_{space.hex}"
    assert located(seed, dataset) == f'"{schema}"."{dataset}"'
    assert (
        seed.one("SELECT schema_name FROM catalog.dataset WHERE table_name = %s", dataset) == schema
    )
    assert seed.one("SELECT to_regclass(%s)", f'workspace."{dataset}"') is None
    assert seed.all(f'SELECT branch, balance FROM public."{source_table}" ORDER BY 1') == [
        ("HN", 10),
        ("SG", 20),
    ]
    # The source's types are kept where the workspace can hold them, and every column is in the
    # catalog: the semantic compiler reads a text month as text, a date as a date.
    assert seed.all(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_schema LIKE 'ws\\_%%' AND table_name = %s ORDER BY ordinal_position",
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


async def test_a_loaded_copy_takes_the_scanned_tables_labels_on_every_run(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    """A column labelled personal on the scanned table is masked on its copy, however late it was
    labelled; a column no scan has seen yet is masked until one has."""
    source_table = f"source_{uuid.uuid4().hex[:8]}"
    dsn = ddl_server["dataagent"]
    parts = urlsplit(dsn)
    with seed.conn.cursor() as cur:
        cur.execute(f'CREATE TABLE public."{source_table}" (email text, balance numeric)')
        cur.execute(f"INSERT INTO public.\"{source_table}\" VALUES ('a@b.vn', 10)")
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Ingest test")
    user = seed.row(
        "org.app_user", org_id=org, external_id="kc-ingest", username="ingest", display_name="I"
    )
    space = seed.row("org.data_space", org_id=org, code="DS-ING", name="Ingest", steward_id=user)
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
    scanned = seed.row(
        "catalog.dataset",
        org_id=org,
        data_space_id=space,
        source_id=source,
        origin="source",
        schema_name="public",
        table_name=source_table,
        display_name="Khách hàng",
        description="Một dòng mỗi khách hàng",
        steward_id=user,
        enabled=True,
    )
    seed.row(
        "catalog.column_meta",
        org_id=org,
        dataset_id=scanned,
        dataset_version=1,
        name="email",
        ordinal=0,
        data_type="text",
        normalized_type="string",
        display_name="Thư điện tử",
        pii_label="email",
        pii_confirmed=True,
    )

    def scanned_column(name: str, ordinal: int) -> uuid.UUID:
        return seed.row(
            "catalog.column_meta",
            org_id=org,
            dataset_id=scanned,
            dataset_version=1,
            name=name,
            ordinal=ordinal,
            data_type="text",
            normalized_type="string",
        )

    balance = scanned_column("balance", 1)
    job = seed.row(
        "ingest.ingestion_job",
        org_id=org,
        data_space_id=space,
        source_id=source,
        name=source_table,
        mode="full",
        # A bare table name is the one in the source's default schema, as the load reads it.
        source_object=source_table,
        created_by=user,
        updated_by=user,
    )

    async def _read(_self: worker.Reader, _org: uuid.UUID, _ref: str) -> Credentials:
        return Credentials(str(parts.username), str(parts.password))

    monkeypatch.setattr(worker.Reader, "read", _read)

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

    def labels(copy: uuid.UUID) -> list[tuple[object, ...]]:
        return seed.all(
            "SELECT name, display_name, pii_label, pii_confirmed FROM catalog.column_meta"
            " WHERE dataset_id = %s ORDER BY ordinal",
            copy,
        )

    await run()
    assert seed.one("SELECT status FROM ingest.job_run WHERE job_id = %s", job) == "succeeded"
    copy = seed.one("SELECT target_dataset_id FROM ingest.ingestion_job WHERE id = %s", job)
    assert copy != scanned
    assert seed.all(
        "SELECT display_name, description, steward_id FROM catalog.dataset WHERE id = %s", copy
    ) == [("Khách hàng", "Một dòng mỗi khách hàng", user)]
    assert labels(copy) == [
        ("email", "Thư điện tử", "email", True),
        ("balance", None, None, False),
    ]

    # Labelled after the copy was made, and a column the source gained before a scan saw it.
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE catalog.column_meta SET pii_label = 'account_no' WHERE id = %s", (balance,)
        )
        cur.execute(f'ALTER TABLE public."{source_table}" ADD COLUMN phone text')
    await run()
    assert labels(copy)[1:] == [
        ("balance", None, "account_no", False),
        ("phone", None, "other", False),
    ]

    scanned_column("phone", 2)
    await run()
    assert labels(copy)[2] == ("phone", None, None, False)
    assert (
        seed.one(
            "SELECT pii_evidence IS NULL FROM catalog.column_meta"
            " WHERE dataset_id = %s AND name = 'phone'",
            copy,
        )
        is True
    )

    # A job of an archived source loads nothing, even run by hand.
    with seed.conn.cursor() as cur:
        cur.execute("UPDATE catalog.source SET status = 'archived' WHERE id = %s", (str(source),))
    await run()
    assert seed.all(
        "SELECT status, count(*) FROM ingest.job_run WHERE job_id = %s GROUP BY 1 ORDER BY 1", job
    ) == [("failed", 1), ("succeeded", 3)]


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
    assert seed.one(f"SELECT count(*) FROM {located(seed, table)}") == 3
    first = seed.one("SELECT cursor_value FROM ingest.ingestion_job WHERE id = %s", job)
    assert first is not None and first.startswith("2026-10-03")

    with seed.conn.cursor() as cur:
        cur.execute(f"INSERT INTO public.\"{source_table}\" VALUES (4, 40, '2026-10-04 08:00+07')")
    await run()
    assert seed.one(f"SELECT count(*) FROM {located(seed, table)}") == 4
    assert (
        seed.one(
            "SELECT rows_read FROM ingest.job_run WHERE job_id = %s AND cursor_from = %s",
            job,
            first,
        )
        == 1
    )

    await run()
    assert seed.one(f"SELECT count(*) FROM {located(seed, table)}") == 4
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
    assert seed.one(f"SELECT note FROM {located(seed, table)} WHERE id = 3") == "late"
    assert seed.one(f"SELECT count(*) FROM {located(seed, table)} WHERE note IS NULL") == 2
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
    assert seed.one(f"SELECT count(*) FROM {located(seed, table)}") == 3


class _Rates:
    """An incremental job over a rates table that gains a column between two runs."""

    def __init__(
        self,
        seed: Seed,
        monkeypatch: pytest.MonkeyPatch,
        ddl_server: dict[str, str],
        *,
        policy: str | None,
        registered: bool = True,
    ) -> None:
        from services.worker_ingest import dlq

        self.seed = seed
        self.source_table = f"rates_{uuid.uuid4().hex[:8]}"
        parts = urlsplit(ddl_server["dataagent"])
        with seed.conn.cursor() as cur:
            cur.execute(f'CREATE TABLE public."{self.source_table}" (id int, rate numeric)')
            cur.execute(f'INSERT INTO public."{self.source_table}" VALUES (1, 5.1), (2, 5.3)')
        self.org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Rates")
        self.owner = seed.row(
            "org.app_user",
            org_id=self.org,
            external_id="kc-own",
            username="own",
            display_name="Own",
        )
        self.steward = seed.row(
            "org.app_user", org_id=self.org, external_id="kc-st", username="st", display_name="St"
        )
        space = seed.row(
            "org.data_space", org_id=self.org, code="DS-RT", name="Rates", steward_id=self.steward
        )
        source = seed.row(
            "catalog.source",
            org_id=self.org,
            data_space_id=space,
            name="Lãi suất",
            kind="postgresql",
            host=parts.hostname,
            port=parts.port,
            database_name=parts.path.lstrip("/"),
            conn_options=json.dumps({"schema": "public", "sslmode": "disable"}),
            secret_ref=f"secret/tenants/{self.org}/sources/rates",
            mode="ingest",
            status="active",
            created_by=self.owner if registered else None,
        )
        self.job = seed.row(
            "ingest.ingestion_job",
            org_id=self.org,
            data_space_id=space,
            source_id=source,
            name="Lãi suất ngày",
            mode="incremental",
            cursor_column="id",
            source_object=self.source_table,
            status="active",
            created_by=self.owner,
            updated_by=self.owner,
            **({"on_schema_change": policy} if policy else {}),
        )
        self.held: list[dict[str, object]] = []

        async def _read(_self: worker.Reader, _org: uuid.UUID, _ref: str) -> Credentials:
            return Credentials(str(parts.username), str(parts.password))

        async def _stored(_org: uuid.UUID, _job: uuid.UUID, row: dict[str, object]) -> str:
            self.held.append(row)
            return f"dlq/{uuid.uuid4()}.json"

        monkeypatch.setattr(worker.Reader, "read", _read)
        monkeypatch.setattr(dlq, "store_payload", _stored)

    async def run(self) -> None:
        await worker.handle(
            Event(
                uuid.uuid4(),
                self.org,
                "ingestion_job.created",
                "ingestion_job",
                self.job,
                {"job_id": str(self.job), "principal_id": str(self.owner)},
            )
        )

    def table(self) -> str:
        name = self.seed.one(
            "SELECT d.table_name FROM catalog.dataset d JOIN ingest.ingestion_job j"
            " ON j.target_dataset_id = d.id WHERE j.id = %s",
            self.job,
        )
        return located(self.seed, name)

    def gain_a_column(self) -> None:
        with self.seed.conn.cursor() as cur:
            cur.execute(f'ALTER TABLE public."{self.source_table}" ADD COLUMN tenor text')
            cur.execute(f"INSERT INTO public.\"{self.source_table}\" VALUES (3, 5.6, '12m')")

    def events(self, event_type: str) -> list[dict]:
        return [
            r[0]
            for r in self.seed.all(
                "SELECT payload FROM ingest.outbox WHERE event_type = %s AND aggregate_id = %s",
                event_type,
                self.job,
            )
        ]


async def test_a_full_job_run_again_for_a_day_keeps_every_row_and_a_stopped_one_loads_nothing(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    rates = _Rates(seed, monkeypatch, ddl_server, policy=None)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE ingest.ingestion_job SET mode = 'full' WHERE id = %s", (str(rates.job),)
        )
    await rates.run()

    async def again() -> str:
        run = seed.row(
            "ingest.job_run", org_id=rates.org, job_id=rates.job, cursor_from="2", cursor_to="2"
        )
        await worker.handle(
            Event(
                uuid.uuid4(),
                rates.org,
                "job_run.backfill_requested",
                "job_run",
                run,
                {
                    "job_id": str(rates.job),
                    "job_run_id": str(run),
                    "principal_id": str(rates.owner),
                },
            )
        )
        return seed.one("SELECT concat(status, ':', error) FROM ingest.job_run WHERE id = %s", run)

    assert await again() == "succeeded:"
    assert seed.one(f"SELECT count(*) FROM {rates.table()}") == 2
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE catalog.source SET status = 'paused' WHERE org_id = %s", (str(rates.org),)
        )
    assert await again() == "failed:the job's source is paused"
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE ingest.ingestion_job SET deleted_at = now() WHERE id = %s", (str(rates.job),)
        )
    assert await again() == "failed:the job is deleted"


@pytest.mark.req("AC-04-06-03")
@pytest.mark.parametrize("registered", [True, False], ids=["owner", "steward"])
async def test_by_default_a_new_source_column_stops_writing_holds_the_rows_and_asks_the_owner(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str], registered: bool
) -> None:
    rates = _Rates(seed, monkeypatch, ddl_server, policy=None, registered=registered)
    job = rates.job
    assert seed.one("SELECT on_schema_change FROM ingest.ingestion_job WHERE id = %s", job) == (
        "pause_and_ask"
    )
    await rates.run()
    rates.gain_a_column()
    await rates.run()
    # Writing stopped: the table and the cursor are as they were.
    assert seed.one(f"SELECT count(*) FROM {rates.table()}") == 2
    assert seed.one("SELECT cursor_value FROM ingest.ingestion_job WHERE id = %s", job) == "2"
    assert seed.one("SELECT status FROM ingest.ingestion_job WHERE id = %s", job) == "paused"
    # The rows read wait in the DLQ.
    assert rates.held == [{"id": 3, "rate": "5.6", "tenor": "12m"}]
    assert (
        seed.one("SELECT error_kind || ': ' || error FROM ingest.dlq_record WHERE job_id = %s", job)
        == "schema_mismatch: nguồn thêm cột tenor"
    )
    # The source's owner is asked; a source nobody registered, its Data Space's steward.
    [ask] = rates.events("hitl.requested")
    assert ask["kind"] == "schema_drift" and ask["context"]["new_columns"] == ["tenor"]
    assert ask["assignee_id"] == str(rates.owner if registered else rates.steward)


async def test_an_accepted_mapping_gives_no_cursor_to_a_job_that_must_load_from_the_start(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    from services.worker_ingest import dlq

    rates = _Rates(seed, monkeypatch, ddl_server, policy=None)
    await rates.run()
    with seed.conn.cursor() as cur:
        cur.execute(f'ALTER TABLE public."{rates.source_table}" RENAME COLUMN rate TO lai_suat')
        cur.execute(f'INSERT INTO public."{rates.source_table}" VALUES (3, 5.6)')
    await rates.run()

    async def _loaded(_ref: str) -> tuple[list[dict[str, str]], list[object]]:
        [row] = rates.held
        return [{"name": name, "type": "text"} for name in row], list(row.values())

    monkeypatch.setattr(dlq, "load_payload", _loaded)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE ingest.ingestion_job SET cursor_value = NULL WHERE id = %s", (str(rates.job),)
        )
    await worker.handle_mapping(
        Event(
            uuid.uuid4(),
            rates.org,
            worker.MAPPING_ACCEPTED,
            "ingestion_job",
            rates.job,
            {
                "job_id": str(rates.job),
                "mapping": {"rate": "lai_suat"},
                "principal_id": str(rates.owner),
            },
        )
    )
    assert seed.one(f"SELECT count(*) FROM {rates.table()}") == 3
    cursor = "SELECT cursor_value FROM ingest.ingestion_job WHERE id = %s"
    assert seed.one(cursor, rates.job) is None


@pytest.mark.parametrize(
    ("policy", "told"), [("continue_and_notify", True), ("accept_new_columns", False)]
)
async def test_a_job_that_goes_on_takes_the_new_column_and_tells_only_if_asked_to(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str], policy: str, told: bool
) -> None:
    rates = _Rates(seed, monkeypatch, ddl_server, policy=policy)
    await rates.run()
    await rates.run()  # nothing new: no column gained, nothing to tell
    assert rates.events("job.columns_added") == []
    rates.gain_a_column()
    await rates.run()
    assert seed.one(f"SELECT tenor FROM {rates.table()} WHERE id = 3") == "12m"
    assert seed.one("SELECT status FROM ingest.ingestion_job WHERE id = %s", rates.job) == "active"
    assert (
        seed.one(
            "SELECT v.change_kind FROM catalog.dataset_version v JOIN ingest.ingestion_job j"
            " ON j.target_dataset_id = v.dataset_id WHERE j.id = %s ORDER BY v.version DESC"
            " LIMIT 1",
            rates.job,
        )
        == "additive"
    )
    added = rates.events("job.columns_added")
    assert [e["columns"] for e in added] == ([["tenor"]] if told else [])


@pytest.mark.req("AC-04-07-01")
async def test_an_accepted_rename_mapping_loads_the_held_rows_into_a_new_version(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    from services.worker_ingest import dlq

    source_table = f"loans_{uuid.uuid4().hex[:8]}"
    parts = urlsplit(ddl_server["dataagent"])
    with seed.conn.cursor() as cur:
        cur.execute(f'CREATE TABLE public."{source_table}" (id int, du_no numeric)')
        cur.execute(f'INSERT INTO public."{source_table}" VALUES (1, 10), (2, 20)')
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Loans")
    owner = seed.row(
        "org.app_user", org_id=org, external_id="kc-ln", username="ln", display_name="Ln"
    )
    space = seed.row("org.data_space", org_id=org, code="DS-LN", name="Loans", steward_id=owner)
    source = seed.row(
        "catalog.source",
        org_id=org,
        data_space_id=space,
        name="Core",
        kind="postgresql",
        host=parts.hostname,
        port=parts.port,
        database_name=parts.path.lstrip("/"),
        conn_options=json.dumps({"schema": "public", "sslmode": "disable"}),
        secret_ref=f"secret/tenants/{org}/sources/core",
        mode="ingest",
        status="active",
        created_by=owner,
    )
    job = seed.row(
        "ingest.ingestion_job",
        org_id=org,
        data_space_id=space,
        source_id=source,
        name="Dư nợ",
        mode="incremental",
        cursor_column="id",
        source_object=source_table,
        status="active",
        created_by=owner,
        updated_by=owner,
    )

    async def _read(_self: worker.Reader, _org: uuid.UUID, _ref: str) -> Credentials:
        return Credentials(str(parts.username), str(parts.password))

    store: dict[str, dict[str, object]] = {}

    async def _stored(_org: uuid.UUID, _job: uuid.UUID, row: dict[str, object]) -> str:
        ref = f"dlq/{uuid.uuid4()}.json"
        store[ref] = row
        return ref

    async def _loaded(ref: str) -> tuple[list[dict[str, str]], list[object]]:
        row = store[ref]
        return [{"name": n, "label": n, "type": "text"} for n in row], list(row.values())

    monkeypatch.setattr(worker.Reader, "read", _read)
    monkeypatch.setattr(dlq, "store_payload", _stored)
    monkeypatch.setattr(dlq, "load_payload", _loaded)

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
    # The source renames du_no to du_no_goc; its next rows wait in the DLQ.
    with seed.conn.cursor() as cur:
        cur.execute(f'ALTER TABLE public."{source_table}" RENAME COLUMN du_no TO du_no_goc')
        cur.execute(f'INSERT INTO public."{source_table}" VALUES (3, 30)')
    await run()
    assert seed.one("SELECT status FROM ingest.ingestion_job WHERE id = %s", job) == "paused"
    ask = seed.one(
        "SELECT payload FROM ingest.outbox WHERE event_type = 'hitl.requested' AND aggregate_id = %s",
        job,
    )
    # The agent's proposal: the column that went and the one that came, of one type.
    mapping = ask["context"]["suggested_mapping"]  # type: ignore[index]
    assert mapping == {"du_no": "du_no_goc"}
    # A row held for another reason, whose columns are still not the table's.
    run_id = seed.one("SELECT id FROM ingest.job_run WHERE job_id = %s LIMIT 1", job)
    other = await _stored(org, job, {"id": 99, "ma_khac": "x"})
    seed.row(
        "ingest.dlq_record",
        org_id=org,
        job_id=job,
        job_run_id=run_id,
        payload_ref=other,
        error_kind="schema_mismatch",
        error="nguồn thêm cột ma_khac",
    )
    old_version = seed.one(
        "SELECT max(version) FROM catalog.dataset_version d JOIN ingest.ingestion_job j"
        " ON j.target_dataset_id = d.dataset_id WHERE j.id = %s",
        job,
    )
    # The balance column carries a confirmed personal-data label.
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE catalog.column_meta c SET pii_label = 'account_no', pii_confirmed = true"
            " FROM ingest.ingestion_job j WHERE j.target_dataset_id = c.dataset_id"
            " AND j.id = %s AND c.name = 'du_no'",
            (str(job),),
        )
    # The owner accepts it.
    await worker.handle_mapping(
        Event(
            uuid.uuid4(),
            org,
            worker.MAPPING_ACCEPTED,
            "ingestion_job",
            job,
            {"job_id": str(job), "mapping": mapping, "principal_id": str(owner)},
        )
    )
    # The held row that matches is loaded under the new name; the other stays held.
    assert seed.one(f"SELECT count(*) FROM {located(seed, table)}") == 3
    assert seed.one(f"SELECT du_no_goc FROM {located(seed, table)} WHERE id = 3") == 30
    assert seed.all(
        "SELECT status FROM ingest.dlq_record WHERE job_id = %s ORDER BY status", job
    ) == [("pending",), ("replayed",)]
    # A new version, the one before still readable where it is kept.
    version, physical, diff = seed.one(  # type: ignore[misc]
        "SELECT d.version, d.physical_table, d.diff FROM catalog.dataset_version d"
        " JOIN ingest.ingestion_job j ON j.target_dataset_id = d.dataset_id"
        " WHERE j.id = %s AND d.valid_to IS NULL",
        job,
    )
    assert version == old_version + 1 and diff["renamed"] == {"du_no": "du_no_goc"}
    # The renamed column keeps its label: a masked column never comes back unmasked.
    assert (
        seed.one(
            "SELECT pii_label || ' ' || pii_confirmed FROM catalog.column_meta c"
            " JOIN ingest.ingestion_job j ON j.target_dataset_id = c.dataset_id"
            " WHERE j.id = %s AND c.name = 'du_no_goc' AND c.removed_in_version IS NULL",
            job,
        )
        == "account_no true"
    )
    before = seed.one(
        "SELECT physical_table FROM catalog.dataset_version d JOIN ingest.ingestion_job j"
        " ON j.target_dataset_id = d.dataset_id WHERE j.id = %s AND d.version = %s",
        job,
        old_version,
    )
    assert seed.one(f"SELECT sum(du_no) FROM {located(seed, before or table)}") == 30
    # The job goes on from where the run that stopped left its cursor.
    assert seed.one("SELECT status FROM ingest.ingestion_job WHERE id = %s", job) == "active"
    # The cursor is past the rows the DLQ held: the next run reads on, nothing twice.
    assert seed.one("SELECT cursor_value FROM ingest.ingestion_job WHERE id = %s", job) == "3"
    with seed.conn.cursor() as cur:
        cur.execute(f'INSERT INTO public."{source_table}" VALUES (4, 40)')
    await run()
    assert seed.all(f"SELECT id FROM {located(seed, table)} ORDER BY id") == [
        (1,),
        (2,),
        (3,),
        (4,),
    ]
    assert physical


async def _held_record(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str], row: list[object]
) -> tuple[Callable[[], Event], str, uuid.UUID]:
    """A job loaded once, with one record held in its DLQ whose payload is `row`; returns a
    maker of replay events for that record, the job's table and the record."""
    import asyncio

    from services.worker_ingest import dlq

    source_table = f"cards_{uuid.uuid4().hex[:8]}"
    parts = urlsplit(ddl_server["dataagent"])
    with seed.conn.cursor() as cur:
        # Text columns: the held row's payload is loaded as text, the workspace table's types.
        cur.execute(f'CREATE TABLE public."{source_table}" (id text, so_du text)')
        cur.execute(f"INSERT INTO public.\"{source_table}\" VALUES ('1', '10')")
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Cards")
    owner = seed.row(
        "org.app_user", org_id=org, external_id="kc-cd", username="cd", display_name="Cd"
    )
    space = seed.row("org.data_space", org_id=org, code="DS-CD", name="Cards", steward_id=owner)
    source = seed.row(
        "catalog.source",
        org_id=org,
        data_space_id=space,
        name="Core",
        kind="postgresql",
        host=parts.hostname,
        port=parts.port,
        database_name=parts.path.lstrip("/"),
        conn_options=json.dumps({"schema": "public", "sslmode": "disable"}),
        secret_ref=f"secret/tenants/{org}/sources/core",
        mode="ingest",
        status="active",
        created_by=owner,
    )
    job = seed.row(
        "ingest.ingestion_job",
        org_id=org,
        data_space_id=space,
        source_id=source,
        name="Thẻ",
        mode="full",
        source_object=source_table,
        status="active",
        created_by=owner,
        updated_by=owner,
    )

    async def _read(_self: worker.Reader, _org: uuid.UUID, _ref: str) -> Credentials:
        return Credentials(str(parts.username), str(parts.password))

    async def _loaded(_ref: str) -> tuple[list[dict[str, str]], list[object]]:
        # Long enough for another handler to read the record before this one writes it.
        await asyncio.sleep(0.3)
        return [{"name": n, "label": n, "type": "text"} for n in ("id", "so_du")], row

    monkeypatch.setattr(worker.Reader, "read", _read)
    monkeypatch.setattr(dlq, "load_payload", _loaded)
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
    table = seed.one(
        "SELECT d.table_name FROM catalog.dataset d JOIN ingest.ingestion_job j"
        " ON j.target_dataset_id = d.id WHERE j.id = %s",
        job,
    )
    run_id = seed.one("SELECT id FROM ingest.job_run WHERE job_id = %s LIMIT 1", job)
    record = seed.row(
        "ingest.dlq_record",
        org_id=org,
        job_id=job,
        job_run_id=run_id,
        payload_ref="dlq/held.json",
        error_kind="type_error",
        error="so_du sai kiểu",
    )

    def replay() -> Event:
        return Event(
            uuid.uuid4(),
            org,
            worker.REPLAY,
            "dlq_record",
            record,
            {"dlq_record_id": str(record), "job_id": str(job), "principal_id": str(owner)},
        )

    return replay, table, record


async def test_concurrent_replays_of_one_record_load_it_once(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    """Two replay events of one record handled at once (a second click before the first was
    handled, or a relay retry) must not both load it: the record is read under its row lock, so
    the second waits and finds it replayed."""
    import asyncio

    replay, table, record = await _held_record(seed, monkeypatch, ddl_server, ["2", "20"])
    await asyncio.gather(worker.handle_replay(replay()), worker.handle_replay(replay()))
    assert seed.one(f"SELECT count(*) FROM {located(seed, table)} WHERE id = '2'") == 1
    assert (
        seed.one(
            "SELECT status || ' ' || replay_count FROM ingest.dlq_record WHERE id = %s", record
        )
        == "replayed 1"
    )


async def test_a_replay_the_database_refuses_is_counted_and_locks_at_three(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    """A held row that still does not fit (one value for two columns) makes the load's SQL fail
    and aborts the transaction. The failure must still be counted on the record: a handler that
    raised instead left it pending at 0, its event retried for hours (the api showed it as queued
    and hid it), and it never reached the three failures that lock it (UC-04-07 E1)."""
    replay, _table, record = await _held_record(seed, monkeypatch, ddl_server, ["2"])

    def state() -> str:
        return str(
            seed.one(
                "SELECT status || ' ' || replay_count FROM ingest.dlq_record WHERE id = %s",
                record,
            )
        )

    await worker.handle_replay(replay())
    assert state() == "pending 1"
    assert "replay failed" in str(
        seed.one("SELECT error FROM ingest.dlq_record WHERE id = %s", record)
    )
    await worker.handle_replay(replay())
    await worker.handle_replay(replay())
    assert state() == "locked 3"


async def test_a_job_does_not_open_a_connection_that_has_not_passed_its_test(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Untested")
    user, space = uuid.uuid4(), uuid.uuid4()
    connection = seed.row(
        "catalog.connection",
        org_id=org,
        data_space_id=space,
        name="Core DB",
        kind="postgresql",
        host="moved.example",
        secret_ref=f"secret/tenants/{org}/sources/core",
    )
    source = seed.row(
        "catalog.source",
        org_id=org,
        data_space_id=space,
        name="Core",
        kind="postgresql",
        secret_ref="",
        connection_id=connection,
        mode="ingest",
        status="draft",
    )
    job = seed.row(
        "ingest.ingestion_job",
        org_id=org,
        data_space_id=space,
        source_id=source,
        name="Orders",
        mode="full",
        source_object="orders",
        created_by=user,
        updated_by=user,
    )
    read: list[str] = []

    async def _read(_self: worker.Reader, _org: uuid.UUID, ref: str) -> Credentials:
        read.append(ref)
        return Credentials("reader", "secret")

    monkeypatch.setattr(worker.Reader, "read", _read)
    payload = {"job_id": str(job), "principal_id": str(user)}
    await worker.handle(
        Event(uuid.uuid4(), org, "ingestion_job.created", "ingestion_job", job, payload)
    )
    assert seed.one("SELECT status FROM ingest.job_run WHERE job_id = %s", job) == "failed"
    assert read == []


async def test_a_copy_loaded_elsewhere_reads_the_table_of_its_sources_data_space(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, ddl_server: dict[str, str]
) -> None:
    """The copy's root is what makes the table's access policies hold on it; one loaded before
    its table was scanned gets it on the next run."""
    rates = _Rates(seed, monkeypatch, ddl_server, policy=None)
    home = seed.row(
        "org.data_space", org_id=rates.org, code="DS-NG", name="Nguồn", steward_id=rates.steward
    )
    source = seed.one("SELECT source_id FROM ingest.ingestion_job WHERE id = %s", rates.job)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE catalog.source SET data_space_id = %s WHERE id = %s", (str(home), str(source))
        )
        cur.execute(
            "UPDATE ingest.ingestion_job SET mode = 'full' WHERE id = %s", (str(rates.job),)
        )
    root = (
        "SELECT d.origin_dataset_id FROM catalog.dataset d JOIN ingest.ingestion_job j"
        " ON j.target_dataset_id = d.id WHERE j.id = %s"
    )
    await rates.run()
    assert seed.one(root, rates.job) is None
    scanned = seed.row(
        "catalog.dataset",
        org_id=rates.org,
        data_space_id=home,
        source_id=source,
        origin="source",
        schema_name="public",
        table_name=rates.source_table,
    )
    await rates.run()
    assert str(seed.one(root, rates.job)) == str(scanned)
