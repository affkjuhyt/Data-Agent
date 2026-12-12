"""Connection tests requested by the catalog API.

The API deliberately records ``source.test_requested`` and returns 202.  This handler is the
small connector-worker boundary for the first V3 connector: PostgreSQL.  It never stores source
credentials; OpenBao is read through the same SecretReader used by in-place queries.
"""

from __future__ import annotations

import contextlib
import datetime
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import asyncpg
import httpx
from sqlalchemy import select

from libs import source_drivers
from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import catalog
from services.worker_agent.events import Event, Handler
from services.worker_agent.query.secrets import SecretUnavailable
from services.worker_agent.questions import secrets

logger = logging.getLogger(__name__)

EVENT_TYPE = "source.test_requested"
ROLE = "svc_catalog"
TIMEOUT_SECONDS = 30


def _ssl_mode(source: catalog.Source) -> str:
    """The source's sslmode, one rule for every driver (libs/source_drivers.ssl_mode)."""
    try:
        return source_drivers.ssl_mode(source)
    except source_drivers.DriverError as exc:
        raise SecretUnavailable(str(exc)) from exc


def _clickhouse_url(source: catalog.Source) -> str:
    """https unless the source says disable; a host with a path or userinfo is refused."""
    try:
        return source_drivers.clickhouse_url(source)
    except source_drivers.DriverError as exc:
        raise ValueError("host") from exc


async def _clickhouse_sql(
    client: httpx.AsyncClient, url: str, database: str | None, sql: str, auth: tuple[str, str]
) -> httpx.Response:
    params = {"database": database} if database else None
    return await client.post(url, params=params, content=sql.encode(), auth=auth)


async def _check_clickhouse(
    source: catalog.Source, org_id: uuid.UUID
) -> tuple[bool, str, str | None]:
    """HTTP ping, a read, and a refused write. The reason never includes the driver text."""
    try:
        credentials = await secrets().read(org_id, source.secret_ref)
        url = _clickhouse_url(source)
    except (SecretUnavailable, ValueError) as exc:
        return False, f"connection failed ({type(exc).__name__})", None
    auth = (credentials.user, credentials.password)
    database = source.database_name or None
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, verify=True) as client:
            version_response = await _clickhouse_sql(
                client, url, database, "SELECT version()", auth
            )
            if version_response.status_code >= 400:
                return False, "connection failed (HTTPStatusError)", None
            version = version_response.text.strip()[:80] or None
            # Drop the probe if the account can create it: the check must not leave a database.
            created = await _clickhouse_sql(
                client, url, database, "CREATE DATABASE da_connector_probe", auth
            )
            if created.status_code < 400:
                with contextlib.suppress(httpx.HTTPError, OSError, TimeoutError):
                    await _clickhouse_sql(
                        client, url, database, "DROP DATABASE IF EXISTS da_connector_probe", auth
                    )
                return False, "the source account has write privileges", version
            read = await _clickhouse_sql(client, url, database, "SELECT 1", auth)
            if read.status_code >= 400:
                return False, "read-only check failed (HTTPStatusError)", None
    except (httpx.HTTPError, OSError, TimeoutError) as exc:
        return False, f"connection failed ({type(exc).__name__})", None
    return True, "connection, login, catalog and read-only checks passed", version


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


async def _check_clickhouse_outcome(source: catalog.Source, org_id: uuid.UUID) -> Outcome:
    passed, reason, version = await _check_clickhouse(source, org_id)
    connected = version is not None or passed
    checks = [
        _item(
            "login", "Kết nối và đăng nhập", connected, "Đăng nhập được." if connected else reason
        )
    ]
    if connected:
        checks.append(_item("read_only", "Không có quyền ghi", passed, reason))
        checks.append(_item("version", "Phiên bản", True, version or "không rõ"))
    return Outcome(passed, reason, version, checks)


async def _check(source: catalog.Source, org_id: uuid.UUID) -> Outcome:
    """Open the source, run read-only capability checks, and return a safe failure reason."""
    if source.kind == "clickhouse":
        return await _check_clickhouse_outcome(source, org_id)
    if source.kind != "postgresql":
        reason = f"connector {source.kind} is not wired yet"
        return Outcome(False, reason, None, [_item("login", "Kết nối và đăng nhập", False, reason)])
    started = time.monotonic()
    try:
        sslmode = _ssl_mode(source)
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
        asyncpg.ClientConfigurationError,
        asyncpg.PostgresError,
        OSError,
        TimeoutError,
    ) as exc:
        # Do not persist driver messages: they can contain usernames, host details or SQL.
        reason = f"connection failed ({type(exc).__name__})"
        return Outcome(False, reason, None, [_item("login", "Kết nối và đăng nhập", False, reason)])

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
        reason = f"read-only check failed ({type(exc).__name__})"
        return Outcome(
            False,
            reason,
            None,
            [
                _item("login", "Kết nối và đăng nhập", True, "Đăng nhập được."),
                _item("catalog", "Đọc danh mục", False, reason),
            ],
        )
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
    checks = [
        _item("login", "Kết nối và đăng nhập", True, f"Đăng nhập được, {latency} ms."),
        _item(
            "tls",
            "Mã hoá TLS",
            tls,
            "Kết nối dùng TLS." if tls else f"Kết nối không dùng TLS (sslmode={sslmode}).",
            # A source declared without TLS (sslmode disable) is the owner's choice: shown, not
            # blocking; one that asked for TLS and did not get it never connects.
            blocking=False,
        ),
        _item("catalog", "Đọc danh mục", True, f"{len(schemas)} schema đọc được."),
        _item(
            "select",
            "Quyền SELECT",
            readable > 0,
            f"SELECT được {readable} bảng." if readable else "Không SELECT được bảng nào.",
        ),
        _item("read_only", "Không có quyền ghi", read_only, write_detail),
        _item("version", "Phiên bản", True, f"PostgreSQL {version}"),
    ]
    fix = None
    if not read_only:
        fix = {
            "reason": "Tài khoản kết nối phải chỉ đọc (BR-14): thu hồi quyền ghi rồi kiểm tra lại.",
            "sql": "ALTER ROLE " + _ident(str(user)) + " NOSUPERUSER;"
            if superuser
            else revoke_sql(str(user), str(database), can_create_db, create_schemas, write_schemas),
        }
        reason = "the source account has write privileges"
    elif readable == 0:
        reason = "the source account cannot SELECT any table"
    else:
        reason = "connection, login, catalog and read-only checks passed"
    passed = all(c["ok"] for c in checks if c["blocking"])
    return Outcome(passed, reason, version, checks, fix, latency)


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
