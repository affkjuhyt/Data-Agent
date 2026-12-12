"""Schema scans requested by the catalog API.

The first scan records structure only.  Value profiling is deliberately a later worker step;
the connection wizard needs the table list before the source can be activated.  PostgreSQL is
read through its catalog.  ClickHouse is read through the HTTP interface, the same one the
connection test uses, because it does not speak the PostgreSQL wire protocol.
"""

from __future__ import annotations

import contextlib
import datetime
import decimal
import itertools
import json
import logging
import os
import re
import uuid
from typing import Any, cast

import asyncpg
import httpx
from sqlalchemy import null, select

from libs import pii
from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import catalog, context
from libs.source_drivers import registry
from libs.tabular import profile as ingest_profile
from services.worker_agent import rule_proposals as proposed_rules
from services.worker_agent import schema_changes, source_meta
from services.worker_agent.events import Event, Handler
from services.worker_agent.questions import secrets
from services.worker_agent.source_tests import _clickhouse_sql, _clickhouse_url, _ssl_mode
from services.worker_agent.understand.value_retrieval import (
    MAX_CATEGORY_CARDINALITY,
    IndexDimension,
    index_writes,
)

# Shown in the catalog's column profile; the value index takes the whole category.
TOP_VALUES = 10
_CLICKHOUSE_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
# PostgreSQL has no min()/max() of boolean, and no equality at all for xml and json (so no
# count(DISTINCT) or GROUP BY): such a column failed the whole profile run. It is profiled through
# its text form; every other type keeps its own order, so a number's min is not a string's.
_PROFILED_AS_TEXT = frozenset({"boolean", "xml", "json"})
# Nor min() of bytea; and a binary value (a product photo) is no category or sample to keep, so
# such a column gets its counts only.
_BINARY = frozenset({"bytea"})

EVENT_TYPE = "scan_run.created"
logger = logging.getLogger(__name__)

ROLE = "svc_catalog"
RELATIONSHIP_ROLE = "svc_context"

# A column whose name says it holds personal data is never sampled (GEN-14). "name", "ten",
# "account", "khoan" (tai_khoan) and "tax"/"thue" are personal unless a word beside them says what
# else they name (product_name, account_type, tax_amount, tien_thue): fail closed, the catalogue
# loses a sample at worst. A name that says nothing is still checked by its values
# (_redact_personal).
_PII_NAME_PARTS = frozenset(
    {
        "address",
        "cccd",
        "cmnd",
        "email",
        "phone",
        "mobile",
        "passport",
        "ssn",
        "dob",
        "birthday",
        "birthdate",
    }
)
_AMBIGUOUS_PARTS = frozenset({"name", "ten", "account", "khoan", "tax", "thue"})
# Words beside an ambiguous one that make it no person's.
_NOT_PERSONAL_PARTS = frozenset(
    {
        "product",
        "item",
        "sku",
        "region",
        "branch",
        "category",
        "brand",
        "store",
        "shop",
        "company",
        "department",
        "file",
        "table",
        "column",
        "city",
        "province",
        "country",
        "channel",
        "segment",
        "promotion",
        "campaign",
        "project",
        "metric",
        "type",
        "amount",
        "rate",
        "total",
        "status",
        "group",
        "class",
        "kind",
        "sp",
        "san",
        "pham",
        "vung",
        "tinh",
        "nhanh",
        "loai",
        "nhom",
        "tien",
        # "account_description": what a general-ledger account is ("Trade Sales"), not whose.
        "description",
    }
)
# Words of a table's name that make it a lookup of codes and their labels (payment_type_code,
# rate_code, vendor, trip_type_code): read in the table's name only, so a "tax_code" column stays
# personal wherever its table says nothing.
_LOOKUP_TABLE_PARTS = frozenset(
    {"code", "codes", "vendor", "type", "types", "rate", "status", "kind"}
)
# Words that make an ambiguous one a person's even beside one above ("customer_type_name").
_PERSON_PARTS = frozenset(
    {
        "customer",
        "client",
        "contact",
        "person",
        "employee",
        "owner",
        "holder",
        "patient",
        "member",
        "user",
        "khach",
        "kh",
        "nv",
        "ho",
    }
)


def _quote_identifier(schema: str, table: str) -> str:
    """Quote source identifiers; metadata never becomes executable SQL."""
    return ".".join(f'"{part.replace(chr(34), chr(34) * 2)}"' for part in (schema, table))


def _profile_value(column_name: str, value: Any, table_name: str = "") -> str:
    """Return a safe JSON text value; likely personal columns are never sampled into the catalog."""
    if _is_sensitive_column(column_name, table_name):
        return "***"
    return str(value)


def _name_parts(name: str) -> list[str]:
    return re.sub(r"([a-z])([A-Z])", r"\1_\2", name).lower().replace("-", "_").split("_")


def _is_sensitive_column(column_name: str, table_name: str = "") -> bool:
    """Whether a column's name says it may hold personal data. An ambiguous name ("name", "ten")
    is read with its table's: a bare "name" of payment_type_code, vendor or rate_code names a
    code's label, and DS-TLC's four lookup cuts had no value index for it (11/12/2026, the
    user's decision); customer.name or employee.name stays personal, and so does a bare "name"
    of a table whose name says nothing."""
    parts = _name_parts(column_name)
    if any(part in _PII_NAME_PARTS for part in parts):
        return True
    if not any(part in _AMBIGUOUS_PARTS for part in parts):
        return False
    table = _name_parts(table_name) if table_name else []
    if any(part in _PERSON_PARTS for part in [*parts, *table]):
        return True
    if any(part in _NOT_PERSONAL_PARTS for part in parts):
        return False
    return not any(part in _NOT_PERSONAL_PARTS | _LOOKUP_TABLE_PARTS for part in table)


# Share of a column's sampled values that, holding personal data, masks the column.
PERSONAL_SHARE = 0.5


def _redact_personal(
    profiles: dict[tuple[str, str, str], dict[str, Any]], packs: tuple[str, ...]
) -> None:
    """A column whose sampled values hold personal data (libs/pii, by the space's country packs)
    keeps its counts only, whatever its name says: "ma_kh" of national ids is masked, an
    invoice number of 12 digits is not."""
    for column in profiles.values():
        top = column.get("top_values")
        category = column.get("category_values")
        listed = [
            *(top if isinstance(top, list) else []),
            *(category if isinstance(category, list) else []),
        ]
        values = [v.get("value") if isinstance(v, dict) else v for v in listed]
        decision = pii.column_decision(values, packs)
        if decision.label is not None:
            # DF-11: what the label rests on, kept with it for the steward who confirms it.
            column["pii_evidence"] = decision.evidence()
            # The label is a suggestion: pii_confirmed stays false until a steward says how it
            # is masked (UC-04-04). How sure a type is decides the share it needs (RES-24).
            column["pii_label"] = decision.label
        # Masking fails closed and does not wait for a label: half the values personal, of any
        # mix of types, or a column of one email repeated, keeps its counts only.
        if decision.label is not None or pii.personal_share(values, packs) >= PERSONAL_SHARE:
            column["top_values"] = [
                {**v, "value": "***"} if isinstance(v, dict) else "***"
                for v in (top if isinstance(top, list) else [])
            ]
            column["category_values"] = []
            column["min_value"] = column["max_value"] = None
            # DF-10: a personal column's distribution says where its values lie; its patterns
            # (a shape, no value) stay, they are what a steward confirms the label by.
            column["quantiles"] = column["histogram"] = None


