"""Request and response shapes of the ingest module (tab 4 A3, group "Nạp dữ liệu").

Field types follow tab 3b D4 for the column of the same name. Responses are the table's columns
minus org_id, created_by, updated_by and deleted_at (A3 "Trả về").
"""

from __future__ import annotations

import codecs
import datetime
import decimal
import re
import uuid
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

JobMode = Literal["full", "incremental", "cdc"]
JobStatus = Literal["draft", "active", "paused", "failing", "schema_drift"]
# DF-07: each kind is one expectation of GX's vocabulary (libs/quality_vocab).
RuleKind = Literal[
    "not_null",
    "range",
    "unique",
    "in_list",
    "sum_matches",
    "freshness",
    "custom_sql",
    "compound_unique",
    "match_regex",
    "decimal_precision",
    "time_order",
]
Severity = Literal["high", "medium", "low"]


def _required_text(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    return value.strip()


class Accepted(BaseModel):
    """A1.6: the body of a 202; Location names where the result appears."""

    id: uuid.UUID
    status: str
    poll_after_ms: int = 1_000


# --- jobs ---------------------------------------------------------------------------------------


# untested: its connection has not passed a test since it was made, changed or restored.
JobSourceState = Literal["in_use", "untested", "paused", "archived", "deleted"]


class JobRunView(BaseModel):
    id: uuid.UUID
    job_id: uuid.UUID
    workflow_id: str | None
    rows_read: int
    rows_written: int
    rows_dlq: int
    cursor_from: str | None
    cursor_to: str | None
    lag_seconds: int | None
    status: str
    started_at: datetime.datetime
    finished_at: datetime.datetime | None
    error: str | None
    # config, transient or system on a failed run (RES-19): whether the person must fix something.
    failure_kind: str | None = None
    created_at: datetime.datetime


class IngestionJobView(BaseModel):
    id: uuid.UUID
    data_space_id: uuid.UUID
    source_id: uuid.UUID
    name: str
    mode: str
    source_object: str
    target_dataset_id: uuid.UUID | None
    cursor_column: str | None
    cursor_value: str | None
    schedule_cron: str | None
    freshness_sla: datetime.timedelta | None
    dlq_retention_days: int
    retry_policy: str = "backoff_3"
    on_schema_change: str = "pause_and_ask"
    on_invalid_record: str = "quarantine_30d"
    skip_today: bool = False
    merge_key_columns: list[str] | None = None
    status: str
    paused_reason: str | None
    paused_at: datetime.datetime | None
    consecutive_failures: int
    created_at: datetime.datetime
    updated_at: datetime.datetime


class IngestionJobDryRun(BaseModel):
    """GET /v1/job-samples/{id}: worker-filled sample after dry_run Accepted."""

    id: uuid.UUID
    status: str
    dry_run: Literal[True] = True
    sample: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[dict[str, Any]] = Field(default_factory=list)
    note: str | None = None
    poll_after_ms: int = 1_000


class IngestionJobSummary(IngestionJobView):
    """GET /v1/jobs: the job with its latest run, lag and pending DLQ records (UC-04-09 step 1)."""

    # The latest run that started; while a retry waits its turn, retry_at says when and this is the
    # run that failed.
    last_run: JobRunView | None = None
    retry_at: datetime.datetime | None = None
    lag_seconds: int | None = None
    dlq_pending: int = 0
    # Of those, the ones whose replay is on its way (an unhandled event): still pending until
    # worker-ingest loads them, but nothing left to decide.
    dlq_queued: int = 0
    # GET /v1/sources leaves a deleted source out, so its job carries the name; a job whose source
    # is not in_use no longer runs.
    source_name: str
    source_state: JobSourceState


RetryPolicy = Literal["backoff_3", "once", "none"]
OnSchemaChange = Literal["accept_new_columns", "pause_and_ask", "continue_and_notify"]
OnInvalidRecord = Literal["quarantine_30d", "skip_and_log", "stop"]


class JobCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    mode: JobMode
    source_object: str = Field(min_length=1, max_length=1_000)
    target_dataset_id: uuid.UUID | None = None
    cursor_column: str | None = Field(default=None, max_length=200)
    schedule_cron: str | None = Field(default=None, max_length=100)
    freshness_sla: datetime.timedelta | None = None
    dlq_retention_days: int | None = Field(default=None, ge=1, le=365)
    retry_policy: RetryPolicy | None = None
    on_schema_change: OnSchemaChange | None = None
    on_invalid_record: OnInvalidRecord | None = None
    skip_today: bool | None = None
    merge_key_columns: list[str] | None = None

    _name = field_validator("name", "source_object")(_required_text)

    @model_validator(mode="after")
    def _cursor_modes_need_a_cursor(self) -> JobCreate:
        # A3: 422 validation_failed when an incremental job has no cursor column.
        # Poll-CDC (mode=cdc) is the same cursor window as incremental, on a dense schedule —
        # not log-based CDC — so it needs cursor_column too.
        if self.mode in ("incremental", "cdc") and not (self.cursor_column or "").strip():
            raise ValueError(f"a {self.mode} job needs cursor_column")
        return self


class JobPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    # Another mode or cursor column loads the whole table again.
    mode: Literal["full", "incremental"] | None = None
    cursor_column: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None
    ) = None
    schedule_cron: str | None = Field(default=None, max_length=100)
    freshness_sla: datetime.timedelta | None = None
    dlq_retention_days: int | None = Field(default=None, ge=1, le=365)
    retry_policy: RetryPolicy | None = None
    on_schema_change: OnSchemaChange | None = None
    on_invalid_record: OnInvalidRecord | None = None
    skip_today: bool | None = None
    merge_key_columns: list[str] | None = None


