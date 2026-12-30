"""Source-table ingestion: a table of a customer's database copied into the workspace.

PostgreSQL through asyncpg; MySQL, SQL Server and ClickHouse through libs/source_drivers, the
drivers worker-agent's executor uses (GEN-12). Another engine is refused and the run recorded as
failed; a job is never marked successful without materializing and cataloguing rows.
"""

from __future__ import annotations

import datetime
import decimal
import functools
import json
import logging
import os
import re
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import asyncpg
from sqlalchemy import exc as db_errors
from sqlalchemy import func, null, select, text, update

from libs import metrics, rest_source, source_drivers, tabular
from libs.dataagent_db import scoped_session, space_schema, versioning
from libs.dataagent_db.models import catalog, ingest
from libs.dataagent_db.outbox_relay import Event, Handler
from libs.dataagent_db.owners import source_owner
from libs.dataagent_db.policies import AWAITING_SCAN
from libs.source_drivers import registry
from services.worker_ingest.secrets import Credentials, Reader, SecretUnavailable

CREATED = "ingestion_job.created"
BACKFILL = "job_run.backfill_requested"
SAMPLE = "ingestion_job.sample_requested"
REPLAY = "dlq_record.replay_requested"
MAPPING_ACCEPTED = "ingestion_job.mapping_accepted"
logger = logging.getLogger(__name__)

ROLE = "svc_ingest"
# UC-04-09 E1 (AC-04-09-03): the third failure in a row tells the source's owner, once; the event
# worker-agent's ingest_notices.py answers (an alert, the source to needs_fix).
JOB_FAILED = "job.failed"
# A job set to continue_and_notify took new source columns: worker-agent tells the owner.
COLUMNS_ADDED = "job.columns_added"
ALERT_AFTER = 3
# AC-04-06-04: retry_policy backoff_3 retries a transient failure three times, 5, 15 and 60
# minutes after it (the outbox holds the retry until next_attempt_at), then stops and says so.
RETRY_DELAYS = (
    datetime.timedelta(minutes=5),
    datetime.timedelta(minutes=15),
    datetime.timedelta(minutes=60),
)
CATALOG_ROLE = "svc_catalog"
SAMPLE_ROWS = 1_000
# What a dry run keeps to show: the rows and errors it read beyond are counted, not kept.
SAMPLE_PREVIEW = 50
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
# How the catalog names a workspace column type (catalog.column_meta.normalized_type). DF-13: a
# column is typed from the source's catalogue through the driver registry (registry.workspace_type),
# so a timestamp or a JSON column keeps its type instead of landing as text.
_NORMALIZED = {
    "text": "string",
    "numeric": "decimal",
    "boolean": "boolean",
    "date": "date",
    "timestamptz": "timestamp",
    "jsonb": "json",
}
# format_type()'s names of the workspace types, as the columns above name them.
_SHORT = {"timestamp with time zone": "timestamptz"}


# The PostgreSQL types a cursor may have (RES-18): numbers, dates and timestamps.
_CURSOR_TYPES = frozenset(
    {"int2", "int4", "int8", "numeric", "float4", "float8", "date", "timestamp", "timestamptz"}
)


class SchemaDrift(ValueError):
    """The source retyped a column the workspace table already holds: appending would mix kinds."""


class NewColumns(ValueError):
    """The source gained columns and the job asks first (on_schema_change pause_and_ask, the
    default since 12/12/2026): nothing of the run is written; its first batch waits in the DLQ
    (AC-04-06-03)."""

    def __init__(
        self,
        gained: list[str],
        columns: Columns,
        batch: list[Any],
        existing: dict[str, str] | None = None,
    ) -> None:
        super().__init__("paused for schema change: " + ", ".join(gained))
        self.gained, self.columns, self.batch = gained, columns, batch
        self.existing = existing or {}


def suggested_renames(existing: dict[str, str], columns: Columns) -> dict[str, str]:
    """The columns the source most likely renamed, {old: new}: a column the table has and the
    source no longer sends, paired with one the source now sends and the table lacks, of the same
    type, when that type leaves one such pair (AC-04-07-01: the agent's proposal, which a person
    accepts or corrects)."""
    sent = {c["name"]: c["type"] for c in columns}
    gone = {n: t for n, t in existing.items() if n not in sent}
    new = {n: t for n, t in sent.items() if n not in existing}
    out: dict[str, str] = {}
    for kind in set(gone.values()):
        olds = [n for n, t in gone.items() if t == kind]
        news = [n for n, t in new.items() if t == kind]
        if len(olds) == 1 and len(news) == 1:
            out[olds[0]] = news[0]
    return out


def _identifier(value: str) -> str:
    if not _IDENTIFIER.fullmatch(value):
        raise ValueError("source_object must be a table identifier")
    return value


def _plain(value: Any) -> Any:
    if isinstance(value, dict | list):  # a JSON column a driver decoded: written back as JSON
        return json.dumps(value, ensure_ascii=False, default=str)
    if isinstance(value, datetime.datetime | datetime.date | datetime.time):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, bytes | bytearray | memoryview):
        return None
    if hasattr(value, "as_tuple"):  # decimal.Decimal without importing a driver-specific type
        return format(value, "f")
    return value


def _capabilities(kind: str) -> registry.Capabilities:
    """What the driver registry says a kind can do (DF-12); a kind with no driver is a
    configuration error, the run's own."""
    try:
        return registry.driver(kind).capabilities
    except registry.UnsupportedKind as exc:
        raise ValueError(f"source connector {kind} is not wired for ingestion") from exc


def _ingestible(kind: str) -> bool:
    return kind in registry.ingest_kinds()


def _quoted(kind: str) -> str:
    """The table's name in the engine's quoting (DF-12: from the driver registry); both parts are
    plain identifiers (_IDENTIFIER). A kind with no driver is a configuration error."""
    return _capabilities(kind).quoted


# The schema a bare table name is in, by engine.
_DEFAULT_SCHEMA = {"postgresql": "public", "sqlserver": "dbo"}


def _workspace_type(values: list[Any]) -> str:
    """The workspace type of a column read through a DB-API driver, from its values: the drivers
    name types by their own codes, the values say the same in Python's terms."""
    present = [v for v in values if v is not None]
    if not present:
        return "text"
    if all(isinstance(v, bool) for v in present):
        return "boolean"
    if all(
        isinstance(v, int | float | decimal.Decimal) and not isinstance(v, bool) for v in present
    ):
        return "numeric"
    if all(isinstance(v, datetime.date) and not isinstance(v, datetime.datetime) for v in present):
        return "date"
    return "text"


# Rows read and written per batch, and at most per run (RES-16): a table larger than memory is
# copied a batch at a time, and one larger than the ceiling fails rather than fill the workspace.
BATCH_ROWS = int(os.environ.get("INGEST_BATCH_ROWS", "5000"))
MAX_ROWS = int(os.environ.get("INGEST_MAX_ROWS", "2000000"))

Columns = list[dict[str, str]]


def _fits(kind: str, value: Any) -> bool:
    """Whether a value read later can go in a column typed from the first batch."""
    if value is None or kind in ("text", "jsonb"):
        return True
    if kind == "timestamptz":
        return isinstance(value, datetime.date | str)
    if kind == "boolean":
        # MySQL's BOOLEAN is TINYINT(1): its driver gives 1 and 0, which the column parses.
        return isinstance(value, bool) or value in (0, 1)
    if kind == "numeric":
        return isinstance(value, int | float | decimal.Decimal) and not isinstance(value, bool)
    return isinstance(value, datetime.date) and not isinstance(value, datetime.datetime)


_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _fits_plain(kind: str, value: Any) -> bool:
    """_fits for a value already in the form the batch carries (_plain): a Decimal is its digits
    and a date its ISO day there. Judged on the raw kinds, every numeric and date value of a
    batch was quarantined as a type error."""
    if isinstance(value, str) and kind == "numeric":
        try:
            return decimal.Decimal(value).is_finite()
        except decimal.InvalidOperation:
            return False
    if isinstance(value, str) and kind == "timestamptz":
        try:
            datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return False
        return True
    if isinstance(value, str) and kind == "date":
        if not _ISO_DATE.match(value):
            return False
        try:
            datetime.date.fromisoformat(value)
        except ValueError:
            return False
        return True
    return _fits(kind, value)


@dataclass(frozen=True)
class Window:
    """An incremental run's slice of the source (RES-17): the cursor column, above the value the
    last run reached (none on a load from the start, which takes the rows without a cursor value
    too), up to the maximum sampled when this run started.
    Backfill sets inclusive_lower so [from, to] keeps the from day."""

    column: str
    after: str | None
    upto: str
    inclusive_lower: bool = False


