"""An extracted value checked against the structured data it must agree with (UC-05-06 E,
AC-05-06-03).

A schema says how its documents join the Data Space's tables in `join_key`: the table
(`dataset_id`), its key column (`column`) and the field of the record that holds the key
(`field`), e.g. a loan contract's number and Core banking's contract code. A number field that
names a `check` (`column`, and the `tolerance` it may differ by, in the field's unit) is compared
with that column of the row the key finds. A value further from it than the tolerance is a
mismatch: the record goes to the review queue with an open field_mismatch issue saying both
values, and the extracted dataset leaves it out until a person decides.

The comparison is a rule, never the model's: the extracted value is read as the field's type the
way the dataset reads it (extracted_dataset.typed) and only a checked value (its quote found) is
compared. The source row is read through the executor as the schema's author and its last editor,
both of whom must be able to read it (as a quality rule runs, quality.evaluate): a schema cannot
look into a table its people may not. Nothing to compare (no key, no row, two rows for one key,
a source that does not answer) is not a mismatch; it is logged. A column the catalogue labels
personal data is never compared, and the issue never holds the source's value (Mismatch.detail).
"""

from __future__ import annotations

import decimal
import logging
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlglot import exp

from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import catalog, document
from libs.sql_guard import SqlRejected, dialect_of
from libs.tabular import profile as ingest_profile
from services.worker_agent.documents import extracted_dataset as ed

log = logging.getLogger(__name__)

ROLE = "svc_document"


@dataclass(frozen=True)
class Mismatch:
    field: str
    extracted: decimal.Decimal
    source: decimal.Decimal
    tolerance: decimal.Decimal
    dataset_id: uuid.UUID

    def detail(self) -> dict[str, Any]:
        """What the review queue shows: that the field differs, never the source's value nor the
        difference (which gives the value back). The source row was read with the schema's
        author's rights; a reviewer of the queue may not read that table (security review)."""
        return {
            "field": self.field,
            "reason": "differs_from_source",
            "value": str(self.extracted),
            "tolerance": str(self.tolerance),
            "dataset_id": str(self.dataset_id),
        }


def _number(value: Any) -> decimal.Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return decimal.Decimal(str(value))
    except decimal.InvalidOperation:
        return None


def checked_fields(fields: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The fields that name a check, by name: a number, not personal data, not a list."""
    out = {}
    for f in fields:
        check = f.get("check")
        if (
            isinstance(check, dict)
            and check.get("column")
            and not f.get("pii")
            and not ed.is_list(f)
            and ed.column_type(f) == "numeric"
        ):
            out[str(f["name"])] = f
    return out


def lookup_sql(
    schema_name: str,
    table_name: str,
    key_column: str,
    key: str,
    columns: list[str],
    dialect: str,
) -> str:
    """The checked columns of the rows whose key is `key`, two at most (two is ambiguous)."""
    return (
        exp.select(*[exp.column(c, quoted=True) for c in columns])
        .from_(exp.table_(table_name, db=schema_name, quoted=True))
        .where(
            exp.EQ(
                this=exp.cast(
                    exp.column(key_column, quoted=True), exp.DataType.build("VARCHAR(255)")
                ),
                expression=exp.Literal.string(key),
            )
        )
        .limit(2)
        .sql(dialect=dialect)
    )


async def check(
    org_id: uuid.UUID,
    schema_id: uuid.UUID,
    data_space_id: uuid.UUID,
    fields: list[dict[str, Any]],
    values: dict[str, Any],
    confidence: dict[str, float],
    profile: ingest_profile.Profile,
) -> list[Mismatch]:
    from services.worker_agent.quality import _source
    from services.worker_agent.query.executor import run_query
    from services.worker_agent.questions import secrets

    wanted = checked_fields(fields)
    if not wanted:
        return []
    async with scoped_session(ROLE, org_id) as session:
        schema = await session.get(document.ExtractionSchema, schema_id)
    join = schema.join_key if schema is not None and isinstance(schema.join_key, dict) else {}
    key_field, key_column = str(join.get("field") or ""), str(join.get("column") or "")
    by_name = {str(f["name"]): f for f in fields}
    if schema is None or not join.get("dataset_id") or not key_column or key_field not in by_name:
        log.info("cross-check | schema %s names checks but no usable join_key", schema_id)
        return []
    key = values.get(key_field)
    if (
        key is None
        or by_name[key_field].get("pii")
        or float(confidence.get(key_field) or 0.0) < ed.CHECKED
    ):
        return []
    principals = list(dict.fromkeys(p for p in (schema.created_by, schema.updated_by) if p))
    if not principals:
        return []
    author = principals[0]
    async with scoped_session("svc_catalog", org_id, author) as session:
        dataset = await session.get(catalog.Dataset, uuid.UUID(str(join["dataset_id"])))
        # Only a live table of the collection's own Data Space.
        if (
            dataset is None
            or dataset.data_space_id != data_space_id
            or dataset.deleted_at is not None
            or not dataset.enabled
        ):
            log.info("cross-check | schema %s: its join table is not readable here", schema_id)
            return []
        source = await _source(session, dataset, org_id)
        # A personal-data column is not read to be compared, whoever wrote the check.
        personal = {
            str(n).lower()
            for n in (
                await session.scalars(
                    select(catalog.ColumnMeta.name).where(
                        catalog.ColumnMeta.dataset_id == dataset.id,
                        catalog.ColumnMeta.removed_in_version.is_(None),
                        catalog.ColumnMeta.pii_label.is_not(None),
                    )
                )
            ).all()
        }
    if source is None:
        return []
    wanted = {n: f for n, f in wanted.items() if str(f["check"]["column"]).lower() not in personal}
    if not wanted:
        return []
    names = list(wanted)
    columns = [str(wanted[n]["check"]["column"]) for n in names]
    try:
        sql = lookup_sql(
            dataset.schema_name,
            dataset.table_name,
            key_column,
            str(key),
            columns,
            dialect_of(source.kind),
        )
    except SqlRejected:
        return []
    rows: list[Any] = []
    for principal in principals:
        outcome = await run_query(
            org_id=org_id,
            data_space_id=data_space_id,
            principal_id=principal,
            caller_kind="ad_hoc",
            caller_id=schema_id,
            source=source,
            sql=sql,
            secrets=secrets(),
            limit=2,
        )
        if not outcome.ok:
            log.info(
                "cross-check | schema %s: the source did not answer (%s)", schema_id, outcome.status
            )
            return []
        if principal == author:
            rows = list(outcome.rows)
    if len(rows) != 1:
        log.info("cross-check | schema %s: %d source rows for one key", schema_id, len(rows))
        return []
    found: list[Mismatch] = []
    for index, name in enumerate(names):
        f = wanted[name]
        if float(confidence.get(name) or 0.0) < ed.CHECKED:
            continue
        try:
            extracted = _number(ed.typed(f, values.get(name), profile))
        except (ValueError, decimal.InvalidOperation, ArithmeticError):
            continue
        source_value = _number(rows[0][index])
        tolerance = _number(f["check"].get("tolerance")) or decimal.Decimal(0)
        if extracted is None or source_value is None:
            continue
        if abs(extracted - source_value) > tolerance:
            found.append(Mismatch(name, extracted, source_value, tolerance, dataset.id))
    return found