async def _refresh_value_index(
    session: Any,
    org_id: uuid.UUID,
    samples: list[tuple[uuid.UUID, str, object]],
) -> None:
    """Upsert category values onto the dimensions whose expression is that column.

    A hand-seeded value the profile did not see is left in place: the top of a
    column is not the whole domain. Time dimensions are skipped; a date is not a
    category label.
    """
    dataset_ids = {dataset_id for dataset_id, _, _ in samples}
    if not dataset_ids:
        return
    entities = (
        await session.scalars(
            select(context.SemanticEntity).where(
                context.SemanticEntity.org_id == org_id,
                context.SemanticEntity.primary_dataset_id.in_(tuple(dataset_ids)),
                context.SemanticEntity.status == "active",
            )
        )
    ).all()
    entity_by_id = {entity.id: entity for entity in entities}
    if not entity_by_id:
        return
    dimensions = (
        await session.scalars(
            select(context.SemanticDimension).where(
                context.SemanticDimension.entity_id.in_(tuple(entity_by_id)),
                context.SemanticDimension.value_index_enabled.is_(True),
                context.SemanticDimension.is_time.is_(False),
            )
        )
    ).all()
    dimensions_for_match: list[IndexDimension] = []
    for dimension in dimensions:
        entity = entity_by_id.get(dimension.entity_id)
        if entity is None:
            continue
        dimensions_for_match.append(
            IndexDimension(
                str(dimension.id),
                str(dimension.data_space_id),
                str(entity.primary_dataset_id),
                dimension.expression,
                dimension.value_index_enabled,
                dimension.is_time,
            )
        )
    if not dimensions_for_match:
        return
    dimension_ids = [uuid.UUID(item.dimension_id) for item in dimensions_for_match]
    existing_rows = (
        await session.scalars(
            select(context.ValueIndex).where(context.ValueIndex.dimension_id.in_(dimension_ids))
        )
    ).all()
    existing = {(row.dimension_id, row.value_code): row for row in existing_rows}
    now = datetime.datetime.now(datetime.UTC)
    paired = [
        (str(dataset_id), column_name, top_values)
        for dataset_id, column_name, top_values in samples
    ]
    writes = index_writes(paired, dimensions_for_match)
    for write in writes:
        dimension_id = uuid.UUID(write.dimension_id)
        entry = write.entry
        row = existing.get((dimension_id, entry.value_code))
        if row is None:
            session.add(
                context.ValueIndex(
                    id=uuid7(),
                    org_id=org_id,
                    data_space_id=uuid.UUID(write.data_space_id),
                    dimension_id=dimension_id,
                    value_code=entry.value_code,
                    value_label=entry.label,
                    label_norm=entry.label_norm,
                    row_count=entry.row_count,
                    refreshed_at=now,
                )
            )
            continue
        row.value_label = entry.label
        row.label_norm = entry.label_norm
        row.row_count = entry.row_count
        row.refreshed_at = now


def _cardinality_for_foreign_key(child_unique: bool) -> str:
    return "one_to_one" if child_unique else "many_to_one"


def _normalized_type(data_type: str) -> str:
    """The catalog's type for an engine's type name (DF-13: the driver registry's, the one the
    ingest worker types its workspace columns by)."""
    return registry.normalized_type(data_type)


def _clickhouse_schemas(source: catalog.Source) -> list[str]:
    """The databases to read. An empty list means the database named on the source, not public."""
    names = [str(name) for name in (source.scan_schemas or []) if str(name)]
    if not names and source.database_name:
        names = [str(source.database_name)]
    if not names or any(_CLICKHOUSE_NAME.fullmatch(name) is None for name in names):
        raise ValueError("database")
    return names


def _clickhouse_object_kind(engine: str) -> str:
    if engine == "View":
        return "view"
    if engine == "MaterializedView":
        return "materialized_view"
    return "table"


def _json_rows(body: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in body.splitlines() if line.strip()]


async def _scan_clickhouse(
    source: catalog.Source, tables: list[str] | None
) -> list[dict[str, Any]]:
    credentials = await secrets().read(source.org_id, source.secret_ref)
    schemas = _clickhouse_schemas(source)
    url = _clickhouse_url(source)
    schema_sql = ", ".join(f"'{name}'" for name in schemas)
    requested = ""
    if tables:
        pairs: list[str] = []
        for item in tables:
            schema, dot, table = str(item).partition(".")
            if dot and _CLICKHOUSE_NAME.fullmatch(schema) and _CLICKHOUSE_NAME.fullmatch(table):
                pairs.append(f"('{schema}', '{table}')")
        if not pairs:
            return []
        requested = f" AND (database, name) IN ({', '.join(pairs)})"
    auth = (credentials.user, credentials.password)
    tables_sql = (
        "SELECT database, name, engine, ifNull(total_rows, 0) AS total_rows "
        "FROM system.tables "
        f"WHERE database IN ({schema_sql}){requested} "
        "ORDER BY database, name FORMAT JSONEachRow"
    )
    columns_sql = (
        "SELECT database, table, name, type, position, is_in_primary_key "
        "FROM system.columns "
        f"WHERE database IN ({schema_sql}){requested.replace('(database, name)', '(database, table)')} "
        "ORDER BY database, table, position FORMAT JSONEachRow"
    )
    async with httpx.AsyncClient(timeout=30, verify=True) as client:
        listed = await _clickhouse_sql(client, url, schemas[0], tables_sql, auth)
        described = await _clickhouse_sql(client, url, schemas[0], columns_sql, auth)
    if listed.status_code >= 400 or described.status_code >= 400:
        raise RuntimeError("clickhouse catalog request failed")
    columns_by_table: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in _json_rows(described.text):
        key = (str(row["database"]), str(row["table"]))
        data_type = str(row["type"])
        columns_by_table.setdefault(key, []).append(
            {
                "name": str(row["name"]),
                "ordinal": int(row["position"]),
                "data_type": data_type,
                "normalized_type": _normalized_type(data_type),
                "is_nullable": data_type.startswith("Nullable("),
                "is_key": row.get("is_in_primary_key") in (1, True, "1"),
            }
        )
    return [
        {
            "schema_name": str(row["database"]),
            "table_name": str(row["name"]),
            "object_kind": _clickhouse_object_kind(str(row["engine"])),
            "row_estimate": max(int(row["total_rows"] or 0), 0),
            "columns": columns_by_table.get((str(row["database"]), str(row["name"])), []),
            "foreign_keys": [],
        }
        for row in _json_rows(listed.text)
    ]