_NUMBER = re.compile(r"-?\d+(\.\d+)?")
_MOMENT = re.compile(
    r"\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2}(\.\d{1,9})?)?)?(Z|[+-]\d{2}(:?\d{2})?)?"
)


def _literal(value: str) -> str:
    """A cursor value as a SQL literal for the DB-API engines, which take the statement as text:
    only a number or an ISO date or timestamp, never any other text. The value is the source's
    own maximum, so a cursor over free text (whose quoting each engine escapes its own way, MySQL
    with backslashes too) is refused rather than quoted."""
    if _NUMBER.fullmatch(value):
        return value
    if _MOMENT.fullmatch(value):
        return "'" + value + "'"
    raise ValueError(
        "an incremental cursor on this engine must be a number, a date or a timestamp column"
    )


async def _declared_types(
    source: catalog.Source, schema: str, table: str, credentials: Credentials
) -> dict[str, str]:
    """The table's columns and their types as the source's catalogue names them (DF-13)."""
    sql = _capabilities(source.kind).columns_sql.format(
        schema=_identifier(schema), table=_identifier(table)
    )
    _, rows = await source_drivers.read(
        source,
        credentials.user,
        credentials.password,
        sql,
        min(int(source.query_timeout_s or 120), 300),
    )
    return {str(r[0]): str(r[1]) for r in rows if r and r[0] is not None}


def _driver_where(kind: str, window: Window | None) -> str:
    if window is None:
        return ""
    column = _quoted(kind).split(".")[0].format(schema=_identifier(window.column))
    upto = f"{column} <= {_literal(window.upto)}"
    if window.after is None:
        return f" WHERE ({upto} OR {column} IS NULL)"
    lower = ">=" if window.inclusive_lower else ">"
    return f" WHERE {column} {lower} {_literal(window.after)} AND {upto}"


async def _driver_batches(
    source: catalog.Source,
    schema: str,
    table: str,
    org_id: uuid.UUID,
    window: Window | None = None,
) -> AsyncIterator[tuple[Columns, list[list[Any]]]]:
    if not _ingestible(source.kind):
        raise ValueError(f"source connector {source.kind} is not wired for ingestion")
    credentials = await Reader().read(org_id, source.secret_ref)
    declared = await _declared_types(source, schema, table, credentials)
    columns: Columns | None = None
    async for names, rows in source_drivers.stream(
        source,
        credentials.user,
        credentials.password,
        "SELECT * FROM "
        + _quoted(source.kind).format(schema=schema, table=table)
        + _driver_where(source.kind, window),
        min(int(source.query_timeout_s or 120), 300),
        BATCH_ROWS,
    ):
        if columns is None:
            # DF-13: each column's type from the source's own catalogue; a column the catalogue
            # does not name (a view's expression) is typed from the first batch's values, and
            # every later batch must agree.
            labels = [c["name"] for c in names]
            columns = [
                {
                    "name": name,
                    "label": label,
                    "type": (
                        registry.workspace_type(source.kind, declared[label])
                        if label in declared
                        else _workspace_type([row[i] for row in rows])
                    ),
                }
                for i, (name, label) in enumerate(
                    zip(tabular.physical_names(labels), labels, strict=True)
                )
            ]
        else:
            for row in rows:
                for column, value in zip(columns, row, strict=True):
                    if not _fits(column["type"], value):
                        raise ValueError(
                            f"column {column['label']} changed type after the first"
                            f" {BATCH_ROWS} rows ({column['type']} expected)"
                        )
        yield columns, [[_plain(value) for value in row] for row in rows]


def _table_of(source: catalog.Source, object_name: str) -> tuple[str, str]:
    parts = object_name.split(".")
    options = source.conn_options or {}
    if len(parts) == 1:
        schema = str(
            options.get("schema")
            or _DEFAULT_SCHEMA.get(source.kind)
            or source.database_name
            or "public"
        )
        table = parts[0]
    elif len(parts) == 2:
        schema, table = parts
    else:
        raise ValueError("source_object must be table or schema.table")
    return _identifier(schema), _identifier(table)


async def _pg_connect(source: catalog.Source, org_id: uuid.UUID) -> asyncpg.Connection:
    options = source.conn_options or {}
    credentials = await Reader().read(org_id, source.secret_ref)
    return await asyncpg.connect(
        host=source.host,
        port=source.port or 5432,
        database=source.database_name,
        user=credentials.user,
        password=credentials.password,
        ssl=str(options.get("sslmode") or "verify-full"),
        timeout=min(source.query_timeout_s, 30),
        statement_cache_size=0,
    )


async def _max_cursor(
    source: catalog.Source, object_name: str, column: str, org_id: uuid.UUID
) -> tuple[str | None, str]:
    """The cursor column's maximum now, as text, and its type: the upper bound of this run, fixed
    before reading so rows written meanwhile wait for the next run instead of being half read."""
    if source.kind == REST:
        # A REST source's cursor is updated_since: this run reads what changed up to now.
        return datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"), "timestamptz"
    schema, table = _table_of(source, object_name)
    column = _identifier(column)
    if _capabilities(source.kind).cursor == "pg_catalog":
        conn = await _pg_connect(source, org_id)
        try:
            # RES-18: the cursor must be a column of the table and of a type that orders the way
            # time or a sequence does, checked before anything is read.
            kind = await conn.fetchval(
                "SELECT t.typname FROM pg_attribute a JOIN pg_type t ON t.oid = a.atttypid"
                " WHERE a.attrelid = to_regclass($1) AND a.attname = $2"
                " AND a.attnum > 0 AND NOT a.attisdropped",
                f'"{schema}"."{table}"',
                column,
            )
            if kind is None:
                raise ValueError(f"cursor column {column} is not a column of {schema}.{table}")
            if kind not in _CURSOR_TYPES:
                raise ValueError(
                    f"cursor column {column} is {kind}; a cursor must be a number, a date or a"
                    " timestamp"
                )
            row = await conn.fetchrow(
                f'SELECT max("{column}")::text AS upto, pg_typeof(max("{column}"))::text AS kind'
                f' FROM "{schema}"."{table}"'
            )
        finally:
            await conn.close()
        return (row["upto"], row["kind"]) if row else (None, "text")
    if not _ingestible(source.kind):
        raise ValueError(f"source connector {source.kind} is not wired for ingestion")
    credentials = await Reader().read(org_id, source.secret_ref)
    quoted = _quoted(source.kind).split(".")[0].format(schema=column)
    _, rows = await source_drivers.read(
        source,
        credentials.user,
        credentials.password,
        f"SELECT MAX({quoted}) FROM " + _quoted(source.kind).format(schema=schema, table=table),
        min(int(source.query_timeout_s or 120), 300),
    )
    value = rows[0][0] if rows and rows[0] else None
    if value is None:
        return None, "text"
    upto = str(_plain(value))
    # The bound goes into the driver's SQL as a literal: a cursor of text or of anything else that
    # is not a number or a moment is refused here, as a configuration error, before a row is read.
    _literal(upto)
    return upto, "text"


# UC-04-06 (AC-04-06-01): a REST API source, read with the request its owner saved
# (catalog.source.conn_options.api: request, mapping) and libs/rest_source's guarded calls.
REST = "rest_api"
REST_SINCE_EPOCH = "1970-01-01T00:00:00+00:00"
REST_TIMEOUT_SECONDS = 30.0
REST_MAX_BYTES = 20 * 1024 * 1024
REST_MAX_PAGES = 200
# The mapping's types (worker_agent/rest_tries._type) as the workspace's.
_REST_TYPES = {"number": "numeric", "date": "timestamptz", "boolean": "boolean", "text": "text"}


def _rest_transport() -> Any:
    """httpx's own transport; the tests answer through a MockTransport instead."""
    return None


async def _rest_resolve(host: str, port: int) -> list[str]:
    return await rest_source.resolve(host, port)


def _rest_columns(mapping: list[dict[str, Any]]) -> tuple[Columns, list[list[str]]]:
    """The table's columns from the saved mapping, and where each value is in a record: the path
    after the records' own ("data[].card_id" → card_id; "data[].owner.name" → owner, name)."""
    columns: Columns = []
    paths: list[list[str]] = []
    seen: set[str] = set()
    for item in mapping:
        name = str(item.get("column") or "")
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", name) or name in seen:
            continue
        seen.add(name)
        path = str(item.get("path") or name).split("[].")[-1]
        kind = (
            "jsonb"
            if item.get("note") == "Giá trị lồng nhau, lưu dạng JSON"
            else (_REST_TYPES.get(str(item.get("type")), "text"))
        )
        columns.append({"name": name, "label": path, "type": kind})
        paths.append([p for p in path.split(".") if p])
    if not columns:
        raise ValueError("the REST source has no field mapping; save one on its API screen")
    return columns, paths


