"""Request and response shapes of the document module (tab 4 A3, group "Tài liệu").
Field types follow tab 3b D4. Responses are the table's columns minus org_id, created_by,
updated_by, deleted_at and storage or secret references (object keys, secret_ref): files are
reached through signed links only (A1.1).
"""

from __future__ import annotations

import datetime
import decimal
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from libs import cron
from services.api.kernel.ingest_profile import IngestProfile

Media = Literal["pdf", "image", "docx", "xlsx", "text", "email", "audio", "html"]
SourceKind = Literal[
    "smb_folder", "sharepoint", "imap_mailbox", "call_recording_api", "object_store"
]
Resolution = Literal["corrected", "confirmed_mask", "page_dropped", "value_fixed"]


class Accepted(BaseModel):
    """A1.6: the body of a 202; Location names where the result appears."""

    id: uuid.UUID
    status: str
    poll_after_ms: int = 2_000


def _text(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    return value.strip()


# --- collections and sources ------------------------------------------------------------------


class CollectionView(BaseModel):
    id: uuid.UUID
    data_space_id: uuid.UUID
    code: str
    name: str
    media_kinds: list[str]
    purpose: str
    pii_policy: str
    retention_days: int | None
    extraction_schema_id: uuid.UUID | None
    qdrant_collection: str
    embed_model: str
    ingest_profile: dict[str, Any]
    status: str
    created_at: datetime.datetime
    updated_at: datetime.datetime


class CollectionCreate(BaseModel):
    code: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
    name: str = Field(min_length=1, max_length=200)
    media_kinds: list[Media] | None = Field(default=None, max_length=6)
    purpose: str = Field(min_length=1, max_length=500)
    pii_policy: Literal["mask", "keep_for_authorized", "reject"] | None = None
    retention_days: int | None = Field(default=None, ge=1, le=36_500)
    ingest_profile: IngestProfile | None = None

    _texts = field_validator("name", "purpose")(_text)


class CollectionPatch(BaseModel):
    """Only the fields sent change; the code, index and embedding model stay (BR-18)."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    media_kinds: list[Media] | None = Field(default=None, max_length=6)
    purpose: str | None = Field(default=None, min_length=1, max_length=500)
    pii_policy: Literal["mask", "keep_for_authorized", "reject"] | None = None
    retention_days: int | None = Field(default=None, ge=1, le=36_500)
    ingest_profile: IngestProfile | None = None
    status: Literal["active", "archived"] | None = None

    @field_validator("name", "purpose")
    @classmethod
    def _texts(cls, value: str | None) -> str | None:
        return None if value is None else _text(value)


class DocumentSourceView(BaseModel):
    id: uuid.UUID
    collection_id: uuid.UUID
    kind: str
    location: str
    sync_cron: str
    last_synced_at: datetime.datetime | None
    status: str
    # Whether credentials are stored; the secret itself is never returned.
    has_credentials: bool
    created_at: datetime.datetime
    updated_at: datetime.datetime


class DocumentSourceCreate(BaseModel):
    collection_id: uuid.UUID
    kind: SourceKind
    location: str = Field(min_length=1, max_length=2_000)
    sync_cron: str = Field(min_length=9, max_length=100)
    credentials: dict[str, str] | None = Field(default=None, max_length=20)

    _location = field_validator("location")(_text)

    @field_validator("sync_cron")
    @classmethod
    def _cron(cls, value: str) -> str:
        try:
            return cron.check(value)
        except cron.CronError as exc:
            raise ValueError(f"sync_cron is a five-field cron expression: {exc}") from exc


# --- documents ----------------------------------------------------------------------------------


class DocumentView(BaseModel):
    id: uuid.UUID
    collection_id: uuid.UUID
    document_source_id: uuid.UUID | None
    sha256: str
    media: str
    file_name: str
    size_bytes: int
    title: str | None
    doc_no: str | None
    issued_on: datetime.date | None
    effective_from: datetime.date | None
    effective_to: datetime.date | None
    supersedes_id: uuid.UUID | None
    parent_document_id: uuid.UUID | None
    page_count: int | None
    status: str
    error: str | None
    created_at: datetime.datetime
    updated_at: datetime.datetime


class Progress(BaseModel):
    """How far preprocessing (UC-05-02) has got, from the rows it has written so far."""

    pages_total: int | None
    pages_read: int
    pages_usable: int
    chunks: int
    chunks_indexed: int


class DocumentDetail(DocumentView):
    progress: Progress
    open_quality_issues: int
    blocking_quality_issues: int
    original_url: str | None = None


# The preprocessing step a document is at, read from its status and the rows the worker has
# written so far (no column records the step): queued until doc_ingest picks it up, then pages,
# passages, vectors; quality_review while a blocking issue waits for a person.
PreprocessingStep = Literal[
    "queued", "reading_pages", "chunking", "indexing", "quality_review", "done", "failed", "removed"
]


class DocumentListItem(DocumentView):
    """A row of GET /v1/documents: the document with its current preprocessing step."""

    step: PreprocessingStep
    progress: Progress


class ValidityChange(BaseModel):
    effective_from: datetime.date | None = None
    effective_to: datetime.date | None = None
    supersedes_id: uuid.UUID | None = None


class DocumentUpdated(DocumentView):
    # UC-05-05: validity changes are proposed for review, not applied; this echoes the proposal.
    proposed_validity: ValidityChange | None = None


class DocumentPatch(BaseModel):
    title: str | None = Field(default=None, max_length=500)
    doc_no: str | None = Field(default=None, max_length=200)
    issued_on: datetime.date | None = None
    effective_from: datetime.date | None = None
    effective_to: datetime.date | None = None
    supersedes_id: uuid.UUID | None = None
    # A corrected page. Both are set together; the worker re-chunks from the stored page
    # text (document.text_revised), and a later reprocess of the original file keeps it
    # while the page hash still matches.
    page_no: int | None = Field(default=None, ge=1)
    page_text: str | None = Field(default=None, max_length=100_000)


class ChunkView(BaseModel):
    id: uuid.UUID
    document_id: uuid.UUID
    collection_id: uuid.UUID
    page_from: int
    page_to: int
    section_path: str | None
    context_header: str | None
    text: str
    tokens: int
    effective_from: datetime.date | None
    effective_to: datetime.date | None
    human_corrected: bool
    injection_suspected: bool
    pii_masked: bool
    created_at: datetime.datetime
    # DI-06/DI-16: what the chunk was cut from, its parent (a Khoản's Điều) and its table.
    kind: Literal["section", "table"] = "section"
    element_ids: list[uuid.UUID] = []
    parent_chunk_id: uuid.UUID | None = None
    table_id: uuid.UUID | None = None
    # DA-15: the stretch of a recording the chunk spans, milliseconds; null for a text document.
    time_from_ms: int | None = None
    time_to_ms: int | None = None


class ElementView(BaseModel):
    """GET /v1/documents/{id}/elements (DI-16): a part of the document in reading order."""

    id: uuid.UUID
    document_id: uuid.UUID
    page_no: int | None
    order_idx: int
    kind: str
    level: int | None
    bbox: dict[str, Any] | None
    text: str | None
    parent_element_id: uuid.UUID | None
    extractor: str
    extractor_version: str
    confidence: decimal.Decimal | None
    # DA-15: where in a recording the segment is said, milliseconds; null for a text document.
    time_from_ms: int | None = None
    time_to_ms: int | None = None


class DocTableView(BaseModel):
    """GET /v1/documents/{id}/tables (DI-16)."""

    id: uuid.UUID
    document_id: uuid.UUID
    element_id: uuid.UUID
    page_from: int | None
    page_to: int | None
    n_rows: int
    n_cols: int
    header_rows: int
    caption: str | None
    continues_table_id: uuid.UUID | None
    numeric_share: decimal.Decimal | None
    # DA-16: layout, or chart_labels / chart_axis for a chart read into a table.
    origin: Literal["layout", "chart_labels", "chart_axis"] = "layout"


class TableCellView(BaseModel):
    """GET /v1/tables/{id}/cells (DI-16): a cell, its span, text and number, page and box.
    `table_id` is the part of a chain it stands in; with ?logical=true `row_idx` counts across
    the chain."""

    table_id: uuid.UUID
    row_idx: int
    col_idx: int
    row_span: int
    col_span: int
    text: str
    numeric_value: decimal.Decimal | None
    unit: str | None
    is_header: bool
    page_no: int | None
    bbox: dict[str, Any] | None


class DocumentBlockView(BaseModel):
    kind: Literal["title", "heading", "paragraph", "picture", "line"]
    text: str
    box: list[float]
    level: int | None = None
    image_url: str | None = None


class DocumentPageView(BaseModel):
    id: uuid.UUID
    document_id: uuid.UUID
    page_no: int
    page_hash: str
    text_layer: bool
    ocr_conf: decimal.Decimal | None
    text: str | None
    human_corrected: bool
    usable: bool
    created_at: datetime.datetime
    updated_at: datetime.datetime
    width: float | None = None
    height: float | None = None
    # A short-lived signed link to the page image (A1.1); null when the page has none.
    image_url: str | None = None
    blocks: list[DocumentBlockView] = Field(default_factory=list)
    chunks: list[ChunkView] = Field(default_factory=list)


class SearchFilters(BaseModel):
    model_config = {"extra": "forbid"}

    document_ids: list[uuid.UUID] | None = Field(default=None, max_length=200)
    media: list[Media] | None = None
    doc_no: str | None = Field(default=None, max_length=200)


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2_000)
    collection_ids: list[uuid.UUID] | None = Field(default=None, max_length=50)
    as_of: datetime.date | None = None
    # UC-05-04 step 2: at most 12 passages reach the model; callers may ask for fewer or a few more.
    top_k: int = Field(default=12, ge=1, le=50)
    filters: SearchFilters | None = None

    _query = field_validator("query")(_text)


class ChunkHit(ChunkView):
    score: float
    document_title: str | None
    doc_no: str | None


# --- quality issues and extraction --------------------------------------------------------------


class QualityIssueView(BaseModel):
    id: uuid.UUID
    document_id: uuid.UUID
    page_no: int | None
    chunk_id: uuid.UUID | None
    extracted_record_id: uuid.UUID | None
    kind: str
    severity: str
    detail: Any
    requires_role: str | None
    status: str
    resolution: str | None
    old_value: str | None
    resolved_by: uuid.UUID | None
    resolved_at: datetime.datetime | None
    created_at: datetime.datetime
    updated_at: datetime.datetime


class StatusCount(BaseModel):
    status: str
    count: int


class IssueCount(BaseModel):
    """Open issues of one kind and severity, and how many documents they touch."""

    kind: str
    severity: str
    count: int
    documents: int


class AffectedDocument(BaseModel):
    id: uuid.UUID
    collection_id: uuid.UUID
    file_name: str
    title: str | None
    status: str
    page_count: int | None
    pages_unusable: int
    open_issues: int
    blocking_issues: int
    kinds: list[str]


class DocumentHealth(BaseModel):
    """RG-09: the health of a Data Space's document corpus, read from quality_issue and the rows
    preprocessing wrote (docs/design/documents.md §9.3). Counts only: no text, no personal data."""

    documents: int
    by_status: list[StatusCount]
    pages_read: int
    pages_unusable: int
    open_issues: int
    blocking_issues: int
    # Documents held by the gate of docs/design/documents.md §9.2: more than 30 % of their pages
    # unusable, waiting for a person.
    gated_documents: int
    chunks: int
    # Passages of ready documents with no vector: indexing failed, keyword search alone finds them.
    chunks_unindexed: int
    chunks_injection_suspected: int
    # BR-109: no longer in force today, or replaced by another document of the space.
    expired_documents: int
    superseded_documents: int
    issues: list[IssueCount]
    most_affected: list[AffectedDocument]


class ResolveIssue(BaseModel):
    resolution: Resolution
    corrected_text: str | None = Field(default=None, max_length=200_000)

    @model_validator(mode="after")
    def _text_for_corrections(self) -> ResolveIssue:
        needs = self.resolution in ("corrected", "value_fixed")
        if needs and not (self.corrected_text or "").strip():
            raise ValueError(f"resolution {self.resolution} needs corrected_text")
        if not needs and self.corrected_text is not None:
            raise ValueError("corrected_text goes with corrected or value_fixed only")
        return self


class ExtractionItem(BaseModel):
    """One column of a list field's rows (DA-09: an invoice's lines, a contract's parties)."""

    name: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    type: str = Field(min_length=1, max_length=50)
    pii: bool = False
    description: str | None = Field(default=None, max_length=1_000)


_COLUMN = r"^[A-Za-z_][A-Za-z0-9_]*$"


class FieldCheck(BaseModel):
    """AC-05-06-03: the column of the schema's join table (join_key) this number must match,
    and how far it may differ from it, in the field's unit; further, the record waits for review."""

    column: str = Field(min_length=1, max_length=100, pattern=_COLUMN)
    tolerance: decimal.Decimal = Field(default=decimal.Decimal(0), ge=0)


class ExtractionJoin(BaseModel):
    """How the schema's documents join a table of the Data Space: its key column, and the field
    of the record that holds the key (a contract's number and the loan system's contract code)."""

    dataset_id: uuid.UUID
    column: str = Field(min_length=1, max_length=100, pattern=_COLUMN)
    field: str = Field(min_length=1, max_length=100, pattern=_COLUMN)


class ExtractionField(BaseModel):
    name: str = Field(min_length=1, max_length=100, pattern=_COLUMN)
    type: str = Field(min_length=1, max_length=50)
    required: bool = False
    pii: bool = False
    target_column: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=1_000)
    # type "list": the columns of its rows, a table of their own (DA-09).
    items: list[ExtractionItem] | None = Field(default=None, min_length=1, max_length=30)
    check: FieldCheck | None = None

    @model_validator(mode="after")
    def _items_of_a_list(self) -> ExtractionField:
        if (self.type.strip().lower() == "list") != (self.items is not None):
            raise ValueError("a field of type list names its items, and only a list does")
        if self.items is not None and len({i.name for i in self.items}) != len(self.items):
            raise ValueError("item names must be unique")
        if self.check is not None and (self.pii or self.items is not None):
            raise ValueError("only a field that is neither personal data nor a list is checked")
        return self


