"""Request and response shapes of the context module (tab 4 A3, group "Lớp ngữ cảnh").

Responses are the table's columns minus org_id, created_by, updated_by (A3 "Trả về"); request
fields carry the type of the D4 column of the same name.
"""

from __future__ import annotations

import datetime
import decimal
import re
import uuid
from typing import Annotated, Any, Literal

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

Classification = Literal["public", "internal", "confidential", "restricted"]
SLUG = r"^[a-z0-9][a-z0-9-]{1,79}$"


class View(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Accepted(BaseModel):
    """A1.6: the body of a 202, next to the Location header."""

    id: uuid.UUID
    status: str
    poll_after_ms: int


# ---------------------------------------------------------------- metrics (UC-07-01)


class MetricVersionCreate(BaseModel):
    display_name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4_000)
    expression: str = Field(min_length=1, max_length=8_000)
    filters: list[dict[str, Any]] | None = None
    unit: str | None = Field(default=None, max_length=50)
    decimals: int | None = Field(default=None, ge=0, le=10)
    direction: Literal["higher_better", "lower_better", "neutral"] | None = None
    period_semantics: Literal["end_of_period", "sum_over_period", "average_over_period"]
    time_grain: (
        Literal["day", "week", "month", "quarter", "year", "fiscal_quarter", "fiscal_year"] | None
    ) = None
    # GEN-22: the time dimension the metric is read along; None: its table's own.
    time_dimension_id: uuid.UUID | None = None
    allowed_dimensions: list[uuid.UUID] | None = None
    additivity: Literal["full", "semi", "none"] | None = None
    legal_basis: str | None = Field(default=None, max_length=1_000)
    change_note: str | None = Field(default=None, max_length=2_000)
    # DF-28: codes of the named business conditions this version applies.
    business_condition_codes: list[str] | None = None


class MetricVersionPatch(BaseModel):
    """A draft version edited in place. A version that left draft is not edited (BR-26)."""

    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4_000)
    expression: str | None = Field(default=None, min_length=1, max_length=8_000)
    filters: list[dict[str, Any]] | None = None
    unit: str | None = Field(default=None, max_length=50)
    decimals: int | None = Field(default=None, ge=0, le=10)
    direction: Literal["higher_better", "lower_better", "neutral"] | None = None
    period_semantics: Literal["end_of_period", "sum_over_period", "average_over_period"] | None = (
        None
    )
    time_grain: (
        Literal["day", "week", "month", "quarter", "year", "fiscal_quarter", "fiscal_year"] | None
    ) = None
    time_dimension_id: uuid.UUID | None = None
    allowed_dimensions: list[uuid.UUID] | None = None
    additivity: Literal["full", "semi", "none"] | None = None
    legal_basis: str | None = Field(default=None, max_length=1_000)
    change_note: str | None = Field(default=None, max_length=2_000)
    business_condition_codes: list[str] | None = None