def _rest_value(record: dict[str, Any], path: list[str]) -> Any:
    node: Any = record
    for part in path:
        node = node.get(part) if isinstance(node, dict) else None
    return _plain(node)


async def _rest_batches(
    source: catalog.Source, org_id: uuid.UUID, window: Window | None
) -> AsyncIterator[tuple[Columns, list[list[Any]]]]:
    """The REST source's records a page at a time, as rows of its mapping's columns. An
    incremental run's `{{last_run}}` is the end of the last run that loaded (the window's lower
    bound), so it reads what changed since; a first run, or a full one, since the beginning.
    With page_param the request walks its pages (from page_start, default 1) until one is empty
    or holds no new record, at most REST_MAX_PAGES."""
    config = (
        (source.conn_options or {}).get("api") if isinstance(source.conn_options, dict) else None
    )
    request = dict((config or {}).get("request") or {})
    columns, paths = _rest_columns(list((config or {}).get("mapping") or []))
    if not request.get("url"):
        raise ValueError("the REST source has no request; save one on its API screen")
    ref = str(request.get("secret_ref") or "")
    sender = functools.partial(
        rest_source.send,
        time_limit=REST_TIMEOUT_SECONDS,
        max_bytes=REST_MAX_BYTES,
        resolver=_rest_resolve,
        transport=_rest_transport,
    )
    try:
        rest_source.check_rest_key(ref, org_id, source.data_space_id)
        fields = await Reader().fields(org_id, ref)
        headers = {
            **rest_source.form_headers(request),
            **await rest_source.auth_headers(fields, str(request.get("auth")), sender),
        }
    except rest_source.Refused as exc:
        raise ValueError(str(exc)) from exc
    since = (window.after if window is not None else None) or REST_SINCE_EPOCH
    base = rest_source.with_query(str(request["url"]), str(request.get("query") or ""), since)
    page_param = str(request.get("page_param") or "")
    page = int(request.get("page_start") or 1)
    sent_any = False
    last: list[list[Any]] | None = None
    for _ in range(REST_MAX_PAGES if page_param else 1):
        url = rest_source.with_query(base, f"{page_param}={page}", since) if page_param else base
        try:
            status, body, cut = await sender("GET", url, headers)
        except rest_source.Refused as exc:
            raise ValueError(str(exc)) from exc
        if status >= 400:
            raise ValueError(f"the API answered HTTP {status}")
        if cut:
            raise ValueError(f"the API's page is over {REST_MAX_BYTES // 1024 // 1024} MB")
        try:
            data = json.loads(body)
        except ValueError as exc:
            raise ValueError("the API did not answer JSON") from exc
        found = rest_source.records(data, request.get("records_path"))
        rows = [[_rest_value(r, p) for p in paths] for r in found]
        if not rows or rows == last:
            break
        sent_any, last = True, rows
        yield columns, rows
        page += 1
    if not sent_any:
        yield columns, []


async def _source_batches(
    source: catalog.Source,
    object_name: str,
    org_id: uuid.UUID,
    window: Window | None = None,
    cursor_type: str = "text",
) -> AsyncIterator[tuple[Columns, list[list[Any]]]]:
    """The source table a batch at a time, with its columns (the same in every batch); an empty
    table is one empty batch. With a window, only the rows of that slice of the cursor."""
    if source.kind == REST:
        async for item in _rest_batches(source, org_id, window):
            yield item
        return
    schema, table = _table_of(source, object_name)
    if _capabilities(source.kind).stream != "asyncpg":
        async for item in _driver_batches(source, schema, table, org_id, window):
            yield item
        return
    conn = await _pg_connect(source, org_id)
    where, params = "", []
    if window is not None:
        # The bounds go as text parameters cast to the column's own type (read with the maximum):
        # asyncpg wants a Python value of a typed parameter, and the cursor is kept as text.
        if not re.fullmatch(r"[a-z0-9 _\[\]]+", cursor_type):
            raise ValueError(f"cursor column type {cursor_type} is not supported")
        column = _identifier(window.column)
        if window.after is None:
            where = f' WHERE ("{column}" <= $1::text::{cursor_type} OR "{column}" IS NULL)'
            params = [window.upto]
        else:
            lower = ">=" if window.inclusive_lower else ">"
            where = (
                f' WHERE "{column}" {lower} $1::text::{cursor_type}'
                f' AND "{column}" <= $2::text::{cursor_type}'
            )
            params = [window.after, window.upto]
    try:
        # A server-side cursor in a read-only transaction: the worker holds one batch at a time.
        async with conn.transaction(readonly=True):
            statement = await conn.prepare(f'SELECT * FROM "{schema}"."{table}"{where}')
            attributes = statement.get_attributes()
            # The source's own names ("CustomerID", "Ngày hạch toán") are labels; the table takes
            # physical ones (GEN-13).
            columns = [
                {
                    "name": name,
                    "label": attr.name,
                    "type": registry.workspace_type(source.kind, attr.type.name),
                }
                for name, attr in zip(
                    tabular.physical_names([a.name for a in attributes]), attributes, strict=True
                )
            ]
            cursor = await statement.cursor(*params)
            sent = False
            while True:
                records = await cursor.fetch(BATCH_ROWS)
                if not records:
                    break
                sent = True
                yield columns, [[_plain(value) for value in record] for record in records]
            if not sent:
                yield columns, []
    finally:
        await conn.close()


async def _no_batches() -> AsyncIterator[tuple[Columns, list[list[Any]]]]:
    """An incremental run with nothing above the cursor reads nothing: a generator over no
    batches (not `return; yield`, which a reader and vulture take for unreachable code)."""
    nothing: tuple[tuple[Columns, list[list[Any]]], ...] = ()
    for batch in nothing:
        yield batch


def _table_name(job: ingest.IngestionJob) -> str:
    stem = re.sub(r"[^a-z0-9]+", "_", job.name.lower()).strip("_")[:45] or "source"
    return f"ingest_{stem}_{job.id.hex[:8]}"


_SAID_OF_A_COLUMN = (
    "display_name",
    "description",
    "description_status",
    "unit",
    "pii_label",
    "pii_confirmed",
    "pii_evidence",
)


def _copied(row: Any, *fields: str) -> dict[str, Any]:
    """The fields of a catalog row that are set, for another row to start from."""
    if row is None:
        return {}
    return {f: getattr(row, f) for f in fields if getattr(row, f) is not None}


def _take_labels(copy: catalog.ColumnMeta, scanned: catalog.ColumnMeta) -> None:
    """Adds to the copy's column the labels its scanned column has and it lacks, removing none:
    a column masked on the table is masked on its copy, however late it was labelled. What a person
    confirmed on the copy stays."""
    awaiting_scan = copy.pii_evidence == AWAITING_SCAN
    if copy.pii_confirmed:
        if awaiting_scan:
            copy.pii_evidence = null()
    elif awaiting_scan or scanned.pii_label is not None:
        copy.pii_label = scanned.pii_label
        copy.pii_confirmed = scanned.pii_confirmed
        # SQL NULL: the ORM writes None to a JSONB column as JSON null.
        copy.pii_evidence = null() if scanned.pii_evidence is None else scanned.pii_evidence
    for field in ("display_name", "unit"):
        if getattr(copy, field) is None and getattr(scanned, field) is not None:
            setattr(copy, field, getattr(scanned, field))
    if copy.description is None and scanned.description is not None:
        copy.description = scanned.description
        copy.description_status = scanned.description_status


async def _scanned_table(
    session: Any, source: catalog.Source, job: ingest.IngestionJob
) -> tuple[catalog.Dataset | None, dict[str, catalog.ColumnMeta]]:
    """The dataset the source's scan made of the job's table in the job's Data Space, and its
    columns by source name; the source's own Data Space's when the job's has none. The copy takes
    their labels, the personal-data ones above all: a column masked on the table would otherwise
    be read unmasked on its copy."""
    try:
        schema_name, table_name = _table_of(source, job.source_object)
    except ValueError:  # a REST path names no scanned table
        return None, {}
    ds = catalog.Dataset
    scanned = await session.scalar(
        select(ds)
        .where(
            ds.source_id == job.source_id,
            ds.data_space_id.in_((job.data_space_id, source.data_space_id)),
            ds.schema_name == schema_name,
            ds.table_name == table_name,
            ds.deleted_at.is_(None),
        )
        .order_by((ds.data_space_id == job.data_space_id).desc())
        .limit(1)
    )
    if scanned is None:
        return None, {}
    columns = await session.scalars(
        select(catalog.ColumnMeta).where(
            catalog.ColumnMeta.dataset_id == scanned.id,
            catalog.ColumnMeta.removed_in_version.is_(None),
        )
    )
    return scanned, {c.name: c for c in columns}


