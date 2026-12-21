"""Request and response shapes of the catalog module (tab 4 A3, group "Nguồn và danh mục").

Responses are the table's columns minus org_id, created_by, updated_by, deleted_at and every
secret reference (A3 "Trả về"). A source stores only OpenBao paths (secret_ref,
writeback_secret_ref), never a password or token (BR-14). Credentials may be that path, or a
username and password the API writes to OpenBao before it answers; the response says only
whether one is set.
"""

from __future__ import annotations

import datetime
import decimal
import uuid
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from libs.source_drivers import registry

SourceKind = Literal[
    "postgresql",
    "oracle",
    "sqlserver",
    "mysql",
    "snowflake",
    "bigquery",
    "databricks",
    "clickhouse",
    "kafka_cdc",
    "object_store",
    "file",
    "sftp",
    "sharepoint",
    "rest_api",
    "other",
]
SourceMode = Literal["federated", "ingest"]
SslMode = Literal["disable", "require", "verify-ca", "verify-full"]
AuthorityLevel = Literal["level_1", "level_2", "level_3", "reference"]
# What a person may set; draft, testing and needs_fix follow from tests and checks.
# draft restores an archived source: it is read again only once a connection test passes.
SettableSourceStatus = Literal["active", "paused", "archived", "draft"]
DescriptionStatus = Literal["none", "suggested", "approved"]
PiiLabel = Literal["national_id", "phone", "email", "account_no", "name", "address", "other"]


class SecretReference(BaseModel):
    """An existing OpenBao path, or the account the API stores there (BR-14).

    The source row keeps only the path. ``username`` and ``password`` are written to OpenBao
    and never returned; ``password`` may be empty when the source does not use one. A path and
    a password in the same object are refused, so a secret cannot be posted beside its reference.
    """

    model_config = ConfigDict(extra="forbid")

    secret_ref: str | None = Field(default=None, min_length=1, max_length=512)
    username: str | None = Field(default=None, min_length=1, max_length=200)
    password: str | None = Field(default=None, max_length=1024)

    @model_validator(mode="after")
    def one_form(self) -> Self:
        has_path = self.secret_ref is not None
        has_account = self.username is not None or self.password is not None
        if has_path and has_account:
            raise ValueError("send a secret_ref or a username and password, not both")
        if has_path:
            return self
        if self.username is None:
            raise ValueError("credentials need a secret_ref or a username")
        if self.password is None:
            self.password = ""
        return self


class _Limits(BaseModel):
    # BR-99 ranges: A3 answers 422 validation_failed outside them, before the CHECK would.
    max_concurrency: int | None = Field(default=None, ge=1, le=64)
    query_timeout_s: int | None = Field(default=None, ge=5, le=3600)


class ConnectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    # One of libs/source_drivers/registry.py; checked by the route.
    kind: str = Field(min_length=1, max_length=50)
    host: str | None = Field(default=None, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    database_name: str | None = Field(default=None, max_length=255)
    sslmode: SslMode | None = None
    credentials: SecretReference | None = None
    shared: bool = False


class ConnectionPatch(BaseModel):
    """The kind never changes: another kind is another connection."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=200)
    host: str | None = Field(default=None, min_length=1, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    database_name: str | None = Field(default=None, max_length=255)
    sslmode: SslMode | None = None
    credentials: SecretReference | None = None
    shared: bool | None = None

    @model_validator(mode="after")
    def no_nulls(self) -> Self:
        for name in ("name", "host", "sslmode", "credentials", "shared"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class ConnectionView(BaseModel):
    id: uuid.UUID
    data_space_id: uuid.UUID
    shared: bool
    name: str
    kind: str
    host: str | None
    port: int | None
    database_name: str | None
    config: Any
    # Never the path: only whether an account is set (BR-14).
    has_credentials: bool = False
    status: str
    status_reason: str | None
    last_checked_at: datetime.datetime | None
    db_version: str | None
    last_test: Any = None
    source_count: int = 0
    created_by: uuid.UUID | None = None
    created_at: datetime.datetime
    updated_at: datetime.datetime

    @classmethod
    def of(cls, row: Any, source_count: int) -> ConnectionView:
        view = cls.model_validate(row, from_attributes=True)
        view.has_credentials, view.source_count = bool(row.secret_ref), source_count
        return view


class ConnectionSource(BaseModel):
    id: uuid.UUID
    name: str
    status: str


class ConnectionDetail(ConnectionView):
    """`sources` names those of the Data Space in use; `source_count` counts all of them."""

    sources: list[ConnectionSource]


class SourceCreate(_Limits):
    """Through an existing connection (`connection_id`), or with the address and account of a new
    one: a connection of the source's name is then made for a database kind."""

    name: str = Field(min_length=1, max_length=200)
    connection_id: uuid.UUID | None = None
    kind: SourceKind | None = None
    host: str | None = Field(default=None, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    database_name: str | None = Field(default=None, max_length=255)
    # Default: federated for a database or warehouse, ingest for the rest (UC-04-01 step 3).
    mode: SourceMode | None = None
    authority_level: AuthorityLevel | None = None
    freshness_sla: datetime.timedelta | None = None
    scan_schemas: list[str] | None = Field(default=None, max_length=1000)
    scan_window: dict[str, Any] | None = None
    work_calendar_id: uuid.UUID | None = None
    # Stored in conn_options; none keeps the driver's fail-closed default (verify-full).
    sslmode: SslMode | None = None
    credentials: SecretReference | None = None
    # A separate write account, only for write-back (UC-06-04); none means no write-back.
    writeback_credentials: SecretReference | None = None

    @model_validator(mode="after")
    def one_way_to_connect(self) -> Self:
        if self.connection_id is None:
            if self.kind is None:
                raise ValueError("send a connection_id or a kind")
            return self
        own = ("kind", "host", "port", "database_name", "sslmode", "credentials")
        if any(getattr(self, name) is not None for name in own):
            raise ValueError(f"with a connection_id, {', '.join(own)} come from the connection")
        return self


# A PostgreSQL role as an unquoted identifier (worker_agent/query/identity.ROLE_NAME).
RoleName = Annotated[str, Field(pattern=r"^[a-z_][a-z0-9_]{0,62}$")]


class RoleMapping(BaseModel):
    """AE-17: the role of a PostgreSQL source a user's or a group's queries run as (SET LOCAL
    ROLE); an asker it does not name runs as the source's service account."""

    model_config = ConfigDict(extra="forbid")

    users: dict[uuid.UUID, RoleName] = Field(default_factory=dict, max_length=1000)
    groups: dict[uuid.UUID, RoleName] = Field(default_factory=dict, max_length=1000)


class SourcePatch(_Limits):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    authority_level: AuthorityLevel | None = None
    freshness_sla: datetime.timedelta | None = None
    scan_schemas: list[str] | None = Field(default=None, max_length=1000)
    scan_window: dict[str, Any] | None = None
    status: SettableSourceStatus | None = None
    sslmode: SslMode | None = None
    credentials: SecretReference | None = None
    # UC-06-04: the tables a writeback may target, schema.table each; [] allows none.
    writeback_tables: (
        list[Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*$")]]
        | None
    ) = Field(default=None, max_length=500)
    role_mapping: RoleMapping | None = None


class ScheduleUpdate(BaseModel):
    """PUT: the four values replace the stored ones; null clears a value."""

    scan_cron: str | None = Field(default=None, max_length=200)
    profile_cron: str | None = Field(default=None, max_length=200)
    scan_window: dict[str, Any] | None = None
    work_calendar_id: uuid.UUID | None = None


class ScanRequest(BaseModel):
    kind: Literal["schema", "profile"] = "schema"
    # Only these tables (schema.table); all tables of scan_schemas when absent.
    tables: list[str] | None = Field(default=None, max_length=10_000)


class ActivateTable(BaseModel):
    name: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*$")
    data_space_id: uuid.UUID
    owner_id: uuid.UUID


class ActivateRequest(BaseModel):
    tables: list[ActivateTable] = Field(default_factory=list, max_length=10_000)
    schema_scan: str = Field(default="daily_0200", max_length=200)
    profiling: str = Field(default="weekly_sun_0300", max_length=200)
    on_schema_change: Literal["pause_and_ask", "continue_and_notify"] = "pause_and_ask"


class Accepted(BaseModel):
    """A1.6: the body of a 202; Location names where the result appears."""

    id: uuid.UUID
    status: str
    poll_after_ms: int = 2_000


class SourceView(BaseModel):
    id: uuid.UUID
    data_space_id: uuid.UUID
    # Null for a REST API or a file.
    connection_id: uuid.UUID | None
    name: str
    kind: str
    connector_icon: str | None
    host: str | None
    port: int | None
    database_name: str | None
    conn_options: Any
    # A3 drops every secret reference from a response: the OpenBao paths are write-only, the
    # response only says whether one is set.
    has_credentials: bool = False
    has_writeback_credentials: bool = False
    writeback_tables: list[str] = Field(default_factory=list)
    # AE-17: who runs as which role on the source; role names only, no secret.
    role_mapping: Any = Field(default_factory=dict)
    mode: str
    authority_level: str
    freshness_sla: datetime.timedelta | None
    max_concurrency: int
    query_timeout_s: int
    scan_schemas: list[str]
    scan_cron: str | None
    profile_cron: str | None
    scan_window: Any
    work_calendar_id: uuid.UUID | None
    status: str
    status_reason: str | None
    last_checked_at: datetime.datetime | None
    db_version: str | None
    # UC-04-01: the last connection test check by check, and the statement that fixes a failed
    # read-only check (worker_agent/source_tests.py); never a driver message.
    last_test: Any = None
    created_at: datetime.datetime
    updated_at: datetime.datetime

    @classmethod
    def of(cls, row: Any) -> SourceView:
        view = cls.model_validate(row, from_attributes=True)
        view.has_credentials = bool(row.secret_ref)
        view.has_writeback_credentials = bool(row.writeback_secret_ref)
        return view


class ConnectorOption(BaseModel):
    value: str
    label: str


class ConnectorField(BaseModel):
    """One box of the connection form (libs/source_drivers/registry.py FormField)."""

    name: registry.FieldName
    label: str
    type: Literal["text", "number", "secret", "select"]
    required: bool
    default: str | int | None
    hint: str | None
    placeholder: str | None
    options: list[ConnectorOption]

    @classmethod
    def of(cls, field: registry.FormField) -> ConnectorField:
        options = [ConnectorOption(value=v, label=label) for v, label in field.options]
        return cls(**{**vars(field), "options": options})


class ConnectorView(BaseModel):
    """A connector the connection wizard may offer; no credentials are included."""

    code: str
    name: str
    category: Literal["database", "warehouse", "app", "file", "document"]
    subtitle: str | None
    connected_count: int
    badge: Literal["new", "upload", "engineering"] | None
    form: list[ConnectorField] | None
    # Whether a source of this kind chooses the schemas it reads (scan_schemas).
    schemas: bool = False
    prep_notes: list[str]
    sample_sql: str | None


class SecretRefView(BaseModel):
    """A labelled OpenBao reference already used in this Data Space, never its value."""

    ref: str
    label: str


class ApiConfigPut(BaseModel):
    """The request/mapping kept with a REST source; credentials remain references only."""

    request: dict[str, Any]
    mapping: list[dict[str, Any]] = Field(default_factory=list)


class ApiConfigView(ApiConfigPut):
    source_id: uuid.UUID
    name: str
    health: dict[str, Any] | None = None


class RestTryRequest(BaseModel):
    request: dict[str, Any]


class RestTryResult(BaseModel):
    status: int
    duration_ms: int
    body: str
    mapping: list[dict[str, Any]] = Field(default_factory=list)


class SourceSchedule(SourceView):
    """The source and its next five scans of each kind (UC-04-05 step 3)."""

    next_scans: list[datetime.datetime] = Field(default_factory=list)
    next_profiles: list[datetime.datetime] = Field(default_factory=list)
    # AC-04-05-03: the last scan of a kind took longer than the window allows; what to do about
    # it (split the schedule by table groups, each group's tables listed).
    warnings: list[str] = Field(default_factory=list)
    split_suggestion: list[list[str]] = Field(default_factory=list)


class ScanRunView(BaseModel):
    id: uuid.UUID
    source_id: uuid.UUID
    kind: str
    trigger: str
    workflow_id: str | None
    status: str
    tables_total: int | None
    tables_scanned: int
    tables_skipped: Any
    resume_from: str | None
    started_at: datetime.datetime
    finished_at: datetime.datetime | None
    created_at: datetime.datetime


class DatasetView(BaseModel):
    id: uuid.UUID
    source_id: uuid.UUID | None
    data_space_id: uuid.UUID
    origin: str
    schema_name: str
    table_name: str
    object_kind: str
    display_name: str | None
    description: str | None
    description_status: str
    row_estimate: int | None
    history_kind: str
    business_date_col: str | None
    knowledge_time_col: str | None
    enabled: bool
    steward_id: uuid.UUID | None
    scope: str
    expires_at: datetime.datetime | None
    current_version: int
    quality_state: str
    created_at: datetime.datetime
    updated_at: datetime.datetime
    # Read by the list and the detail: whether the version in use is certified (BR-156,
    # dataset_version.certified_at) and how many columns it still has. None where a route does
    # not read them, so an unread value is never said to be "not certified".
    certified: bool | None = None
    column_count: int | None = None


class ColumnProfileView(BaseModel):
    scan_run_id: uuid.UUID
    sample_rows: int
    null_ratio: decimal.Decimal | None
    distinct_est: int | None
    min_value: str | None
    max_value: str | None
    top_values: Any
    pattern_hint: str | None
    # DF-10: {p05..p95}; {lo, hi, bins}; {min, max, avg}; [{pattern, share}]. Null on a profile
    # written before them, on a source other than PostgreSQL, and on a personal column.
    quantiles: dict[str, Any] | None = None
    histogram: dict[str, Any] | None = None
    length_stats: dict[str, Any] | None = None
    value_patterns: list[dict[str, Any]] | None = None
    created_at: datetime.datetime


class ColumnView(BaseModel):
    id: uuid.UUID
    dataset_version: int
    name: str
    ordinal: int
    data_type: str
    normalized_type: str
    is_nullable: bool
    is_key: bool
    display_name: str | None
    description: str | None
    description_status: str
    unit: str | None
    pii_label: str | None
    pii_confirmed: bool
    # DF-11: what the label rests on, from the last scan that labelled it: {pii_type, share,
    # distinct_hits, samples_checked, scan_run_id}. Counts only, no value.
    pii_evidence: dict[str, Any] | None = None
    profile: ColumnProfileView | None = None


class ColumnStatsView(BaseModel):
    name: str
    type_label: str
    null_ratio: float
    distinct: int
    min: str
    max: str
    median: str
    histogram: list[dict[str, bool | float]] = Field(default_factory=list)
    buckets_text: str


class CursorCandidateView(BaseModel):
    name: str
    data_type: str
    normalized_type: str
    # Why it can serve, and what it misses ("chỉ bắt dòng thêm mới").
    hint: str


class DatasetDetail(DatasetView):
    # The current columns (not removed) with their latest profile.
    columns: list[ColumnView] = Field(default_factory=list)
    # DF-13: whether the source's login can SELECT the table, at its last scan; None where the
    # engine does not say, and for a table that is not a source's.
    can_select: bool | None = None
    # DF-13: the columns an incremental job on a source table can use as its cursor, best first
    # (libs/source_drivers.registry.cursor_candidates); empty for a workspace table.
    cursor_candidates: list[CursorCandidateView] = Field(default_factory=list)


class ColumnPatch(BaseModel):
    id: uuid.UUID
    display_name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=4_000)
    description_status: DescriptionStatus | None = None
    unit: str | None = Field(default=None, max_length=50)
    pii_label: PiiLabel | None = None
    pii_confirmed: bool | None = None


class DatasetPatch(BaseModel):
    enabled: bool | None = None
    steward_id: uuid.UUID | None = None
    # personal: only its maker reads it (BR-111); a steward opens it to the Data Space.
    scope: Literal["personal", "data_space"] | None = None
    display_name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=4_000)
    description_status: DescriptionStatus | None = None
    business_date_col: str | None = Field(default=None, max_length=200)
    knowledge_time_col: str | None = Field(default=None, max_length=200)
    columns: list[ColumnPatch] | None = Field(default=None, max_length=5_000)


class DatasetDeriveRequest(BaseModel):
    filters: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    drop_duplicates: bool = False


class DerivedDatasetAccepted(BaseModel):
    id: uuid.UUID
    name: str
    # None until worker-agent has built the table (the dataset is enabled then).
    row_count: int | None = None


class DerivedTableCreate(BaseModel):
    name: str = Field(
        pattern=r"^[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*$",
        max_length=255,
    )
    data_space_id: uuid.UUID
    write_mode: Literal["replace", "append", "merge"]
    refresh: Literal["after_etl", "hourly", "manual"]
    access: Literal["inherit", "owner_only"]
    sql: str = Field(min_length=1, max_length=100_000)


class DerivedTableView(BaseModel):
    id: uuid.UUID
    name: str
    data_space_id: uuid.UUID
    write_mode: Literal["replace", "append", "merge"]
    refresh: Literal["after_etl", "hourly", "manual"]
    access: Literal["inherit", "owner_only"]
    version: int


class SnapshotView(BaseModel):
    """A version's Parquet snapshot (DF-05): `skipped` has no file, and says so."""

    id: uuid.UUID
    status: str
    sha256: str | None
    row_count: int
    byte_size: int | None
    available_at: datetime.datetime
    created_at: datetime.datetime


class DatasetVersionView(BaseModel):
    id: uuid.UUID
    dataset_id: uuid.UUID
    version: int
    schema_hash: str
    diff: Any
    change_kind: str
    proposal_id: uuid.UUID | None
    valid_from: datetime.datetime
    valid_to: datetime.datetime | None
    scan_run_id: uuid.UUID | None
    certified_at: datetime.datetime | None
    certified_by: uuid.UUID | None
    created_at: datetime.datetime
    # DF-02, DF-05: the workspace table that holds the version (None before versioning), how long
    # it is kept once superseded, and its snapshot (None until worker-agent has taken it).
    physical_table: str | None = None
    retained_until: datetime.datetime | None = None
    snapshot: SnapshotView | None = None


class ContractRule(BaseModel):
    """A rule the contract requires, in GX's vocabulary (libs/quality_vocab)."""

    model_config = ConfigDict(extra="forbid")

    expectation: str = Field(min_length=1, max_length=100)
    column: str | None = Field(default=None, max_length=200)
    columns: list[str] | None = Field(default=None, max_length=20)
    severity: Literal["high", "medium", "low"] = "high"


class FreshnessSla(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["max_age"] = "max_age"
    # Hours or days: "26h", "2d".
    value: str = Field(pattern=r"^[1-9][0-9]{0,3}[hd]$")


class ContractView(BaseModel):
    """DF-09: what a steward commits a dataset to. `none` (version 0) before one is written."""

    dataset_id: uuid.UUID
    status: Literal["none", "draft", "active", "broken"]
    version: int
    schema_hash_expected: str | None = None
    schema_hash_current: str | None = None
    freshness_sla: FreshnessSla | None = None
    required_rules: list[ContractRule] = Field(default_factory=list)
    broken_reason: str | None = None
    updated_at: datetime.datetime | None = None
    updated_by: uuid.UUID | None = None


class ContractPut(BaseModel):
    """PUT /v1/datasets/{id}/contract with If-Match: the contract's version as read."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["draft", "active"] = "draft"
    schema_hash_expected: str | None = Field(default=None, max_length=128)
    freshness_sla: FreshnessSla | None = None
    required_rules: list[ContractRule] = Field(default_factory=list, max_length=50)


class CertificationView(BaseModel):
    id: uuid.UUID
    dataset_version_id: uuid.UUID
    action: str
    actor_id: uuid.UUID
    note: str | None
    reason: str | None
    created_at: datetime.datetime


class CertifiedVersion(DatasetVersionView):
    """The version after the change, with the history row just written (BR-156)."""

    certification: CertificationView


class CertifyRequest(BaseModel):
    note: str | None = Field(default=None, max_length=4_000)


class RevokeRequest(BaseModel):
    reason: str = Field(max_length=4_000)

    @field_validator("reason")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        # AC-14-05-07: a blank or whitespace-only reason is refused.
        if not value.strip():
            raise ValueError("reason must not be blank (BR-156)")
        return value.strip()
