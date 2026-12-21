"""Connection tests requested by the catalog API, of a source or of a connection.

The API records ``source.test_requested`` or ``connection.test_requested`` and returns 202; the
handler opens it with the account at its OpenBao path, runs read-only checks one by one and writes
the verdict back. One check per kind of the driver registry (``CHECKS``); credentials are never
stored, and a stored reason is never a driver's own message.
"""

from __future__ import annotations

import contextlib
import datetime
import logging
import socket
import ssl
import time
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import asyncpg
import httpx
from sqlalchemy import select
from sqlglot import exp

from libs import source_drivers
from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import catalog
from libs.dataagent_db.outbox_relay import Event, Handler
from libs.source_drivers import registry
from libs.sql_guard import dialect_of
from services.worker_agent import source_meta
from services.worker_agent.query.secrets import SecretUnavailable
from services.worker_agent.questions import secrets

logger = logging.getLogger(__name__)

EVENT_TYPE = "source.test_requested"
CONNECTION_EVENT_TYPE = "connection.test_requested"
# Not in use, so a test that comes late leaves it as it is.
UNTESTED = ("paused", "archived")
ROLE = "svc_catalog"
TIMEOUT_SECONDS = 30
LOGIN = "Kết nối và đăng nhập"
PASSED = "Kết nối được, tài khoản chỉ đọc."
WRITES = "Tài khoản nguồn có quyền ghi."
READ_ONLY = "Không có quyền ghi, tạo hay xoá."
TLS_UNVERIFIED = (
    "Chứng chỉ TLS của nguồn không xác minh được. Kiểm tra chứng chỉ hoặc chọn chế độ TLS khác."
)
TLS_REFUSED = "Nguồn không bật TLS. Bật TLS trên máy chủ, hoặc chọn Tắt nếu nguồn ở mạng nội bộ."
WRONG_ACCOUNT = (
    "Sai tài khoản hoặc mật khẩu, hoặc tài khoản không được đăng nhập từ máy của Data Agent."
)
WRONG_DATABASE = "Không mở được cơ sở dữ liệu: sai tên, hoặc tài khoản chưa được cấp quyền vào."
LOGIN_REFUSED = "Máy chủ từ chối đăng nhập: kiểm tra tài khoản, mật khẩu và tên cơ sở dữ liệu."
UNKNOWN_HOST = "Không tìm thấy máy chủ: kiểm tra lại tên máy chủ."
NO_ANSWER = "Không tới được máy chủ: kiểm tra địa chỉ, cổng và tường lửa."
NO_SECRET = "Chưa đọc được tài khoản đã lưu. Thử lại, hoặc nhập lại tài khoản và mật khẩu."
# MySQL error numbers, PostgreSQL SQLSTATEs and ClickHouse exception codes.
LOGIN_ERRORS: dict[Any, str] = {
    **dict.fromkeys((1045, 1698, "28P01", "28000", "192", "193", "194", "516"), WRONG_ACCOUNT),
    **dict.fromkeys((1044, 1049, "3D000", "81"), WRONG_DATABASE),
}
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
    # The schemas the account reads tables in ({name, tables}); None: the kind has none to choose.
    schemas: list[dict[str, Any]] | None = None

    def test(self) -> dict[str, Any]:
        found = {} if self.schemas is None else {"schemas": self.schemas}
        return {"checks": self.checks, "fix": self.fix, "latency_ms": self.latency_ms, **found}


def _item(key: str, title: str, ok: bool, detail: str, blocking: bool = True) -> dict[str, Any]:
    return {"key": key, "title": title, "ok": ok, "detail": detail, "blocking": blocking}