async def _workspace_columns(
    session: Any, table_name: str, schema: str = space_schema.SHARED
) -> dict[str, str]:
    """The table's columns and their types; empty when the table is not there yet."""
    rows = await session.execute(
        text(
            # By name through the catalogue: svc_ingest has no USAGE on the workspace schema,
            # which to_regclass would need (the table is written by a SECURITY DEFINER function).
            "SELECT a.attname, format_type(a.atttypid, a.atttypmod) FROM pg_attribute a"
            " JOIN pg_class c ON c.oid = a.attrelid"
            " JOIN pg_namespace n ON n.oid = c.relnamespace"
            " WHERE n.nspname = :schema AND c.relname = :t"
            " AND a.attnum > 0 AND NOT a.attisdropped ORDER BY a.attnum"
        ),
        {"t": table_name, "schema": schema},
    )
    return {str(name): _SHORT.get(str(kind), str(kind)) for name, kind in rows}


def keep_legacy_text(existing: dict[str, str], columns: Columns) -> None:
    """A column a table loaded before DF-13 holds as text (a timestamp, a JSON) stays text when
    rows are appended to it: its values still fit, and calling it drift would stop every
    incremental job over such a table. A full run builds the next version with its real type."""
    for column in columns:
        if existing.get(column["name"]) == "text" and column["type"] in ("timestamptz", "jsonb"):
            column["type"] = "text"


def check_drift(existing: dict[str, str], columns: Columns) -> None:
    """RES-18, after Airbyte's schema evolution: a column the source gained is added, one it dropped
    stays (NULL from now on), and one it retyped stops the job: rows of two kinds in one column
    would be wrong silently. The person rebuilds the table with a full run or fixes the source."""
    retyped = [
        f"{column['name']} {existing[column['name']]} → {column['type']}"
        for column in columns
        if column["name"] in existing and existing[column["name"]] != column["type"]
    ]
    if retyped:
        raise SchemaDrift("source columns changed type: " + ", ".join(retyped))


async def _materialize(
    session: Any,
    table_name: str,
    columns: list[dict[str, str]],
    rows: list[list[Any]],
    *,
    replace: bool,
    merge_keys: list[str] | None = None,
    schema: str = space_schema.SHARED,
) -> None:
    typed = [{"name": column["name"], "type": column["type"]} for column in columns]
    if merge_keys and not replace:
        await session.execute(
            text(
                "SELECT public.da_materialize_upsert(:table_name, CAST(:columns AS jsonb),"
                " CAST(:rows AS jsonb), CAST(:keys AS text[]), :schema)"
            ),
            {
                "schema": schema,
                "table_name": table_name,
                "columns": json.dumps(typed),
                "rows": json.dumps(rows),
                "keys": merge_keys,
            },
        )
        return
    await session.execute(
        text(
            "SELECT public.da_materialize_upload(:table_name, CAST(:columns AS jsonb),"
            " CAST(:rows AS jsonb), :replace, :schema)"
        ),
        {
            "schema": schema,
            "table_name": table_name,
            "columns": json.dumps(typed),
            "rows": json.dumps(rows),
            "replace": replace,
        },
    )


def _cap_skip_today(upto: str, skip_today: bool) -> str:
    """RES-17: when skip_today, do not read the current UTC calendar day for date/timestamp cursors."""
    if not skip_today:
        return upto
    today = datetime.datetime.now(datetime.UTC).date().isoformat()
    if not (upto.startswith(today) or (len(upto) >= 10 and upto[:10] >= today)):
        return upto
    yesterday = (
        datetime.datetime.now(datetime.UTC).date() - datetime.timedelta(days=1)
    ).isoformat()
    return yesterday if len(upto) <= 10 else yesterday + upto[10:]


# What the person must fix (credentials, rights, a table or column that is not there) against what
# may pass on its own (a timeout, a dropped connection, a busy source), after Airbyte's failure
# types (RES-19); everything else is the platform's own fault.
_CONFIG_PG = (
    asyncpg.InvalidPasswordError,
    asyncpg.InvalidAuthorizationSpecificationError,
    asyncpg.InsufficientPrivilegeError,
    asyncpg.UndefinedTableError,
    asyncpg.UndefinedColumnError,
    asyncpg.InvalidCatalogNameError,
    asyncpg.InvalidSchemaNameError,
)
_TRANSIENT_PG = (
    asyncpg.QueryCanceledError,
    asyncpg.ConnectionDoesNotExistError,
    asyncpg.CannotConnectNowError,
    asyncpg.TooManyConnectionsError,
    asyncpg.AdminShutdownError,
)


# The same of the other drivers, whose error carries only the cause's type or an HTTP status.
_CONFIG_DRIVER = re.compile(r"TLS|sslmode|certificate|\(ProgrammingError\)|\(40[0134]\)")
# MySQL: access to the database, the login, an unknown database, rights on the table or a column.
_CONFIG_MYSQL = {1044, 1045, 1049, 1142, 1143}


def _driver_config(exc: source_drivers.DriverError) -> bool:
    cause = exc.__cause__
    return bool(_CONFIG_DRIVER.search(str(exc))) or (
        cause is not None
        # SQL Server's login refusal is read by its text: pymssql may keep an older error's number.
        and ("Login failed" in str(cause) or next(iter(cause.args), None) in _CONFIG_MYSQL)
    )


def failure_kind(exc: BaseException) -> str:
    """config, transient or system: whether a person must act, a later run may pass, or it is ours."""
    if isinstance(exc, (SecretUnavailable, ValueError, *_CONFIG_PG)):
        return "config"
    if isinstance(exc, (*_TRANSIENT_PG, TimeoutError, ConnectionError, OSError)):
        return "transient"
    if isinstance(exc, source_drivers.DriverError):
        return "config" if _driver_config(exc) else "transient"
    # The platform's own database, which nobody using the job can set right.
    if isinstance(exc, db_errors.TimeoutError) or (
        isinstance(exc, db_errors.DBAPIError)
        and (
            exc.connection_invalidated
            or isinstance(
                getattr(exc.orig, "__cause__", None),
                (*_TRANSIENT_PG, asyncpg.TransactionRollbackError),
            )
        )
    ):
        return "transient"
    return "system"


def _reason(exc: BaseException) -> str:
    """The error's own message; of a database error the driver's first line, not the statement and
    its parameters, which are the customer's rows."""
    if isinstance(exc, db_errors.DBAPIError):
        return next(iter(str(exc.orig).splitlines()), "")[:300] or type(exc).__name__
    return str(exc) or type(exc).__name__


def _columns_added(
    event: Event,
    job: ingest.IngestionJob,
    dataset_id: uuid.UUID,
    run_id: uuid.UUID,
    columns: list[str],
) -> ingest.Outbox:
    return ingest.Outbox(
        id=uuid.uuid4(),
        org_id=event.org_id,
        aggregate_type="ingestion_job",
        aggregate_id=job.id,
        event_type=COLUMNS_ADDED,
        payload={
            "job_id": str(job.id),
            "source_id": str(job.source_id),
            "data_space_id": str(job.data_space_id),
            "dataset_id": str(dataset_id),
            "job_run_id": str(run_id),
            "columns": columns,
        },
    )


def _job_failed(
    event: Event, job: ingest.IngestionJob, failures: int, kind: str, *, exhausted: bool
) -> ingest.Outbox:
    return ingest.Outbox(
        id=uuid.uuid4(),
        org_id=event.org_id,
        aggregate_type="ingestion_job",
        aggregate_id=job.id,
        event_type=JOB_FAILED,
        payload={
            "job_id": str(job.id),
            "source_id": str(job.source_id),
            "data_space_id": str(job.data_space_id),
            "consecutive_failures": failures,
            "failure_kind": kind,
            "retries_exhausted": exhausted,
        },
    )


async def _fail(
    event: Event, run_id: uuid.UUID, message: str, kind: str, *, drift: bool = False
) -> None:
    async with scoped_session(ROLE, event.org_id, event.payload.get("principal_id")) as session:
        await session.execute(
            update(ingest.JobRun)
            .where(ingest.JobRun.id == run_id)
            .values(
                status="schema_drift" if drift else "failed",
                error=message,
                failure_kind=kind,
                finished_at=datetime.datetime.now(datetime.UTC),
            )
        )
        await session.execute(
            update(ingest.IngestionJob)
            .where(ingest.IngestionJob.id == event.payload.get("job_id", event.aggregate_id))
            .values(
                consecutive_failures=ingest.IngestionJob.consecutive_failures + 1,
                # A drifted job leaves the schedule (it runs only when active) until a person acts.
                **({"status": "schema_drift"} if drift else {}),
            )
        )
        job = await session.get(
            ingest.IngestionJob, uuid.UUID(str(event.payload.get("job_id", event.aggregate_id)))
        )
        # Exactly the third in a row: two failures tell no one, and the fourth (when retries ran
        # out) is told by _maybe_retry.
        if job is not None and int(job.consecutive_failures or 0) == ALERT_AFTER:
            session.add(_job_failed(event, job, ALERT_AFTER, kind, exhausted=False))


