"""UC-04-01: a source's connection test, check by check, against a real PostgreSQL and MySQL
(worker_agent/source_tests.py): a read-only account passes and its first scan is queued; an
account that may INSERT is refused, naming the check and the statement that revokes it."""

from __future__ import annotations

import json
import uuid
from typing import Any

import psycopg2
import pytest

from libs.dataagent_db import uuid7
from libs.dataagent_db.outbox_relay import Event
from services.worker_agent import questions, source_tests
from services.worker_agent.query.secrets import StaticReader

from .conftest import Seed
from .test_answers import PASSWORD
from .test_answers import warehouse as warehouse
from .test_mysql_source import mysql as mysql

pytestmark = [pytest.mark.integration]

WRITER = "loans_writer"


def _writer(dsn: str) -> None:
    conn = psycopg2.connect(dsn)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute(
            "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'loans_writer') THEN "
            "CREATE ROLE loans_writer LOGIN; END IF; END $$"
        )
        cur.execute("ALTER ROLE loans_writer PASSWORD %s", (PASSWORD,))
        cur.execute("GRANT USAGE ON SCHEMA bank TO loans_writer")
        cur.execute("GRANT SELECT, INSERT ON bank.loan TO loans_writer")
    conn.close()


def _postgres(warehouse: dict[str, Any]) -> dict[str, Any]:  # noqa: F811
    return {
        "kind": "postgresql",
        "host": warehouse["host"],
        "port": warehouse["port"],
        "database_name": warehouse["database"],
        "conn_options": json.dumps({"schema": "bank", "sslmode": "disable"}),
    }


def _mysql(box: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "mysql",
        "host": box["host"],
        "port": box["port"],
        "database_name": "shop",
        "conn_options": json.dumps({"sslmode": "disable"}),
    }