# Not "DriftResolve": acquire's body of /v1/schema-drifts/{id}:resolve has that name, and OpenAPI
# keys schemas by class name, so the two overwrote each other in the frontend's generated types.
class JobDriftResolve(BaseModel):
    action: Literal["rebuild_full", "accept_additive", "pause", "accept_mapping"]
    # accept_mapping (AC-04-07-01): the columns the source renamed, {old: new}, as the job's
    # schema_drift request suggests them or as the person corrects them.
    mapping: dict[str, str] | None = Field(default=None, max_length=200)

    @field_validator("mapping")
    @classmethod
    def _names(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        for old, new in (value or {}).items():
            for name in (old, new):
                if not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", name):
                    raise ValueError(f"{name!r} is not a column name")
        return value


class Reason(BaseModel):
    reason: str = Field(min_length=1, max_length=2_000)

    _reason = field_validator("reason")(_required_text)


class Backfill(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_: datetime.date = Field(alias="from")
    to: datetime.date

    @model_validator(mode="after")
    def _ordered(self) -> Backfill:
        if self.to < self.from_:
            raise ValueError("to must not be before from")
        return self


class DlqRecordView(BaseModel):
    id: uuid.UUID
    job_id: uuid.UUID
    job_run_id: uuid.UUID
    payload_ref: str
    error_kind: str
    error: str
    replay_count: int
    status: str
    discard_reason: str | None
    expires_at: datetime.datetime
    created_at: datetime.datetime
    # A replay is on its way (its dlq_record.replay_requested not handled yet by worker-ingest):
    # the record is still pending, and asking again queues nothing.
    replay_queued: bool = False


# A job holds up to 10,000 pending records at once that the screen reads (allPages); one bulk
# call takes them all.
DLQ_BULK_MAX = 10_000


class DlqBulk(BaseModel):
    """The records of one job a bulk replay acts on, as the list showed them."""

    record_ids: list[uuid.UUID] = Field(min_length=1, max_length=DLQ_BULK_MAX)


class DlqBulkDiscard(DlqBulk):
    reason: str = Field(min_length=1, max_length=2_000)

    _reason = field_validator("reason")(_required_text)


class DlqRefusal(BaseModel):
    """Records a bulk action did not touch, for one reason: the code a single record's route
    would have answered (invalid_state, not_found, business_rule_violated)."""

    code: str
    detail: str
    record_ids: list[uuid.UUID]


class DlqBulkReplay(Accepted):
    """202 of a bulk replay: `id` is the job, whose DLQ list (Location) shows each record leave
    pending as worker-ingest loads it. `skipped` were already on their way or loaded."""

    queued: int
    skipped: int
    refused: list[DlqRefusal]


class DlqBulkDiscarded(BaseModel):
    """`skipped` were already discarded."""

    discarded: int
    skipped: int
    refused: list[DlqRefusal]


# --- uploads ------------------------------------------------------------------------------------


class FileUploadView(BaseModel):
    id: uuid.UUID
    data_space_id: uuid.UUID
    uploader_id: uuid.UUID
    file_name: str
    object_key: str
    size_bytes: int
    sheet: str | None
    header_row: int | None
    encoding: str | None
    decimal_sep: str | None
    column_map: Any
    validation: Any
    error_ratio: decimal.Decimal | None
    target_dataset_id: uuid.UUID | None
    replace_mode: str | None
    expires_at: datetime.datetime
    status: str
    created_at: datetime.datetime
    updated_at: datetime.datetime


class UploadPreview(BaseModel):
    file_name: str
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool


class UploadLayout(BaseModel):
    """DA-06: the layout operations the review keeps; one left out stays as it was."""

    drop_totals: bool | None = None
    fill_down: bool | None = None
    unpivot: bool | None = None
    # DA-14: which table of a sheet holding several (0-based, as validation.layout.tables lists).
    table: int | None = Field(default=None, ge=0, le=200)


class UploadCommit(BaseModel):
    """The fields :commit takes with it (A3); a PATCH takes these and the layout."""

    sheet: str | None = Field(default=None, max_length=200)
    header_row: int | None = Field(default=None, ge=0, le=1_000)
    encoding: str | None = Field(default=None, max_length=50)

    @field_validator("encoding")
    @classmethod
    def _known_encoding(cls, value: str | None) -> str | None:
        # A name Python has no codec for would fail every later read of the file with a 500.
        if value is not None:
            try:
                codecs.lookup(value)
            except LookupError as exc:
                raise ValueError(f"unknown encoding {value}") from exc
        return value

    decimal_sep: Literal[".", ","] | None = None
    column_map: list[dict[str, Any]] | None = Field(default=None, max_length=2_000)
    target_dataset_id: uuid.UUID | None = None
    replace_mode: Literal["replace", "keep"] | None = None


class UploadPatch(UploadCommit):
    layout: UploadLayout | None = None


class DatasetView(BaseModel):
    """A3 "Trả về: Dataset" of :commit (catalog.dataset). A new manual table is registered by the
    catalog consumer of file_upload.committed under the id given here; until then `registered`
    is false and only the fields known at commit are set."""

    id: uuid.UUID
    data_space_id: uuid.UUID
    origin: str
    registered: bool
    schema_name: str | None = None
    table_name: str | None = None
    display_name: str | None = None
    scope: str | None = None
    expires_at: datetime.datetime | None = None
    current_version: int | None = None
    quality_state: str | None = None
    enabled: bool | None = None


# --- quality ------------------------------------------------------------------------------------


class QualityRuleView(BaseModel):
    id: uuid.UUID
    data_space_id: uuid.UUID
    dataset_id: uuid.UUID
    column_name: str | None
    kind: str
    params: Any
    severity: str
    origin: str
    status: str
    created_at: datetime.datetime
    updated_at: datetime.datetime


class QualityRuleLastResult(BaseModel):
    """The rule's newest quality_result, however old: "last run" no longer depends on how far
    back a client reads GET /v1/quality-results."""

    id: uuid.UUID
    run_kind: str
    passed: bool
    violations: int
    checked_at: datetime.datetime


class QualityRuleDay(BaseModel):
    """The rule's checks of one UTC day."""

    day: datetime.date
    checks: int
    failed: int


class QualityRuleSummary(QualityRuleView):
    """A row of GET /v1/quality-rules: the rule with its last result and its checks of the last
    seven UTC days (today included), oldest first, only the days it ran."""

    last_result: QualityRuleLastResult | None
    recent_days: list[QualityRuleDay]


class QualityRuleCreate(BaseModel):
    dataset_id: uuid.UUID
    column_name: str | None = Field(default=None, max_length=200)
    kind: RuleKind
    params: dict[str, Any] | None = None
    severity: Severity | None = None


class QualityRulePatch(BaseModel):
    params: dict[str, Any] | None = None
    severity: Severity | None = None
    status: Literal["draft", "active", "disabled"] | None = None


class QualityResultView(BaseModel):
    id: uuid.UUID
    rule_id: uuid.UUID
    run_kind: str
    run_ref: uuid.UUID | None
    passed: bool
    violations: int
    sample_ref: str | None
    acknowledged_by: uuid.UUID | None
    acknowledged_at: datetime.datetime | None = None
    acknowledged_note: str | None = None
    checked_at: datetime.datetime
    # From the rule, so the list reads without a second call.
    dataset_id: uuid.UUID
    severity: str
    # DF-07: the outcome in GX's shape (expectation, success, element_count, unexpected_count,
    # unexpected_percent, mostly); None for a result written before.
    result: Any = None


class Acknowledge(BaseModel):
    note: str = Field(min_length=1, max_length=4_000)

    _note = field_validator("note")(_required_text)