async def _reach(session: Any, job_id: uuid.UUID, run_id: uuid.UUID, window: Window) -> None:
    job = ingest.IngestionJob
    await session.execute(
        update(job)
        # Not over a load method changed since.
        .where(job.id == job_id, job.cursor_column == window.column, job.mode != "full")
        .values(cursor_value=window.upto)
    )
    await session.execute(
        update(ingest.JobRun)
        .where(ingest.JobRun.id == run_id)
        .values(cursor_from=window.after, cursor_to=window.upto)
    )


async def handle(event: Event) -> None:
    principal_id = event.payload.get("principal_id")
    if principal_id is None:
        raise ValueError("ingestion event has no principal_id")
    job_id = uuid.UUID(str(event.payload.get("job_id", event.aggregate_id)))
    run_id = (
        uuid.UUID(str(event.payload["job_run_id"]))
        if event.event_type == BACKFILL
        else uuid.uuid4()
    )
    is_backfill = event.event_type == BACKFILL
    # DF-14: what the run took and wrote, for /metrics (libs/metrics INGEST_*).
    started = time.monotonic()
    run_mode = "backfill" if is_backfill else "unknown"
    dlq_total = 0
    rebuild_full = bool(event.payload.get("rebuild_full"))
    try:
        if event.event_type == CREATED:
            async with scoped_session(ROLE, event.org_id, principal_id) as session:
                session.add(ingest.JobRun(id=run_id, org_id=event.org_id, job_id=job_id))
        async with scoped_session(ROLE, event.org_id, principal_id) as session:
            job = await session.scalar(
                select(ingest.IngestionJob).where(ingest.IngestionJob.id == job_id)
            )
            run_row = await session.scalar(select(ingest.JobRun).where(ingest.JobRun.id == run_id))
            source = (
                await session.scalar(
                    select(catalog.Source).where(catalog.Source.id == job.source_id)
                )
                if job
                else None
            )
            if job is None or source is None:
                raise ValueError("ingestion job or source not found")
            if job.deleted_at is not None:
                raise ValueError("the job is deleted")
            if source.deleted_at is not None or source.status == "archived":
                raise ValueError("the job's source is archived or deleted")
            if source.status == "paused":
                raise ValueError("the job's source is paused")
            if source.connection_id is not None and source.status == "draft":
                raise ValueError("the source's connection has not passed its test")
            if job.status == "paused" and not rebuild_full:
                raise ValueError("ingestion job is paused")
            if job.mode not in ("full", "incremental", "cdc"):
                raise ValueError(f"ingestion mode {job.mode} is not wired")
            # Poll-CDC (mode=cdc) shares the incremental cursor window; Temporal fires it densely.
            has_cursor = job.mode != "full"
            # A full job replaces its table: loading only the asked days would drop every other row.
            dated = (
                has_cursor
                and run_row is not None
                and bool(run_row.cursor_from or run_row.cursor_to)
            )
            # No cursor yet, or a rebuild: the table is replaced, for an append would repeat the
            # rows it already holds.
            from_start = has_cursor and not dated and (rebuild_full or job.cursor_value is None)
            mode_full = not has_cursor or from_start
            if not is_backfill:
                run_mode = str(job.mode)
            dataset_id = job.target_dataset_id or uuid.uuid4()
            table_name = _table_name(job)
            # AC-04-06-05: the job's tables are in its Data Space's schema.
            schema = space_schema.schema_for(job.data_space_id)
            window: Window | None = None
            cursor_type = "text"
            advance_cursor = False
            if dated and run_row:
                if not job.cursor_column:
                    raise ValueError("a dated backfill needs cursor_column on the job")
                _, cursor_type = await _max_cursor(
                    source, job.source_object, job.cursor_column, event.org_id
                )
                window = Window(
                    job.cursor_column,
                    run_row.cursor_from,
                    run_row.cursor_to or run_row.cursor_from or "",
                    inclusive_lower=True,
                )
                if not window.upto:
                    raise ValueError("backfill needs cursor_to")
            elif has_cursor:
                if not job.cursor_column:
                    raise ValueError(f"a {job.mode} job needs cursor_column")
                upto, cursor_type = await _max_cursor(
                    source, job.source_object, job.cursor_column, event.org_id
                )
                if upto is not None:
                    upto = _cap_skip_today(upto, bool(getattr(job, "skip_today", False)))
                reached = None if from_start else job.cursor_value
                if upto is not None and upto != reached:
                    window = Window(job.cursor_column, reached, upto)
                    advance_cursor = True
            # Full: the first batch replaces the table, the others append to it. Incremental/CDC:
            # every batch appends (or upserts when merge_key_columns is set).
            columns: Columns = []
            read = 0
            # A source without a cursor value to read up to: only a table already made is replaced.
            nothing_new = (
                has_cursor
                and window is None
                and not (from_start and job.target_dataset_id is not None)
            )
            batches = (
                _source_batches(source, job.source_object, event.org_id, window, cursor_type)
                if not nothing_new
                else _no_batches()
            )
            # DF-02: a full run writes a new version's table and points the view at it; any other
            # run writes the current version's table. Before versioning, the table itself.
            start = await versioning.current(session, dataset_id) if versioning.ENABLED else None
            new_version: int | None = None
            write_to = table_name
            if start is not None and mode_full:
                new_version = await versioning.next_version(session, table_name, start, schema)
                write_to = versioning.physical_name(table_name, new_version)
            elif start is not None and start.physical:
                write_to = start.physical
            legacy: str | None = None
            existing: dict[str, str] | None = None
            merge_keys = list(job.merge_key_columns or []) or None
            on_schema = (
                getattr(job, "on_schema_change", "accept_new_columns") or "accept_new_columns"
            )
            async for columns, batch in batches:
                if existing is None and not mode_full:
                    existing = await _workspace_columns(session, table_name, schema)
                    keep_legacy_text(existing, columns)
                    # Retype always stops as schema_drift; additive columns follow on_schema_change.
                    check_drift(existing, columns)
                    gained = [c["name"] for c in columns if existing and c["name"] not in existing]
                    if gained and on_schema == "pause_and_ask":
                        # The run's transaction rolls back: nothing is written, and
                        # _paused_for_new_columns pauses the job in one of its own.
                        raise NewColumns(gained, columns, list(batch), existing)
                    if gained and on_schema == "continue_and_notify":
                        # In the run's transaction: told only if the run commits.
                        session.add(_columns_added(event, job, dataset_id, run_id, gained))
                read += len(batch)
                if read > MAX_ROWS:
                    raise ValueError(
                        f"the source table has more than {MAX_ROWS} rows; ingest it incrementally"
                    )
                if batch or mode_full:
                    good, dlq_n = await _filter_batch(
                        session,
                        event.org_id,
                        job,
                        run_id,
                        columns,
                        batch,
                        getattr(job, "on_invalid_record", "quarantine_30d") or "quarantine_30d",
                    )
                    dlq_total += dlq_n
                    if dlq_n:
                        await session.execute(
                            update(ingest.JobRun)
                            .where(ingest.JobRun.id == run_id)
                            .values(rows_dlq=ingest.JobRun.rows_dlq + dlq_n)
                        )
                    if good or mode_full:
                        first = mode_full and read == len(batch)
                        merging = has_cursor and merge_keys is not None
                        if first and merging:
                            await _materialize(
                                session, write_to, columns, [], replace=True, schema=schema
                            )
                        await _materialize(
                            session,
                            write_to,
                            columns,
                            good,
                            replace=first and not merging,
                            merge_keys=merge_keys if merging else None,
                            schema=schema,
                        )
            if columns and start is not None and write_to != table_name:
                # A table written before versioning becomes the version it held.
                legacy = versioning.physical_name(table_name, start.version or max(start.latest, 1))
                if not await versioning.swap(session, table_name, write_to, legacy, schema):
                    legacy = None
            if columns and mode_full:
                # The rows held before were read again with the rest: replayed too, they would be
                # in the table twice.
                await session.execute(
                    update(ingest.DlqRecord)
                    .where(
                        ingest.DlqRecord.job_id == job.id,
                        ingest.DlqRecord.job_run_id != run_id,
                        ingest.DlqRecord.status.in_(("pending", "locked")),
                    )
                    .values(status="discarded", discard_reason="Bảng đã được nạp lại từ đầu")
                )
            # A load from the start says so only once catalogued: a worker that dies in between
            # leaves no cursor, and the next run starts over.
            reach_later = from_start and bool(columns)
            if advance_cursor and window is not None and not reach_later:
                await _reach(session, job.id, run_id, window)
            await session.execute(
                update(ingest.JobRun)
                .where(ingest.JobRun.id == run_id)
                .values(
                    status="succeeded",
                    rows_read=read,
                    # DF-14: what went to the workspace, not the rows set aside in the DLQ.
                    rows_written=read - dlq_total,
                    finished_at=datetime.datetime.now(datetime.UTC),
                )
            )
            metrics.INGEST_ROWS.labels("written").inc(read - dlq_total)
            metrics.INGEST_ROWS.labels("dlq").inc(dlq_total)
            metrics.INGEST_RUN_SECONDS.labels(run_mode, "succeeded").observe(
                time.monotonic() - started
            )
            await session.execute(
                update(ingest.IngestionJob)
                .where(ingest.IngestionJob.id == job.id)
                .values(
                    target_dataset_id=dataset_id if columns else job.target_dataset_id,
                    consecutive_failures=0,
                )
            )
        if not columns:
            # An incremental run with nothing new before any table was made: nothing to catalogue.
            return
        async with scoped_session(CATALOG_ROLE, event.org_id, principal_id) as session:
            dataset = await session.get(catalog.Dataset, dataset_id)
            now = versioning.now()
            # DF-02: the table a version's rows are in; None for a table written before versioning.
            physical = write_to if write_to != table_name else None
            scanned, scanned_columns = await _scanned_table(session, source, job)
            # The access policies of the table hold on its copy (governance.policy_in_force).
            root_id = (scanned.origin_dataset_id or scanned.id) if scanned else None
            if dataset is None:
                session.add(
                    catalog.Dataset(
                        id=dataset_id,
                        org_id=event.org_id,
                        # AUD-07: provenance — origin=source iff source_id is set (CHECK).
                        source_id=job.source_id,
                        data_space_id=job.data_space_id,
                        origin="source",
                        origin_dataset_id=root_id,
                        # AC-04-06-05: the schema of its Data Space, not the shared one.
                        schema_name=schema,
                        table_name=table_name,
                        display_name=(scanned and scanned.display_name) or job.name,
                        **_copied(scanned, "description", "description_status", "steward_id"),
                        row_estimate=read,
                        enabled=True,
                        scope="data_space",
                        quality_state="unknown",
                        current_version=new_version or 1,
                        created_by=principal_id,
                        updated_by=principal_id,
                    )
                )
                version_no = new_version or 1
                session.add(
                    catalog.DatasetVersion(
                        id=uuid.uuid4(),
                        org_id=event.org_id,
                        dataset_id=dataset_id,
                        version=version_no,
                        schema_hash=_schema_hash(columns),
                        diff={"added": [c["name"] for c in columns]},
                        change_kind="initial",
                        valid_from=now,
                        physical_table=physical,
                        created_by=principal_id,
                    )
                )
                if physical is not None:
                    # DF-05: worker-agent snapshots the version (versioning.announce).
                    await session.flush()
                    versioning.announce(
                        session,
                        org_id=event.org_id,
                        dataset_id=dataset_id,
                        version=version_no,
                        physical=physical,
                        kind="job_run",
                        run_id=run_id,
                        at=now,
                    )
            else:
                if dataset.source_id is None:
                    dataset.source_id = job.source_id
                    dataset.origin = "source"
                dataset.origin_dataset_id = dataset.origin_dataset_id or root_id
                dataset.row_estimate = read
                dataset.updated_by = principal_id
                version_no = (
                    await session.scalar(
                        select(func.max(catalog.DatasetVersion.version)).where(
                            catalog.DatasetVersion.dataset_id == dataset_id
                        )
                    )
                    or 1
                )
            present = (
                await session.scalars(
                    select(catalog.ColumnMeta).where(catalog.ColumnMeta.dataset_id == dataset_id)
                )
            ).all()
            current = {c.name: c for c in present if c.removed_in_version is None}
            known = set(current)
            for column in columns:
                if column["name"] in current and column["label"] in scanned_columns:
                    _take_labels(current[column["name"]], scanned_columns[column["label"]])
            added = [column for column in columns if column["name"] not in known]
            versioned_full = False
            if dataset is not None and new_version is not None:
                versioned_full = True
                # A full run's new version: its own table, the one before ended.
                kind, diff = versioning.change_kind(known, [c["name"] for c in columns])
                if legacy is not None and start is not None:
                    # The table that stood where the view now is holds the version before.
                    await session.execute(
                        update(catalog.DatasetVersion)
                        .where(
                            catalog.DatasetVersion.dataset_id == dataset_id,
                            catalog.DatasetVersion.version == (start.version or version_no),
                        )
                        .values(physical_table=legacy)
                    )
                await session.execute(
                    update(catalog.DatasetVersion)
                    .where(
                        catalog.DatasetVersion.dataset_id == dataset_id,
                        catalog.DatasetVersion.valid_to.is_(None),
                    )
                    .values(valid_to=now)
                )
                version_no = int(new_version)
                # The version's table has only what the source sent.
                for name in known - {c["name"] for c in columns}:
                    current[name].removed_in_version = version_no
                session.add(
                    catalog.DatasetVersion(
                        id=uuid.uuid4(),
                        org_id=event.org_id,
                        dataset_id=dataset_id,
                        version=version_no,
                        schema_hash=_schema_hash(columns),
                        diff=diff,
                        change_kind=kind if kind != "initial" else "reload",
                        valid_from=now,
                        physical_table=physical,
                        created_by=principal_id,
                    )
                )
                dataset.current_version = version_no
                await session.flush()
                await versioning.mark_retention(session, dataset_id, version_no)
                if physical is not None:
                    versioning.announce(
                        session,
                        org_id=event.org_id,
                        dataset_id=dataset_id,
                        version=version_no,
                        physical=physical,
                        kind="job_run",
                        run_id=run_id,
                        at=now,
                    )
            if added:
                if known and not versioned_full:
                    version_no = int(version_no) + 1
                    session.add(
                        catalog.DatasetVersion(
                            id=uuid.uuid4(),
                            org_id=event.org_id,
                            dataset_id=dataset_id,
                            version=version_no,
                            schema_hash=_schema_hash(columns),
                            diff={"added": [c["name"] for c in added]},
                            change_kind="additive",
                            valid_from=now,
                            # Same table: an incremental run's columns join the current version's.
                            physical_table=physical,
                            created_by=principal_id,
                        )
                    )
                    if dataset is not None:
                        dataset.current_version = version_no
                await session.flush()
                last_known = {c.name: c for c in sorted(present, key=lambda c: c.dataset_version)}
                for ordinal, column in enumerate(added):
                    meta = catalog.ColumnMeta(
                        id=uuid.uuid4(),
                        org_id=event.org_id,
                        dataset_id=dataset_id,
                        dataset_version=version_no,
                        name=column["name"],
                        ordinal=len(present) + ordinal,
                        data_type=column["type"],
                        normalized_type=_NORMALIZED[column["type"]],
                        created_by=principal_id,
                        updated_by=principal_id,
                        # A column the source dropped and sends again keeps what was said of it.
                        **_copied(last_known.get(column["name"]), *_SAID_OF_A_COLUMN),
                    )
                    if column["label"] in scanned_columns:
                        _take_labels(meta, scanned_columns[column["label"]])
                    elif scanned is not None:
                        meta.pii_label = meta.pii_label or "other"
                        meta.pii_evidence = AWAITING_SCAN
                    if meta.display_name is None and column["label"] != column["name"]:
                        meta.display_name = column["label"]
                    session.add(meta)
        if advance_cursor and window is not None and reach_later:
            async with scoped_session(ROLE, event.org_id, principal_id) as session:
                await _reach(session, job.id, run_id, window)
    except NewColumns as exc:
        metrics.INGEST_RUN_SECONDS.labels(run_mode, "failed").observe(time.monotonic() - started)
        await _paused_for_new_columns(event, job_id, run_id, exc)
    # Any error ends the run: one left `running` keeps the job's load method from being changed.
    except Exception as exc:
        kind = failure_kind(exc)
        if kind == "system":
            logger.exception("ingest run %s of job %s failed", run_id, job_id)
        metrics.INGEST_RUN_SECONDS.labels(run_mode, "failed").observe(time.monotonic() - started)
        await _fail(
            event,
            run_id,
            _reason(exc),
            kind,
            drift=isinstance(exc, SchemaDrift),
        )
        # RES-19: re-queue a transient failure when the job asks for retries.
        if kind == "transient" and not isinstance(exc, SchemaDrift):
            await _maybe_retry(event, job_id, principal_id)


