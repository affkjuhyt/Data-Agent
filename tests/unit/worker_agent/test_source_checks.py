"""Connection tests per kind (worker_agent/source_tests.py): ClickHouse's login, read and refused
write; MySQL's and SQL Server's checks over a fake driver; every registry kind has a check."""

from __future__ import annotations

import socket
import ssl
import uuid
from types import SimpleNamespace
from typing import Any

import asyncpg
import httpx
import pytest

from libs import source_drivers
from libs.source_drivers import registry
from services.worker_agent import questions, source_meta, source_tests
from services.worker_agent.query.secrets import StaticReader

pytestmark = [pytest.mark.unit]

ORG = uuid.uuid4()
REF = f"secret/tenants/{ORG}/sources/play"


def _source(kind: str = "clickhouse", **options: Any) -> SimpleNamespace:
    return SimpleNamespace(
        kind=kind,
        host="play.clickhouse.com" if kind == "clickhouse" else "db.noibo",
        port=443,
        database_name="blogs" if kind == "clickhouse" else "shop",
        secret_ref=REF,
        conn_options=options or None,
        scan_schemas=None,
        query_timeout_s=30,
    )


@pytest.fixture(autouse=True)
def _account():
    previous = questions._secrets
    questions._secrets = StaticReader({REF: {"user": "explorer", "password": ""}})
    yield
    questions._secrets = previous


def test_every_registry_kind_has_a_connection_check() -> None:
    assert set(registry.REGISTRY) <= set(source_tests.CHECKS)


# --- ClickHouse ----------------------------------------------------------------------------------


async def test_https_playground_with_an_empty_password_passes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []

    async def _sql(
        client: httpx.AsyncClient, url: str, database: str | None, sql: str, auth: tuple[str, str]
    ) -> httpx.Response:
        assert auth == ("explorer", "")
        assert url.startswith("https://play.clickhouse.com") and database == "blogs"
        seen.append(sql)
        if sql.startswith("CREATE"):
            return httpx.Response(500, text="readonly")
        if sql.startswith("SELECT version"):
            return httpx.Response(200, text="26.10.1.2435\n")
        return httpx.Response(200, text="1\n")

    monkeypatch.setattr(source_tests, "_clickhouse_sql", _sql)
    outcome = await source_tests._check_clickhouse(_source(), ORG)  # type: ignore[arg-type]
    assert outcome.passed is True
    assert outcome.reason == source_tests.PASSED
    assert outcome.version == "26.10.1.2435"
    assert any(sql.startswith("CREATE DATABASE") for sql in seen)


async def test_a_writable_clickhouse_account_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _sql(
        client: httpx.AsyncClient, url: str, database: str | None, sql: str, auth: tuple[str, str]
    ) -> httpx.Response:
        return httpx.Response(200, text="26.9\n" if sql.startswith("SELECT version") else "ok\n")

    monkeypatch.setattr(source_tests, "_clickhouse_sql", _sql)
    outcome = await source_tests._check_clickhouse(_source(), ORG)  # type: ignore[arg-type]
    assert outcome.passed is False
    assert outcome.reason == source_tests.WRITES
    assert outcome.version == "26.9"


async def test_a_redirect_is_not_an_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _sql(
        client: httpx.AsyncClient, url: str, database: str | None, sql: str, auth: tuple[str, str]
    ) -> httpx.Response:
        return httpx.Response(302, headers={"location": "/play"})

    monkeypatch.setattr(source_tests, "_clickhouse_sql", _sql)
    outcome = await source_tests._check_clickhouse(_source(), ORG)  # type: ignore[arg-type]
    assert outcome.passed is False and outcome.checks[0]["key"] == "login"


@pytest.mark.parametrize(
    "host", ["play.clickhouse.com/evil", "user:pw@evil.example", "evil.example?x=1", "a b", ""]
)
async def test_a_host_that_would_retarget_the_request_is_refused(host: str) -> None:
    source = _source()
    source.host = host
    with pytest.raises(source_drivers.DriverError):
        source_drivers.clickhouse_url(source)
    outcome = await source_tests._check_clickhouse(source, ORG)  # type: ignore[arg-type]
    assert outcome.passed is False and outcome.checks[0]["key"] == "login"


