"""A Data Space's semantic model as a YAML file, in and out (R1-06, D4: our model, an open format).

The file follows MetricFlow's layout, so a model written for dbt reads mostly as is and ours reads
in a MetricFlow editor: `semantic_models` (one per entity: its table, key, dimensions, measures),
then `metrics`. Where our model differs, the file says it our way:

    version: 1
    semantic_models:
      - name: don_hang                  # entity code
        label: Đơn hàng
        model: sales.orders             # schema.table of a catalogued dataset, or its id
        primary_key: [order_id]
        dimensions:
          - {name: ngay, label: Ngày, type: time, expr: order_date}
          - {name: kenh, label: Kênh, type: categorical, expr: channel}
        measures:
          - {name: doanh_thu, label: Doanh thu, agg: sum, expr: amount}
          - {name: gia_von, label: Giá vốn, agg: sum, expr: cost}
    relationships:
      - {from: sales.orders, from_columns: [store_id], to: sales.stores, to_columns: [id],
         cardinality: many_to_one}
    metrics:
      - name: GROSS_MARGIN
        label: Biên lợi nhuận gộp
        expr: (doanh_thu - gia_von) / doanh_thu * 100  # over measure codes
        period_semantics: sum_over_period
        time_grain: month
        time_dimension: ngay            # the time it is read along (GEN-22)
        unit: "%"
        dimensions: [kenh]              # the cuts the owner allows (BR-81)
        filters: [{dimension: kenh, op: "!=", values: [NOI_BO]}]

`synonyms` are the other ways people say a metric, a dimension or a dimension's value
(`{phrase: revenue, metric: DOANH_THU}`, `{phrase: USA, dimension: quoc_gia, value: United States}`):
imported pending_review, each a proposal for review, never active; the export writes the active
ones.

`glossary` holds the terms the business defines its own way (UC-07-09): `{term, definition}`, and
for a term read several ways its `meanings` (`{label, expression}`, what each one filters or
reads) and which one is the `default_meaning` (an index; none means the asker is asked). Imported
pending_review like a synonym, with the event POST /v1/terms emits; an active term of the same
wording is left as it is. The agent's planner reads the active ones (worker agentic/glossary.py).

A table (`model`, a relationship's `from` and `to`) is a dataset of this Data Space by its id, or
by `schema.table` (the table alone when it has no schema) when one dataset only has that name:
two sources of one space may each have `public.orders`, and a name that fits both is refused with
their ids (GEN-22). A metric's `time_dimension` names the time dimension it is read along.

A measure is `agg` over `expr` (MetricFlow); an `expr` that already aggregates (`SUM(CASE …)`) is
kept whole. Importing never approves anything: a relationship is pending_review (BR-100), a new
or changed metric gets a draft version (BR-26), each with the outbox event the API's own create
emits, so review (UC-07-03) is the same as for a steward's edit. Entities, dimensions and
measures have no review of their own; they are written as read, matched by code.

`business_conditions` are named, reusable filters (DF-28): `{code, label, tree}`, where `tree` is a
typed-condition tree `{op: and|or|not|leaf, leaf?: {dimension, op, values}, children?: [...]}`. A
metric names the ones it applies in its `business_conditions: [CODE, ...]`, ANDed in at compile
time. Imported like a metric — the condition gets a draft version promoted through maker-checker —
so a reader uses it only once certified; the compiler is the authority on the tree's shape.

Run where the api runs (it reads DATAAGENT_DB_URL__SVC_CONTEXT):

    python -m services.api.modules.context.semantic_yaml export --org <org id> --space <code>
    python -m services.api.modules.context.semantic_yaml import model.yaml --org <org id> \
        --space <code> --as steward [--dry-run]

(`make semantic-export` / `make semantic-import` run it in the api pod.)
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import catalog, context
from libs.dataagent_db.models import org as org_models
from libs.sql_guard import expression_columns, has_aggregate
from services.api.kernel.auth import Principal
from services.api.modules.context.common import (
    ROLE,
    audit,
    emit,
    normalize,
    now,
    waiting_change,
)

FORMAT_VERSION = 1
_CODE = r"^[A-Za-z_][A-Za-z0-9_]{0,63}$"
_AGGS = {"sum": "SUM", "count": "COUNT", "avg": "AVG", "min": "MIN", "max": "MAX"}


class _Item(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class DimensionDef(_Item):
    name: str = Field(pattern=_CODE)
    label: str | None = None
    type: Literal["categorical", "time"] = "categorical"
    expr: str = Field(min_length=1, max_length=2_000)
    # DF-36b: the reusable value-domain this dimension carries, by data_element code.
    data_element: str | None = Field(default=None, pattern=_CODE)


class MeasureDef(_Item):
    name: str = Field(pattern=_CODE)
    label: str | None = None
    agg: Literal["sum", "count", "count_distinct", "avg", "min", "max", "last"] = "sum"
    expr: str = Field(min_length=1, max_length=4_000)
    additivity: Literal["full", "semi", "none"] = "full"
    unit: str | None = None
    # DF-36b: the reusable value-domain this measure carries, by data_element code.
    data_element: str | None = Field(default=None, pattern=_CODE)


class SemanticModelDef(_Item):
    name: str = Field(pattern=_CODE)
    label: str | None = None
    description: str | None = None
    # A dataset id, schema.table, or the table alone (Datasets resolves it).
    model: str = Field(pattern=r"^[^.\s]+(?:\.[^.\s]+)?$")
    primary_key: list[str] = Field(min_length=1)
    dimensions: list[DimensionDef] = Field(default_factory=list)
    measures: list[MeasureDef] = Field(default_factory=list)


class RelationshipDef(_Item):
    from_: str = Field(alias="from")
    from_columns: list[str] = Field(min_length=1)
    to: str
    to_columns: list[str] = Field(min_length=1)
    cardinality: Literal["one_to_one", "many_to_one", "one_to_many"] = "many_to_one"


class MetricDef(_Item):
    name: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{1,63}$")
    label: str = Field(min_length=1, max_length=200)
    description: str | None = None
    expr: str = Field(min_length=1, max_length=8_000)
    period_semantics: Literal["end_of_period", "sum_over_period", "average_over_period"]
    time_grain: Literal[
        "day", "week", "month", "quarter", "year", "fiscal_quarter", "fiscal_year"
    ] = "day"
    time_dimension: str | None = None
    unit: str | None = None
    decimals: int = Field(default=2, ge=0, le=10)
    direction: Literal["higher_better", "lower_better", "neutral"] = "neutral"
    additivity: Literal["full", "semi", "none"] = "none"
    dimensions: list[str] = Field(default_factory=list)
    filters: list[dict[str, Any]] = Field(default_factory=list)
    business_conditions: list[str] = Field(default_factory=list)
    legal_basis: str | None = None


class BusinessConditionDef(_Item):
    """A named, reusable filter (DF-28): a typed-condition tree ANDed into metrics that name it.
    A node is {op: and|or|not|leaf, leaf?: {dimension, op, values}, children?: [...]}."""

    code: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{1,63}$")
    label: str = Field(min_length=1, max_length=200)
    description: str | None = None
    tree: dict[str, Any] = Field(default_factory=dict)


class DataElementDef(_Item):
    """A reusable business value-domain (DF-36): one place to declare a value's base type, unit,
    decimals, format, range, length, pattern, allowed values and example. Dimensions, measures and
    the glossary share it, and the agent's planner reads it as value-domain vocabulary. Written as
    read, like a dimension or a measure (no review of its own), matched by code."""

    code: str = Field(pattern=_CODE)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4_000)
    base_type: Literal["text", "integer", "decimal", "boolean", "date", "timestamp", "enum"]
    unit: str | None = Field(default=None, max_length=100)
    decimals: int | None = Field(default=None, ge=0, le=18)
    format: str | None = Field(default=None, max_length=100)
    min_value: float | None = None
    max_value: float | None = None
    min_length: int | None = Field(default=None, ge=0)
    max_length: int | None = Field(default=None, ge=0)
    validation_pattern: str | None = Field(default=None, max_length=500)
    allowed_values: list[str] = Field(default_factory=list, max_length=1_000)
    example_value: str | None = Field(default=None, max_length=1_000)

    @model_validator(mode="after")
    def _coherent(self) -> DataElementDef:
        if (
            self.min_value is not None
            and self.max_value is not None
            and self.min_value > self.max_value
        ):
            raise ValueError(f"data_element {self.code}: min_value > max_value")
        if (
            self.min_length is not None
            and self.max_length is not None
            and self.min_length > self.max_length
        ):
            raise ValueError(f"data_element {self.code}: min_length > max_length")
        if self.validation_pattern is not None:
            try:
                re.compile(self.validation_pattern)
            except re.error as exc:
                raise ValueError(
                    f"data_element {self.code}: validation_pattern does not compile: {exc}"
                ) from exc
        return self


class SynonymDef(_Item):
    """Another way people say a metric, a dimension or a dimension's value."""

    phrase: str = Field(min_length=1, max_length=200)
    metric: str | None = None
    dimension: str | None = None
    # With `dimension`: the value code the phrase names ("USA" for "United States").
    value: str | None = None