async def _paused_for_new_columns(
    event: Event, job_id: uuid.UUID, run_id: uuid.UUID, exc: NewColumns
) -> None:
    """AC-04-06-03: the source added columns mid-run. Writing stops (the run rolled back), the job
    is paused, the batch read waits in the DLQ as schema_mismatch, and the source's owner is asked
    in the inbox (hitl kind schema_drift) whether to take the new columns."""
    from services.worker_ingest import dlq as dlq_store

    principal_id = event.payload.get("principal_id")
    what = "nguồn thêm cột " + ", ".join(exc.gained)
    async with scoped_session(ROLE, event.org_id, principal_id) as session:
        job = await session.get(ingest.IngestionJob, job_id, with_for_update=True)
        if job is None:
            return
        job.status, job.paused_reason = (
            "paused",
            f"schema change: new columns {', '.join(exc.gained)}",
        )
        job.paused_at = datetime.datetime.now(datetime.UTC)
        await session.execute(
            update(ingest.JobRun)
            .where(ingest.JobRun.id == run_id)
            .values(
                status="schema_drift",
                error=what,
                failure_kind="config",
                rows_dlq=len(exc.batch),
                finished_at=datetime.datetime.now(datetime.UTC),
            )
        )
        names = [c["name"] for c in exc.columns]
        for row in exc.batch:
            ref = await dlq_store.store_payload(
                event.org_id, job.id, dict(zip(names, row, strict=True))
            )
            session.add(
                ingest.DlqRecord(
                    id=uuid.uuid4(),
                    org_id=event.org_id,
                    job_id=job.id,
                    job_run_id=run_id,
                    payload_ref=ref,
                    error_kind="schema_mismatch",
                    error=what,
                )
            )
        async with scoped_session(CATALOG_ROLE, event.org_id) as catalog_session:
            source = await catalog_session.get(catalog.Source, job.source_id)
            owner = await source_owner(catalog_session, source, job.created_by)
        session.add(
            ingest.Outbox(
                id=uuid.uuid4(),
                org_id=event.org_id,
                aggregate_type="ingestion_job",
                aggregate_id=job.id,
                event_type="hitl.requested",
                payload={
                    "hitl_request_id": str(uuid.uuid5(job.id, f"new-columns:{run_id}")),
                    "data_space_id": str(job.data_space_id),
                    "kind": "schema_drift",
                    "risk": "medium",
                    "title": f"Job “{job.name}”: {what}; nhận cột mới và nạp tiếp?",
                    "context": {
                        "job_id": str(job.id),
                        "job_run_id": str(run_id),
                        "new_columns": exc.gained,
                        "records_held": len(exc.batch),
                        # {old: new}: accepted through POST /v1/jobs/{id}:resolve-drift
                        # (accept_mapping), the held rows load under the new names.
                        "suggested_mapping": suggested_renames(exc.existing, exc.columns),
                    },
                    "options": [],
                    "source_service": "ingest",
                    "source_ref": str(job.id),
                    "created_by": str(principal_id) if principal_id else None,
                    "assignee_id": str(owner) if owner else None,
                    "assignee_group": None,
                    "assignee_capability": None if owner else "admin_data",
                    "approval_steps": [],
                    "excluded_approver_ids": [],
                    "due_at": None,
                    "parent_run_label": None,
                },
            )
        )