def _unreachable(exc: BaseException | str) -> str:
    # Drivers word a TLS failure each their own way (PyMySQL wraps it in OperationalError).
    text = str(exc)
    if isinstance(exc, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in text:
        return TLS_UNVERIFIED
    if "rejected SSL upgrade" in text or "doesn't support SSL" in text:
        return TLS_REFUSED
    return f"Không kết nối được ({exc if isinstance(exc, str) else type(exc).__name__})."


def _known(error: BaseException) -> str | None:
    if isinstance(error, SecretUnavailable):
        return NO_SECRET
    if isinstance(error, socket.gaierror):
        return UNKNOWN_HOST
    if isinstance(error, ConnectionError | TimeoutError | httpx.TransportError):
        return NO_ANSWER
    # pymssql keeps the number of an earlier failure (18456), so its text is read. It has no reason
    # for a host it cannot resolve, and one for a wrong password and a wrong database.
    text = str(error)
    if "DB-Lib error message 20009" in text or "failed for an unknown reason" in text:
        return NO_ANSWER
    if "DB-Lib error message 20018" in text:
        return LOGIN_REFUSED
    code = getattr(error, "sqlstate", None) or next(iter(error.args), None)
    return LOGIN_ERRORS.get(code) if isinstance(code, int | str) else None


def _login_reason(exc: BaseException) -> str:
    """Why the login failed, for the person who fills the form: never a driver's own words, which
    may name the account."""
    cause = exc.__cause__ if isinstance(exc, source_drivers.DriverError) else exc
    if cause is None:
        return str(exc)  # our own refusal: it names what to change
    said = _unreachable(cause)
    if said in (TLS_UNVERIFIED, TLS_REFUSED):
        return said
    chain: list[BaseException] = []
    error: BaseException | None = cause
    while error is not None and error not in chain:
        chain.append(error)
        error = error.__cause__ or error.__context__
    # The innermost knows most: PyMySQL has one number for an unknown host and a closed port.
    return next(filter(None, map(_known, reversed(chain))), said)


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


def _quote(name: str, kind: str) -> str:
    return exp.to_identifier(name, quoted=True).sql(dialect=dialect_of(kind))


def _schema_list(tables: Mapping[str, int]) -> list[dict[str, Any]]:
    return [{"name": name, "tables": count} for name, count in sorted(tables.items())]


def _verdict(
    *,
    latency: int,
    sslmode: str,
    tls: bool,
    catalog_detail: str,
    readable: int,
    unknown: int,
    write_detail: str,
    fix_sql: str | None,
    engine: str,
    version: str,
    schemas: list[dict[str, Any]] | None = None,
) -> Outcome:
    """The six checks every SQL engine reports, and the verdict: a fix means a write privilege."""
    if readable:
        select_detail = f"SELECT được {readable} bảng."
    elif unknown:
        select_detail = (
            f"Chưa xác định được quyền SELECT trên {unknown} bảng; lần quét sẽ cho biết."
        )
    else:
        select_detail = "Không SELECT được bảng nào."
    tls_detail = "Kết nối dùng TLS." if tls else f"Kết nối không dùng TLS (sslmode={sslmode})."
    checks = [
        _item("login", LOGIN, True, f"Đăng nhập được, {latency} ms."),
        # A source declared without TLS (sslmode disable) is the owner's choice: shown, not
        # blocking; one that asked for TLS and did not get it is refused.
        _item("tls", "Mã hoá TLS", tls, tls_detail, blocking=sslmode != "disable"),
        _item("catalog", "Đọc danh mục", True, catalog_detail),
        _item("select", "Quyền SELECT", bool(readable or unknown), select_detail),
        _item("read_only", "Không có quyền ghi", fix_sql is None, write_detail),
        _item("version", "Phiên bản", True, f"{engine} {version}"),
    ]
    fix = {"reason": FIX_REASON, "sql": fix_sql} if fix_sql else None
    if fix:
        reason = WRITES
    elif not (readable or unknown):
        reason = "Tài khoản nguồn không SELECT được bảng nào."
    else:
        reason = PASSED
    passed = all(c["ok"] for c in checks if c["blocking"])
    return Outcome(passed, reason, version, checks, fix, latency, schemas)


# --- ClickHouse ----------------------------------------------------------------------------------


async def _clickhouse_sql(
    client: httpx.AsyncClient, url: str, database: str | None, sql: str, auth: tuple[str, str]
) -> httpx.Response:
    # Always a query string: ClickHouse's own playground redirects a bare POST to its web page.
    params = {"default_format": "TabSeparated", **({"database": database} if database else {})}
    return await client.post(url, params=params, content=sql.encode(), auth=auth)


async def _check_clickhouse(source: catalog.Source, org_id: uuid.UUID) -> Outcome:
    """HTTP ping, a read, and a refused write: ClickHouse has no privilege view a read-only
    profile can query, so the write is tried on a probe database and dropped if it was made."""
    try:
        credentials = await secrets().read(org_id, source.secret_ref)
        url = source_drivers.clickhouse_url(source)
    except (SecretUnavailable, source_drivers.DriverError) as exc:
        return _login_failed(_login_reason(exc))
    auth = (credentials.user, credentials.password)
    database = source.database_name or None
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, verify=True) as client:
            answer = await _clickhouse_sql(client, url, database, "SELECT version()", auth)
            # Only a 2xx is an answer: a redirect (a proxy, a web page) is not.
            if not answer.is_success:
                code = answer.headers.get("X-ClickHouse-Exception-Code")
                return _login_failed(LOGIN_ERRORS.get(code) or _unreachable("HTTPStatusError"))
            version = answer.text.strip()[:80] or None
            created = await _clickhouse_sql(
                client, url, database, "CREATE DATABASE da_connector_probe", auth
            )
            if created.is_success:
                with contextlib.suppress(httpx.HTTPError, OSError, TimeoutError):
                    await _clickhouse_sql(
                        client, url, database, "DROP DATABASE IF EXISTS da_connector_probe", auth
                    )
                passed, reason = False, WRITES
            else:
                read = await _clickhouse_sql(client, url, database, "SELECT 1", auth)
                passed = read.is_success
                reason = PASSED if passed else "Không kiểm tra được quyền (HTTPStatusError)."
    except (httpx.HTTPError, OSError, TimeoutError) as exc:
        return _login_failed(_login_reason(exc))
    checks = [
        _item("login", LOGIN, True, "Đăng nhập được."),
        _item("read_only", "Không có quyền ghi", passed, READ_ONLY if passed else reason),
        _item("version", "Phiên bản", True, version or "không rõ"),
    ]
    return Outcome(passed, reason, version, checks)