class MetricCreate(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{1,63}$")
    owner_id: uuid.UUID
    consumer_group: str | None = Field(default=None, max_length=200)
    canonical_dataset_id: uuid.UUID | None = None
    # The first version's definition; without it the metric starts with no version.
    definition: MetricVersionCreate | None = None


class MetricPatch(BaseModel):
    code: str | None = Field(default=None, pattern=r"^[A-Za-z][A-Za-z0-9_]{1,63}$")
    consumer_group: str | None = Field(default=None, max_length=200)


class MetricPreview(BaseModel):
    periods: int | None = Field(default=None, ge=1, le=24)


class MetricVersionView(View):
    id: uuid.UUID
    metric_id: uuid.UUID
    version: int
    display_name: str
    description: str | None
    expression: str
    filters: Any
    unit: str | None
    decimals: int
    direction: str
    period_semantics: str
    time_grain: str
    time_dimension_id: uuid.UUID | None
    allowed_dimensions: list[uuid.UUID]
    additivity: str
    legal_basis: str | None
    change_note: str | None
    business_condition_codes: list[str]
    status: str
    certified_by: uuid.UUID | None
    certified_at: datetime.datetime | None
    valid_from: datetime.datetime | None
    valid_to: datetime.datetime | None
    proposal_id: uuid.UUID | None
    created_at: datetime.datetime


class MetricView(View):
    id: uuid.UUID
    data_space_id: uuid.UUID
    code: str
    owner_id: uuid.UUID
    consumer_group: str | None
    canonical_dataset_id: uuid.UUID | None
    current_version: int | None
    in_filed_report: bool
    status: str
    created_at: datetime.datetime
    updated_at: datetime.datetime
    # Display name of the current version, else of the latest one.
    display_name: str | None = None
    certified: bool = False


class MetricUsage(BaseModel):
    """Where the metric is used, as far as schema context can see (data products, pages)."""

    data_product_ids: list[uuid.UUID] = Field(default_factory=list)
    knowledge_page_ids: list[uuid.UUID] = Field(default_factory=list)


class MetricTreeNode(BaseModel):
    metric_id: uuid.UUID
    code: str
    name: str


class MetricIdentityView(BaseModel):
    """One line of the metric tree (AN-07, libs.metric_tree): a metric and the metrics its
    definition is made of, read off the expressions of the versions in force."""

    kind: Literal["sum", "product", "ratio"]
    text: str
    metric: MetricTreeNode
    parts: list[MetricTreeNode]


class MetricTreeView(BaseModel):
    """Every identity of the space's metrics in force (GET /v1/metric-tree)."""

    identities: list[MetricIdentityView]


class MetricDetail(MetricView):
    versions: list[MetricVersionView] = Field(default_factory=list)
    usage: MetricUsage = Field(default_factory=MetricUsage)
    # The metrics this one breaks down into, and those it is a part of.
    made_of: list[MetricIdentityView] = Field(default_factory=list)
    part_of: list[MetricIdentityView] = Field(default_factory=list)


# ---------------------------------------------------------------- relationships, synonyms, examples


DataElementBaseType = Literal["text", "integer", "decimal", "boolean", "date", "timestamp", "enum"]


def _check_data_element_domain(m: DataElementCreate | DataElementPatch) -> None:
    if m.min_value is not None and m.max_value is not None and m.min_value > m.max_value:
        raise ValueError("min_value > max_value")
    if m.min_length is not None and m.max_length is not None and m.min_length > m.max_length:
        raise ValueError("min_length > max_length")
    if m.validation_pattern is not None:
        try:
            re.compile(m.validation_pattern)
        except re.error as exc:
            raise ValueError(f"validation_pattern does not compile: {exc}") from exc


class DataElementCreate(BaseModel):
    """DF-36: a reusable business value-domain standard."""

    code: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{1,63}$")
    name: str = Field(min_length=1, max_length=200)
    base_type: DataElementBaseType
    description: str | None = Field(default=None, max_length=4_000)
    unit: str | None = Field(default=None, max_length=100)
    decimals: int | None = Field(default=None, ge=0, le=18)
    format: str | None = Field(default=None, max_length=100)
    min_value: decimal.Decimal | None = None
    max_value: decimal.Decimal | None = None
    min_length: int | None = Field(default=None, ge=0)
    max_length: int | None = Field(default=None, ge=0)
    validation_pattern: str | None = Field(default=None, max_length=500)
    allowed_values: list[str] = Field(default_factory=list, max_length=1_000)
    example_value: str | None = Field(default=None, max_length=1_000)

    @model_validator(mode="after")
    def _coherent(self) -> DataElementCreate:
        _check_data_element_domain(self)
        return self


class DataElementPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    base_type: DataElementBaseType | None = None
    description: str | None = Field(default=None, max_length=4_000)
    unit: str | None = Field(default=None, max_length=100)
    decimals: int | None = Field(default=None, ge=0, le=18)
    format: str | None = Field(default=None, max_length=100)
    min_value: decimal.Decimal | None = None
    max_value: decimal.Decimal | None = None
    min_length: int | None = Field(default=None, ge=0)
    max_length: int | None = Field(default=None, ge=0)
    validation_pattern: str | None = Field(default=None, max_length=500)
    allowed_values: list[str] | None = Field(default=None, max_length=1_000)
    example_value: str | None = Field(default=None, max_length=1_000)

    @model_validator(mode="after")
    def _coherent(self) -> DataElementPatch:
        _check_data_element_domain(self)
        return self


class DataElementView(View):
    id: uuid.UUID
    data_space_id: uuid.UUID
    code: str
    name: str
    description: str | None
    base_type: str
    unit: str | None
    decimals: int | None
    format: str | None
    min_value: decimal.Decimal | None
    max_value: decimal.Decimal | None
    min_length: int | None
    max_length: int | None
    validation_pattern: str | None
    allowed_values: list[str]
    example_value: str | None
    status: str
    created_at: datetime.datetime
    updated_at: datetime.datetime


class RelationshipCreate(BaseModel):
    from_dataset_id: uuid.UUID
    from_columns: list[str] = Field(min_length=1, max_length=16)
    to_dataset_id: uuid.UUID
    to_columns: list[str] = Field(min_length=1, max_length=16)
    cardinality: Literal["one_to_one", "many_to_one", "one_to_many"]

    @model_validator(mode="after")
    def _pairs(self) -> RelationshipCreate:
        if len(self.from_columns) != len(self.to_columns):
            raise ValueError("from_columns and to_columns pair up one to one")
        return self


class RelationshipRetire(BaseModel):
    # Why the join should go; the reviewer reads it in the proposal.
    reason: str = Field(min_length=1, max_length=2000)


# ---------------------------------------------------------------- entity model (UC-07-02)


class DatasetRef(BaseModel):
    id: uuid.UUID
    name: str


class EntityRelationship(BaseModel):
    """A relationship of the entity's primary table; the entity at the other end, if one is
    declared on that table, by its key."""

    id: uuid.UUID
    from_dataset_id: uuid.UUID
    from_columns: list[str]
    from_entity: str | None
    to_dataset_id: uuid.UUID
    to_columns: list[str]
    to_entity: str | None
    cardinality: str
    origin: str
    status: str


EntityName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
KeyColumns = Annotated[list[str], Field(min_length=1, max_length=8)]


def _distinct(columns: list[str] | None) -> None:
    if columns is not None and len(set(columns)) != len(columns):
        raise ValueError("key_columns must not repeat a column")


EntityDescription = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4_000)]