async def _scan_source(source: catalog.Source, tables: list[str] | None) -> list[dict[str, Any]]:
    # DF-12: how a kind's catalogue is read comes from the driver registry; a kind with no driver
    # raises UnsupportedKind, and the scan fails saying so.
    scan = registry.driver(source.kind).capabilities.scan
    if scan == "clickhouse_system":
        return await _scan_clickhouse(source, tables)
    credentials = await secrets().read(source.org_id, source.secret_ref)
    if scan == "information_schema":
        # MySQL, SQL Server: INFORMATION_SCHEMA through the executor's driver (GEN-12).
        run = source_meta.driver_run(source, credentials.user, credentials.password)
        return await source_meta.scan(source, tables, run, _normalized_type)
    schemas = list(source.scan_schemas or ["public"])
    requested = set(tables or [])
    conn = await asyncpg.connect(
        host=source.host,
        port=source.port or 5432,
        database=source.database_name,
        user=credentials.user,
        password=credentials.password,
        ssl=_ssl_mode(source),
        timeout=30,
        statement_cache_size=0,
        server_settings={"application_name": "dataagent-schema-scan"},
    )
    try:
        rows = await conn.fetch(
            """
            SELECT n.nspname AS schema_name, c.relname AS table_name,
                   CASE c.relkind WHEN 'v' THEN 'view' WHEN 'm' THEN 'materialized_view'
                                  ELSE 'table' END AS object_kind,
                   c.reltuples::bigint AS row_estimate,
                   has_table_privilege(c.oid, 'SELECT') AS can_select,
                   a.attname, format_type(a.atttypid, a.atttypmod) AS data_type,
                   NOT a.attnotnull AS is_nullable, a.attnum AS ordinal
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
            WHERE c.relkind IN ('r', 'v', 'm')
              AND n.nspname = ANY($1::text[])
              AND ($2::text[] IS NULL OR n.nspname || '.' || c.relname = ANY($2::text[]))
            ORDER BY n.nspname, c.relname, a.attnum
            """,
            schemas,
            sorted(requested) if requested else None,
        )
        keys = await conn.fetch(
            """
            SELECT n.nspname AS schema_name, c.relname AS table_name, a.attname
            FROM pg_constraint con
            JOIN pg_class c ON c.oid = con.conrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            JOIN LATERAL unnest(con.conkey) AS key(attnum) ON true
            JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = key.attnum
            WHERE con.contype = 'p'
              AND n.nspname = ANY($1::text[])
              AND ($2::text[] IS NULL OR n.nspname || '.' || c.relname = ANY($2::text[]))
            """,
            schemas,
            sorted(requested) if requested else None,
        )
        foreign_keys = await conn.fetch(
            """
            SELECT child_ns.nspname AS child_schema, child.relname AS child_table,
                   child_col.attname AS child_column,
                   parent_ns.nspname AS parent_schema, parent.relname AS parent_table,
                   parent_col.attname AS parent_column,
                   EXISTS (
                       SELECT 1 FROM pg_constraint unique_con
                       WHERE unique_con.conrelid = con.conrelid
                         AND unique_con.contype IN ('p', 'u')
                         AND unique_con.conkey = con.conkey
                   ) AS child_unique
            FROM pg_constraint con
            JOIN pg_class child ON child.oid = con.conrelid
            JOIN pg_namespace child_ns ON child_ns.oid = child.relnamespace
            JOIN pg_class parent ON parent.oid = con.confrelid
            JOIN pg_namespace parent_ns ON parent_ns.oid = parent.relnamespace
            JOIN LATERAL unnest(con.conkey, con.confkey) AS key(child_attnum, parent_attnum) ON true
            JOIN pg_attribute child_col
              ON child_col.attrelid = child.oid AND child_col.attnum = key.child_attnum
            JOIN pg_attribute parent_col
              ON parent_col.attrelid = parent.oid AND parent_col.attnum = key.parent_attnum
            WHERE con.contype = 'f'
              AND child_ns.nspname = ANY($1::text[])
              AND ($2::text[] IS NULL OR child_ns.nspname || '.' || child.relname = ANY($2::text[]))
            ORDER BY child_ns.nspname, child.relname, con.conname, child_col.attnum
            """,
            schemas,
            sorted(requested) if requested else None,
        )
    finally:
        await conn.close()
    primary_keys = {
        (str(row["schema_name"]), str(row["table_name"]), str(row["attname"])) for row in keys
    }
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        key = (str(row["schema_name"]), str(row["table_name"]))
        table = grouped.setdefault(
            key,
            {
                "schema_name": key[0],
                "table_name": key[1],
                "object_kind": str(row["object_kind"]),
                "row_estimate": max(int(row["row_estimate"] or 0), 0),
                # DF-13: whether the source's login reads the table (a job on it would fail).
                "can_select": bool(row["can_select"]),
                "columns": [],
                "foreign_keys": [],
            },
        )
        table["columns"].append(
            {
                "name": str(row["attname"]),
                "ordinal": int(row["ordinal"]),
                "data_type": str(row["data_type"]),
                "normalized_type": _normalized_type(str(row["data_type"])),
                "is_nullable": bool(row["is_nullable"]),
                "is_key": (
                    str(row["schema_name"]),
                    str(row["table_name"]),
                    str(row["attname"]),
                )
                in primary_keys,
            }
        )
    for row in foreign_keys:
        key = (str(row["child_schema"]), str(row["child_table"]))
        child = grouped.get(key)
        if child is not None:
            child["foreign_keys"].append(
                {
                    "child_column": str(row["child_column"]),
                    "parent_schema": str(row["parent_schema"]),
                    "parent_table": str(row["parent_table"]),
                    "parent_column": str(row["parent_column"]),
                    "child_unique": bool(row["child_unique"]),
                }
            )
    return list(grouped.values())


# RES-23: one aggregate scan per table for every column's counts and bounds (in groups, so a wide
# table stays under PostgreSQL's limit on target columns), on a block sample once the catalogue
# estimates the table past PROFILE_SAMPLE_ABOVE rows; the most frequent values of a column read
# from the same sample, except a category column's, read whole so the value index misses none.
PROFILE_SAMPLE_ABOVE = int(os.environ.get("PROFILE_SAMPLE_ABOVE", "200000"))
PROFILE_SAMPLE_ROWS = int(os.environ.get("PROFILE_SAMPLE_ROWS", "100000"))
COLUMNS_PER_SCAN = 100