class ExtractionSchemaView(BaseModel):
    id: uuid.UUID
    collection_id: uuid.UUID
    version: int
    fields: Any
    target_dataset_id: uuid.UUID | None
    join_key: Any
    sample_accuracy: Any
    status: str
    created_at: datetime.datetime
    updated_at: datetime.datetime


class ExtractionSchemaCreate(BaseModel):
    collection_id: uuid.UUID
    fields: list[ExtractionField] = Field(min_length=1, max_length=200)
    target_dataset_id: uuid.UUID | None = None
    join_key: ExtractionJoin | None = None

    @field_validator("fields")
    @classmethod
    def _unique(cls, value: list[ExtractionField]) -> list[ExtractionField]:
        names = [f.name for f in value]
        if len(set(names)) != len(names):
            raise ValueError("field names must be unique")
        return value

    @model_validator(mode="after")
    def _checks_need_a_join(self) -> ExtractionSchemaCreate:
        if any(f.check is not None for f in self.fields) and self.join_key is None:
            raise ValueError("a checked field needs the schema's join_key")
        if self.join_key is not None:
            key = next((f for f in self.fields if f.name == self.join_key.field), None)
            if key is None or key.pii or key.items is not None:
                raise ValueError("join_key.field is a field of the schema, not personal data")
        return self


class ExtractionTest(BaseModel):
    # UC-05-06 step 2: 10 to 30 sample files; none means the worker picks from the collection.
    sample_document_ids: list[uuid.UUID] | None = Field(default=None, max_length=30)