async def _filter_batch(
    session: Any,
    org_id: uuid.UUID,
    job: ingest.IngestionJob,
    run_id: uuid.UUID,
    columns: Columns,
    batch: list[list[Any]],
    policy: str,
) -> tuple[list[list[Any]], int]:
    """Drop or quarantine rows that do not fit column types; stop the run when policy is stop."""
    from services.worker_ingest import dlq as dlq_store

    good: list[list[Any]] = []
    quarantined = 0
    for row in batch:
        bad = None
        for column, value in zip(columns, row, strict=True):
            # The batch is already in its stored form (_plain): "10", "2026-09-30".
            if not _fits_plain(column["type"], value):
                bad = f"column {column['label']} value does not fit {column['type']}"
                break
        if bad is None:
            good.append(row)
            continue
        if policy == "stop":
            raise ValueError(bad)
        if policy == "skip_and_log":
            continue
        # quarantine_30d (default)
        payload = {c["name"]: v for c, v in zip(columns, row, strict=True)}
        ref = await dlq_store.store_payload(org_id, job.id, payload)
        session.add(
            ingest.DlqRecord(
                id=uuid.uuid4(),
                org_id=org_id,
                job_id=job.id,
                job_run_id=run_id,
                payload_ref=ref,
                error_kind="type_error",
                error=bad,
            )
        )
        quarantined += 1
    return good, quarantined


def _schema_hash(columns: Columns) -> str:
    return versioning.schema_hash(columns)


async def _maybe_retry(event: Event, job_id: uuid.UUID, principal_id: Any) -> None:
    async with scoped_session(ROLE, event.org_id, principal_id) as session:
        job = await session.scalar(
            select(ingest.IngestionJob).where(ingest.IngestionJob.id == job_id)
        )
        if job is None:
            return
        policy = getattr(job, "retry_policy", "backoff_3") or "backoff_3"
        if policy == "none":
            return
        failures = int(job.consecutive_failures or 0)
        if policy == "once" and failures > 1:
            return
        if policy == "backoff_3" and failures > len(RETRY_DELAYS):
            await session.execute(
                update(ingest.IngestionJob)
                .where(ingest.IngestionJob.id == job.id)
                .values(status="failing")
            )
            # The retries ran out: the owner is told so (AC-04-06-04).
            session.add(_job_failed(event, job, failures, "transient", exhausted=True))
            return
        run = ingest.JobRun(id=uuid.uuid4(), org_id=event.org_id, job_id=job.id)
        session.add(run)
        await session.flush()
        delay = (
            RETRY_DELAYS[failures - 1]
            if policy == "backoff_3" and 1 <= failures <= len(RETRY_DELAYS)
            else None
        )
        session.add(
            ingest.Outbox(
                id=uuid.uuid4(),
                org_id=event.org_id,
                aggregate_type="job_run",
                aggregate_id=run.id,
                event_type=BACKFILL,
                payload={
                    "job_id": str(job.id),
                    "job_run_id": str(run.id),
                    "principal_id": str(principal_id),
                    "retry_of": str(event.event_id),
                },
                # Not claimed before then (outbox_relay.DUE).
                next_attempt_at=datetime.datetime.now(datetime.UTC) + delay if delay else None,
            )
        )


async def handle_sample(event: Event) -> None:
    principal_id = event.payload.get("principal_id")
    sample_id = uuid.UUID(str(event.payload.get("sample_id", event.aggregate_id)))
    if principal_id is None:
        raise ValueError("sample event has no principal_id")
    async with scoped_session(ROLE, event.org_id, principal_id) as session:
        sample = await session.scalar(
            select(ingest.JobSample).where(ingest.JobSample.id == sample_id)
        )
        source = (
            await session.scalar(
                select(catalog.Source).where(catalog.Source.id == sample.source_id)
            )
            if sample
            else None
        )
        if sample is None or source is None:
            return
        try:
            rows_out: list[dict[str, Any]] = []
            errors: list[dict[str, Any]] = []
            read = 0
            async for columns, batch in _source_batches(
                source, sample.source_object, event.org_id, None, "text"
            ):
                names = [c["name"] for c in columns]
                for row in batch:
                    read += 1
                    if read > SAMPLE_ROWS:
                        break
                    # AC-04-06-01: a row a run would not write (a value that does not fit its
                    # column) is counted as an error, saying which column.
                    bad = next(
                        (
                            c["label"]
                            for c, v in zip(columns, row, strict=True)
                            if not _fits_plain(c["type"], v)
                        ),
                        None,
                    )
                    if bad is not None:
                        errors.append({"row": read, "column": bad, "reason": "sai kiểu dữ liệu"})
                        continue
                    rows_out.append(dict(zip(names, row, strict=True)))
                if read >= SAMPLE_ROWS:
                    break
            read = min(read, SAMPLE_ROWS)
            sample.sample = rows_out[:SAMPLE_PREVIEW]
            sample.errors = errors[:SAMPLE_PREVIEW]
            sample.status = "succeeded"
            sample.note = (
                f"Đọc {read} bản ghi, ghi được {len(rows_out)}, lỗi {len(errors)}"
                f" (chạy thử đọc tối đa {SAMPLE_ROWS})."
            )
            sample.finished_at = datetime.datetime.now(datetime.UTC)
        except Exception as exc:  # noqa: BLE001 — surface any sample failure to the poller
            sample.status = "failed"
            sample.error = str(exc) or type(exc).__name__
            sample.finished_at = datetime.datetime.now(datetime.UTC)