# DF-10: how many sampled values a string column's patterns are read from, the quantiles kept, the
# bins of a number's histogram, and the share a pattern needs to be the column's pattern_hint.
PATTERN_SAMPLE = 200
QUANTILES = (0.05, 0.25, 0.5, 0.75, 0.95)
HISTOGRAM_BINS = 20
PATTERN_HINT_SHARE = 0.8
_NUMERIC = frozenset({"integer", "decimal"})
_TEMPORAL = frozenset({"date", "timestamp"})
# A value longer than this is prose, not a code: it has no pattern worth naming.
_PATTERN_MAX_LENGTH = 64


def _char_class(char: str) -> str:
    if char.isdigit():
        return r"\d"
    if char.isascii() and char.isupper():
        return "[A-Z]"
    if char.isascii() and char.islower():
        return "[a-z]"
    if char.isalpha():
        # Any other letter (ễ, Ж, 漢) is a letter, never itself: a pattern names no value's
        # characters, so a personal column's pattern does not spell its names.
        return r"[^\W\d_]"
    if char.isascii() and char.isprintable():
        return re.escape(char)
    return "."


def value_pattern(value: str) -> str | None:
    """A value's shape as a regular expression: a run of digits becomes \\d{n}, of capitals
    [A-Z]{n}, of small letters [a-z]{n}, of other letters a letter class; only ASCII punctuation
    stands for itself. Deterministic, so two scans of the same values name the same patterns."""
    if not value or len(value) > _PATTERN_MAX_LENGTH:
        return None
    parts: list[str] = []
    for cls, run in itertools.groupby(value, key=_char_class):
        n = len(list(run))
        parts.append(cls if n == 1 else f"{cls}{{{n}}}")
    return "".join(parts)