class EntityCreate(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{1,63}$")
    name: EntityName
    description: EntityDescription | None = None
    primary_dataset_id: uuid.UUID
    key_columns: KeyColumns

    @model_validator(mode="after")
    def _keys(self) -> EntityCreate:
        _distinct(self.key_columns)
        return self


class EntityPatch(BaseModel):
    """Only the fields sent count; description may be sent as null to clear it."""

    name: EntityName | None = None
    description: EntityDescription | None = None
    primary_dataset_id: uuid.UUID | None = None
    key_columns: KeyColumns | None = None

    @model_validator(mode="after")
    def _set_fields(self) -> EntityPatch:
        for name in self.model_fields_set - {"description"}:
            if getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        _distinct(self.key_columns)
        return self


class EntityRetire(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class EntityPendingChange(BaseModel):
    action: Literal["create", "update", "retire", "parts"]
    fields: dict[str, Any]
    requested_at: datetime.datetime
    # The proposal it waits in; null until the worker has checked it and opened one.
    proposal_id: uuid.UUID | None = None


class EntityView(View):
    id: uuid.UUID
    # The entity's code: unique in its Data Space, the {key} of GET /v1/entities/{key}.
    key: str = Field(validation_alias=AliasChoices("key", "code"))
    data_space_id: uuid.UUID
    name: str
    description: str | None
    primary_dataset: DatasetRef | None = None
    # The grain: one row of the primary table per value of these columns.
    key_columns: list[str]
    status: str
    relationships: list[EntityRelationship] = Field(default_factory=list)
    # A change waiting for review; the row keeps its values until it is accepted.
    pending_change: EntityPendingChange | None = None
    # The key check of the last submission (passed, reason, checked_at).
    check_result: dict[str, Any] | None = None
    created_at: datetime.datetime
    updated_at: datetime.datetime


class EntityPart(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    expression: str
    # A certified or pending_review metric version reads it: only its name (a measure's unit too)
    # changes. Not removable while anything names it; used_by says what.
    in_use: bool = False
    removable: bool = True
    used_by: list[str] = Field(default_factory=list)


class EntityDimension(EntityPart):
    parent_dimension_id: uuid.UUID | None
    is_time: bool


class EntityMeasure(EntityPart):
    aggregation: str
    unit: str | None
    additivity: str


PartCode = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")]
PartExpression = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4_000)
]
Aggregation = Literal["sum", "count", "count_distinct", "avg", "min", "max", "last"]


class DimensionValues(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: EntityName | None = None
    expression: PartExpression | None = None
    is_time: bool | None = None


class MeasureValues(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: EntityName | None = None
    expression: PartExpression | None = None
    aggregation: Aggregation | None = None
    additivity: Literal["full", "semi", "none"] | None = None
    # The only field an update may clear (null).
    unit: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] | None = None


_OP_KEYS = {"op", "code", "before"}


def _check_op(op: Any, required: set[str]) -> None:
    """add sends every required field, update the fields it changes with the values it read them
    with (`before`), remove nothing."""
    sent = op.model_fields_set - _OP_KEYS
    if op.op == "add" and (missing := required - sent):
        raise ValueError(f"add {op.code}: {', '.join(sorted(missing))} required")
    if op.op == "update" and not (
        sent and op.before is not None and sent <= op.before.model_fields_set
    ):
        raise ValueError(f"update {op.code}: send the fields it changes and their before values")
    if op.op == "remove" and (sent or op.before is not None):
        raise ValueError(f"remove {op.code}: only op and code")
    if nulls := [k for k in sent - {"unit"} if getattr(op, k) is None]:
        raise ValueError(f"{op.code}: {', '.join(sorted(nulls))} cannot be null")


class DimensionOp(DimensionValues):
    op: Literal["add", "update", "remove"]
    code: PartCode
    before: DimensionValues | None = None

    @model_validator(mode="after")
    def _fields(self) -> DimensionOp:
        _check_op(self, {"name", "expression"})
        return self


class MeasureOp(MeasureValues):
    op: Literal["add", "update", "remove"]
    code: PartCode
    before: MeasureValues | None = None

    @model_validator(mode="after")
    def _fields(self) -> MeasureOp:
        _check_op(self, {"name", "expression", "aggregation"})
        return self


class EntityParts(BaseModel):
    """One change of the entity: at most one op per code across both lists, so their order does
    not matter."""

    dimensions: list[DimensionOp] = Field(default_factory=list, max_length=100)
    measures: list[MeasureOp] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def _one_op_per_code(self) -> EntityParts:
        codes = [o.code for o in self.dimensions] + [o.code for o in self.measures]
        if not codes:
            raise ValueError("send at least one op")
        if twice := sorted({c for c in codes if codes.count(c) > 1}):
            raise ValueError(f"one op per code: {', '.join(twice)}")
        return self


class EntityMetric(BaseModel):
    id: uuid.UUID
    code: str
    display_name: str | None
    status: str


class EntityDetail(EntityView):
    dimensions: list[EntityDimension] = Field(default_factory=list)
    measures: list[EntityMeasure] = Field(default_factory=list)
    # Metrics computed on the entity's table or broken down by one of its dimensions.
    metrics: list[EntityMetric] = Field(default_factory=list)


class RelationshipView(View):
    id: uuid.UUID
    data_space_id: uuid.UUID
    from_dataset_id: uuid.UUID
    from_columns: list[str]
    to_dataset_id: uuid.UUID
    to_columns: list[str]
    cardinality: str
    origin: str
    overlap_ratio: decimal.Decimal | None
    status: str
    # AC-07-02-02: the deterministic check before review (passed, reason, checked_at).
    check_result: dict[str, Any] | None = None
    created_at: datetime.datetime
    updated_at: datetime.datetime


SynonymTarget = Literal["metric", "dimension", "measure", "entity", "value", "column"]


class SynonymCreate(BaseModel):
    phrase: str = Field(min_length=1, max_length=200)
    target_kind: SynonymTarget
    target_id: uuid.UUID
    target_value: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _value(self) -> SynonymCreate:
        if (self.target_kind == "value") != (self.target_value is not None):
            raise ValueError("target_value is required with target_kind value, and only with it")
        return self


class SynonymView(View):
    id: uuid.UUID
    data_space_id: uuid.UUID
    phrase: str
    phrase_norm: str
    target_kind: str
    target_id: uuid.UUID
    target_value: str | None
    origin: str
    status: str
    created_at: datetime.datetime
    updated_at: datetime.datetime
    # Set when the phrase already meant something else: the term that now holds both meanings
    # (UC-07-02 E1).
    glossary_term_id: uuid.UUID | None = None


class ExampleCreate(BaseModel):
    question: str = Field(min_length=1, max_length=2_000)
    sql: str = Field(min_length=1, max_length=20_000)
    metric_ids: list[uuid.UUID] | None = None


class ExamplePatch(BaseModel):
    question: str | None = Field(default=None, min_length=1, max_length=2_000)
    sql: str | None = Field(default=None, min_length=1, max_length=20_000)
    # active confirms the example into the standard set (BR-118); rejected drops a suggestion.
    status: Literal["active", "rejected"] | None = None


class ExampleView(View):
    id: uuid.UUID
    data_space_id: uuid.UUID
    question: str
    sql: str
    metric_ids: list[uuid.UUID]
    origin: str
    last_verified_at: datetime.datetime | None
    status: str
    # AC-07-02-02: the deterministic check before review (passed, reason, checked_at).
    check_result: dict[str, Any] | None = None
    created_at: datetime.datetime
    updated_at: datetime.datetime


# ---------------------------------------------------------------- glossary (UC-07-09)


class TermCreate(BaseModel):
    term: str = Field(min_length=1, max_length=200)
    definition: str = Field(min_length=1, max_length=4_000)
    meanings: list[dict[str, Any]] | None = Field(default=None, max_length=20)
    default_meaning: int | None = Field(default=None, ge=0)
    legal_basis: str | None = Field(default=None, max_length=1_000)

    @model_validator(mode="after")
    def _default_in_meanings(self) -> TermCreate:
        if self.default_meaning is not None and self.default_meaning >= len(self.meanings or []):
            raise ValueError("default_meaning is an index into meanings")
        return self


class TermView(View):
    id: uuid.UUID
    data_space_id: uuid.UUID
    term: str
    term_norm: str
    definition: str
    meanings: Any
    default_meaning: int | None
    legal_basis: str | None
    status: str
    # Who wrote the term down; the glossary names them as its owner (glossary_term has no owner).
    created_by: uuid.UUID | None = None
    created_at: datetime.datetime
    updated_at: datetime.datetime


class UnmappedPhraseView(View):
    id: uuid.UUID
    data_space_id: uuid.UUID
    phrase_norm: str
    sample_questions: list[str]
    ask_count: int
    suggested_target: Any
    first_seen_at: datetime.datetime
    last_seen_at: datetime.datetime
    status: str


class TermPreference(BaseModel):
    glossary_term_id: uuid.UUID
    meaning_index: int = Field(ge=0)


class TermPreferencesPut(BaseModel):
    preferences: list[TermPreference] = Field(max_length=500)


class UserTermPrefView(View):
    id: uuid.UUID
    data_space_id: uuid.UUID
    user_id: uuid.UUID
    glossary_term_id: uuid.UUID
    meaning_index: int
    created_at: datetime.datetime
    updated_at: datetime.datetime


# ---------------------------------------------------------------- knowledge pages (UC-07-10..12)

PageKind = Literal["metric", "entity", "source", "topic"]


class KnowledgePageCreate(BaseModel):
    kind: PageKind
    subject_kind: Literal[
        "metric",
        "organization",
        "product",
        "segment",
        "branch",
        "channel",
        "dataset",
        "document_collection",
        "crawl_source",
        "topic",
    ]
    subject_ref: str | None = Field(default=None, max_length=200)
    slug: str = Field(pattern=SLUG)
    title: str = Field(min_length=1, max_length=300)
    index_summary: str | None = Field(default=None, max_length=300)
    tags: list[str] | None = Field(default=None, max_length=30)
    owner_id: uuid.UUID


class KnowledgePageView(View):
    id: uuid.UUID
    data_space_id: uuid.UUID
    kind: str
    subject_kind: str
    subject_ref: str | None
    slug: str
    title: str
    index_summary: str
    tags: list[str]
    owner_id: uuid.UUID
    status: str
    stale_reason: str | None
    current_version_id: uuid.UUID | None
    latest_version_no: int
    required_data_space_ids: list[uuid.UUID]
    classification: str
    pii_column_refs: list[str]
    has_external_source: bool
    certification_suspended: bool
    policy_state: str
    policy_computed_at: datetime.datetime | None
    last_read_at: datetime.datetime | None
    read_count_30d: int
    created_at: datetime.datetime
    updated_at: datetime.datetime


class KnowledgeIndexEntry(View):
    """One line of the index the planner reads before querying (UC-07-10)."""

    id: uuid.UUID
    slug: str
    kind: str
    subject_kind: str
    subject_ref: str | None
    title: str
    index_summary: str
    tags: list[str]
    status: str
    classification: str
    current_version_id: uuid.UUID | None
    has_external_source: bool
    certification_suspended: bool
    updated_at: datetime.datetime


class SourceIn(BaseModel):
    # Joins this source to the claims and figures that cite it within the request.
    source_key: str = Field(min_length=1, max_length=64)
    source_kind: Literal[
        "conflict_claim",
        "dataset_version",
        "document_version",
        "document_chunk",
        "metric_version",
        "answer",
        "glossary_term",
        "knowledge_page",
    ]
    source_ref: uuid.UUID
    source_label: str = Field(min_length=1, max_length=300)
    dataset_version_id: uuid.UUID | None = None
    external: bool = False
    content_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    data_space_id: uuid.UUID | None = None
    classification: Classification = "internal"
    pii_column_refs: list[str] = Field(default_factory=list, max_length=100)


class ClaimIn(BaseModel):
    anchor: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    statement: str = Field(min_length=1, max_length=1_000)
    subject_key: str | None = Field(default=None, max_length=200)
    attribute: str | None = Field(default=None, max_length=200)
    period: str | None = Field(default=None, max_length=50)
    source_key: str
    valid_from: datetime.date
    valid_to: datetime.date | None = None
    figure_condition: dict[str, Any] | None = None


class FigureIn(BaseModel):
    token: str = Field(min_length=5, max_length=500)
    binding_kind: Literal["metric", "aggregate"]
    metric_code: str | None = Field(default=None, max_length=100)
    aggregate_code: str | None = Field(default=None, max_length=100)
    dataset_id: uuid.UUID | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    display_format: Literal["auto", "percent_2", "amount_billion", "count"] = "auto"
    source_key: str


class LinkIn(BaseModel):
    to_page_id: uuid.UUID | None = None
    to_slug: str | None = Field(default=None, pattern=SLUG)
    link_kind: Literal[
        "see_also", "defines", "part_of", "competitor_of", "uses_metric", "derived_from"
    ] = "see_also"

    @model_validator(mode="after")
    def _one_target(self) -> LinkIn:
        if (self.to_page_id is None) == (self.to_slug is None):
            raise ValueError("a link names to_page_id or to_slug")
        return self


class KnowledgeVersionCreate(BaseModel):
    body: str = Field(min_length=1, max_length=20_000)
    summary: str | None = Field(default=None, max_length=2_000)
    change_note: str | None = Field(default=None, max_length=2_000)
    change_size: Literal["minor", "major"] | None = None
    # saveback goes through :from-answer.
    origin: Literal["manual", "ingest", "lint_fix"] | None = None
    knowledge_run_id: uuid.UUID | None = None
    sources: list[SourceIn] = Field(min_length=1, max_length=200)
    claims: list[ClaimIn] = Field(max_length=500)
    figures: list[FigureIn] | None = Field(default=None, max_length=500)
    links: list[LinkIn] | None = Field(default=None, max_length=200)


class KnowledgeVersionView(View):
    id: uuid.UUID
    page_id: uuid.UUID
    version: int
    parent_version_id: uuid.UUID | None
    status: str
    origin: str
    body: str
    body_sha256: str
    summary: str
    change_note: str | None
    change_size: str
    knowledge_run_id: uuid.UUID | None
    agent_run_id: uuid.UUID | None
    source_answer_id: uuid.UUID | None
    proposal_id: uuid.UUID | None
    reviewed_by: uuid.UUID | None
    reviewed_at: datetime.datetime | None
    certified_by: uuid.UUID | None
    certified_at: datetime.datetime | None
    created_at: datetime.datetime


class SourceView(View):
    id: uuid.UUID
    source_kind: str
    source_ref: uuid.UUID
    source_label: str
    dataset_version_id: uuid.UUID | None
    external: bool
    content_sha256: str
    data_space_id: uuid.UUID
    classification: str
    # Carried into the next version, whose policy masks these columns of the source.
    pii_column_refs: list[str]


class ClaimView(View):
    id: uuid.UUID
    anchor: str
    statement: str
    subject_key: str | None
    attribute: str | None
    period: str | None
    source_link_id: uuid.UUID
    valid_from: datetime.date
    valid_to: datetime.date | None
    figure_condition: Any


class FigureView(View):
    id: uuid.UUID
    token: str
    binding_kind: str
    metric_code: str | None
    aggregate_code: str | None
    dataset_id: uuid.UUID | None
    params: Any
    display_format: str
    source_link_id: uuid.UUID


class LinkView(View):
    id: uuid.UUID
    to_page_id: uuid.UUID
    link_kind: str


class RenderedKnowledgePage(BaseModel):
    """A served (or named) version with what a reader needs to show it. Figures are the
    placeholders' bindings: query.semantic fills them for the reader (BR-162), never this table."""

    page: KnowledgePageView
    version: KnowledgeVersionView | None
    as_of: datetime.date
    render: str
    claims: list[ClaimView] = Field(default_factory=list)
    figures: list[FigureView] = Field(default_factory=list)
    sources: list[SourceView] = Field(default_factory=list)
    links: list[LinkView] = Field(default_factory=list)
    labels: list[str] = Field(default_factory=list)
    parent_body: str | None = None
    diff: str | None = None


class CertifyBody(BaseModel):
    note: str | None = Field(default=None, max_length=2_000)


class ReasonBody(BaseModel):
    reason: str = Field(min_length=1, max_length=2_000)


class FromAnswer(BaseModel):
    answer_id: uuid.UUID
    mode: Literal["new_page", "append"] | None = None
    target_page_id: uuid.UUID | None = None
    title: str | None = Field(default=None, min_length=1, max_length=300)
    note: str | None = Field(default=None, max_length=2_000)

    @model_validator(mode="after")
    def _target(self) -> FromAnswer:
        if self.mode == "append" and self.target_page_id is None:
            raise ValueError("mode append needs target_page_id")
        return self


class SavebackAccepted(Accepted):
    """202 of :from-answer: the saveback run, and the page version it wrote for review."""

    page_id: uuid.UUID
    version_id: uuid.UUID
    # The target page was not the caller's to write: a new page of their Data Space instead.
    new_page: bool
    target_refused: bool = False
    # Readers of the target page who would lose it once this version is served (BR-163).
    readers_losing_access: int = 0


class KnowledgeRunCreate(BaseModel):
    kind: Literal["ingest", "lint"]
    data_space_id: uuid.UUID
    source_kind: str | None = Field(default=None, max_length=50)
    source_ref: uuid.UUID | None = None
    page_limit: int | None = Field(default=None, ge=1, le=50)


class KnowledgeRunView(View):
    id: uuid.UUID
    data_space_id: uuid.UUID
    kind: str
    trigger: str
    trigger_event: str | None
    source_kind: str | None
    source_ref: uuid.UUID | None
    status: str
    page_limit: int
    sources_seen: int
    sources_skipped_unchanged: int
    pages_analyzed: int
    pages_changed: int
    pages_deferred: int
    findings_count: int
    hitl_count: int
    agent_run_id: uuid.UUID | None
    cost: decimal.Decimal | None
    started_at: datetime.datetime | None
    finished_at: datetime.datetime | None
    created_at: datetime.datetime


class RunVersionRef(View):
    id: uuid.UUID
    page_id: uuid.UUID
    version: int
    status: str


class KnowledgeRunDetail(KnowledgeRunView):
    page_versions: list[RunVersionRef] = Field(default_factory=list)


FindingAction = Literal[
    "propose_edit", "mark_stale", "retire_page", "create_page", "dismiss", "reassign"
]


class FindingResolve(BaseModel):
    action: FindingAction
    reason: str | None = Field(default=None, max_length=2_000)
    assignee_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _needs(self) -> FindingResolve:
        if self.action == "dismiss" and not (self.reason or "").strip():
            # BR-166: a finding is dismissed only with a reason.
            raise ValueError("dismiss needs a reason")
        if (self.action == "reassign") != (self.assignee_id is not None):
            raise ValueError("assignee_id is required with reassign, and only with it")
        return self


class FindingView(View):
    id: uuid.UUID
    run_id: uuid.UUID
    data_space_id: uuid.UUID
    page_id: uuid.UUID | None
    related_page_id: uuid.UUID | None
    kind: str
    severity: str
    fingerprint: str
    detail: Any
    status: str
    action: str | None
    action_reason: str | None
    page_version_id: uuid.UUID | None
    proposal_id: uuid.UUID | None
    hitl_request_id: uuid.UUID | None
    suppressed_until: datetime.datetime | None
    resolved_by: uuid.UUID | None
    resolved_at: datetime.datetime | None
    created_at: datetime.datetime


# ---------------------------------------------------------------- data products (UC-07-13)


class SampleQuestion(BaseModel):
    model_config = ConfigDict(extra="allow")

    text: str = Field(min_length=1, max_length=1_000)
    metric_code: str | None = None
    period: str | None = None
    expected: Any = None


class ScopeEntity(BaseModel):
    dimension: str = Field(min_length=1, max_length=100)
    values: list[str] = Field(default_factory=list, max_length=500)


PeriodGrain = Literal["day", "week", "month", "quarter", "year", "event"]

# P07 fields: the context layer's own; P06 fields: the published layer's (pipeline).
CONTEXT_REQUIRED = (
    "description",
    "period_grain",
    "period_from",
    "owner_id",
    "steward_id",
    "freshness_statement",
)
CONTEXT_ONLY = (
    *CONTEXT_REQUIRED,
    "sample_questions",
    "scope_entities",
    "period_to",
    "out_of_scope_note",
)
PUBLISHED_ONLY = ("dataset_id", "data_mart_id", "contract")


class DataProductCreate(BaseModel):
    """One operation for both layers (docs/DECISIONS.md D15): `context` is the P07 data product
    (context.data_product), `published` the P06 shared product (pipeline.data_product)."""

    layer: Literal["context", "published"] = "context"
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, min_length=1, max_length=2_000)
    sample_questions: list[SampleQuestion] | None = Field(default=None, max_length=500)
    scope_entities: list[ScopeEntity] | None = Field(default=None, max_length=50)
    period_grain: PeriodGrain | None = None
    period_from: datetime.date | None = None
    period_to: datetime.date | None = None
    out_of_scope_note: str | None = Field(default=None, max_length=2_000)
    # Both layers name an owner (P07 owner, P06 approver of publishing; A3 12/10/2026).
    owner_id: uuid.UUID
    steward_id: uuid.UUID | None = None
    freshness_statement: str | None = Field(default=None, min_length=1, max_length=500)
    dataset_id: uuid.UUID | None = None
    data_mart_id: uuid.UUID | None = None
    contract: dict[str, Any] | None = None


class DataProductPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, min_length=1, max_length=2_000)
    sample_questions: list[SampleQuestion] | None = Field(default=None, max_length=500)
    scope_entities: list[ScopeEntity] | None = Field(default=None, max_length=50)
    period_from: datetime.date | None = None
    period_to: datetime.date | None = None
    out_of_scope_note: str | None = Field(default=None, max_length=2_000)
    owner_id: uuid.UUID | None = None
    steward_id: uuid.UUID | None = None
    freshness_statement: str | None = Field(default=None, min_length=1, max_length=500)


