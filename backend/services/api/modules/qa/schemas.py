"""Wire shapes of the A2 groups Hỏi đáp and Truy vấn (tab 4 A3).

Request bodies take exactly A3's fields ("*" required), typed after the D4 column
of the same name. Responses are the table's columns minus org_id, created_by,
updated_by, deleted_at and storage references (A3 "Trả về").
"""

from __future__ import annotations

import datetime
import uuid
from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

from libs.contracts.v1 import TrustCode
from services.api.modules.eval.public import ExpectedAction

KnowledgeMode = Literal["latest", "period_close", "at"]
# BigQuery Fast / Thinking, on the question box. Accepted so the client can send it.
# The worker still plans every question the same way until a careful path exists.
AnswerDepth = Literal["fast", "careful"]
ErrorKind = Literal[
    "wrong_metric", "wrong_scope", "wrong_period", "wrong_number", "wrong_document", "other"
]


class _Row(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class _Body(BaseModel):
    # A3 names every field a request takes; anything else is a client error, not silently dropped.
    model_config = ConfigDict(extra="forbid")


class JobAccepted(BaseModel):
    """A1.6: the body of a 202; Location points at the resource to poll."""

    id: uuid.UUID
    status: str
    poll_after_ms: int = 1000


# ─── questions and plans ───


class QuestionCreate(_Body):
    text: str = Field(min_length=1, max_length=32_000)
    as_of: datetime.date | None = None
    knowledge_mode: KnowledgeMode = "latest"
    answer_depth: AnswerDepth = "fast"
    knowledge_at: datetime.datetime | None = None
    purpose: str | None = Field(default=None, max_length=2_000)
    parent_question_id: uuid.UUID | None = None
    conversation_id: uuid.UUID | None = None
    # The session the new conversation belongs to (qa.conversation.workspace_id): an investigation
    # opened from an alert runs its prepared plan on the conversation's first question (AL-11).
    workspace_id: uuid.UUID | None = None
    # The agent that answers within its serving version's scope (UI-29).
    agent_id: uuid.UUID | None = None
    stream: bool = False


class QuestionAccepted(JobAccepted):
    question_id: uuid.UUID
    conversation_id: uuid.UUID
    stream_url: str | None = None


class PlanView(_Row):
    id: uuid.UUID
    question_id: uuid.UUID | None
    version: int
    chips: Any
    steps: Any
    confidence: float | None
    edited_by_user: bool
    edit_note: str | None
    created_at: datetime.datetime


class TurnStepView(BaseModel):
    """One step of an Ask turn as the timeline draws it (worker turn_trace.py step contract)."""

    step_id: str
    seq: int
    action: str
    title: str
    target: str = ""
    chips: list[dict[str, str]] = Field(default_factory=list)
    status: Literal["running", "done", "failed", "skipped"]
    started_at: datetime.datetime
    duration_ms: int | None = None
    detail: dict[str, Any] | None = None
    summary: str | None = None
    # The step a model call served; None for every other step.
    parent: str | None = None


class QuestionStepsView(BaseModel):
    question_id: uuid.UUID
    run_id: uuid.UUID | None = None
    status: str | None = None
    duration_ms: int | None = None
    tokens: int = 0
    steps: list[TurnStepView] = Field(default_factory=list)


class QuestionAgent(BaseModel):
    id: uuid.UUID
    name: str | None
    config_version: int


class QuestionView(_Row):
    id: uuid.UUID
    conversation_id: uuid.UUID
    seq: int
    text: str
    parent_question_id: uuid.UUID | None
    as_of: datetime.date | None
    knowledge_mode: str
    knowledge_at: datetime.datetime | None
    purpose: str | None
    answer_depth: AnswerDepth
    status: str
    received_at: datetime.datetime
    answered_at: datetime.datetime | None
    plan: PlanView | None = None
    answer_id: uuid.UUID | None = None
    agent: QuestionAgent | None = None


class PlanPatch(_Body):
    # Plan chips: metric, scope, period, dimensions, data mode (D4 qa.plan.chips).
    chips: list[dict[str, Any]] = Field(min_length=1, max_length=50)
    edit_note: str | None = Field(default=None, max_length=4_000)
    # AC-01-03-04: the plan version the edit was made on; another edit since answers 409.
    base_version: int | None = Field(default=None, ge=1)


class PlanAccepted(JobAccepted):
    plan_id: uuid.UUID
    version: int


# ─── conversations ───


class ConversationView(_Row):
    id: uuid.UUID
    data_space_id: uuid.UUID
    user_id: uuid.UUID
    channel: str
    api_client_id: uuid.UUID | None
    title: str | None
    workspace_id: uuid.UUID | None
    last_question_at: datetime.datetime
    pinned_at: datetime.datetime | None
    deleted_at: datetime.datetime | None
    question_count: int = 0
    running: bool = False
    created_at: datetime.datetime
    updated_at: datetime.datetime


class ConversationPatch(_Body):
    title: str | None = None
    pinned: bool | None = None


class ConversationTurnView(_Row):
    """One question in a conversation, ordered by seq (R1-13 reopen)."""

    question_id: uuid.UUID = Field(validation_alias=AliasChoices("question_id", "id"))
    seq: int
    text: str
    status: str
    answer_id: uuid.UUID | None = None
    received_at: datetime.datetime
    answered_at: datetime.datetime | None = None
    answer_depth: AnswerDepth
    knowledge_mode: KnowledgeMode
    knowledge_at: datetime.datetime | None = None
    agent_id: uuid.UUID | None = None


class ConversationDetail(_Row):
    """Conversation with ordered turns for Ask URL hydrate (R1-13)."""

    id: uuid.UUID
    data_space_id: uuid.UUID
    user_id: uuid.UUID
    channel: str
    api_client_id: uuid.UUID | None
    title: str | None
    workspace_id: uuid.UUID | None
    last_question_at: datetime.datetime
    created_at: datetime.datetime
    updated_at: datetime.datetime
    turns: list[ConversationTurnView] = Field(default_factory=list)


# ─── answers, lineage, feedback ───


class AnswerTrust(BaseModel):
    """What qa.answer.envelope keeps (AE-04): the answer's path, each figure's and block's code,
    why an agent turn stopped early. `path` is null for an answer older than v3_0045, whose codes
    the api works out when it is read."""

    version: int = 1
    path: Literal["verified", "governed", "agentic", "explore", "document"] | None = None
    trust_code: TrustCode
    figures: dict[str, TrustCode | None] = Field(default_factory=dict)
    blocks: list[TrustCode | None] = Field(default_factory=list)
    stopped: str | None = None
    # AE-13: a document's figure checked against the data's (ReconciliationNote,
    # docs/design/api.md §7.7); `refusal` is SOURCE_CONFLICT when they differ and nothing
    # settles which holds, the answer still showing both figures.
    reconciliation: dict[str, Any] | None = None
    refusal: dict[str, str] | None = None


class MyFeedback(_Row):
    id: uuid.UUID
    rating: str
    error_kind: str | None
    status: str


class AnswerView(_Row):
    id: uuid.UUID
    question_id: uuid.UUID
    plan_id: uuid.UUID
    kind: str
    forecast_job_id: uuid.UUID | None
    number_check: Any
    text: str
    figures: Any
    chart_spec: Any | None
    citations: Any
    filed_vs_current: Any | None
    reconcile_badge: str | None
    agent_name: str | None
    latency_ms: int | None
    lineage_hash: str | None
    data_product_id: uuid.UUID | None
    product_scope: str
    created_at: datetime.datetime
    # The next questions the answer offers, each read back and compiled by the worker.
    follow_ups: list[str] = Field(default_factory=list)
    blocks: list[dict[str, Any]] = Field(default_factory=list)
    # How far the answer can be trusted, as the server set it (docs/design/agent.md §11.2); a
    # screen maps the code to its own words and never reads a level out of a label.
    trust_code: TrustCode
    trust: AnswerTrust
    # UC-01-05: reported wrong (or turned down by three people) and not decided yet; shown to
    # everyone who reads the answer as "đang kiểm tra" (qa/review.py).
    under_review: bool = False
    # The reader's newest feedback on it, a report included, a superseded vote not.
    my_feedback: MyFeedback | None = None
    # The reader reported it and no one has decided yet: a second report is refused (409).
    my_report_pending: bool = False


class MetricVersionRef(BaseModel):
    id: uuid.UUID
    metric_id: uuid.UUID
    version: int
    display_name: str
    status: str
    certified_by: uuid.UUID | None
    certified_at: datetime.datetime | None


class QueryRunRef(BaseModel):
    id: uuid.UUID
    route: str
    source_id: uuid.UUID | None
    period_close_id: uuid.UUID | None
    as_of: datetime.date | None
    metric_version_ids: list[uuid.UUID]
    policies_applied: list[uuid.UUID]
    row_count: int | None
    result_hash: str | None
    status: str
    started_at: datetime.datetime


class LineageFigure(BaseModel):
    figure_key: str | None
    figure: Any
    metric_version: MetricVersionRef | None = None
    query_run: QueryRunRef | None = None
    compute_run_id: uuid.UUID | None = None
    receipt_figure: Any | None = None
    # AC-01-02-05: the metric's newest certified version when it is newer than the one the figure
    # was computed with, read now ("Đã có định nghĩa mới"); None when the figure's is the newest.
    newer_version: int | None = None


class LineageView(BaseModel):
    answer_id: uuid.UUID
    lineage_hash: str | None
    plan: PlanView | None
    figures: list[LineageFigure]


class FeedbackCreate(_Body):
    rating: Literal["up", "down", "wrong"]
    error_kind: ErrorKind | None = None
    expected_value: str | None = Field(default=None, max_length=4_000)
    comment: str | None = Field(default=None, max_length=4_000)

    @model_validator(mode="after")
    def wrong_has_kind(self) -> FeedbackCreate:
        # A3: 422 validation_failed (not the CHECK's business_rule_violated) for this one.
        if self.rating == "wrong" and self.error_kind is None:
            raise ValueError("error_kind is required when rating is 'wrong'")
        return self


class FeedbackView(_Row):
    id: uuid.UUID
    answer_id: uuid.UUID
    user_id: uuid.UUID
    rating: str
    error_kind: str | None
    expected_value: str | None
    comment: str | None
    status: str
    reviewer_id: uuid.UUID | None
    decided_at: datetime.datetime | None
    reason: str | None
    proposal_id: uuid.UUID | None
    eval_item_id: uuid.UUID | None
    created_at: datetime.datetime
    updated_at: datetime.datetime


class FeedbackRow(FeedbackView):
    """A row of the steward's list: the question, and the answer as the steward may read it."""

    question: str
    answer_summary: str | None
    conversation_deleted: bool
    reporter_name: str | None
    # Every figure of the texts above is "…" for this reader (review.restricted).
    numbers_hidden: bool
    has_receipt: bool


class FeedbackCounts(BaseModel):
    up: int = 0
    down: int = 0
    wrong: int = 0


class FeedbackPage(BaseModel):
    items: list[FeedbackRow]
    next_page_token: str = ""
    # Over the list's filters but its rating, so the bar shows every rating.
    counts: FeedbackCounts


class FeedbackPatch(_Body):
    status: Literal["open", "in_review", "confirmed", "rejected"]
    reason: str | None = Field(default=None, max_length=4_000)

    @model_validator(mode="after")
    def rejection_has_reason(self) -> FeedbackPatch:
        # UC-01-05 5a: a rejection carries its reason.
        if self.status == "rejected" and not (self.reason and self.reason.strip()):
            raise ValueError("reason is required when status is 'rejected'")
        return self


class FeedbackToEval(_Body):
    eval_set_id: uuid.UUID
    # The eval item's answer key; the reporter's expected_value when not given.
    expected: Any | None = None
    expected_action: ExpectedAction = "answer"


class EvalItemAccepted(JobAccepted):
    """The eval item is created by the Eval service from feedback.sent_to_eval; `id` is the id it
    will carry (qa.feedback.eval_item_id)."""

    feedback_id: uuid.UUID
    eval_set_id: uuid.UUID


# ─── exports ───


class ExportCreate(_Body):
    format: Literal["xlsx", "csv", "pdf", "png"]
    include_detail_rows: bool = False


class ExportView(_Row):
    id: uuid.UUID
    answer_id: uuid.UUID | None
    artifact_id: uuid.UUID | None
    requested_by: uuid.UUID
    format: str
    include_detail_rows: bool
    row_count: int | None
    status: str
    hitl_request_id: uuid.UUID | None
    expires_at: datetime.datetime | None
    created_at: datetime.datetime
    # Signed for 15 minutes once the file is ready; None until a signer is configured.
    download_url: str | None = None


class ExportList(BaseModel):
    items: list[ExportView]


# ─── receipts and replays ───


class ReceiptFigureView(_Row):
    id: uuid.UUID
    figure_key: str
    label: str
    value: str | None
    unit: str | None
    display_state: str
    stale_note: str | None
    requested_period: str | None
    metric_id: uuid.UUID | None
    metric_version_id: uuid.UUID | None
    metric_version_no: int | None
    metric_certified_by: uuid.UUID | None
    metric_certified_at: datetime.datetime | None
    source_kind: str
    query_run_id: uuid.UUID | None
    compute_run_id: uuid.UUID | None
    published_result_id: uuid.UUID | None
    compiled_sql_sha256: str | None
    expr_sha256: str | None
    result_sha256: str | None
    dataset_versions: Any
    as_of: datetime.date | None
    freshness_state: str
    due_at: datetime.datetime | None
    created_at: datetime.datetime

    @field_validator("value", mode="before")
    @classmethod
    def decimal_as_string(cls, value: object) -> object:
        # A1.1: figures travel as decimal strings so no digit is lost.
        return None if value is None else str(value)


class FiledPeriodView(BaseModel):
    period_label: str
    business_date: datetime.date
    version: int


class ReceiptView(_Row):
    id: uuid.UUID
    answer_id: uuid.UUID
    receipt_no: str
    # Null for an answer outside every data product (AE-05): its receipt names no product.
    data_product_id: uuid.UUID | None
    data_product_code: str | None
    data_product_version: int | None
    plan_id: uuid.UUID
    answered_at: datetime.datetime
    knowledge_mode: str
    knowledge_at: datetime.datetime | None
    compiler_version: str
    runtime_version: str
    models: Any
    frontier_used: bool
    freshness: Any
    figure_count: int
    masked_count: int
    receipt_sha256: str | None
    sealed_at: datetime.datetime | None
    retain_until: datetime.date
    created_at: datetime.datetime
    figures: list[ReceiptFigureView] = []
    # The period closes its filed figures were read from (route period_snapshot), oldest first.
    filed_periods: list[FiledPeriodView] = []
    # Only with ?verify=true: the stored SHA-256 recomputed over the stored rows.
    hash_match: bool | None = None


class ReplayCreate(_Body):
    mode: Literal["figures", "figures_and_text"] = "figures"
    reason: str | None = Field(default=None, max_length=4_000)


# BR-177: regenerated wording is always labelled.
REPLAY_TEXT_LABEL = "Câu chữ sinh lại, có thể khác bản gốc; số giữ nguyên"


class ReplayView(_Row):
    id: uuid.UUID
    receipt_id: uuid.UUID
    requested_by: uuid.UUID
    reason: str | None
    mode: str
    compiler_version_used: str
    status: str
    outcome: str | None
    figure_results: Any
    differs_count: int
    cause_summary: str | None
    retro_change_ids: list[uuid.UUID]
    replay_text: str | None
    replay_text_label: str | None = None
    replay_model: str | None
    query_run_ids: list[uuid.UUID]
    error_book_entry_id: uuid.UUID | None
    started_at: datetime.datetime
    finished_at: datetime.datetime | None
    created_at: datetime.datetime

    @model_validator(mode="after")
    def label_regenerated_text(self) -> ReplayView:
        if self.replay_text is not None:
            self.replay_text_label = REPLAY_TEXT_LABEL
        return self


# ─── query runs ───


class ExploreFilter(_Body):
    dimension_id: uuid.UUID
    op: Literal["eq", "in"] = "eq"
    values: list[str] = Field(min_length=1, max_length=500)


class ExploreQueryCreate(_Body):
    metric_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)
    dimensions: list[uuid.UUID] = Field(default_factory=list, max_length=10)
    filters: list[ExploreFilter] = Field(default_factory=list, max_length=50)
    as_of: datetime.date | None = None
    # A comparison the compiler adds as a second period, e.g. previous_period.
    compare: str | None = Field(default=None, max_length=64)
    # K1: the period read ("2013", "2013-Q3", "2013-09", "2013-01-01/2013-07-01", end exclusive)
    # and the grain a time cut is read at; with a grain and no time cut, the metric's own time.
    period: str | None = Field(
        default=None,
        max_length=32,
        pattern=r"^\d{4}(-Q[1-4]|-\d{2})?$|^\d{4}-\d{2}-\d{2}/\d{4}-\d{2}-\d{2}$",
    )
    grain: Literal["day", "week", "month", "quarter", "year"] | None = None