@pytest.mark.parametrize(
    ("options", "url"),
    [
        ({}, "https://play.clickhouse.com/"),
        ({"sslmode": "verify-full"}, "https://play.clickhouse.com/"),
        ({"sslmode": "disable"}, "http://play.clickhouse.com:443/"),
    ],
)
def test_clickhouse_is_https_unless_the_source_says_disable(
    options: dict[str, str], url: str
) -> None:
    assert source_drivers.clickhouse_url(_source(**options)) == url


# --- MySQL and SQL Server over a fake driver -----------------------------------------------------


def _fake(monkeypatch: pytest.MonkeyPatch, answers: dict[str, list[list[Any]]]) -> list[str]:
    """driver_run answering each SQL by the first key it contains; the SQL sent, in order."""
    sent: list[str] = []

    def driver_run(source: Any, user: str, password: str) -> source_meta.Run:
        async def run(sql: str) -> tuple[list[dict[str, str]], list[list[Any]]]:
            sent.append(sql)
            for key, rows in answers.items():
                if key in sql:
                    return [], rows
            if sql == "SELECT 1":
                return [], [[1]]
            raise AssertionError(f"unexpected SQL: {sql}")

        return run

    monkeypatch.setattr(source_meta, "driver_run", driver_run)
    return sent


def _mysql(
    *, writes: list[list[Any]] | None = None, cipher: str = "TLS_AES_256_GCM_SHA384"
) -> dict[str, list[list[Any]]]:
    return {
        source_tests.MYSQL_WRITES_SQL: writes or [],
        "VERSION()": [["8.4.3"]],
        "Ssl_cipher": [["Ssl_cipher", cipher]],
        "'global', NULL, NULL": [["schema", "shop", None]],  # can_select: SELECT on shop.*
        "INFORMATION_SCHEMA.TABLES": [["shop", "customers"], ["shop", "orders"]],
    }


def _checks(outcome: source_tests.Outcome) -> dict[str, dict[str, Any]]:
    return {c["key"]: c for c in outcome.checks}


async def test_a_read_only_mysql_account_passes_every_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake(monkeypatch, _mysql())
    outcome = await source_tests._check_information_schema(_source("mysql"), ORG)  # type: ignore[arg-type]
    checks = _checks(outcome)
    assert outcome.passed is True and outcome.reason == source_tests.PASSED
    assert set(checks) == {"login", "tls", "catalog", "select", "read_only", "version"}
    assert all(c["ok"] for c in checks.values()) and outcome.fix is None
    assert checks["select"]["detail"] == "SELECT được 2 bảng."
    assert checks["version"]["detail"] == "MySQL 8.4.3" and outcome.version == "8.4.3"


async def test_a_mysql_account_that_may_insert_is_refused_with_the_revoke_statement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    writes = [
        ["schema", "'reader'@'%'", "shop", None, "INSERT"],
        ["schema", "'reader'@'%'", "shop", None, "DELETE"],
        ["table", "'reader'@'%'", "crm", "lead", "UPDATE"],
    ]
    _fake(monkeypatch, _mysql(writes=writes))
    outcome = await source_tests._check_information_schema(_source("mysql"), ORG)  # type: ignore[arg-type]
    assert outcome.passed is False
    assert outcome.reason == source_tests.WRITES
    read_only = _checks(outcome)["read_only"]
    assert read_only["ok"] is False and "shop.*" in read_only["detail"]
    assert outcome.fix is not None
    assert outcome.fix["sql"].splitlines() == [
        "REVOKE DELETE, INSERT ON `shop`.* FROM 'reader'@'%';",
        "REVOKE UPDATE ON `crm`.`lead` FROM 'reader'@'%';",
    ]