class MeaningDef(_Item):
    """One reading of a glossary term: its name and what it filters or reads."""

    label: str = Field(min_length=1, max_length=200)
    expression: str | None = Field(default=None, max_length=1_000)


class GlossaryDef(_Item):
    """A term the business defines its own way (POST /v1/terms' fields)."""

    term: str = Field(min_length=1, max_length=200)
    definition: str = Field(min_length=1, max_length=4_000)
    meanings: list[MeaningDef] = Field(default_factory=list, max_length=20)
    default_meaning: int | None = Field(default=None, ge=0)
    legal_basis: str | None = Field(default=None, max_length=1_000)


class SemanticFile(_Item):
    version: Literal[1] = 1
    semantic_models: list[SemanticModelDef] = Field(default_factory=list)
    relationships: list[RelationshipDef] = Field(default_factory=list)
    business_conditions: list[BusinessConditionDef] = Field(default_factory=list)
    data_elements: list[DataElementDef] = Field(default_factory=list)
    metrics: list[MetricDef] = Field(default_factory=list)
    synonyms: list[SynonymDef] = Field(default_factory=list)
    glossary: list[GlossaryDef] = Field(default_factory=list)


class ImportProblem(ValueError):
    """The file cannot be imported as a whole; every reason, each a line a steward can act on."""

    def __init__(self, problems: Sequence[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = list(problems)


@dataclass
class ImportReport:
    created: dict[str, int] = field(default_factory=dict)
    updated: dict[str, int] = field(default_factory=dict)
    unchanged: dict[str, int] = field(default_factory=dict)
    skipped_pending: dict[str, int] = field(default_factory=dict)
    # Entities left as they are, with their dimensions and measures: a change of theirs awaits review.
    pending_entities: list[str] = field(default_factory=list)

    def count(
        self, kind: str, what: Literal["created", "updated", "unchanged", "skipped_pending"]
    ) -> None:
        bucket = getattr(self, what)
        bucket[kind] = bucket.get(kind, 0) + 1


def parse(text: str) -> SemanticFile:
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ImportProblem([f"Tệp không phải YAML hợp lệ: {exc}"]) from exc
    try:
        return SemanticFile.model_validate(raw or {})
    except ValidationError as exc:
        raise ImportProblem(
            [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()]
        ) from exc


def measure_expression(m: MeasureDef) -> str:
    """The stored aggregate: `agg(expr)`, or `expr` as written when it aggregates already."""
    try:
        aggregated = has_aggregate(m.expr)
    except ValueError as exc:
        raise ImportProblem([f"measure {m.name}: expr không phải một biểu thức SQL"]) from exc
    if aggregated:
        return m.expr
    if m.agg == "count_distinct":
        return f"COUNT(DISTINCT {m.expr})"
    if m.agg == "last":
        raise ImportProblem([f"measure {m.name}: agg last needs its own expression"])
    return f"{_AGGS[m.agg]}({m.expr})"


def _measure_def(
    row: context.SemanticMeasure, de_code: dict[uuid.UUID, str] | None = None
) -> dict[str, Any]:
    agg = _AGGS.get(row.aggregation)
    simple = (
        re.fullmatch(rf"\s*{agg}\s*\((.+)\)\s*", row.expression, re.IGNORECASE) if agg else None
    )
    inner = simple.group(1) if simple and not _aggregates(simple.group(1)) else None
    out: dict[str, Any] = {
        "name": row.code,
        "label": row.name,
        "agg": row.aggregation,
        "expr": inner or row.expression,
        "additivity": row.additivity,
    }
    if row.unit:
        out["unit"] = row.unit
    if de_code and row.data_element_id in de_code:
        out["data_element"] = de_code[row.data_element_id]
    return out


def _aggregates(expression: str) -> bool:
    # A stored expression sqlglot cannot read is exported as written, not unwrapped.
    try:
        return has_aggregate(expression)
    except ValueError:
        return True


@dataclass
class Datasets:
    """The datasets of a space by the names a file may use: id, or a name only one of them has."""

    by_name: dict[str, catalog.Dataset]
    # A name more than one dataset has → their ids.
    ambiguous: dict[str, list[str]]

    def __contains__(self, name: str) -> bool:
        return name in self.by_name

    def __getitem__(self, name: str) -> catalog.Dataset:
        return self.by_name[name]

    def name_of(self, dataset_id: uuid.UUID) -> str:
        """The name the export writes: the unique schema.table, else the id."""
        return next(
            (n for n, d in self.by_name.items() if d.id == dataset_id and n != str(d.id)),
            str(dataset_id),
        )

    def problem(self, where: str, name: str) -> str:
        if name in self.ambiguous:
            return f"{where}: bảng {name} có ở nhiều nguồn, hãy dùng id: {', '.join(self.ambiguous[name])}"
        return f"{where}: bảng {name} chưa có trong catalog"


def _qualified(d: catalog.Dataset) -> str:
    return f"{d.schema_name}.{d.table_name}" if d.schema_name else d.table_name


async def _datasets(session: AsyncSession, data_space: uuid.UUID) -> Datasets:
    rows = (
        await session.scalars(
            select(catalog.Dataset).where(
                catalog.Dataset.data_space_id == data_space, catalog.Dataset.deleted_at.is_(None)
            )
        )
    ).all()
    named: dict[str, list[catalog.Dataset]] = {}
    for d in rows:
        named.setdefault(_qualified(d), []).append(d)
    by_name = {str(d.id): d for d in rows}
    by_name.update({n: ds[0] for n, ds in named.items() if len(ds) == 1})
    ambiguous = {n: sorted(str(d.id) for d in ds) for n, ds in named.items() if len(ds) > 1}
    return Datasets(by_name, ambiguous)


def _chosen(
    versions: Sequence[context.MetricVersion | context.BusinessConditionVersion],
    current: int | None,
) -> Any:
    """The version a reader uses (semantic/loader.py): the current one when certified, else the
    certified one, else the newest."""
    by_no = {v.version: v for v in versions}
    head = by_no.get(current) if current is not None else None
    certified = next(
        (v for v in sorted(versions, key=lambda v: -v.version) if v.status == "certified"), None
    )
    if head is not None and head.status == "certified":
        return head
    return certified or head or (max(versions, key=lambda v: v.version) if versions else None)


async def export_model(session: AsyncSession, data_space: uuid.UUID) -> dict[str, Any]:
    datasets = await _datasets(session, data_space)
    entities = (
        await session.scalars(
            select(context.SemanticEntity)
            .where(
                context.SemanticEntity.data_space_id == data_space,
                context.SemanticEntity.status != "retired",
            )
            .order_by(context.SemanticEntity.code)
        )
    ).all()
    dims = (
        await session.scalars(
            select(context.SemanticDimension)
            .where(context.SemanticDimension.data_space_id == data_space)
            .order_by(context.SemanticDimension.code)
        )
    ).all()
    measures = (
        await session.scalars(
            select(context.SemanticMeasure)
            .where(context.SemanticMeasure.data_space_id == data_space)
            .order_by(context.SemanticMeasure.code)
        )
    ).all()
    de_code: dict[uuid.UUID, str] = {
        did: code
        for code, did in (
            await session.execute(
                select(context.DataElement.code, context.DataElement.id).where(
                    context.DataElement.data_space_id == data_space
                )
            )
        ).all()
    }
    models = []
    for e in entities:
        item: dict[str, Any] = {"name": e.code, "label": e.name}
        if e.description:
            item["description"] = e.description
        item["model"] = datasets.name_of(e.primary_dataset_id)
        item["primary_key"] = list(e.key_columns)
        item["dimensions"] = [
            {
                "name": d.code,
                "label": d.name,
                "type": "time" if d.is_time else "categorical",
                "expr": d.expression,
                **(
                    {"data_element": de_code[d.data_element_id]}
                    if d.data_element_id in de_code
                    else {}
                ),
            }
            for d in dims
            if d.entity_id == e.id
        ]
        item["measures"] = [_measure_def(m, de_code) for m in measures if m.entity_id == e.id]
        models.append(item)
    relationships = [
        {
            "from": datasets.name_of(r.from_dataset_id),
            "from_columns": list(r.from_columns),
            "to": datasets.name_of(r.to_dataset_id),
            "to_columns": list(r.to_columns),
            "cardinality": r.cardinality,
        }
        for r in (
            await session.scalars(
                select(context.Relationship)
                .where(
                    context.Relationship.data_space_id == data_space,
                    context.Relationship.status == "active",
                )
                .order_by(context.Relationship.created_at)
            )
        ).all()
        if str(r.from_dataset_id) in datasets and str(r.to_dataset_id) in datasets
    ]
    dim_code = {d.id: d.code for d in dims}
    metrics = []
    for m in (
        await session.scalars(
            select(context.Metric)
            .where(context.Metric.data_space_id == data_space, context.Metric.status != "retired")
            .order_by(context.Metric.code)
        )
    ).all():
        versions = (
            await session.scalars(
                select(context.MetricVersion).where(context.MetricVersion.metric_id == m.id)
            )
        ).all()
        v = _chosen(versions, m.current_version)
        if v is None:
            continue
        item = {"name": m.code, "label": v.display_name}
        if v.description:
            item["description"] = v.description
        item.update(
            expr=v.expression,
            period_semantics=v.period_semantics,
            time_grain=v.time_grain,
            **(
                {"time_dimension": dim_code[v.time_dimension_id]}
                if v.time_dimension_id in dim_code
                else {}
            ),
            unit=v.unit,
            decimals=v.decimals,
            direction=v.direction,
            additivity=v.additivity,
            dimensions=sorted(dim_code[d] for d in (v.allowed_dimensions or ()) if d in dim_code),
            filters=list(v.filters or ()),
        )
        if v.legal_basis:
            item["legal_basis"] = v.legal_basis
        if v.business_condition_codes:
            item["business_conditions"] = sorted(v.business_condition_codes)
        metrics.append(item)
    metric_code = {
        m.id: m.code
        for m in (
            await session.scalars(
                select(context.Metric).where(context.Metric.data_space_id == data_space)
            )
        ).all()
    }
    synonyms = []
    for syn in (
        await session.scalars(
            select(context.Synonym)
            .where(context.Synonym.data_space_id == data_space, context.Synonym.status == "active")
            .order_by(context.Synonym.phrase)
        )
    ).all():
        if syn.target_kind == "metric" and syn.target_id in metric_code:
            synonyms.append({"phrase": syn.phrase, "metric": metric_code[syn.target_id]})
        elif syn.target_kind in ("dimension", "value") and syn.target_id in dim_code:
            entry = {"phrase": syn.phrase, "dimension": dim_code[syn.target_id]}
            if syn.target_kind == "value" and syn.target_value:
                entry["value"] = syn.target_value
            synonyms.append(entry)
    business_conditions = []
    for bc in (
        await session.scalars(
            select(context.BusinessCondition)
            .where(
                context.BusinessCondition.data_space_id == data_space,
                context.BusinessCondition.status != "retired",
            )
            .order_by(context.BusinessCondition.code)
        )
    ).all():
        bc_versions = (
            await session.scalars(
                select(context.BusinessConditionVersion).where(
                    context.BusinessConditionVersion.business_condition_id == bc.id
                )
            )
        ).all()
        chosen = _chosen(bc_versions, bc.current_version)
        if chosen is None:
            continue
        condition: dict[str, Any] = {
            "code": bc.code,
            "label": chosen.display_name or bc.display_name,
            "tree": chosen.tree,
        }
        if bc.description:
            condition["description"] = bc.description
        business_conditions.append(condition)
    data_elements = [
        {
            k: v
            for k, v in {
                "code": de.code,
                "name": de.name,
                "description": de.description,
                "base_type": de.base_type,
                "unit": de.unit,
                "decimals": de.decimals,
                "format": de.format,
                "min_value": float(de.min_value) if de.min_value is not None else None,
                "max_value": float(de.max_value) if de.max_value is not None else None,
                "min_length": de.min_length,
                "max_length": de.max_length,
                "validation_pattern": de.validation_pattern,
                "allowed_values": list(de.allowed_values) if de.allowed_values else None,
                "example_value": de.example_value,
            }.items()
            if v is not None
        }
        for de in (
            await session.scalars(
                select(context.DataElement)
                .where(
                    context.DataElement.data_space_id == data_space,
                    context.DataElement.status == "active",
                )
                .order_by(context.DataElement.code)
            )
        ).all()
    ]
    out: dict[str, Any] = {
        "version": FORMAT_VERSION,
        "semantic_models": models,
        "relationships": relationships,
        "metrics": metrics,
    }
    if business_conditions:
        out["business_conditions"] = business_conditions
    if data_elements:
        out["data_elements"] = data_elements
    if synonyms:
        out["synonyms"] = synonyms
    glossary = []
    for term in (
        await session.scalars(
            select(context.GlossaryTerm)
            .where(
                context.GlossaryTerm.data_space_id == data_space,
                context.GlossaryTerm.status == "active",
            )
            .order_by(context.GlossaryTerm.term)
        )
    ).all():
        found: dict[str, Any] = {"term": term.term, "definition": term.definition}
        meanings = [
            {k: m[k] for k in ("label", "expression") if m.get(k)}
            for m in (term.meanings or [])
            if isinstance(m, dict) and m.get("label")
        ]
        if meanings:
            found["meanings"] = meanings
            if term.default_meaning is not None and term.default_meaning < len(meanings):
                found["default_meaning"] = term.default_meaning
        if term.legal_basis:
            found["legal_basis"] = term.legal_basis
        glossary.append(found)
    if glossary:
        out["glossary"] = glossary
    return out


def dump(model: dict[str, Any]) -> str:
    text: str = yaml.safe_dump(model, allow_unicode=True, sort_keys=False, width=100)
    return text


def _condition_dims(tree: Any, where: str, problems: list[str], depth: int = 0) -> set[str]:
    """Leaf dimensions a condition tree names; records a problem for a malformed tree. The worker's
    compiler.condition_of is the authority at compile time; this is the file-level shape check (the
    api must not import the worker), like the light check on a metric's filters."""
    if depth > 6:
        problems.append(f"{where}: cây điều kiện lồng quá sâu")
        return set()
    if not isinstance(tree, dict):
        problems.append(f"{where}: nút điều kiện không phải object")
        return set()
    op = str(tree.get("op") or "").lower()
    if op == "leaf":
        leaf = tree.get("leaf")
        if not isinstance(leaf, dict) or not leaf.get("dimension"):
            problems.append(f"{where}: lá thiếu dimension")
            return set()
        return {str(leaf["dimension"])}
    if op in ("and", "or", "not"):
        children = tree.get("children")
        if not isinstance(children, list) or not children or (op == "not" and len(children) != 1):
            problems.append(f"{where}: {op} cần số con hợp lệ")
            return set()
        out: set[str] = set()
        for child in children:
            out |= _condition_dims(child, where, problems, depth + 1)
        return out
    problems.append(f"{where}: op lạ {op!r}")
    return set()


def _check(file: SemanticFile, datasets: Datasets, known: set[str]) -> None:
    """Every reference in the file resolves, or nothing is written."""
    problems: list[str] = []
    measures = {m.name for sm in file.semantic_models for m in sm.measures} | known
    dims = {d.name for sm in file.semantic_models for d in sm.dimensions}
    times = {d.name for sm in file.semantic_models for d in sm.dimensions if d.type == "time"}
    for kind, names in (
        ("semantic_models", [sm.name for sm in file.semantic_models]),
        ("dimensions", [d.name for sm in file.semantic_models for d in sm.dimensions]),
        ("measures", [m.name for sm in file.semantic_models for m in sm.measures]),
        ("metrics", [m.name for m in file.metrics]),
    ):
        twice = sorted({n for n in names if names.count(n) > 1})
        if twice:
            problems.append(f"{kind}: tên lặp lại {', '.join(twice)}")
    for sm in file.semantic_models:
        if sm.model not in datasets:
            problems.append(datasets.problem(f"semantic_models.{sm.name}", sm.model))
        for m in sm.measures:
            try:
                measure_expression(m)
            except ImportProblem as exc:
                problems += exc.problems
    for r in file.relationships:
        for table in (r.from_, r.to):
            if table not in datasets:
                problems.append(datasets.problem("relationships", table))
    for metric in file.metrics:
        try:
            unknown = sorted(expression_columns(metric.expr) - measures)
        except ValueError:
            problems.append(f"metrics.{metric.name}: expr không phải một biểu thức SQL")
            unknown = []
        if unknown:
            problems.append(
                f"metrics.{metric.name}: expr nêu measure chưa định nghĩa {', '.join(unknown)}"
            )
        named = set(metric.dimensions) | {str(f.get("dimension") or "") for f in metric.filters}
        missing = sorted(named - dims - {""})
        if missing:
            problems.append(f"metrics.{metric.name}: chiều chưa định nghĩa {', '.join(missing)}")
        if metric.time_dimension is not None and metric.time_dimension not in times:
            problems.append(
                f"metrics.{metric.name}: time_dimension {metric.time_dimension} không phải chiều"
                " thời gian của tệp"
            )
    condition_names = [c.code for c in file.business_conditions]
    twice = sorted({n for n in condition_names if condition_names.count(n) > 1})
    if twice:
        problems.append(f"business_conditions: mã lặp lại {', '.join(twice)}")
    de_codes = [de.code for de in file.data_elements]
    twice = sorted({c for c in de_codes if de_codes.count(c) > 1})
    if twice:
        problems.append(f"data_elements: mã lặp lại {', '.join(twice)}")
    de_set = set(de_codes)
    for sm in file.semantic_models:
        for d in sm.dimensions:
            if d.data_element and d.data_element not in de_set:
                problems.append(f"dimensions.{d.name}: data_element {d.data_element} chưa khai")
        for m in sm.measures:
            if m.data_element and m.data_element not in de_set:
                problems.append(f"measures.{m.name}: data_element {m.data_element} chưa khai")
    for cond in file.business_conditions:
        where = f"business_conditions.{cond.code}"
        used = _condition_dims(cond.tree, where, problems)
        unknown_dims = sorted(used - dims)
        if unknown_dims:
            problems.append(f"{where}: chiều chưa định nghĩa {', '.join(unknown_dims)}")
    condition_codes = set(condition_names)
    for metric in file.metrics:
        unknown = sorted(set(metric.business_conditions) - condition_codes)
        if unknown:
            problems.append(f"metrics.{metric.name}: hạn định chưa định nghĩa {', '.join(unknown)}")
    metric_names = {m.name for m in file.metrics}
    for syn in file.synonyms:
        where = f"synonyms.{syn.phrase}"
        if (syn.metric is None) == (syn.dimension is None):
            problems.append(f"{where}: nêu đúng một trong metric hoặc dimension")
        elif syn.metric is not None and syn.metric not in metric_names:
            problems.append(f"{where}: metric {syn.metric} không có trong tệp")
        elif syn.dimension is not None and syn.dimension not in dims:
            problems.append(f"{where}: chiều {syn.dimension} không có trong tệp")
        if syn.value is not None and syn.dimension is None:
            problems.append(f"{where}: value đi cùng dimension")
    seen_terms: set[str] = set()
    for term in file.glossary:
        where = f"glossary.{term.term}"
        if not normalize(term.term):
            problems.append(f"{where}: thuật ngữ rỗng khi chuẩn hoá")
        elif normalize(term.term) in seen_terms:
            problems.append(f"{where}: thuật ngữ lặp lại")
        seen_terms.add(normalize(term.term))
        if term.default_meaning is not None and term.default_meaning >= len(term.meanings):
            problems.append(f"{where}: default_meaning là chỉ số trong meanings")
    if problems:
        raise ImportProblem(problems)


def _version_values(m: MetricDef, dim_ids: dict[str, uuid.UUID]) -> dict[str, Any]:
    return {
        "display_name": m.label,
        "description": m.description,
        "expression": m.expr,
        "filters": m.filters,
        "unit": m.unit,
        "decimals": m.decimals,
        "direction": m.direction,
        "period_semantics": m.period_semantics,
        "time_grain": m.time_grain,
        "time_dimension_id": dim_ids[m.time_dimension] if m.time_dimension else None,
        "allowed_dimensions": sorted((dim_ids[d] for d in m.dimensions), key=str),
        "additivity": m.additivity,
        "legal_basis": m.legal_basis,
        "business_condition_codes": list(m.business_conditions),
    }


def _same(row: context.MetricVersion, values: dict[str, Any]) -> bool:
    for key, value in values.items():
        have = getattr(row, key)
        if key == "allowed_dimensions":
            have, value = sorted(map(str, have or ())), sorted(map(str, value))
        elif key in ("filters", "business_condition_codes"):
            have = list(have or ())
        if have != value:
            return False
    return True


async def import_model(
    session: AsyncSession,
    principal: Principal,
    data_space: uuid.UUID,
    file: SemanticFile,
) -> ImportReport:
    """Write the file into the Data Space in the caller's transaction; ImportProblem when any
    reference does not resolve, before anything is written."""
    datasets = await _datasets(session, data_space)
    existing_measures = set(
        (
            await session.scalars(
                select(context.SemanticMeasure.code).where(
                    context.SemanticMeasure.data_space_id == data_space
                )
            )
        ).all()
    )
    _check(file, datasets, existing_measures)
    report = ImportReport()
    who = {"updated_by": principal.user_id}

    async def by_code(model: Any, code: str) -> Any:
        return await session.scalar(
            select(model).where(model.data_space_id == data_space, model.code == code)
        )

    # Data elements (DF-36): reusable value-domains, imported first so a measure or a dimension can
    # name one; written as read like a dimension or a measure (no review of its own), matched by code.
    for de in file.data_elements:
        fields: dict[str, Any] = {
            "name": de.name,
            "description": de.description,
            "base_type": de.base_type,
            "unit": de.unit,
            "decimals": de.decimals,
            "format": de.format,
            "min_value": de.min_value,
            "max_value": de.max_value,
            "min_length": de.min_length,
            "max_length": de.max_length,
            "validation_pattern": de.validation_pattern,
            "allowed_values": list(de.allowed_values),
            "example_value": de.example_value,
        }
        de_row = await by_code(context.DataElement, de.code)
        if de_row is None:
            session.add(
                context.DataElement(
                    id=uuid7(),
                    org_id=principal.org_id,
                    data_space_id=data_space,
                    code=de.code,
                    status="active",
                    created_by=principal.user_id,
                    **fields,
                    **who,
                )
            )
            report.count("data_element", "created")
            continue
        same = True
        for key, value in fields.items():
            stored = getattr(de_row, key)
            if key in ("min_value", "max_value") and stored is not None:
                stored = float(stored)
            elif key == "allowed_values":
                stored = list(stored or ())
            if stored != value:
                same = False
                break
        if same:
            report.count("data_element", "unchanged")
            continue
        for key, value in fields.items():
            setattr(de_row, key, value)
        de_row.updated_by, de_row.updated_at = principal.user_id, now()
        report.count("data_element", "updated")
    await session.flush()
    de_ids: dict[str, uuid.UUID] = {}
    for de_code_row, de_id_row in (
        await session.execute(
            select(context.DataElement.code, context.DataElement.id).where(
                context.DataElement.data_space_id == data_space,
                context.DataElement.status == "active",
            )
        )
    ).all():
        de_ids[de_code_row] = de_id_row

    dim_ids: dict[str, uuid.UUID] = {}
    for sm in file.semantic_models:
        dataset = datasets[sm.model]
        entity = await by_code(context.SemanticEntity, sm.name)
        if entity is not None and waiting_change(entity.pending_change) is not None:
            report.count("semantic_model", "skipped_pending")
            report.pending_entities.append(sm.name)
            continue
        if entity is not None:
            entity.pending_change = None
        values = {
            "name": sm.label or sm.name,
            "description": sm.description,
            "primary_dataset_id": dataset.id,
            "key_columns": sm.primary_key,
        }
        if entity is None:
            entity = context.SemanticEntity(
                id=uuid7(),
                org_id=principal.org_id,
                data_space_id=data_space,
                code=sm.name,
                status="active",
                created_by=principal.user_id,
                **values,
                **who,
            )
            session.add(entity)
            report.count("semantic_model", "created")
        elif any(getattr(entity, k) != v for k, v in values.items()):
            for k, v in {**values, **who, "updated_at": now()}.items():
                setattr(entity, k, v)
            report.count("semantic_model", "updated")
        else:
            report.count("semantic_model", "unchanged")
        await session.flush()
        for d in sm.dimensions:
            row = await by_code(context.SemanticDimension, d.name)
            dvalues = {
                "entity_id": entity.id,
                "name": d.label or d.name,
                "expression": d.expr,
                "is_time": d.type == "time",
                "data_element_id": de_ids.get(d.data_element) if d.data_element else None,
            }
            row = await _upsert(
                session,
                principal,
                data_space,
                context.SemanticDimension,
                row,
                d.name,
                dvalues,
                report,
                "dimension",
            )
            dim_ids[d.name] = row.id
        for m in sm.measures:
            row = await by_code(context.SemanticMeasure, m.name)
            mvalues = {
                "entity_id": entity.id,
                "name": m.label or m.name,
                "expression": measure_expression(m),
                "aggregation": m.agg,
                "additivity": m.additivity,
                "unit": m.unit,
                "data_element_id": de_ids.get(m.data_element) if m.data_element else None,
            }
            await _upsert(
                session,
                principal,
                data_space,
                context.SemanticMeasure,
                row,
                m.name,
                mvalues,
                report,
                "measure",
            )
    for code, dim_id in (
        await session.execute(
            select(context.SemanticDimension.code, context.SemanticDimension.id).where(
                context.SemanticDimension.data_space_id == data_space
            )
        )
    ).all():
        dim_ids.setdefault(code, dim_id)
    if report.pending_entities:
        wanted = {d for m in file.metrics for d in [*m.dimensions, m.time_dimension] if d}
        if missing := sorted(wanted - dim_ids.keys()):
            raise ImportProblem(
                [
                    f"chiều {', '.join(missing)} thuộc thực thể đang chờ duyệt"
                    f" ({', '.join(report.pending_entities)}), chưa có"
                ]
            )

    for r in file.relationships:
        source, target = datasets[r.from_].id, datasets[r.to].id
        found = await session.scalar(
            select(context.Relationship).where(
                context.Relationship.data_space_id == data_space,
                context.Relationship.from_dataset_id == source,
                context.Relationship.to_dataset_id == target,
                context.Relationship.from_columns == r.from_columns,
                context.Relationship.to_columns == r.to_columns,
                context.Relationship.status != "rejected",
            )
        )
        if found is not None:
            report.count("relationship", "unchanged")
            continue
        # BR-100: a declared relationship waits for review before the compiler joins on it.
        rel = context.Relationship(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=data_space,
            from_dataset_id=source,
            from_columns=r.from_columns,
            to_dataset_id=target,
            to_columns=r.to_columns,
            cardinality=r.cardinality,
            origin="declared",
            status="pending_review",
            created_by=principal.user_id,
            **who,
        )
        session.add(rel)
        emit(
            session,
            principal,
            "relationship",
            rel.id,
            "relationship.created",
            relationship_id=rel.id,
            data_space_id=data_space,
            status=rel.status,
        )
        report.count("relationship", "created")

    # Business conditions (DF-28): the parent is active; its definition is a draft version like a
    # metric's, promoted to certified through maker-checker before a reader uses it (loader loads
    # only certified ones, so a metric referencing a still-draft condition fails closed).
    for cond in file.business_conditions:
        row = await by_code(context.BusinessCondition, cond.code)
        if row is None:
            row = context.BusinessCondition(
                id=uuid7(),
                org_id=principal.org_id,
                data_space_id=data_space,
                code=cond.code,
                display_name=cond.label,
                description=cond.description,
                current_version=1,
                status="active",
                created_by=principal.user_id,
                **who,
            )
            session.add(row)
            await session.flush()
            first = context.BusinessConditionVersion(
                id=uuid7(),
                org_id=principal.org_id,
                business_condition_id=row.id,
                version=1,
                display_name=cond.label,
                tree=cond.tree,
                status="draft",
                created_by=principal.user_id,
            )
            session.add(first)
            emit(
                session,
                principal,
                "business_condition",
                row.id,
                "business_condition.created",
                business_condition_id=row.id,
                data_space_id=data_space,
                code=row.code,
                status=row.status,
                version_id=first.id,
                created_by=principal.user_id,
            )
            report.count("business_condition", "created")
            continue
        bc_versions = (
            await session.scalars(
                select(context.BusinessConditionVersion).where(
                    context.BusinessConditionVersion.business_condition_id == row.id
                )
            )
        ).all()
        bc_latest = max(bc_versions, key=lambda v: v.version) if bc_versions else None
        bc_certified = max(
            (v for v in bc_versions if v.status == "certified"),
            key=lambda v: v.version,
            default=None,
        )
        if any(v is not None and v.tree == cond.tree for v in (bc_latest, bc_certified)):
            report.count("business_condition", "unchanged")
            continue
        bc_version = context.BusinessConditionVersion(
            id=uuid7(),
            org_id=principal.org_id,
            business_condition_id=row.id,
            version=(bc_latest.version if bc_latest else 0) + 1,
            display_name=cond.label,
            tree=cond.tree,
            status="draft",
            created_by=principal.user_id,
        )
        session.add(bc_version)
        row.updated_by, row.updated_at = principal.user_id, now()
        emit(
            session,
            principal,
            "business_condition_version",
            bc_version.id,
            "business_condition_version.created",
            business_condition_id=row.id,
            version_id=bc_version.id,
            version=bc_version.version,
            data_space_id=data_space,
            status=bc_version.status,
            created_by=principal.user_id,
        )
        report.count("business_condition", "updated")

    for defn in file.metrics:
        values = _version_values(defn, dim_ids)
        metric = await by_code(context.Metric, defn.name)
        if metric is None:
            metric = context.Metric(
                id=uuid7(),
                org_id=principal.org_id,
                data_space_id=data_space,
                code=defn.name,
                owner_id=principal.user_id,
                status="draft",
                created_by=principal.user_id,
                **who,
            )
            session.add(metric)
            await session.flush()
            version = context.MetricVersion(
                id=uuid7(),
                org_id=principal.org_id,
                metric_id=metric.id,
                version=1,
                status="draft",
                change_note="Nhập từ tệp semantic model",
                **values,
            )
            session.add(version)
            emit(
                session,
                principal,
                "metric",
                metric.id,
                "metric.created",
                metric_id=metric.id,
                data_space_id=data_space,
                code=metric.code,
                status=metric.status,
                version_id=version.id,
                created_by=principal.user_id,
            )
            report.count("metric", "created")
            continue
        versions = (
            await session.scalars(
                select(context.MetricVersion).where(context.MetricVersion.metric_id == metric.id)
            )
        ).all()
        latest = max(versions, key=lambda v: v.version) if versions else None
        certified = max(
            (v for v in versions if v.status == "certified"), key=lambda v: v.version, default=None
        )
        # The file is the certified definition: nothing to import, whatever draft sits above it. An
        # empty draft made on the screen (SO_CHUYEN_XANH v2, 03/12/2026) made every import of
        # ds-tlc.yaml add a version equal to the certified one (11/12/2026).
        if any(v is not None and _same(v, values) for v in (latest, certified)):
            report.count("metric", "unchanged")
            continue
        # BR-26: a change of formula is a new version; the certified one stays as it is.
        version = context.MetricVersion(
            id=uuid7(),
            org_id=principal.org_id,
            metric_id=metric.id,
            version=(latest.version if latest else 0) + 1,
            status="draft",
            change_note="Nhập từ tệp semantic model",
            **values,
        )
        session.add(version)
        metric.updated_by, metric.updated_at = principal.user_id, now()
        emit(
            session,
            principal,
            "metric_version",
            version.id,
            "metric_version.created",
            metric_id=metric.id,
            version_id=version.id,
            version=version.version,
            data_space_id=data_space,
            status=version.status,
            created_by=principal.user_id,
        )
        report.count("metric", "updated")

    # A synonym changes what a question means, so it is a proposal like a relationship: written
    # pending_review with the event the API's own create emits, never active (BR-100).
    for syn in file.synonyms:
        if syn.metric is not None:
            target = await by_code(context.Metric, syn.metric)
            kind, target_id = "metric", target.id if target is not None else None
        else:
            kind = "value" if syn.value is not None else "dimension"
            target_id = dim_ids.get(str(syn.dimension))
        if target_id is None:
            continue
        norm = normalize(syn.phrase)
        found = await session.scalar(
            select(context.Synonym.id).where(
                context.Synonym.data_space_id == data_space,
                context.Synonym.phrase_norm == norm,
                context.Synonym.target_kind == kind,
                context.Synonym.target_id == target_id,
                context.Synonym.target_value.is_(None)
                if syn.value is None
                else context.Synonym.target_value == syn.value,
                context.Synonym.status != "rejected",
            )
        )
        if found is not None:
            report.count("synonym", "unchanged")
            continue
        row = context.Synonym(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=data_space,
            phrase=syn.phrase,
            phrase_norm=norm,
            target_kind=kind,
            target_id=target_id,
            target_value=syn.value,
            origin="manual",
            status="pending_review",
            created_by=principal.user_id,
            **who,
        )
        session.add(row)
        emit(
            session,
            principal,
            "synonym",
            row.id,
            "synonym.created",
            synonym_id=row.id,
            data_space_id=data_space,
            status=row.status,
            glossary_term_id=None,
        )
        report.count("synonym", "created")
    # A glossary term changes how a question is read: a proposal like a synonym, never active
    # until reviewed. An unrejected term of the same wording is the space's already.
    for term in file.glossary:
        norm = normalize(term.term)
        found = await session.scalar(
            select(context.GlossaryTerm.id).where(
                context.GlossaryTerm.data_space_id == data_space,
                context.GlossaryTerm.term_norm == norm,
                context.GlossaryTerm.status != "retired",
            )
        )
        if found is not None:
            report.count("glossary_term", "unchanged")
            continue
        row = context.GlossaryTerm(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=data_space,
            term=term.term,
            term_norm=norm,
            definition=term.definition,
            meanings=[m.model_dump(exclude_none=True) for m in term.meanings],
            default_meaning=term.default_meaning,
            legal_basis=term.legal_basis,
            status="pending_review",
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(row)
        emit(
            session,
            principal,
            "glossary_term",
            row.id,
            "glossary_term.created",
            glossary_term_id=row.id,
            data_space_id=data_space,
            status=row.status,
        )
        report.count("glossary_term", "created")
    audit(
        session,
        principal,
        action="semantic_model.imported",
        object_kind="data_space",
        object_id=data_space,
        after={"created": report.created, "updated": report.updated},
    )
    await session.flush()
    return report


async def _upsert(
    session: AsyncSession,
    principal: Principal,
    data_space: uuid.UUID,
    model: Any,
    row: Any,
    code: str,
    values: dict[str, Any],
    report: ImportReport,
    kind: str,
) -> Any:
    if row is None:
        row = model(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=data_space,
            code=code,
            created_by=principal.user_id,
            updated_by=principal.user_id,
            **values,
        )
        session.add(row)
        report.count(kind, "created")
    elif any(getattr(row, k) != v for k, v in values.items()):
        for k, v in values.items():
            setattr(row, k, v)
        row.updated_by, row.updated_at = principal.user_id, now()
        report.count(kind, "updated")
    else:
        report.count(kind, "unchanged")
    await session.flush()
    return row


# ---------------------------------------------------------------- command line


class _DryRun(Exception):
    """Raised inside the import's transaction so that it rolls back."""


async def _principal(org_id: uuid.UUID, space_code: str, username: str | None) -> Principal:
    """The Data Space and acting user named on the command line, within the organisation."""
    async with scoped_session(ROLE, org_id, None) as session:
        space = await session.scalar(
            select(org_models.DataSpace).where(
                org_models.DataSpace.org_id == org_id, org_models.DataSpace.code == space_code
            )
        )
        user = (
            await session.scalar(
                select(org_models.AppUser).where(
                    org_models.AppUser.org_id == org_id, org_models.AppUser.username == username
                )
            )
            if username
            else None
        )
    if space is None:
        raise SystemExit(f"no Data Space {space_code} in organisation {org_id}")
    if username and user is None:
        raise SystemExit(f"no user {username} in organisation {org_id}")
    return Principal(
        user_id=user.id if user else space.steward_id,
        org_id=org_id,
        external_id=user.external_id if user else "",
        data_space_id=space.id,
    )


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="semantic_yaml", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("export", "import"):
        p = sub.add_parser(name)
        if name == "import":
            p.add_argument("file", help="the YAML file; - reads it from stdin")
            p.add_argument("--as", dest="username", required=True)
            p.add_argument("--dry-run", action="store_true")
        p.add_argument("--org", required=True, type=uuid.UUID, help="the organisation's id")
        p.add_argument("--space", required=True)
    args = parser.parse_args(argv)
    if args.command == "export":
        return asyncio.run(_export(args.org, args.space))
    try:
        if args.file == "-":
            text = sys.stdin.read()
        else:
            with open(args.file, encoding="utf-8") as handle:
                text = handle.read()
        file = parse(text)
        return asyncio.run(_import(args.org, args.space, args.username, file, args.dry_run))
    except ImportProblem as exc:
        sys.stderr.write("\n".join(exc.problems) + "\n")
        return 1


async def _export(org_id: uuid.UUID, space: str) -> int:
    principal = await _principal(org_id, space, None)
    assert principal.data_space_id is not None
    async with scoped_session(ROLE, principal.org_id, principal.user_id) as session:
        sys.stdout.write(dump(await export_model(session, principal.data_space_id)))
    return 0


async def _import(
    org_id: uuid.UUID, space: str, username: str, file: SemanticFile, dry_run: bool
) -> int:
    principal = await _principal(org_id, space, username)
    assert principal.data_space_id is not None
    try:
        async with scoped_session(ROLE, principal.org_id, principal.user_id) as session:
            report = await import_model(session, principal, principal.data_space_id, file)
            if dry_run:
                raise _DryRun
    except _DryRun:
        pass
    sys.stdout.write(
        dump(
            {
                "dry_run": dry_run,
                "created": report.created,
                "updated": report.updated,
                "unchanged": report.unchanged,
                "skipped_pending": report.skipped_pending,
                "pending_entities": report.pending_entities,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