class RowFilter(_Body):
    """A condition on one column of the dataset (SCR-12 Khám phá bảng)."""

    column: str = Field(min_length=1, max_length=200)
    op: Literal["eq", "ne", "gt", "gte", "lt", "lte", "in"] = "eq"
    value: str | int | float | bool | None | list[str | int | float] = None

    @model_validator(mode="after")
    def _list_only_for_in(self) -> RowFilter:
        if (self.op == "in") != isinstance(self.value, list):
            raise ValueError("value is a list exactly when op is `in`")
        return self


class QueryRunCreate(_Body):
    """POST /v1/query-runs: one dataset with filters, or one read-only SQL statement."""

    dataset_id: uuid.UUID | None = None
    sql: str | None = Field(default=None, min_length=1, max_length=100_000)
    filters: list[RowFilter] = Field(default_factory=list, max_length=50)
    # BR-03: a run returns at most 10,000 rows.
    limit: int = Field(default=1_000, ge=1, le=10_000)
    as_of: datetime.date | None = None

    @model_validator(mode="after")
    def _one_target(self) -> QueryRunCreate:
        if (self.dataset_id is None) == (self.sql is None):
            raise ValueError("send dataset_id or sql, not both")
        if self.sql is not None and self.filters:
            raise ValueError("filters apply to a dataset; write them in the SQL instead")
        return self


class QueryRunView(_Row):
    """QueryRun without its SQL (GET .../sql, view_detail) and its storage reference."""

    id: uuid.UUID
    data_space_id: uuid.UUID
    caller_kind: str
    caller_id: uuid.UUID
    principal_id: uuid.UUID
    source_id: uuid.UUID | None
    route: str
    period_close_id: uuid.UUID | None
    policies_applied: list[uuid.UUID]
    metric_version_ids: list[uuid.UUID]
    as_of: datetime.date | None
    row_count: int | None
    result_hash: str | None
    duration_ms: int | None
    status: str
    error: str | None
    started_at: datetime.datetime


class QuerySqlView(BaseModel):
    sql_executed: str
    policies_applied: list[uuid.UUID]
    sql_generated: str


class QueryRowsPage(BaseModel):
    columns: Any
    items: list[Any]
    next_page_token: str = ""
    truncated: bool
    expires_at: datetime.datetime


class MemoryFactView(BaseModel):
    """What the agent remembered of the caller in this Data Space (worker_agent/agentic/memory.py)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    content: str
    times: int
    last_seen_at: datetime.datetime