# --- MySQL and SQL Server ------------------------------------------------------------------------

_MYSQL_WRITES = ", ".join(
    f"'{p}'"
    for p in "INSERT,UPDATE,DELETE,CREATE,DROP,ALTER,INDEX,CREATE VIEW,TRIGGER,EVENT,CREATE ROUTINE,"
    "ALTER ROUTINE,FILE,SUPER".split(",")
)
# The account's own grants only: an account that may read mysql.* sees every account's rows.
# CURRENT_USER() is user@host, GRANTEE is 'user'@'host'; the host never holds an @.
_MYSQL_ME = (
    "CONCAT('''', LEFT(CURRENT_USER(), CHAR_LENGTH(CURRENT_USER())"
    " - CHAR_LENGTH(SUBSTRING_INDEX(CURRENT_USER(), '@', -1)) - 1),"
    " '''@''', SUBSTRING_INDEX(CURRENT_USER(), '@', -1), '''')"
)
_MYSQL_MINE = f"PRIVILEGE_TYPE IN ({_MYSQL_WRITES}) AND GRANTEE = {_MYSQL_ME}"
MYSQL_WRITES_SQL = (
    "SELECT 'global', GRANTEE, NULL, NULL, PRIVILEGE_TYPE FROM INFORMATION_SCHEMA.USER_PRIVILEGES"
    f" WHERE {_MYSQL_MINE}"
    " UNION ALL SELECT 'schema', GRANTEE, TABLE_SCHEMA, NULL, PRIVILEGE_TYPE"
    f" FROM INFORMATION_SCHEMA.SCHEMA_PRIVILEGES WHERE {_MYSQL_MINE}"
    " UNION ALL SELECT 'table', GRANTEE, TABLE_SCHEMA, TABLE_NAME, PRIVILEGE_TYPE"
    f" FROM INFORMATION_SCHEMA.TABLE_PRIVILEGES WHERE {_MYSQL_MINE}"
)
SQLSERVER_ROLES_SQL = (
    "SELECT USER_NAME(), SUSER_SNAME(), IS_SRVROLEMEMBER('sysadmin'), IS_ROLEMEMBER('db_owner'),"
    " IS_ROLEMEMBER('db_datawriter'), IS_ROLEMEMBER('db_ddladmin'),"
    " HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'CREATE TABLE')"
)
Writes = tuple[list[str], str | None]  # what the account may change, the statements that stop it