async def handle_replay(event: Event) -> None:
    principal_id = event.payload.get("principal_id")
    record_id = uuid.UUID(str(event.payload.get("dlq_record_id", event.aggregate_id)))
    if principal_id is None:
        raise ValueError("replay event has no principal_id")
    async with scoped_session(ROLE, event.org_id, principal_id) as session:
        # Under the record's lock: two replay events of one record handled at once (a relay
        # retry, a replay queued before the api checked for one on its way) would both find it
        # pending and both load it. The second waits here and finds it replayed.
        record = await session.scalar(
            select(ingest.DlqRecord).where(ingest.DlqRecord.id == record_id).with_for_update()
        )
        job = (
            await session.scalar(
                select(ingest.IngestionJob).where(ingest.IngestionJob.id == record.job_id)
            )
            if record
            else None
        )
        if record is None or job is None or record.status != "pending":
            return
        try:
            # In a savepoint: a row that still does not fit fails the load's SQL, which aborts
            # the transaction, and the failure could not then be written on the record. The
            # handler raised, the record stayed pending at 0 while its event was retried for
            # hours (the api shows it as queued meanwhile) and it never reached the lock below.
            async with session.begin_nested():
                # Payload is a JSON object list of values aligned to the workspace table columns.
                from services.worker_ingest.dlq import load_payload

                columns, row = await load_payload(record.payload_ref)
                # DF-02: into the current version's table; the view in front of it takes no rows.
                target = _table_name(job)
                if versioning.ENABLED and job.target_dataset_id:
                    start = await versioning.current(session, job.target_dataset_id)
                    target = start.physical or target
                await _materialize(
                    session,
                    target,
                    columns,
                    [row],
                    replace=False,
                    merge_keys=list(job.merge_key_columns or []) or None,
                    schema=space_schema.schema_for(job.data_space_id),
                )
            record.status = "replayed"
            record.replay_count = int(record.replay_count or 0) + 1
        except Exception as exc:  # noqa: BLE001
            record.replay_count = int(record.replay_count or 0) + 1
            record.error = (record.error or "") + f"; replay failed: {_reason(exc)}"
            if record.replay_count >= 3:
                record.status = "locked"


def _cursor_key(value: str) -> tuple[int, Any]:
    """A cursor value as its column orders it: a number by its value, a date or time as ISO text
    (which orders the same)."""
    try:
        return (0, decimal.Decimal(value))
    except (decimal.InvalidOperation, ValueError):
        return (1, value)


async def handle_mapping(event: Event) -> None:
    """AC-04-07-01: the source's owner accepted how its columns were renamed ({old: new}). The
    job's next version is the current one with those columns renamed (the version before stays
    readable), the rows the DLQ holds for the job load into it when every column they carry is
    one it has (the others stay held), and the job is active again: its cursor is where the run
    that stopped left it, so the next run reads on from there."""
    principal_id = event.payload.get("principal_id")
    job_id = uuid.UUID(str(event.payload["job_id"]))
    renames = {str(k): str(v) for k, v in (event.payload.get("mapping") or {}).items()}
    if principal_id is None or not renames:
        return
    from services.worker_ingest.dlq import load_payload

    async with scoped_session(ROLE, event.org_id, principal_id) as session:
        job = await session.get(ingest.IngestionJob, job_id, with_for_update=True)
        if job is None or job.target_dataset_id is None or job.status != "paused":
            return
        dataset_id = job.target_dataset_id
        table_name = _table_name(job)
        schema = space_schema.schema_for(job.data_space_id)
        start = await versioning.current(session, dataset_id)
        source_table = start.physical or table_name
        before = await _workspace_columns(session, source_table, schema)
        renames = {old: new for old, new in renames.items() if old in before and new not in before}
        if not renames:
            return
        new_version = await versioning.next_version(session, table_name, start, schema)
        write_to = versioning.physical_name(table_name, new_version)
        await session.execute(
            text(
                "SELECT public.da_copy_version_renamed(:name, :src, :dst, CAST(:renames AS jsonb), :schema)"
            ),
            {
                "name": table_name,
                "src": source_table,
                "dst": write_to,
                "renames": json.dumps(renames),
                "schema": schema,
            },
        )
        legacy = (
            versioning.physical_name(table_name, start.version or max(start.latest, 1))
            if start.physical is None
            else None
        )
        if not await versioning.swap(session, table_name, write_to, legacy, schema):
            legacy = None
        after = await _workspace_columns(session, write_to, schema)
        held = (
            await session.scalars(
                select(ingest.DlqRecord).where(
                    ingest.DlqRecord.job_id == job.id,
                    ingest.DlqRecord.status == "pending",
                    ingest.DlqRecord.error_kind == "schema_mismatch",
                )
            )
        ).all()
        loaded = 0
        reached: list[str] = []
        for record in held:
            columns, row = await load_payload(record.payload_ref)
            if not {c["name"] for c in columns} <= set(after):
                continue  # still not a row of the table: it stays held
            await _materialize(session, write_to, columns, [row], replace=False, schema=schema)
            record.status = "replayed"
            record.replay_count = int(record.replay_count or 0) + 1
            loaded += 1
            names = [c["name"] for c in columns]
            if job.cursor_column in names and row[names.index(job.cursor_column)] is not None:
                reached.append(str(row[names.index(job.cursor_column)]))
        # The cursor moves past the rows just loaded, so the next run reads from where the one
        # that stopped would have gone on, and never loads them twice. A job without a cursor
        # loads from the start next.
        if reached and job.cursor_value is not None:
            job.cursor_value = max([*reached, job.cursor_value], key=_cursor_key)
        job.status, job.paused_reason, job.paused_at = "active", None, None
        job.consecutive_failures = 0
    async with scoped_session(CATALOG_ROLE, event.org_id, principal_id) as session:
        now = versioning.now()
        if legacy is not None:
            await session.execute(
                update(catalog.DatasetVersion)
                .where(
                    catalog.DatasetVersion.dataset_id == dataset_id,
                    catalog.DatasetVersion.version == (start.version or max(start.latest, 1)),
                )
                .values(physical_table=legacy)
            )
        await session.execute(
            update(catalog.DatasetVersion)
            .where(
                catalog.DatasetVersion.dataset_id == dataset_id,
                catalog.DatasetVersion.valid_to.is_(None),
            )
            .values(valid_to=now)
        )
        session.add(
            catalog.DatasetVersion(
                id=uuid.uuid4(),
                org_id=event.org_id,
                dataset_id=dataset_id,
                version=new_version,
                schema_hash=_schema_hash([{"name": n, "type": t} for n, t in after.items()]),
                diff={"renamed": renames, "replayed": loaded},
                change_kind="reload",
                valid_from=now,
                physical_table=write_to,
                created_by=principal_id,
            )
        )
        metas = (
            await session.scalars(
                select(catalog.ColumnMeta).where(
                    catalog.ColumnMeta.dataset_id == dataset_id,
                    catalog.ColumnMeta.name.in_(list(renames)),
                    catalog.ColumnMeta.removed_in_version.is_(None),
                )
            )
        ).all()
        for meta in metas:
            meta.removed_in_version = new_version
            # The same column under a new name: everything said of it stays, its personal-data
            # label and evidence above all, or a masked column would come back unmasked.
            session.add(
                catalog.ColumnMeta(
                    id=uuid.uuid4(),
                    org_id=event.org_id,
                    dataset_id=dataset_id,
                    dataset_version=new_version,
                    name=renames[meta.name],
                    ordinal=meta.ordinal,
                    data_type=meta.data_type,
                    normalized_type=meta.normalized_type,
                    is_nullable=meta.is_nullable,
                    is_key=meta.is_key,
                    display_name=meta.display_name,
                    description=meta.description,
                    description_status=meta.description_status,
                    unit=meta.unit,
                    pii_label=meta.pii_label,
                    pii_confirmed=meta.pii_confirmed,
                    pii_evidence=meta.pii_evidence,
                    created_by=principal_id,
                    updated_by=principal_id,
                )
            )
        dataset = await session.get(catalog.Dataset, dataset_id)
        if dataset is not None:
            dataset.current_version = new_version
        await session.flush()
        await versioning.mark_retention(session, dataset_id, new_version)
        versioning.announce(
            session,
            org_id=event.org_id,
            dataset_id=dataset_id,
            version=new_version,
            physical=write_to,
            kind="job_run",
            run_id=uuid.uuid4(),
            at=now,
        )
    logger.info("job %s: renamed %s, %d held rows loaded", job_id, renames, loaded)


HANDLERS: dict[str, Handler] = {
    CREATED: handle,
    BACKFILL: handle,
    SAMPLE: handle_sample,
    REPLAY: handle_replay,
    MAPPING_ACCEPTED: handle_mapping,
}
