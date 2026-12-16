"""Connection tests requested by the catalog API.

The API records ``source.test_requested`` and returns 202; this handler opens the source with the
account at its OpenBao path, runs read-only checks one by one and writes the verdict back. One
check per kind of the driver registry (``CHECKS``); credentials are never stored, and a stored
reason is never a driver's own message.
"""

from __future__ import annotations

import contextlib
import datetime
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import asyncpg
import httpx
from sqlalchemy import select

from libs import source_drivers
from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import catalog
from libs.sql_guard import dialect_of
from services.worker_agent import source_meta
from services.worker_agent.events import Event, Handler
from services.worker_agent.query.secrets import SecretUnavailable
from services.worker_agent.questions import secrets

logger = logging.getLogger(__name__)

EVENT_TYPE = "source.test_requested"
ROLE = "svc_catalog"
TIMEOUT_SECONDS = 30
LOGIN = "Kết nối và đăng nhập"
PASSED = "connection, login, catalog and read-only checks passed"
FIX_REASON = "Tài khoản kết nối phải chỉ đọc (BR-14): thu hồi quyền ghi rồi kiểm tra lại."


@dataclass
class Outcome:
    """What one test found: whether the source may be used, why (a safe sentence), its version,
    and the checks one by one (catalog.source.last_test) with the statement that fixes a
    failed read-only check."""

    passed: bool
    reason: str
    version: str | None
    checks: list[dict[str, Any]] = field(default_factory=list)
    fix: dict[str, str] | None = None
    latency_ms: int | None = None

    def test(self) -> dict[str, Any]:
        return {"checks": self.checks, "fix": self.fix, "latency_ms": self.latency_ms}


def _item(key: str, title: str, ok: bool, detail: str, blocking: bool = True) -> dict[str, Any]:
    return {"key": key, "title": title, "ok": ok, "detail": detail, "blocking": blocking}


def _login_failed(reason: str) -> Outcome:
    return Outcome(False, reason, None, [_item("login", LOGIN, False, reason)])


def _catalog_failed(reason: str) -> Outcome:
    return Outcome(
        False,
        reason,
        None,
        [
            _item("login", LOGIN, True, "Đăng nhập được."),
            _item("catalog", "Đọc danh mục", False, reason),
        ],
    )


def _failure(exc: BaseException) -> str:
    """A reason safe to store: a DriverError names the engine and the error class, never the
    account or the SQL, and says what to change (a SQL Server verify mode); others only their
    class, as driver messages can carry user names, hosts or SQL."""
    if isinstance(exc, source_drivers.DriverError):
        return str(exc)
    return f"connection failed ({type(exc).__name__})"


def _verdict(
    checks: list[dict[str, Any]], fix_sql: str | None, readable: bool, version: str, latency: int
) -> Outcome:
    fix = {"reason": FIX_REASON, "sql": fix_sql} if fix_sql else None
    if fix:
        reason = "the source account has write privileges"
    elif not readable:
        reason = "the source account cannot SELECT any table"
    else:
        reason = PASSED
    passed = all(c["ok"] for c in checks if c["blocking"])
    return Outcome(passed, reason, version, checks, fix, latency)


def _standard_checks(
    *,
    latency: int,
    sslmode: str,
    tls: bool,
    catalog_detail: str,
    select_ok: bool,
    select_detail: str,
    read_only: bool,
    write_detail: str,
    version_detail: str,
) -> list[dict[str, Any]]:
    tls_detail = "Kết nối dùng TLS." if tls else f"Kết nối không dùng TLS (sslmode={sslmode})."
    return [
        _item("login", LOGIN, True, f"Đăng nhập được, {latency} ms."),
        # A source declared without TLS (sslmode disable) is the owner's choice: shown, not
        # blocking; one that asked for TLS and did not get it is refused.
        _item("tls", "Mã hoá TLS", tls, tls_detail, blocking=sslmode != "disable"),
        _item("catalog", "Đọc danh mục", True, catalog_detail),
        _item("select", "Quyền SELECT", select_ok, select_detail),
        _item("read_only", "Không có quyền ghi", read_only, write_detail),
        _item("version", "Phiên bản", True, version_detail),
    ]