def value_patterns(values: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The three most common shapes of sampled values ([{value, count}]), with the share of the
    sampled rows each covers; a value with no pattern (too long) counts against every share."""
    total = 0
    counts: dict[str, int] = {}
    for item in values:
        n = int(item.get("count") or 0)
        total += n
        pattern = value_pattern(str(item.get("value", "")))
        if pattern is not None:
            counts[pattern] = counts.get(pattern, 0) + n
    if total <= 0:
        return []
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    return [{"pattern": pattern, "share": round(n / total, 4)} for pattern, n in ranked]


def pattern_hint(patterns: list[dict[str, Any]]) -> str | None:
    """The column's pattern when one shape covers most of it (a code: SO43659, 2024-03); free
    text has none."""
    if patterns and float(patterns[0]["share"]) >= PATTERN_HINT_SHARE:
        return str(patterns[0]["pattern"])
    return None


def _or_null(value: Any) -> Any:
    return null() if value is None else value


def _number(value: Any) -> float | None:
    return None if value is None else float(value)


async def _profile_pg_table(
    conn: Any, table: dict[str, Any]
) -> dict[tuple[str, str, str], dict[str, Any]]:
    schema_name, table_name = str(table["schema_name"]), str(table["table_name"])
    table_sql = _quote_identifier(schema_name, table_name)
    estimate = int(cast(Any, table.get("row_estimate")) or 0)
    sampled = estimate > PROFILE_SAMPLE_ABOVE
    source_sql = (
        f"{table_sql} TABLESAMPLE SYSTEM ({max(0.01, PROFILE_SAMPLE_ROWS / estimate * 100):.4f})"
        if sampled
        else table_sql
    )
    columns = list(cast(list[dict[str, Any]], table["columns"]))
    exprs: list[tuple[str, str, bool]] = []  # name, SQL, binary
    kinds: dict[str, str] = {}  # name -> normalized type, of the columns DF-10 profiles deeper
    for column in columns:
        name = str(column["name"])
        data_type = str(column.get("data_type", "")).lower()
        column_sql = f'"{name.replace(chr(34), chr(34) * 2)}"'
        if data_type in _PROFILED_AS_TEXT:
            column_sql = f"{column_sql}::text"
        exprs.append((name, column_sql, data_type in _BINARY))
        normalized = str(column.get("normalized_type") or _normalized_type(data_type))
        # A personal column by its name is not read past its counts; nor are its quantiles.
        if not _is_sensitive_column(name, table_name) and data_type not in _BINARY:
            kinds[name] = normalized
    stats: dict[str, Any] = {}
    sample_rows = 0
    for start in range(0, len(exprs), COLUMNS_PER_SCAN):
        group = exprs[start : start + COLUMNS_PER_SCAN]
        parts = ["count(*)::bigint AS n"]
        fractions = "ARRAY[" + ", ".join(str(q) for q in QUANTILES) + "]"
        for i, (name, column_sql, binary) in enumerate(group):
            parts.append(f"count(*) FILTER (WHERE {column_sql} IS NULL)::bigint AS z{i}")
            parts.append(f"count(DISTINCT {column_sql})::bigint AS d{i}")
            if binary:
                parts.append(f"NULL::text AS lo{i}, NULL::text AS hi{i}")
            else:
                parts.append(f"min({column_sql})::text AS lo{i}, max({column_sql})::text AS hi{i}")
            # DF-10, on the same sample: a number's quantiles interpolated, a date's taken from
            # the values (percentile_cont has no dates), a string's lengths.
            kind = kinds.get(name)
            if kind in _NUMERIC:
                parts.append(
                    f"percentile_cont({fractions}) WITHIN GROUP "
                    f"(ORDER BY {column_sql}::double precision) AS q{i}"
                )
                parts.append(
                    f"min({column_sql})::double precision AS nlo{i}, "
                    f"max({column_sql})::double precision AS nhi{i}"
                )
            elif kind in _TEMPORAL:
                parts.append(
                    f"(percentile_disc({fractions}) WITHIN GROUP (ORDER BY {column_sql}))::text[] AS q{i}"
                )
            elif kind == "string":
                parts.append(
                    f"min(length({column_sql}::text)) AS lmin{i}, "
                    f"max(length({column_sql}::text)) AS lmax{i}, "
                    f"avg(length({column_sql}::text))::double precision AS lavg{i}"
                )
        row = await conn.fetchrow(f"SELECT {', '.join(parts)} FROM {source_sql}")
        sample_rows = int(row["n"] or 0)
        for i, (name, _, _) in enumerate(group):
            kind = kinds.get(name)
            quantiles = row[f"q{i}"] if kind in _NUMERIC or kind in _TEMPORAL else None
            stats[name] = {
                "nulls": int(row[f"z{i}"] or 0),
                "distinct": int(row[f"d{i}"] or 0),
                "lo": row[f"lo{i}"],
                "hi": row[f"hi{i}"],
                "quantiles": (
                    {
                        f"p{round(q * 100):02d}": (
                            _number(v) if kind in _NUMERIC else (None if v is None else str(v))
                        )
                        for q, v in zip(QUANTILES, quantiles, strict=True)
                    }
                    if quantiles is not None and any(v is not None for v in quantiles)
                    else None
                ),
                "range": (
                    (_number(row[f"nlo{i}"]), _number(row[f"nhi{i}"])) if kind in _NUMERIC else None
                ),
                "length_stats": (
                    {
                        "min": int(row[f"lmin{i}"]),
                        "max": int(row[f"lmax{i}"]),
                        "avg": round(float(row[f"lavg{i}"]), 2),
                    }
                    if kind == "string" and row[f"lmin{i}"] is not None
                    else None
                ),
            }
    profiles: dict[tuple[str, str, str], dict[str, Any]] = {}
    for name, column_sql, binary in exprs:
        s = stats[name]
        category = s["distinct"] <= MAX_CATEGORY_CARDINALITY and not binary
        values: list[dict[str, Any]] = []
        # A string column's patterns read from PATTERN_SAMPLE values, most frequent first.
        limit = (
            MAX_CATEGORY_CARDINALITY
            if category
            else (PATTERN_SAMPLE if kinds.get(name) == "string" else TOP_VALUES)
        )
        histogram: dict[str, Any] | None = None
        bounds = s["range"]
        if bounds is not None and bounds[0] is not None and bounds[1] is not None:
            lo, hi = bounds
            if hi > lo:
                # width_bucket puts the maximum in bin n+1: it belongs to the last bin.
                bins = await conn.fetch(
                    f"""
                    SELECT least(width_bucket({column_sql}::double precision, $1, $2, $3), $3)
                               AS bin,
                           count(*)::bigint AS n
                    FROM {source_sql}
                    WHERE {column_sql} IS NOT NULL
                    GROUP BY 1
                    """,
                    lo,
                    hi,
                    HISTOGRAM_BINS,
                )
                counts = [0] * HISTOGRAM_BINS
                for b in bins:
                    counts[int(b["bin"]) - 1] += int(b["n"])
                histogram = {"lo": lo, "hi": hi, "bins": counts}
            else:
                # One value only: a single bin holds every row that has it.
                histogram = {"lo": lo, "hi": hi, "bins": [sample_rows - s["nulls"]]}
        if not _is_sensitive_column(name, table_name) and not binary:
            top = await conn.fetch(
                f"""
                SELECT {column_sql}::text AS value, count(*)::bigint AS value_count
                FROM {table_sql if category else source_sql}
                WHERE {column_sql} IS NOT NULL
                GROUP BY {column_sql}
                ORDER BY value_count DESC, value
                LIMIT {limit}
                """
            )
            values = [
                {
                    "value": _profile_value(name, r["value"], table_name),
                    "count": int(r["value_count"]),
                }
                for r in top
            ]
        patterns = value_patterns(values) if kinds.get(name) == "string" else []
        profiles[(schema_name, table_name, name)] = {
            "sample_rows": sample_rows,
            "null_ratio": decimal.Decimal(str(s["nulls"] / sample_rows))
            if sample_rows
            else decimal.Decimal("0"),
            # On a sampled table the distinct count is the sample's: a lower bound.
            "distinct_est": s["distinct"],
            "min_value": None if _is_sensitive_column(name, table_name) else s["lo"],
            "max_value": None if _is_sensitive_column(name, table_name) else s["hi"],
            "top_values": values[:TOP_VALUES],
            # Every value of a category column, for the value index (GEN-23).
            "category_values": values if category else [],
            "quantiles": s["quantiles"],
            "histogram": histogram,
            "length_stats": s["length_stats"],
            "value_patterns": patterns or None,
            "pattern_hint": pattern_hint(patterns),
        }
    return profiles


async def _read_activity(conn: Any, tables: list[dict[str, Any]]) -> None:
    """DF-10: a PostgreSQL table's writes and last analyze, from pg_stat_user_tables, onto each
    table found (`activity`). The counters are the server's since its statistics were last reset:
    a change between two scans says the table moved, the totals alone say little."""
    if not tables:
        return
    try:
        rows = await conn.fetch(
            """
            SELECT schemaname, relname, n_tup_ins, n_tup_upd, n_tup_del, n_live_tup,
                   last_analyze, last_autoanalyze, now() AS observed_at
            FROM pg_stat_user_tables
            WHERE schemaname || '.' || relname = ANY($1::text[])
            """,
            [f"{t['schema_name']}.{t['table_name']}" for t in tables],
        )
    except asyncpg.PostgresError as exc:
        # Freshness is a hint: a server that hides its statistics costs the profile nothing.
        logger.warning("pg_stat_user_tables not read (%s)", type(exc).__name__)
        return
    by_name = {(str(r["schemaname"]), str(r["relname"])): r for r in rows}
    for table in tables:
        r = by_name.get((str(table["schema_name"]), str(table["table_name"])))
        if r is None:
            continue
        table["activity"] = {
            "n_tup_ins": int(r["n_tup_ins"] or 0),
            "n_tup_upd": int(r["n_tup_upd"] or 0),
            "n_tup_del": int(r["n_tup_del"] or 0),
            "n_live_tup": int(r["n_live_tup"] or 0),
            "last_analyze": r["last_analyze"].isoformat() if r["last_analyze"] else None,
            "last_autoanalyze": (
                r["last_autoanalyze"].isoformat() if r["last_autoanalyze"] else None
            ),
            "observed_at": r["observed_at"].isoformat(),
        }


# The connection itself is gone: what is left of the run cannot be read now (UC-04-02 E2).
CONNECTION_LOST = (
    asyncpg.InterfaceError,
    asyncpg.exceptions.ConnectionDoesNotExistError,
    asyncpg.exceptions.AdminShutdownError,
    asyncpg.exceptions.CannotConnectNowError,
    ConnectionError,
    OSError,
)


def _label(table: dict[str, Any]) -> str:
    return f"{table['schema_name']}.{table['table_name']}"


def resumed(tables: list[dict[str, Any]], resume_from: str | None) -> list[dict[str, Any]]:
    """The tables from `resume_from` on, in the scan's order (schema, then table name); all of
    them when there is nothing to resume or the table is gone."""
    if not resume_from:
        return tables
    ordered = sorted(tables, key=_label)
    labels = [_label(t) for t in ordered]
    if resume_from not in labels:
        return [t for t in ordered if _label(t) > resume_from] or tables
    return ordered[labels.index(resume_from) :]


async def _profile_source(
    source: catalog.Source,
    tables: list[dict[str, Any]],
    skipped: list[dict[str, str]] | None = None,
    progress: dict[str, Any] | None = None,
) -> dict[tuple[str, str, str], dict[str, Any]]:
    """Profile current source tables with bounded aggregates, never returning raw rows. A table
    whose profile fails is appended to `skipped` with why (AC-04-02-04). When the connection is
    lost, the tables profiled so far are kept and progress["resume_from"] names the table the next
    run starts from (AC-04-02-05)."""
    credentials = await secrets().read(source.org_id, source.secret_ref)
    if registry.driver(source.kind).capabilities.profile == "clickhouse_http":
        async with httpx.AsyncClient(
            timeout=min(int(source.query_timeout_s or 120), 300)
        ) as client:
            run = source_meta.clickhouse_run(
                client,
                _clickhouse_url(source),
                _clickhouse_schemas(source)[0],
                (credentials.user, credentials.password),
            )
            return await source_meta.profile(
                source, tables, run, _is_sensitive_column, _profile_value
            )
    if registry.driver(source.kind).capabilities.stream != "asyncpg":
        run = source_meta.driver_run(source, credentials.user, credentials.password)
        return await source_meta.profile(source, tables, run, _is_sensitive_column, _profile_value)
    conn = await asyncpg.connect(
        host=source.host,
        port=source.port or 5432,
        database=source.database_name,
        user=credentials.user,
        password=credentials.password,
        ssl=_ssl_mode(source),
        timeout=30,
        statement_cache_size=0,
        server_settings={"application_name": "dataagent-schema-profile"},
    )
    profiles: dict[tuple[str, str, str], dict[str, Any]] = {}
    timeout_ms = min(int(source.query_timeout_s or 120), 300) * 1000
    try:
        await conn.execute(f"SET statement_timeout = {timeout_ms}")
        await _read_activity(conn, tables)
        for table in sorted(tables, key=_label):
            try:
                profiles.update(await _profile_pg_table(conn, table))
            except CONNECTION_LOST as exc:
                logger.warning("profile stopped at %s (%s)", _label(table), type(exc).__name__)
                if progress is not None:
                    progress["resume_from"] = _label(table)
                break
            except asyncpg.PostgresError as exc:
                # One table that cannot be read (rights, a timeout, a type it cannot compare)
                # does not cost the scan the others; the run says which and why (UC-04-02 E1).
                logger.warning(
                    "profile of %s.%s skipped (%s)",
                    table["schema_name"],
                    table["table_name"],
                    type(exc).__name__,
                )
                if skipped is not None:
                    reason = (
                        f"Truy vấn thống kê quá {timeout_ms // 1000} giây, bỏ qua hồ sơ bảng này."
                        if isinstance(exc, asyncpg.QueryCanceledError)
                        else f"Không lập được hồ sơ ({type(exc).__name__})."
                    )
                    skipped.append(
                        {"table": f"{table['schema_name']}.{table['table_name']}", "reason": reason}
                    )
    finally:
        with contextlib.suppress(*CONNECTION_LOST):
            await conn.close()
    return profiles


async def _resume_point(session: Any, source_id: uuid.UUID) -> str | None:
    """Where the source's last profile run stopped, when it stopped short (resume_from)."""
    last = await session.scalar(
        select(catalog.ScanRun)
        .where(
            catalog.ScanRun.source_id == source_id,
            catalog.ScanRun.kind == "profile",
            catalog.ScanRun.status.in_(("succeeded", "partial", "failed")),
        )
        .order_by(catalog.ScanRun.started_at.desc())
        .limit(1)
    )
    return last.resume_from if last is not None else None


async def mirror_linked(session: Any, primary: catalog.Dataset) -> None:
    """AC-04-04-03: the datasets other Data Spaces hold of this table follow its structure. A
    column the table gained arrives with what its own Data Space knows of it (its personal-data
    label included); one it lost is closed; a column both still have keeps what the other Data
    Space said of it, its masking among it. Their enabling and policies stay their own."""
    linked = (
        await session.scalars(
            select(catalog.Dataset).where(
                catalog.Dataset.source_id == primary.source_id,
                catalog.Dataset.schema_name == primary.schema_name,
                catalog.Dataset.table_name == primary.table_name,
                catalog.Dataset.id != primary.id,
                catalog.Dataset.deleted_at.is_(None),
            )
        )
    ).all()
    if not linked:
        return
    live = catalog.ColumnMeta.removed_in_version.is_(None)
    source_columns = {
        c.name: c
        for c in (
            await session.scalars(
                select(catalog.ColumnMeta).where(catalog.ColumnMeta.dataset_id == primary.id, live)
            )
        ).all()
    }
    version = int(primary.current_version or 1)
    for other in linked:
        theirs = {
            c.name: c
            for c in (
                await session.scalars(
                    select(catalog.ColumnMeta).where(
                        catalog.ColumnMeta.dataset_id == other.id, live
                    )
                )
            ).all()
        }
        for name, column in theirs.items():
            if name not in source_columns:
                column.removed_in_version = version
        for name, column in source_columns.items():
            if name in theirs:
                theirs[name].ordinal = column.ordinal
                continue
            session.add(
                catalog.ColumnMeta(
                    id=uuid7(),
                    org_id=primary.org_id,
                    dataset_id=other.id,
                    dataset_version=version,
                    name=name,
                    ordinal=column.ordinal,
                    data_type=column.data_type,
                    normalized_type=column.normalized_type,
                    is_nullable=column.is_nullable,
                    is_key=column.is_key,
                    pii_label=column.pii_label,
                    pii_confirmed=column.pii_confirmed,
                    pii_evidence=column.pii_evidence,
                    created_by=column.created_by,
                )
            )
        other.current_version = version
        other.row_estimate = primary.row_estimate


async def scan_schema(event: Event) -> None:
    run_id = uuid.UUID(str(event.payload["scan_run_id"]))
    source_id = uuid.UUID(str(event.payload["source_id"]))
    requested = event.payload.get("tables")
    async with scoped_session(ROLE, event.org_id, event.payload.get("requested_by")) as session:
        run = await session.scalar(
            select(catalog.ScanRun)
            .where(
                catalog.ScanRun.id == run_id,
                catalog.ScanRun.org_id == event.org_id,
                catalog.ScanRun.status == "running",
            )
            .with_for_update()
        )
        source = await session.scalar(
            select(catalog.Source).where(
                catalog.Source.id == source_id,
                catalog.Source.org_id == event.org_id,
            )
        )
        if run is None or source is None or run.kind not in ("schema", "profile"):
            return
        # A profile run of the whole source picks up where the last one lost its connection.
        resume_from = (
            await _resume_point(session, source_id)
            if run.kind == "profile" and not requested
            else None
        )
    try:
        found = await _scan_source(source, requested if isinstance(requested, list) else None)
        skipped: list[dict[str, str]] = []
        progress: dict[str, Any] = {}
        profiles = (
            await _profile_source(source, resumed(found, resume_from), skipped, progress)
            if run.kind == "profile"
            else {}
        )
        if profiles:
            async with scoped_session(ROLE, event.org_id) as session:
                packs = (await ingest_profile.load(session, source.data_space_id)).pii_packs
            _redact_personal(profiles, packs)
        relationship_proposals: list[dict[str, Any]] = []
        breaking: list[schema_changes.Pending] = []
        additive_notices: list[dict[str, Any]] = []
        value_samples: list[tuple[uuid.UUID, str, object]] = []
        rule_proposals: list[proposed_rules.Proposal] = []
        now = datetime.datetime.now(datetime.UTC)
        async with scoped_session(ROLE, event.org_id, event.payload.get("requested_by")) as session:
            run = await session.scalar(
                select(catalog.ScanRun).where(catalog.ScanRun.id == run_id).with_for_update()
            )
            datasets_by_name: dict[tuple[str, str], catalog.Dataset] = {}
            for item in found:
                table_label = f"{item['schema_name']}.{item['table_name']}"
                try:
                    # RES-22: one table that fails to write does not roll back the others.
                    async with session.begin_nested():
                        existing = await session.scalar(
                            select(catalog.Dataset)
                            .where(
                                catalog.Dataset.org_id == event.org_id,
                                catalog.Dataset.source_id == source_id,
                                # The source's own Data Space; another one that took the table
                                # has a dataset of its own, kept in step below (AC-04-04-03).
                                catalog.Dataset.data_space_id == source.data_space_id,
                                catalog.Dataset.schema_name == item["schema_name"],
                                catalog.Dataset.table_name == item["table_name"],
                                catalog.Dataset.deleted_at.is_(None),
                            )
                            .with_for_update()
                        )
                        dataset = existing or catalog.Dataset(
                            id=uuid7(),
                            org_id=event.org_id,
                            source_id=source_id,
                            data_space_id=source.data_space_id,
                            origin="source",
                            schema_name=str(item["schema_name"]),
                            table_name=str(item["table_name"]),
                            object_kind=str(item["object_kind"]),
                            row_estimate=int(item["row_estimate"]),
                            created_by=event.payload.get("requested_by"),
                        )
                        if "can_select" in item:
                            # DF-13: None where the engine does not say (ClickHouse, a MySQL role).
                            dataset.can_select = item["can_select"]
                        if item.get("activity") is not None:
                            # DF-10: what the source says of the table's writes, on a profile run.
                            dataset.source_activity = item["activity"]
                        session.add(dataset)
                        await session.flush()
                        datasets_by_name[(str(item["schema_name"]), str(item["table_name"]))] = (
                            dataset
                        )
                        version = int(dataset.current_version or 1)
                        if existing is not None and run.kind == "schema":
                            # UC-04-03: the table was read again; its structure may have moved.
                            found_columns = cast(list[dict[str, Any]], item["columns"])
                            d = schema_changes.diff(
                                await schema_changes.current_columns(session, existing),
                                found_columns,
                            )
                            if d.change == "additive":
                                await schema_changes.write_version(
                                    session,
                                    existing,
                                    found_columns,
                                    d,
                                    org_id=event.org_id,
                                    by=event.payload.get("requested_by"),
                                    scan_run_id=run_id,
                                    proposal_id=None,
                                    now=now,
                                )
                                additive_notices.append(
                                    {
                                        "dataset_id": existing.id,
                                        "data_space_id": existing.data_space_id,
                                        "table": table_label,
                                        "added": [c["name"] for c in d.added],
                                    }
                                )
                            elif d.change == "breaking":
                                await schema_changes.break_contract(
                                    session, existing.id, d, now=now
                                )
                                breaking.append(
                                    schema_changes.Pending(
                                        dataset_id=existing.id,
                                        data_space_id=existing.data_space_id,
                                        table=table_label,
                                        from_version=version,
                                        columns=found_columns,
                                        diff=d,
                                    )
                                )
                        if existing is None:
                            columns = item["columns"]
                            schema_hash = schema_changes.schema_hash(
                                cast(list[dict[str, Any]], columns)
                            )
                            session.add(
                                catalog.DatasetVersion(
                                    id=uuid7(),
                                    org_id=event.org_id,
                                    dataset_id=dataset.id,
                                    version=version,
                                    schema_hash=schema_hash,
                                    valid_from=now,
                                    scan_run_id=run_id,
                                    created_by=event.payload.get("requested_by"),
                                )
                            )
                            for column in columns:
                                session.add(
                                    catalog.ColumnMeta(
                                        id=uuid7(),
                                        org_id=event.org_id,
                                        dataset_id=dataset.id,
                                        dataset_version=version,
                                        name=str(column["name"]),
                                        ordinal=int(column["ordinal"]),
                                        data_type=str(column["data_type"]),
                                        normalized_type=str(column["normalized_type"]),
                                        is_nullable=bool(column["is_nullable"]),
                                        is_key=bool(column.get("is_key", False)),
                                        created_by=event.payload.get("requested_by"),
                                    )
                                )
                        await session.flush()
                        await mirror_linked(session, dataset)
                except Exception as exc:  # noqa: BLE001 - one table must not fail the scan (RES-22)
                    logger.warning(
                        "schema scan of %s skipped (%s)", table_label, type(exc).__name__
                    )
                    skipped.append(
                        {"table": table_label, "reason": f"{type(exc).__name__}: {exc}"[:240]}
                    )
                    continue
            if run.kind == "schema":
                for item in found:
                    from_dataset = datasets_by_name.get(
                        (str(item["schema_name"]), str(item["table_name"]))
                    )
                    if from_dataset is None:
                        continue
                    for foreign_key in item.get("foreign_keys", []):
                        to_dataset = datasets_by_name.get(
                            (str(foreign_key["parent_schema"]), str(foreign_key["parent_table"]))
                        )
                        if to_dataset is None:
                            continue
                        child_column = str(foreign_key["child_column"])
                        parent_column = str(foreign_key["parent_column"])
                        if not any(
                            proposal["from_dataset_id"] == from_dataset.id
                            and proposal["to_dataset_id"] == to_dataset.id
                            and proposal["from_columns"] == [child_column]
                            and proposal["to_columns"] == [parent_column]
                            for proposal in relationship_proposals
                        ):
                            relationship_proposals.append(
                                {
                                    "from_dataset_id": from_dataset.id,
                                    "from_columns": [child_column],
                                    "to_dataset_id": to_dataset.id,
                                    "to_columns": [parent_column],
                                    "cardinality": _cardinality_for_foreign_key(
                                        bool(foreign_key["child_unique"])
                                    ),
                                }
                            )
            else:
                for item in found:
                    profiled = datasets_by_name.get(
                        (str(item["schema_name"]), str(item["table_name"]))
                    )
                    if profiled is None:
                        continue
                    # Every column the current version has, whichever version recorded it
                    # (ColumnMeta.dataset_version is the first version with the column).
                    columns = (
                        await session.scalars(
                            schema_changes.live_columns(
                                profiled.id, int(profiled.current_version or 1)
                            )
                        )
                    ).all()
                    for column in columns:
                        profile = profiles.get(
                            (str(item["schema_name"]), str(item["table_name"]), column.name)
                        )
                        if profile is None:
                            continue
                        session.add(
                            catalog.ColumnProfile(
                                id=uuid7(),
                                org_id=event.org_id,
                                column_id=column.id,
                                scan_run_id=run_id,
                                sample_rows=int(profile["sample_rows"]),
                                null_ratio=profile["null_ratio"],
                                distinct_est=int(profile["distinct_est"]),
                                min_value=profile["min_value"],
                                max_value=profile["max_value"],
                                top_values=profile["top_values"],
                                pattern_hint=profile.get("pattern_hint"),
                                # An absent measure is SQL NULL, not JSON null: the
                                # ORM writes None to a JSONB column as 'null'.
                                quantiles=_or_null(profile.get("quantiles")),
                                histogram=_or_null(profile.get("histogram")),
                                length_stats=_or_null(profile.get("length_stats")),
                                value_patterns=_or_null(profile.get("value_patterns")),
                            )
                        )
                        rule_proposals.extend(
                            proposed_rules.propose(
                                profiled.id,
                                column.name,
                                column.normalized_type,
                                is_nullable=column.is_nullable,
                                is_key=column.is_key,
                                # A masked value ("***") never reaches a rule either way.
                                personal=profile.get("pii_label") is not None
                                or column.pii_label is not None
                                or _is_sensitive_column(column.name, str(item["table_name"])),
                                profile=profile,
                            )
                        )
                        if profile.get("pii_label"):
                            if column.pii_label is None:
                                column.pii_label = str(profile["pii_label"])
                            if profile.get("pii_evidence"):
                                column.pii_evidence = {
                                    **profile["pii_evidence"],
                                    "scan_run_id": str(run_id),
                                }
                            # A personal column's values are no category of the value index.
                            continue
                        # Free text is not a category list. A dimension over it stays
                        # hand-seeded rather than matching a question to a sentence.
                        distinct_raw = profile["distinct_est"]
                        distinct = distinct_raw if isinstance(distinct_raw, int) else 0
                        # The whole category, not its top ten: a filter on a member past the
                        # tenth ("Hải Phòng" of 63 provinces) was otherwise never recognised.
                        category_values = profile.get("category_values") or profile["top_values"]
                        if (
                            distinct <= MAX_CATEGORY_CARDINALITY
                            and isinstance(category_values, list)
                            and category_values
                        ):
                            value_samples.append((profiled.id, column.name, category_values))
            scanned = len(found) - len({item["table"] for item in skipped})
            run.tables_total = len(found)
            run.tables_scanned = scanned
            run.tables_skipped = skipped
            run.resume_from = progress.get("resume_from")
            run.status = "partial" if skipped or run.resume_from else "succeeded"
            run.finished_at = now
            session.add(
                catalog.Outbox(
                    id=uuid7(),
                    org_id=event.org_id,
                    aggregate_type="scan_run",
                    aggregate_id=run_id,
                    event_type="scan.completed",
                    payload={
                        "scan_run_id": str(run_id),
                        "source_id": str(source_id),
                        "tables_scanned": scanned,
                        "tables_skipped": len(skipped),
                        "status": run.status,
                    },
                )
            )
        for notice in additive_notices:
            # AC-04-03-03: additive column → notification only, no proposal.
            await schema_changes.notify_additive(
                org_id=event.org_id,
                user_id=event.payload.get("requested_by") or source.created_by,
                data_space_id=notice["data_space_id"],
                dataset_id=notice["dataset_id"],
                table=notice["table"],
                added=notice["added"],
            )
        if breaking:
            # UC-04-03 AC-07: a removed or retyped column waits for a person; the scan writes
            # nothing of it, and asks once per table and new structure.
            proposer = event.payload.get("requested_by") or source.created_by
            if proposer is not None:
                await schema_changes.propose(event, breaking, uuid.UUID(str(proposer)))
        if rule_proposals:
            # DF-11: drafts a steward turns active; a rule already there, in any status, stays.
            written = await proposed_rules.write(
                event.org_id,
                source.data_space_id,
                rule_proposals,
                event.payload.get("requested_by"),
            )
            logger.info("scan %s proposed %d quality rules", run_id, written)
        if relationship_proposals:
            async with scoped_session(
                RELATIONSHIP_ROLE, event.org_id, event.payload.get("requested_by")
            ) as relation_session:
                for proposal in relationship_proposals:
                    recorded = (
                        await relation_session.scalars(
                            select(context.Relationship).where(
                                context.Relationship.org_id == event.org_id,
                                context.Relationship.from_dataset_id == proposal["from_dataset_id"],
                                context.Relationship.to_dataset_id == proposal["to_dataset_id"],
                                context.Relationship.status != "rejected",
                            )
                        )
                    ).all()
                    if any(
                        relation.from_columns == proposal["from_columns"]
                        and relation.to_columns == proposal["to_columns"]
                        for relation in recorded
                    ):
                        continue
                    relation = context.Relationship(
                        id=uuid7(),
                        org_id=event.org_id,
                        data_space_id=source.data_space_id,
                        from_dataset_id=proposal["from_dataset_id"],
                        from_columns=proposal["from_columns"],
                        to_dataset_id=proposal["to_dataset_id"],
                        to_columns=proposal["to_columns"],
                        cardinality=proposal["cardinality"],
                        origin="inferred",
                        status="pending_review",
                        created_by=event.payload.get("requested_by"),
                    )
                    relation_session.add(relation)
                    relation_session.add(
                        context.Outbox(
                            id=uuid7(),
                            org_id=event.org_id,
                            aggregate_type="relationship",
                            aggregate_id=relation.id,
                            event_type="relationship.created",
                            payload={
                                "relationship_id": str(relation.id),
                                "data_space_id": str(source.data_space_id),
                                "status": "pending_review",
                            },
                        )
                    )
        if value_samples:
            async with scoped_session(
                RELATIONSHIP_ROLE, event.org_id, event.payload.get("requested_by")
            ) as index_session:
                await _refresh_value_index(index_session, event.org_id, value_samples)
    except Exception:
        async with scoped_session(ROLE, event.org_id, event.payload.get("requested_by")) as session:
            run = await session.scalar(
                select(catalog.ScanRun).where(catalog.ScanRun.id == run_id).with_for_update()
            )
            if run is not None:
                run.status = "failed"
                run.finished_at = datetime.datetime.now(datetime.UTC)
        raise


HANDLERS: dict[str, Handler] = {EVENT_TYPE: scan_schema}