def _source(
    seed: Seed,
    target: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    user: str,
    password: str = PASSWORD,
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Ngân hàng")
    admin = seed.row(
        "org.app_user", org_id=org, external_id="kc-ad", username="ad", display_name="Ad"
    )
    space = seed.row("org.data_space", org_id=org, code="DS-TD", name="Tín dụng", steward_id=admin)
    ref = f"secret/tenants/{org}/sources/core"
    source = seed.row(
        "catalog.source",
        org_id=org,
        data_space_id=space,
        name="Core banking",
        secret_ref=ref,
        mode="federated",
        authority_level="level_1",
        freshness_sla="1 day",
        status="testing",
        **target,
    )
    monkeypatch.setattr(
        questions, "_secrets", StaticReader({ref: {"user": user, "password": password}})
    )
    return org, admin, source


async def _test(org: uuid.UUID, admin: uuid.UUID, source: uuid.UUID) -> None:
    await source_tests.test_source(
        Event(
            uuid7(),
            org,
            source_tests.EVENT_TYPE,
            "source",
            source,
            {"source_id": str(source), "requested_by": str(admin)},
        )
    )


def _row(seed: Seed, source: uuid.UUID) -> tuple[Any, ...]:
    return seed.one(  # type: ignore[return-value]
        "SELECT status, mode, authority_level, freshness_sla, last_test, db_version"
        " FROM catalog.source WHERE id = %s",
        source,
    )


@pytest.mark.req("AC-04-01-01")
async def test_a_read_only_account_passes_each_check_and_queues_the_first_scan(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org, admin, source = _source(seed, _postgres(warehouse), monkeypatch, "loans_reader")
    await _test(org, admin, source)
    status, mode, authority, sla, last_test, version = _row(seed, source)
    assert (status, mode, authority) == ("active", "federated", "level_1") and sla is not None
    checks = {c["key"]: c for c in last_test["checks"]}
    assert set(checks) == {"login", "tls", "catalog", "select", "read_only", "version"}
    assert all(checks[k]["ok"] for k in ("login", "catalog", "select", "read_only", "version"))
    # The test database has no TLS: shown, not blocking (the source declared sslmode disable).
    assert checks["tls"]["blocking"] is False
    assert last_test["fix"] is None and last_test["latency_ms"] >= 0
    assert version and checks["version"]["detail"].startswith("PostgreSQL")
    # The first scan is queued, once.
    assert seed.one(
        "SELECT kind, trigger, status FROM catalog.scan_run WHERE source_id = %s", source
    ) == ("schema", "initial", "running")
    assert (
        seed.one(
            "SELECT count(*) FROM catalog.outbox WHERE event_type = 'scan_run.created'"
            " AND payload->>'source_id' = %s",
            str(source),
        )
        == 1
    )
    with seed.conn.cursor() as cur:
        cur.execute("UPDATE catalog.source SET status = 'testing' WHERE id = %s", (str(source),))
    await _test(org, admin, source)
    assert seed.one("SELECT count(*) FROM catalog.scan_run WHERE source_id = %s", source) == 1


@pytest.mark.req("AC-04-01-03")
async def test_an_account_that_may_insert_is_refused_with_the_revoke_statement(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    ddl_server: dict[str, str],
) -> None:
    _writer(ddl_server["dataagent"])
    org, admin, source = _source(seed, _postgres(warehouse), monkeypatch, WRITER)
    await _test(org, admin, source)
    status, _, _, _, last_test, _ = _row(seed, source)
    assert status == "needs_fix"
    read_only = next(c for c in last_test["checks"] if c["key"] == "read_only")
    assert read_only["ok"] is False and "bank.loan" in read_only["detail"]
    assert (
        'REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA "bank" FROM "loans_writer";'
        in (last_test["fix"]["sql"])
    )
    # Not usable, so not scanned.
    assert seed.one("SELECT count(*) FROM catalog.scan_run WHERE source_id = %s", source) == 0


async def test_a_read_only_mysql_account_passes_each_check(
    seed: Seed,
    mysql: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org, admin, source = _source(seed, _mysql(mysql), monkeypatch, "ro", "pw")
    await _test(org, admin, source)
    status, _, _, _, last_test, version = _row(seed, source)
    assert status == "active", last_test
    checks = {c["key"]: c for c in last_test["checks"]}
    assert set(checks) == {"login", "tls", "catalog", "select", "read_only", "version"}
    assert all(checks[k]["ok"] for k in ("login", "catalog", "select", "read_only", "version"))
    assert checks["tls"]["blocking"] is False and last_test["fix"] is None
    assert version and version.startswith("8.4")


async def test_a_mysql_account_that_may_write_is_refused_with_the_revoke_statement(
    seed: Seed,
    mysql: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The container's own user holds ALL on its database.
    org, admin, source = _source(seed, _mysql(mysql), monkeypatch, "reader", "pw")
    await _test(org, admin, source)
    status, _, _, _, last_test, _ = _row(seed, source)
    assert status == "needs_fix"
    read_only = next(c for c in last_test["checks"] if c["key"] == "read_only")
    assert read_only["ok"] is False and "shop.*" in read_only["detail"]
    fix = last_test["fix"]["sql"]
    assert "REVOKE " in fix and "INSERT" in fix and "ON `shop`.* FROM 'reader'@'%';" in fix
    assert seed.one("SELECT count(*) FROM catalog.scan_run WHERE source_id = %s", source) == 0


async def test_an_account_that_sees_every_grant_is_judged_on_its_own(
    seed: Seed,
    mysql: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # root may read mysql.*, so the privilege views list every account's grants.
    org, admin, source = _source(seed, _mysql(mysql), monkeypatch, "root", mysql["root_password"])
    await _test(org, admin, source)
    fix = _row(seed, source)[4]["fix"]["sql"]
    assert "FROM 'root'@'%';" in fix
    assert "'reader'@" not in fix and "mysql." not in fix


async def test_an_active_source_is_tested_again_and_a_late_outcome_is_dropped(
    seed: Seed,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = {"kind": "mysql", "host": "old", "conn_options": "{}"}
    org, admin, source = _source(seed, target, monkeypatch, "reader")
    moves = [False, True]

    async def check(tested: Any, org_id: uuid.UUID) -> source_tests.Outcome:
        if moves.pop(0):
            with seed.conn.cursor() as cur:
                cur.execute(
                    "UPDATE catalog.source SET host = 'new', status = 'draft' WHERE id = %s",
                    (str(source),),
                )
        return source_tests.Outcome(False, "Không kết nối được.", None)

    monkeypatch.setattr(source_tests, "_check", check)
    with seed.conn.cursor() as cur:
        cur.execute("UPDATE catalog.source SET status = 'active' WHERE id = %s", (str(source),))
    await _test(org, admin, source)
    assert _row(seed, source)[0] == "needs_fix"
    # The address changed while the old one was being tested: the outcome is not the new one's.
    await _test(org, admin, source)
    assert _row(seed, source)[0] == "draft"


async def test_a_connection_is_tested_like_a_source(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org, admin, source = _source(seed, _postgres(warehouse), monkeypatch, "loans_reader")
    connection = seed.row(
        "catalog.connection",
        org_id=org,
        data_space_id=uuid.uuid4(),
        name="Core DB",
        kind="postgresql",
        host=warehouse["host"],
        port=warehouse["port"],
        database_name=warehouse["database"],
        config=json.dumps({"sslmode": "disable"}),
        secret_ref=f"secret/tenants/{org}/sources/core",
        status="testing",
    )
    payload = {"connection_id": str(connection), "requested_by": str(admin)}
    kind = source_tests.CONNECTION_EVENT_TYPE
    await source_tests.HANDLERS[kind](Event(uuid7(), org, kind, "connection", connection, payload))
    status, last_test, version = seed.one(  # type: ignore[misc]
        "SELECT status, last_test, db_version FROM catalog.connection WHERE id = %s", connection
    )
    assert status == "ok" and version
    assert {"login", "select", "read_only"} <= {c["key"] for c in last_test["checks"]}


async def test_the_schemas_the_account_reads_are_listed_and_a_test_of_others_is_dropped(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    ddl_server: dict[str, str],
) -> None:
    with psycopg2.connect(ddl_server["dataagent"]) as conn, conn.cursor() as cur:
        cur.execute("CREATE SCHEMA IF NOT EXISTS n3_sales")
        cur.execute("CREATE TABLE IF NOT EXISTS n3_sales.deal (id int)")
        cur.execute("CREATE TABLE IF NOT EXISTS n3_sales.hidden (id int)")
        cur.execute("GRANT USAGE ON SCHEMA n3_sales TO loans_reader")
        cur.execute("GRANT SELECT ON n3_sales.deal TO loans_reader")
    org, admin, source = _source(seed, _postgres(warehouse), monkeypatch, "loans_reader")
    await _test(org, admin, source)
    listed = {s["name"]: s["tables"] for s in _row(seed, source)[4]["schemas"]}
    assert listed["n3_sales"] == 1 and listed["bank"] > 0

    real_check = source_tests._check

    async def choose_meanwhile(tested: Any, org_id: uuid.UUID) -> source_tests.Outcome:
        with seed.conn.cursor() as cur:
            cur.execute(
                "UPDATE catalog.source SET scan_schemas = '{n3_sales}', status = 'draft'"
                " WHERE id = %s",
                (str(source),),
            )
        return await real_check(tested, org_id)

    monkeypatch.setattr(source_tests, "_check", choose_meanwhile)
    await _test(org, admin, source)
    assert _row(seed, source)[0] == "draft"


async def test_a_source_test_is_its_connections_unless_it_chose_its_schemas(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = {"kind": "mysql", "host": "db", "conn_options": "{}"}
    org, admin, source = _source(seed, target, monkeypatch, "reader")
    connection = seed.row(
        "catalog.connection",
        org_id=org,
        data_space_id=uuid.uuid4(),
        name="Core DB",
        kind="mysql",
        host="db",
        secret_ref=f"secret/tenants/{org}/sources/core",
    )
    outcomes = [source_tests.Outcome(ok, "lý do", "8.4") for ok in (True, False)]

    async def check(tested: Any, org_id: uuid.UUID) -> source_tests.Outcome:
        return outcomes.pop(0)

    def found() -> object:
        return seed.one(
            "SELECT status, status_reason, db_version, last_checked_at IS NOT NULL"
            " FROM catalog.connection WHERE id = %s",
            connection,
        )

    monkeypatch.setattr(source_tests, "_check", check)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE catalog.source SET connection_id = %s WHERE id = %s",
            (str(connection), str(source)),
        )
    await _test(org, admin, source)
    assert found() == ("ok", "lý do", "8.4", True)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE catalog.source SET scan_schemas = '{shop}' WHERE id = %s", (str(source),)
        )
    await _test(org, admin, source)
    assert _row(seed, source)[0] == "needs_fix"
    assert found() == ("ok", "lý do", "8.4", True)