def _write_detail(objects: list[str]) -> str:
    if not objects:
        return "Không có quyền ghi, tạo hay xoá."
    more = f" và {len(objects) - 5} mục khác" if len(objects) > 5 else ""
    return f"Tài khoản ghi hoặc tạo được trên {', '.join(objects[:5])}{more}."


# --- ClickHouse ----------------------------------------------------------------------------------


async def _clickhouse_sql(
    client: httpx.AsyncClient, url: str, database: str | None, sql: str, auth: tuple[str, str]
) -> httpx.Response:
    params = {"database": database} if database else None
    return await client.post(url, params=params, content=sql.encode(), auth=auth)


async def _check_clickhouse(source: catalog.Source, org_id: uuid.UUID) -> Outcome:
    """HTTP ping, a read, and a refused write: ClickHouse has no privilege view a read-only
    profile can query, so the write is tried on a probe database and dropped if it was made."""
    try:
        credentials = await secrets().read(org_id, source.secret_ref)
        url = source_drivers.clickhouse_url(source)
    except (SecretUnavailable, source_drivers.DriverError) as exc:
        return _login_failed(f"connection failed ({type(exc).__name__})")
    auth = (credentials.user, credentials.password)
    database = source.database_name or None
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, verify=True) as client:
            answer = await _clickhouse_sql(client, url, database, "SELECT version()", auth)
            if answer.status_code >= 400:
                return _login_failed("connection failed (HTTPStatusError)")
            version = answer.text.strip()[:80] or None
            created = await _clickhouse_sql(
                client, url, database, "CREATE DATABASE da_connector_probe", auth
            )
            if created.status_code < 400:
                with contextlib.suppress(httpx.HTTPError, OSError, TimeoutError):
                    await _clickhouse_sql(
                        client, url, database, "DROP DATABASE IF EXISTS da_connector_probe", auth
                    )
                passed, reason = False, "the source account has write privileges"
            else:
                read = await _clickhouse_sql(client, url, database, "SELECT 1", auth)
                passed = read.status_code < 400
                reason = PASSED if passed else "read-only check failed (HTTPStatusError)"
    except (httpx.HTTPError, OSError, TimeoutError) as exc:
        return _login_failed(f"connection failed ({type(exc).__name__})")
    checks = [
        _item("login", LOGIN, True, "Đăng nhập được."),
        _item("read_only", "Không có quyền ghi", passed, reason),
        _item("version", "Phiên bản", True, version or "không rõ"),
    ]
    return Outcome(passed, reason, version, checks)


# --- MySQL and SQL Server ------------------------------------------------------------------------

Run = source_meta.Run
Writes = tuple[list[str], str | None]  # what the account may change, the statements that stop it

MYSQL_WRITES = (
    "INSERT",
    "UPDATE",
    "DELETE",
    "CREATE",
    "DROP",
    "ALTER",
    "INDEX",
    "CREATE VIEW",
    "TRIGGER",
    "EVENT",
    "CREATE ROUTINE",
    "ALTER ROUTINE",
    "FILE",
    "SUPER",
)
_MYSQL_LISTED = ", ".join(f"'{p}'" for p in MYSQL_WRITES)
# These views list the current account's own grants only.
MYSQL_WRITES_SQL = (
    "SELECT 'global', GRANTEE, NULL, NULL, PRIVILEGE_TYPE FROM INFORMATION_SCHEMA.USER_PRIVILEGES"
    f" WHERE PRIVILEGE_TYPE IN ({_MYSQL_LISTED})"
    " UNION ALL SELECT 'schema', GRANTEE, TABLE_SCHEMA, NULL, PRIVILEGE_TYPE"
    f" FROM INFORMATION_SCHEMA.SCHEMA_PRIVILEGES WHERE PRIVILEGE_TYPE IN ({_MYSQL_LISTED})"
    " UNION ALL SELECT 'table', GRANTEE, TABLE_SCHEMA, TABLE_NAME, PRIVILEGE_TYPE"
    f" FROM INFORMATION_SCHEMA.TABLE_PRIVILEGES WHERE PRIVILEGE_TYPE IN ({_MYSQL_LISTED})"
)