@pytest.mark.parametrize(("sslmode", "blocks"), [("require", True), ("disable", False)])
async def test_mysql_without_tls_blocks_only_when_tls_was_asked_for(
    monkeypatch: pytest.MonkeyPatch, sslmode: str, blocks: bool
) -> None:
    _fake(monkeypatch, _mysql(cipher=""))
    source = _source("mysql", sslmode=sslmode)
    outcome = await source_tests._check_information_schema(source, ORG)  # type: ignore[arg-type]
    tls = _checks(outcome)["tls"]
    assert tls["ok"] is False and tls["blocking"] is blocks
    assert outcome.passed is (not blocks)


def _sqlserver(roles: list[Any], writable: list[list[Any]] | None = None) -> dict[str, Any]:
    return {
        "SERVERPROPERTY": [["16.0.4135.4"]],
        source_tests.SQLSERVER_ROLES_SQL: [["reader", "reader_login", *roles]],
        "'OBJECT', 'INSERT')": writable or [],
        "'SELECT')": [["dbo", "orders", 1]],  # can_select
        "INFORMATION_SCHEMA.TABLES": [["dbo", "orders"]],
    }


async def test_a_db_datareader_login_passes_on_sql_server(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake(monkeypatch, _sqlserver([0, 0, 0, 0, 0]))
    source = _source("sqlserver", sslmode="require")
    outcome = await source_tests._check_information_schema(source, ORG)  # type: ignore[arg-type]
    checks = _checks(outcome)
    assert outcome.passed is True, outcome.checks
    assert checks["tls"]["ok"] and checks["version"]["detail"] == "SQL Server 16.0.4135.4"


async def test_a_db_datawriter_login_is_refused_with_the_role_to_drop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent = _fake(monkeypatch, _sqlserver([0, 0, 1, 0, 1]))
    source = _source("sqlserver", sslmode="require")
    outcome = await source_tests._check_information_schema(source, ORG)  # type: ignore[arg-type]
    assert outcome.passed is False and outcome.fix is not None
    assert outcome.fix["sql"] == "ALTER ROLE [db_datawriter] DROP MEMBER [reader];"
    # A role covers the tables: their grants are not listed one by one.
    assert not any("'OBJECT', 'INSERT'" in sql for sql in sent)


async def test_a_table_grant_on_sql_server_is_revoked_table_by_table(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake(monkeypatch, _sqlserver([0, 0, 0, 0, 0], writable=[["dbo", "orders"]]))
    source = _source("sqlserver", sslmode="require")
    outcome = await source_tests._check_information_schema(source, ORG)  # type: ignore[arg-type]
    assert outcome.fix is not None
    assert outcome.fix["sql"] == "REVOKE INSERT, UPDATE, DELETE ON [dbo].[orders] FROM [reader];"


async def test_sql_server_is_judged_on_every_schema_until_the_source_chooses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A write grant outside dbo was not seen, and the person may choose that schema next."""
    answers = {
        "SELECT DISTINCT TABLE_SCHEMA": [["sales"], ["dbo"]],
        **_sqlserver([0, 0, 0, 0, 0]),
        "'SELECT')": [["dbo", "orders", 1], ["sales", "deals", 1], ["sales", "pay", 0]],
        "INFORMATION_SCHEMA.TABLES": [["dbo", "orders"], ["sales", "deals"], ["sales", "pay"]],
    }
    sent = _fake(monkeypatch, answers)
    source = _source("sqlserver", sslmode="require")
    outcome = await source_tests._check_information_schema(source, ORG)  # type: ignore[arg-type]
    writes = next(sql for sql in sent if "'OBJECT', 'INSERT')" in sql)
    assert "'dbo', 'sales'" in writes
    # Only tables the account reads are counted.
    assert outcome.test()["schemas"] == [
        {"name": "dbo", "tables": 1},
        {"name": "sales", "tables": 1},
    ]

    sent.clear()
    source.scan_schemas = ["sales"]
    await source_tests._check_information_schema(source, ORG)  # type: ignore[arg-type]
    writes = next(sql for sql in sent if "'OBJECT', 'INSERT')" in sql)
    assert "'sales'" in writes and "'dbo'" not in writes


async def test_sql_server_with_a_verify_mode_says_what_to_set() -> None:
    # The real driver refuses before it connects; its reason names the fix, not the account.
    outcome = await source_tests._check_information_schema(_source("sqlserver"), ORG)  # type: ignore[arg-type]
    assert outcome.passed is False
    assert "set conn_options.sslmode to require or disable" in outcome.reason
    assert "explorer" not in outcome.reason


@pytest.mark.parametrize(
    ("error", "said"),
    [
        (ssl.SSLCertVerificationError("certificate verify failed"), source_tests.TLS_UNVERIFIED),
        # PyMySQL wraps the certificate failure in its OperationalError.
        (
            OSError(2003, "[SSL: CERTIFICATE_VERIFY_FAILED] self-signed"),
            source_tests.TLS_UNVERIFIED,
        ),
        (ConnectionError('server at "db:5432" rejected SSL upgrade'), source_tests.TLS_REFUSED),
        (TimeoutError(), "Không kết nối được (TimeoutError)."),
    ],
)
def test_a_tls_failure_is_said_in_words_not_a_driver_class(error: Exception, said: str) -> None:
    assert source_tests._unreachable(error) == said


def _caused(error: Exception, by: Exception | None = None) -> Exception:
    error.__cause__ = by
    return error


@pytest.mark.parametrize(
    ("kind", "error", "said"),
    [
        ("mysql", OSError(1045, "Access denied for 'explorer'"), source_tests.WRONG_ACCOUNT),
        ("mysql", OSError(1044, "Access denied to 'shop'"), source_tests.WRONG_DATABASE),
        (
            "mysql",
            _caused(OSError(2003, "Can't connect"), socket.gaierror(-2, "unknown")),
            source_tests.UNKNOWN_HOST,
        ),
        (
            "mysql",
            _caused(OSError(2003, "Can't connect"), ConnectionRefusedError(111, "refused")),
            source_tests.NO_ANSWER,
        ),
        # pymssql gives 18456 for both: it is the number of an earlier failure.
        (
            "sqlserver",
            Exception((18456, b"DB-Lib error message 20009, severity 9")),
            source_tests.NO_ANSWER,
        ),
        (
            "sqlserver",
            Exception("Connection to the database failed for an unknown reason."),
            source_tests.NO_ANSWER,
        ),
        (
            "sqlserver",
            Exception((18456, b"Login failed for 'explorer'.DB-Lib error message 20018")),
            source_tests.LOGIN_REFUSED,
        ),
        (
            "mysql",
            OSError(2003, "[SSL: CERTIFICATE_VERIFY_FAILED] self-signed"),
            source_tests.TLS_UNVERIFIED,
        ),
        ("mysql", ValueError("explorer"), "Không kết nối được (ValueError)."),
    ],
)
async def test_a_failed_login_says_what_to_check(
    monkeypatch: pytest.MonkeyPatch, kind: str, error: Exception, said: str
) -> None:
    async def refuse(*_: Any) -> Any:
        raise source_drivers.DriverError(f"{kind} query failed") from error

    monkeypatch.setattr(source_meta, "driver_run", lambda *_: refuse)
    outcome = await source_tests._check_information_schema(_source(kind), ORG)  # type: ignore[arg-type]
    assert (outcome.passed, outcome.reason) == (False, said)


@pytest.mark.parametrize(
    ("error", "said"),
    [
        (asyncpg.InvalidPasswordError("for user explorer"), source_tests.WRONG_ACCOUNT),
        (asyncpg.InvalidCatalogNameError("shop"), source_tests.WRONG_DATABASE),
        (TimeoutError(), source_tests.NO_ANSWER),
    ],
)
def test_a_postgresql_login_failure_is_said_the_same_way(error: Exception, said: str) -> None:
    assert source_tests._login_reason(error) == said