async def _mysql_writes(run: source_meta.Run, schemas: list[str]) -> Writes:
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
            name, target = f"{schema}.*", f"{_quote(schema, 'mysql')}.*"
        else:
            name, target = (
                f"{schema}.{table}",
                f"{_quote(schema, 'mysql')}.{_quote(table, 'mysql')}",
            )
        objects.append(name)
        statements.append(f"REVOKE {', '.join(sorted(privileges))} ON {target} FROM {grantee};")
    return objects, "\n".join(statements) or None


async def _sqlserver_writes(run: source_meta.Run, schemas: list[str]) -> Writes:
    """A role that writes is named first: revoking a table grant it covers would change nothing."""
    _, [[user, login, sysadmin, *roles, create_table]] = await run(SQLSERVER_ROLES_SQL)
    who = _quote(str(user), "sqlserver")
    objects, statements = [], []
    if sysadmin == 1:
        objects.append("vai trò sysadmin")
        statements.append(
            f"ALTER SERVER ROLE [sysadmin] DROP MEMBER {_quote(str(login), 'sqlserver')};"
        )
    for role, member in zip(("db_owner", "db_datawriter", "db_ddladmin"), roles, strict=True):
        if member == 1:
            objects.append(f"vai trò {role}")
            statements.append(f"ALTER ROLE [{role}] DROP MEMBER {who};")
    if not statements and create_table == 1:
        objects.append("quyền CREATE TABLE")
        statements.append(f"REVOKE CREATE TABLE FROM {who};")
    if not statements:
        writable = " OR ".join(
            "HAS_PERMS_BY_NAME(QUOTENAME(TABLE_SCHEMA) + '.' + QUOTENAME(TABLE_NAME), 'OBJECT',"
            f" '{p}') = 1"
            for p in ("INSERT", "UPDATE", "DELETE")
        )
        _, tables = await run(
            "SELECT TABLE_SCHEMA, TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_TYPE ="
            f" 'BASE TABLE' AND TABLE_SCHEMA IN ({source_meta.in_list(schemas, 'tsql')})"
            f" AND ({writable}) ORDER BY 1, 2"
        )
        for schema, table in tables:
            objects.append(f"{schema}.{table}")
            statements.append(
                f"REVOKE INSERT, UPDATE, DELETE ON {_quote(str(schema), 'sqlserver')}."
                f"{_quote(str(table), 'sqlserver')} FROM {who};"
            )
    return objects, "\n".join(statements) or None


# The engine's version query and the account's write privileges, per kind.
PROBES: dict[str, tuple[str, Callable[[source_meta.Run, list[str]], Awaitable[Writes]]]] = {
    "mysql": ("SELECT VERSION()", _mysql_writes),
    "sqlserver": (
        "SELECT CAST(SERVERPROPERTY('ProductVersion') AS nvarchar(128))",
        _sqlserver_writes,
    ),
}