class DataProductView(View):
    layer: Literal["context"] = "context"
    id: uuid.UUID
    data_space_id: uuid.UUID
    code: str
    name: str
    description: str
    sample_questions: Any
    scope_entities: Any
    period_grain: str
    period_from: datetime.date
    period_to: datetime.date | None
    out_of_scope_note: str | None
    owner_id: uuid.UUID
    steward_id: uuid.UUID
    freshness_statement: str
    classification: str
    eval_set_id: uuid.UUID | None
    version: int
    status: str
    suspended_reason: str | None
    proposal_id: uuid.UUID | None
    activated_by: uuid.UUID | None
    activated_at: datetime.datetime | None
    created_at: datetime.datetime
    updated_at: datetime.datetime
    # Worst state of the primary datasets: missing, overdue, unknown, fresh.
    freshness_state: str = "unknown"


class PublishedDataProductView(BaseModel):
    """The P06 row as the pipeline module returns it."""

    model_config = ConfigDict(extra="ignore")

    layer: Literal["published"] = "published"
    id: uuid.UUID
    data_space_id: uuid.UUID
    code: str
    name: str
    version: int
    dataset_id: uuid.UUID | None = None
    data_mart_id: uuid.UUID | None = None
    contract: Any = None
    consumers: list[uuid.UUID] = Field(default_factory=list)
    status: str
    breaking_notice_at: datetime.datetime | None = None
    retire_after: datetime.datetime | None = None
    approved_by: uuid.UUID | None = None
    owner_id: uuid.UUID
    created_at: datetime.datetime
    updated_at: datetime.datetime