def _backtick(name: str) -> str:
    return "`" + name.replace("`", "``") + "`"


def _bracket(name: str) -> str:
    return "[" + name.replace("]", "]]") + "]"


async def _mysql_tls(run: Run, sslmode: str) -> bool:
    # PyMySQL goes on in clear when the server offers no TLS, so the session is asked.
    _, rows = await run("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
    return bool(rows and rows[0][1])


async def _mysql_writes(run: Run, schemas: list[str]) -> Writes:
    _, rows = await run(MYSQL_WRITES_SQL)
    grants: dict[tuple[str, str, str, str], set[str]] = {}
    for level, grantee, schema, table, privilege in rows:
        key = (str(level), str(grantee), str(schema or ""), str(table or ""))
        grants.setdefault(key, set()).add(str(privilege))
    objects, statements = [], []
    for (level, grantee, schema, table), privileges in sorted(grants.items()):
        if level == "global":
            name, target = "mọi database", "*.*"
        elif level == "schema":
            name, target = f"{schema}.*", f"{_backtick(schema)}.*"
        else:
            name, target = f"{schema}.{table}", f"{_backtick(schema)}.{_backtick(table)}"
        objects.append(name)
        statements.append(f"REVOKE {', '.join(sorted(privileges))} ON {target} FROM {grantee};")
    return objects, "\n".join(statements) or None


async def _sqlserver_tls(run: Run, sslmode: str) -> bool:
    # FreeTDS with encryption=require does not open a session it cannot encrypt.
    return sslmode != "disable"


SQLSERVER_ROLES_SQL = (
    "SELECT USER_NAME(), SUSER_SNAME(), IS_SRVROLEMEMBER('sysadmin'), IS_ROLEMEMBER('db_owner'),"
    " IS_ROLEMEMBER('db_datawriter'), IS_ROLEMEMBER('db_ddladmin'),"
    " HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'CREATE TABLE')"
)


def _sqlserver_writable_sql(schemas: list[str]) -> str:
    perms = " OR ".join(
        "HAS_PERMS_BY_NAME(QUOTENAME(TABLE_SCHEMA) + '.' + QUOTENAME(TABLE_NAME), 'OBJECT',"
        f" '{p}') = 1"
        for p in ("INSERT", "UPDATE", "DELETE")
    )
    return (
        "SELECT TABLE_SCHEMA, TABLE_NAME FROM INFORMATION_SCHEMA.TABLES"
        f" WHERE TABLE_TYPE = 'BASE TABLE' AND TABLE_SCHEMA IN ({source_meta.in_list(schemas, 'tsql')})"
        f" AND ({perms}) ORDER BY 1, 2"
    )


async def _sqlserver_writes(run: Run, schemas: list[str]) -> Writes:
    """A role that writes is named first: revoking a table grant it covers would change nothing."""
    _, [[user, login, sysadmin, *roles, create_table]] = await run(SQLSERVER_ROLES_SQL)
    who = _bracket(str(user))
    objects, statements = [], []
    if sysadmin == 1:
        objects.append("vai trò sysadmin")
        statements.append(f"ALTER SERVER ROLE [sysadmin] DROP MEMBER {_bracket(str(login))};")
    for role, member in zip(("db_owner", "db_datawriter", "db_ddladmin"), roles, strict=True):
        if member == 1:
            objects.append(f"vai trò {role}")
            statements.append(f"ALTER ROLE [{role}] DROP MEMBER {who};")
    if not statements and create_table == 1:
        objects.append("quyền CREATE TABLE")
        statements.append(f"REVOKE CREATE TABLE FROM {who};")
    if not statements:
        _, tables = await run(_sqlserver_writable_sql(schemas))
        for schema, table in tables:
            objects.append(f"{schema}.{table}")
            statements.append(
                f"REVOKE INSERT, UPDATE, DELETE ON {_bracket(str(schema))}.{_bracket(str(table))}"
                f" FROM {who};"
            )
    return objects, "\n".join(statements) or None


@dataclass(frozen=True)
class _Probe:
    engine: str
    version_sql: str
    tls: Callable[[Run, str], Awaitable[bool]]
    writes: Callable[[Run, list[str]], Awaitable[Writes]]


PROBES = {
    "mysql": _Probe("MySQL", "SELECT VERSION()", _mysql_tls, _mysql_writes),
    "sqlserver": _Probe(
        "SQL Server",
        "SELECT CAST(SERVERPROPERTY('ProductVersion') AS nvarchar(128))",
        _sqlserver_tls,
        _sqlserver_writes,
    ),
}


async def _check_information_schema(source: catalog.Source, org_id: uuid.UUID) -> Outcome:
    """MySQL and SQL Server: PostgreSQL's checks, read from INFORMATION_SCHEMA and the engine's
    privilege views, through the executor's driver (its read-only transaction, timeout, TLS)."""
    probe = PROBES[source.kind]
    started = time.monotonic()
    try:
        sslmode = source_drivers.ssl_mode(source)
        credentials = await secrets().read(org_id, source.secret_ref)
        run = source_meta.driver_run(source, credentials.user, credentials.password)
        await run("SELECT 1")
    except (SecretUnavailable, source_drivers.DriverError) as exc:
        return _login_failed(_failure(exc))
    latency = int((time.monotonic() - started) * 1000)
    schemas = source_meta.schemas_of(source)
    listed = source_meta.in_list(schemas, dialect_of(source.kind))
    try:
        _, version_rows = await run(probe.version_sql)
        version = str(version_rows[0][0])
        tls = await probe.tls(run, sslmode)
        _, tables = await run(
            "SELECT TABLE_SCHEMA, TABLE_NAME FROM INFORMATION_SCHEMA.TABLES"
            f" WHERE TABLE_SCHEMA IN ({listed})"
        )
        selectable = await source_meta.can_select(source, schemas, run)
        written, fix_sql = await probe.writes(run, schemas)
    except source_drivers.DriverError as exc:
        return _catalog_failed(f"read-only check failed ({exc})")
    answers = [selectable(str(s), str(t)) for s, t in tables]
    readable, unknown = answers.count(True), answers.count(None)
    if readable:
        select_detail = f"SELECT được {readable} bảng."
    elif unknown:
        select_detail = (
            f"Chưa xác định được quyền SELECT trên {unknown} bảng; lần quét sẽ cho biết."
        )
    else:
        select_detail = "Không SELECT được bảng nào."
    checks = _standard_checks(
        latency=latency,
        sslmode=sslmode,
        tls=tls,
        catalog_detail=f"{len(tables)} bảng trong {', '.join(schemas)}.",
        select_ok=bool(readable or unknown),
        select_detail=select_detail,
        read_only=not written,
        write_detail=_write_detail(written),
        version_detail=f"{probe.engine} {version}",
    )
    return _verdict(checks, fix_sql, bool(readable or unknown), version, latency)


# --- PostgreSQL ----------------------------------------------------------------------------------

# The schemas a source's system keeps for itself: never what the account is checked on.
SYSTEM_SCHEMAS = ("pg_catalog", "information_schema", "pg_toast")
WRITE_PRIVILEGES = ("INSERT", "UPDATE", "DELETE", "TRUNCATE")


def _ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def revoke_sql(
    user: str, database: str, create_db: bool, create_schemas: list[str], write_schemas: list[str]
) -> str:
    """The statements that take the account's write privileges away (AC-04-01-03)."""
    who = _ident(user)
    lines = []
    if create_db:
        lines.append(f"REVOKE CREATE ON DATABASE {_ident(database)} FROM {who};")
    lines += [f"REVOKE CREATE ON SCHEMA {_ident(s)} FROM {who};" for s in create_schemas]
    lines += [
        f"REVOKE {', '.join(WRITE_PRIVILEGES)} ON ALL TABLES IN SCHEMA {_ident(s)} FROM {who};"
        for s in write_schemas
    ]
    return "\n".join(lines)


async def _check_postgres(source: catalog.Source, org_id: uuid.UUID) -> Outcome:
    started = time.monotonic()
    try:
        sslmode = source_drivers.ssl_mode(source)
        credentials = await secrets().read(org_id, source.secret_ref)
        conn = await asyncpg.connect(
            host=source.host,
            port=source.port or 5432,
            database=source.database_name,
            user=credentials.user,
            password=credentials.password,
            ssl=sslmode,
            timeout=TIMEOUT_SECONDS,
            statement_cache_size=0,
            server_settings={"application_name": "dataagent-connector-test"},
        )
    except (
        SecretUnavailable,
        source_drivers.DriverError,
        asyncpg.ClientConfigurationError,
        asyncpg.PostgresError,
        OSError,
        TimeoutError,
    ) as exc:
        return _login_failed(f"connection failed ({type(exc).__name__})")

    try:
        async with conn.transaction(readonly=True):
            await conn.fetchval("SELECT 1")
            latency = int((time.monotonic() - started) * 1000)
            version = str(await conn.fetchval("SELECT current_setting('server_version')"))
            user, database = await conn.fetchrow("SELECT current_user, current_database()")
            tls = bool(
                await conn.fetchval("SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()")
            )
            superuser = bool(
                await conn.fetchval("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")
            )
            can_create_db = bool(
                await conn.fetchval(
                    "SELECT has_database_privilege(current_user, current_database(), 'CREATE')"
                )
            )
            schemas = [
                r[0]
                for r in await conn.fetch(
                    "SELECT nspname FROM pg_namespace WHERE nspname <> ALL($1::text[])"
                    " AND nspname NOT LIKE 'pg_temp%' AND nspname NOT LIKE 'pg_toast%'"
                    " AND has_schema_privilege(current_user, oid, 'USAGE')",
                    list(SYSTEM_SCHEMAS),
                )
            ]
            create_schemas = [
                r[0]
                for r in await conn.fetch(
                    "SELECT nspname FROM pg_namespace WHERE nspname = ANY($1::text[])"
                    " AND has_schema_privilege(current_user, oid, 'CREATE') ORDER BY nspname",
                    schemas,
                )
            ]
            # A table the account may write in: INSERT, UPDATE, DELETE or TRUNCATE.
            writable = await conn.fetch(
                "SELECT n.nspname, c.relname FROM pg_class c"
                " JOIN pg_namespace n ON n.oid = c.relnamespace"
                " WHERE c.relkind IN ('r', 'p') AND n.nspname = ANY($1::text[])"
                " AND (has_table_privilege(c.oid, 'INSERT') OR has_table_privilege(c.oid, 'UPDATE')"
                " OR has_table_privilege(c.oid, 'DELETE') OR has_table_privilege(c.oid, 'TRUNCATE'))"
                " ORDER BY 1, 2",
                schemas,
            )
            readable = int(
                await conn.fetchval(
                    "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
                    " WHERE c.relkind IN ('r', 'p', 'v', 'm') AND n.nspname = ANY($1::text[])"
                    " AND has_table_privilege(c.oid, 'SELECT')",
                    schemas,
                )
                or 0
            )
            await conn.fetchval("SELECT 1 FROM information_schema.tables LIMIT 1")
    except (asyncpg.PostgresError, OSError, TimeoutError) as exc:
        return _catalog_failed(f"read-only check failed ({type(exc).__name__})")
    finally:
        await conn.close()

    write_schemas = sorted({r[0] for r in writable})
    read_only = not (superuser or can_create_db or create_schemas or writable)
    if superuser:
        write_detail = "Tài khoản là superuser: có mọi quyền ghi."
    elif writable:
        names = ", ".join(f"{r[0]}.{r[1]}" for r in writable[:5])
        more = f" và {len(writable) - 5} bảng khác" if len(writable) > 5 else ""
        write_detail = (
            f"Tài khoản ghi được (INSERT, UPDATE, DELETE hoặc TRUNCATE) vào {names}{more}."
        )
    elif can_create_db or create_schemas:
        write_detail = "Tài khoản tạo được đối tượng (CREATE) trong cơ sở dữ liệu hoặc schema."
    else:
        write_detail = "Không có quyền ghi, tạo hay xoá."
    fix_sql = None
    if not read_only:
        fix_sql = (
            "ALTER ROLE " + _ident(str(user)) + " NOSUPERUSER;"
            if superuser
            else revoke_sql(str(user), str(database), can_create_db, create_schemas, write_schemas)
        )
    checks = _standard_checks(
        latency=latency,
        sslmode=sslmode,
        tls=tls,
        catalog_detail=f"{len(schemas)} schema đọc được.",
        select_ok=readable > 0,
        select_detail=f"SELECT được {readable} bảng."
        if readable
        else "Không SELECT được bảng nào.",
        read_only=read_only,
        write_detail=write_detail,
        version_detail=f"PostgreSQL {version}",
    )
    return _verdict(checks, fix_sql, readable > 0, version, latency)


# --- dispatch ------------------------------------------------------------------------------------

Check = Callable[[catalog.Source, uuid.UUID], Awaitable[Outcome]]
# One check per kind of libs/source_drivers/registry.py (a unit test holds the two together).
CHECKS: dict[str, Check] = {
    "postgresql": _check_postgres,
    "clickhouse": _check_clickhouse,
    "mysql": _check_information_schema,
    "sqlserver": _check_information_schema,
}


async def _check(source: catalog.Source, org_id: uuid.UUID) -> Outcome:
    check = CHECKS.get(source.kind)
    if check is None:
        return _login_failed(f"connector {source.kind} is not wired yet")
    return await check(source, org_id)


async def test_source(event: Event) -> None:
    source_id = uuid.UUID(str(event.payload["source_id"]))
    actor = event.payload.get("requested_by")
    async with scoped_session(ROLE, event.org_id, actor) as session:
        source = await session.scalar(
            select(catalog.Source)
            .where(catalog.Source.id == source_id, catalog.Source.org_id == event.org_id)
            .with_for_update()
        )
        if source is None or source.status != "testing":
            return

    outcome = await _check(source, event.org_id)
    async with scoped_session(ROLE, event.org_id, actor) as session:
        source = await session.scalar(
            select(catalog.Source)
            .where(catalog.Source.id == source_id, catalog.Source.org_id == event.org_id)
            .with_for_update()
        )
        if source is None or source.status != "testing":
            return
        source.status = "active" if outcome.passed else "needs_fix"
        source.status_reason = outcome.reason
        source.db_version = outcome.version
        source.last_test = outcome.test()
        source.last_checked_at = datetime.datetime.now(datetime.UTC)
        if outcome.passed:
            await _first_scan(session, source, actor)


async def _first_scan(session: Any, source: catalog.Source, actor: Any) -> None:
    """A source that passes its first test is scanned at once (UC-04-01 step 6): a schema
    scan_run, trigger initial, as POST /v1/sources/{id}:scan makes. Only the first time: a
    source scanned before is rescanned on its schedule or by hand."""
    scanned = await session.scalar(
        select(catalog.ScanRun.id).where(catalog.ScanRun.source_id == source.id).limit(1)
    )
    if scanned is not None:
        return
    run = catalog.ScanRun(
        id=uuid7(), org_id=source.org_id, source_id=source.id, kind="schema", trigger="initial"
    )
    session.add(run)
    await session.flush()
    session.add(
        catalog.Outbox(
            id=uuid7(),
            org_id=source.org_id,
            aggregate_type="scan_run",
            aggregate_id=run.id,
            event_type="scan_run.created",
            payload={
                "scan_run_id": str(run.id),
                "source_id": str(source.id),
                "data_space_id": str(source.data_space_id),
                "kind": run.kind,
                "trigger": run.trigger,
                "tables": None,
                "requested_by": str(actor) if actor else None,
            },
        )
    )


HANDLERS: dict[str, Handler] = {EVENT_TYPE: test_source}