async def _check_information_schema(source: catalog.Source, org_id: uuid.UUID) -> Outcome:
    """MySQL and SQL Server: PostgreSQL's checks, read from INFORMATION_SCHEMA and the engine's
    privilege views, through the executor's driver (its read-only transaction, timeout, TLS)."""
    version_sql, writes = PROBES[source.kind]
    started = time.monotonic()
    try:
        sslmode = source_drivers.ssl_mode(source)
        credentials = await secrets().read(org_id, source.secret_ref)
        run = source_meta.driver_run(source, credentials.user, credentials.password)
        await run("SELECT 1")
    except (SecretUnavailable, source_drivers.DriverError) as exc:
        return _login_failed(_login_reason(exc))
    latency = int((time.monotonic() - started) * 1000)
    chooses_schemas = registry.driver(source.kind).schemas
    schemas = source_meta.schemas_of(source)
    try:
        if chooses_schemas and not source.scan_schemas:
            # None chosen yet: judged on every schema the account sees, as PostgreSQL is.
            _, seen = await run("SELECT DISTINCT TABLE_SCHEMA FROM INFORMATION_SCHEMA.TABLES")
            schemas = sorted(str(row[0]) for row in seen) or schemas
        version = str((await run(version_sql))[1][0][0])
        if source.kind == "mysql":
            # PyMySQL goes on in clear when the server offers no TLS, so the session is asked.
            _, cipher = await run("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
            tls = bool(cipher and cipher[0][1])
        else:
            # FreeTDS with encryption=require does not open a session it cannot encrypt.
            tls = sslmode != "disable"
        _, tables = await run(
            "SELECT TABLE_SCHEMA, TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA IN"
            f" ({source_meta.in_list(schemas, dialect_of(source.kind))})"
        )
        selectable = await source_meta.can_select(source, schemas, run)
        written, fix_sql = await writes(run, schemas)
    except source_drivers.DriverError as exc:
        return _catalog_failed(
            f"Không kiểm tra được quyền ({type(exc.__cause__ or exc).__name__})."
        )
    answers = [selectable(str(s), str(t)) for s, t in tables]
    readable = Counter(
        str(s) for (s, _), answer in zip(tables, answers, strict=True) if answer is not False
    )
    more = f" và {len(written) - 5} mục khác" if len(written) > 5 else ""
    return _verdict(
        latency=latency,
        sslmode=sslmode,
        tls=tls,
        catalog_detail=f"{len(tables)} bảng trong {', '.join(schemas[:5])}"
        + (f" và {len(schemas) - 5} schema khác." if len(schemas) > 5 else "."),
        readable=answers.count(True),
        unknown=answers.count(None),
        write_detail=f"Tài khoản ghi hoặc tạo được trên {', '.join(written[:5])}{more}."
        if written
        else READ_ONLY,
        fix_sql=fix_sql,
        engine=registry.driver(source.kind).name,
        version=version,
        schemas=_schema_list(readable) if chooses_schemas else None,
    )


# --- PostgreSQL ----------------------------------------------------------------------------------

# The schemas a source's system keeps for itself: never what the account is checked on.
SYSTEM_SCHEMAS = ("pg_catalog", "information_schema", "pg_toast")
WRITE_PRIVILEGES = ("INSERT", "UPDATE", "DELETE", "TRUNCATE")


def revoke_sql(
    user: str, database: str, create_db: bool, create_schemas: list[str], write_schemas: list[str]
) -> str:
    """The statements that take the account's write privileges away (AC-04-01-03)."""
    who = _quote(user, "postgresql")
    lines = []
    if create_db:
        lines.append(f"REVOKE CREATE ON DATABASE {_quote(database, 'postgresql')} FROM {who};")
    lines += [
        f"REVOKE CREATE ON SCHEMA {_quote(s, 'postgresql')} FROM {who};" for s in create_schemas
    ]
    lines += [
        f"REVOKE {', '.join(WRITE_PRIVILEGES)} ON ALL TABLES IN SCHEMA {_quote(s, 'postgresql')}"
        f" FROM {who};"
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
            ssl=source_drivers.postgres_tls(sslmode, source.conn_options),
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
        return _login_failed(_login_reason(exc))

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
            # The kinds of relation a scan reads (schema_scans._scan_source).
            tables = await conn.fetch(
                "SELECT n.nspname, count(*) FROM pg_class c"
                " JOIN pg_namespace n ON n.oid = c.relnamespace"
                " WHERE c.relkind IN ('r', 'v', 'm') AND n.nspname = ANY($1::text[])"
                " AND has_table_privilege(c.oid, 'SELECT') GROUP BY 1",
                schemas,
            )
            await conn.fetchval("SELECT 1 FROM information_schema.tables LIMIT 1")
    except (asyncpg.PostgresError, OSError, TimeoutError) as exc:
        return _catalog_failed(f"Không kiểm tra được quyền ({type(exc).__name__}).")
    finally:
        await conn.close()

    if superuser:
        write_detail = "Tài khoản là superuser: có mọi quyền ghi."
        fix_sql: str | None = f"ALTER ROLE {_quote(str(user), 'postgresql')} NOSUPERUSER;"
    elif writable or can_create_db or create_schemas:
        names = ", ".join(f"{r[0]}.{r[1]}" for r in writable[:5])
        more = f" và {len(writable) - 5} bảng khác" if len(writable) > 5 else ""
        write_detail = (
            f"Tài khoản ghi được (INSERT, UPDATE, DELETE hoặc TRUNCATE) vào {names}{more}."
            if writable
            else "Tài khoản tạo được đối tượng (CREATE) trong cơ sở dữ liệu hoặc schema."
        )
        write_schemas = sorted({r[0] for r in writable})
        fix_sql = revoke_sql(str(user), str(database), can_create_db, create_schemas, write_schemas)
    else:
        write_detail, fix_sql = READ_ONLY, None
    return _verdict(
        latency=latency,
        sslmode=sslmode,
        tls=tls,
        catalog_detail=f"{len(schemas)} schema đọc được.",
        readable=readable,
        unknown=0,
        write_detail=write_detail,
        fix_sql=fix_sql,
        engine=registry.driver(source.kind).name,
        version=version,
        schemas=_schema_list({str(name): int(count) for name, count in tables}),
    )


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


def endpoint_of(source: catalog.Source) -> tuple[Any, ...]:
    return (
        source.host,
        source.port,
        source.database_name,
        source.conn_options,
        source.secret_ref,
    )


def _record(tested: catalog.Source | catalog.Connection, outcome: Outcome) -> None:
    passed, failed = (
        ("ok", "failed") if isinstance(tested, catalog.Connection) else ("active", "needs_fix")
    )
    tested.status = passed if outcome.passed else failed
    tested.status_reason = outcome.reason
    tested.db_version = outcome.version
    tested.last_test = outcome.test()
    tested.last_checked_at = datetime.datetime.now(datetime.UTC)


async def test_source(event: Event) -> None:
    source_id = uuid.UUID(str(event.payload["source_id"]))
    actor = event.payload.get("requested_by")
    query = (
        select(catalog.Source)
        .where(
            catalog.Source.id == source_id,
            catalog.Source.org_id == event.org_id,
            catalog.Source.deleted_at.is_(None),
            catalog.Source.status.not_in(UNTESTED),
        )
        .with_for_update()
    )
    async with scoped_session(ROLE, event.org_id, actor) as session:
        source = await session.scalar(query)
        if source is None:
            return
        tested = endpoint_of(source), source.scan_schemas

    outcome = await _check(source, event.org_id)
    async with scoped_session(ROLE, event.org_id, actor) as session:
        # Locked before the source, as every writer of a connection does.
        connection = await session.scalar(
            select(catalog.Connection)
            .where(
                catalog.Connection.id
                == select(catalog.Source.connection_id)
                .where(catalog.Source.id == source_id)
                .scalar_subquery()
            )
            .with_for_update()
        )
        source = await session.scalar(query)
        # Another address, account or schemas since: this outcome says nothing about them.
        if source is None or (endpoint_of(source), source.scan_schemas) != tested:
            return
        _record(source, outcome)
        # A source that chose its schemas was judged on those alone, not on the whole connection.
        if connection is not None and not source.scan_schemas:
            _record(connection, outcome)
        if outcome.passed:
            await _first_scan(session, source, actor)


def _as_source(connection: catalog.Connection) -> catalog.Source:
    """What a check reads of a source, with no schema chosen: the engine's default one."""
    return catalog.Source(
        kind=connection.kind,
        host=connection.host,
        port=connection.port,
        database_name=connection.database_name,
        conn_options=connection.config,
        secret_ref=connection.secret_ref,
        scan_schemas=[],
    )


async def test_connection(event: Event) -> None:
    connection_id = uuid.UUID(str(event.payload["connection_id"]))
    actor = event.payload.get("requested_by")
    query = (
        select(catalog.Connection)
        .where(
            catalog.Connection.id == connection_id,
            catalog.Connection.org_id == event.org_id,
            catalog.Connection.deleted_at.is_(None),
        )
        .with_for_update()
    )
    async with scoped_session(ROLE, event.org_id, actor) as session:
        connection = await session.scalar(query)
        if connection is None:
            return
        tested = _as_source(connection)

    outcome = await _check(tested, event.org_id)
    async with scoped_session(ROLE, event.org_id, actor) as session:
        connection = await session.scalar(query)
        if connection is None or endpoint_of(_as_source(connection)) != endpoint_of(tested):
            return
        _record(connection, outcome)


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


HANDLERS: dict[str, Handler] = {
    EVENT_TYPE: test_source,
    CONNECTION_EVENT_TYPE: test_connection,
}