class PublishedCatalogProduct(BaseModel):
    """The minimal cross-Data-Space shape used by the shared product picker."""

    id: uuid.UUID
    code: str
    name: str
    version: str
    owner_space: dict[str, uuid.UUID | str]
    has_pii: bool


class ProductUseRequestBody(BaseModel):
    product_ids: list[uuid.UUID] = Field(min_length=1, max_length=100)
    data_space_id: uuid.UUID


class ProductUseRequestView(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID
    status: str


MemberKind = Literal["dataset", "metric", "knowledge_page", "document_collection", "shared_product"]


class MemberCreate(BaseModel):
    member_kind: MemberKind
    member_ref: uuid.UUID
    role: Literal["primary", "reference"] | None = None
    sla_kind: Literal["none", "schedule", "max_age"] | None = None
    sla_cron: str | None = Field(
        default=None, pattern=r"^\s*\S+(\s+\S+){4}\s*$", description="5-field cron, local time"
    )
    sla_event_calendar_code: str | None = Field(default=None, max_length=100)
    sla_timezone: str | None = Field(default=None, max_length=64)
    sla_work_calendar_id: uuid.UUID | None = None
    sla_max_age: datetime.timedelta | None = None
    sla_grace: datetime.timedelta | None = None
    as_of_col: str | None = Field(default=None, max_length=200)


class MemberView(View):
    id: uuid.UUID
    data_product_id: uuid.UUID
    member_kind: str
    member_ref: uuid.UUID
    role: str
    sla_kind: str
    sla_cron: str | None
    sla_event_calendar_code: str | None
    sla_timezone: str
    sla_work_calendar_id: uuid.UUID | None
    sla_max_age: datetime.timedelta | None
    sla_grace: datetime.timedelta
    as_of_col: str | None
    last_as_of: datetime.datetime | None
    last_loaded_at: datetime.datetime | None
    expected_as_of: datetime.datetime | None
    next_due_at: datetime.datetime | None
    freshness_state: str
    last_checked_at: datetime.datetime | None
    classification: str
    classification_confirmed_by: uuid.UUID | None
    created_at: datetime.datetime
    updated_at: datetime.datetime


class PeriodState(BaseModel):
    period: datetime.date
    # BR-178: shown, masked_stale (due and missing), not_available (not due yet).
    state: Literal["shown", "masked_stale", "not_available"]


class DatasetFreshness(BaseModel):
    member_id: uuid.UUID
    dataset_id: uuid.UUID
    sla_kind: str
    last_as_of: datetime.datetime | None
    last_loaded_at: datetime.datetime | None
    expected_as_of: datetime.datetime | None
    due_at: datetime.datetime | None
    next_due_at: datetime.datetime | None
    state: str
    periods: list[PeriodState] | None = None


class FreshnessReport(BaseModel):
    data_product_id: uuid.UUID
    at: datetime.datetime
    datasets: list[DatasetFreshness]


class DataProductDetail(DataProductView):
    members: list[MemberView] = Field(default_factory=list)
    freshness: list[DatasetFreshness] = Field(default_factory=list)
    # Held by the eval module (eval.eval_run, eval.error_book_entry); svc_context has no
    # eval_read grant, so these stay null until the eval module exposes them.
    latest_eval_run: dict[str, Any] | None = None
    open_error_book_entries: int | None = None


class DataProductSubmitted(Accepted):
    """202 of :submit: `id` is the eval run, named again as A3 asks."""

    eval_run_id: uuid.UUID


class SubmitBody(BaseModel):
    note: str | None = Field(default=None, max_length=2_000)


class ScopeMatch(BaseModel):
    data_product_id: uuid.UUID
    in_scope: bool
    reasons: list[str] = Field(default_factory=list)


class DataProductScope(BaseModel):
    """One active data product as the Understander matches it (dataproduct.match, G5.16)."""

    id: uuid.UUID
    code: str
    name: str
    version: int
    metric_codes: list[str]
    scope_entities: Any
    period_grain: str
    period_from: datetime.date
    period_to: datetime.date | None
    out_of_scope_note: str | None
    freshness_statement: str
    classification: str
    match: ScopeMatch | None = None


# ---------------------------------------------------------------- business conditions (DF-28)


class BusinessConditionVersionCreate(BaseModel):
    """A condition definition: a typed-filter tree {op: and|or|not|leaf, leaf?, children?}."""

    display_name: str | None = Field(default=None, max_length=200)
    tree: dict[str, Any] = Field(default_factory=dict)


class BusinessConditionCreate(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{1,63}$")
    display_name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4_000)
    # The first version's definition; without it the condition starts with no version.
    definition: BusinessConditionVersionCreate | None = None


class BusinessConditionPatch(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4_000)


class BusinessConditionVersionView(View):
    id: uuid.UUID
    business_condition_id: uuid.UUID
    version: int
    display_name: str | None
    tree: Any
    status: str
    certified_by: uuid.UUID | None
    certified_at: datetime.datetime | None
    valid_from: datetime.datetime | None
    valid_to: datetime.datetime | None
    proposal_id: uuid.UUID | None
    created_at: datetime.datetime


class BusinessConditionView(View):
    id: uuid.UUID
    data_space_id: uuid.UUID
    code: str
    display_name: str
    description: str | None
    current_version: int | None
    status: str
    created_at: datetime.datetime
    updated_at: datetime.datetime


class BusinessConditionDetail(BusinessConditionView):
    versions: list[BusinessConditionVersionView] = Field(default_factory=list)
    # Codes of metrics whose version in force references this condition (dependency guard).
    used_by_metric_ids: list[uuid.UUID] = Field(default_factory=list)
