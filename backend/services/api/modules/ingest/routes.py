"""A2 group Nạp dữ liệu: ingestion jobs, DLQ, file uploads, data quality rules (schema ingest).

UC-04-06 to UC-04-09 and UC-06-07. The api only records intent: running a job, a backfill, a
replay, analysing or loading an uploaded file and evaluating a quality rule are worker-ingest's
work, started by the event this module writes to ingest.outbox in the same transaction as the
row (D1 rule 8). Sources and datasets belong to catalog; they are read here through the
catalog_read grant (definitions.json cross_reads) and never written.
"""

from __future__ import annotations

import datetime
import decimal
import io
import os
import re
import uuid
import warnings
from collections.abc import Callable, Sequence
from typing import Annotated, Any, TypeVar
from zipfile import BadZipFile

from fastapi import APIRouter, Depends, File, Form, Path, Query, Response, UploadFile
from fastapi._compat import get_cached_model_fields
from sqlalchemy import Date, Row, cast, exists, func, literal_column, select, true, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from libs import quality_vocab, tabular
from libs.dataagent_db import uuid7
from libs.dataagent_db.models import catalog, ingest
from libs.source_drivers import registry
from libs.tabular import layout as tabular_layout
from libs.tabular import markup as tabular_markup
from libs.tabular.inputs import upload_inputs
from services.api.catalogue import endpoint
from services.api.kernel.auth import CurrentDataSpace, CurrentPrincipal, Principal
from services.api.kernel.db import transaction
from services.api.kernel.pagination import (
    Order,
    Page,
    PageRequest,
    encode_page_token,
    invalid_page_token,
    keyset,
    next_page,
    order_by,
    page_request,
)
from services.api.kernel.problems import FieldError, Problem
from services.api.modules.ingest.schemas import (
    Accepted,
    Acknowledge,
    Backfill,
    DatasetView,
    DlqBulk,
    DlqBulkDiscard,
    DlqBulkDiscarded,
    DlqBulkReplay,
    DlqRecordView,
    DlqRefusal,
    FileUploadView,
    IngestionJobDryRun,
    IngestionJobSummary,
    IngestionJobView,
    JobCreate,
    JobDriftResolve,
    JobPatch,
    JobRunView,
    JobSourceState,
    JobStatus,
    QualityResultView,
    QualityRuleCreate,
    QualityRuleDay,
    QualityRuleLastResult,
    QualityRulePatch,
    QualityRuleSummary,
    QualityRuleView,
    Reason,
    Severity,
    UploadCommit,
    UploadPatch,
    UploadPreview,
)
from services.api.modules.ingest.storage import BUCKET, ObjectStore, object_store

# Table ingest: the kinds a driver loads (DF-12, libs/source_drivers/registry.py).
INGESTABLE_KINDS = registry.ingest_kinds()

router = APIRouter()
ROLE = "svc_ingest"
IdPath = Annotated[uuid.UUID, Path(alias="id")]
POLL_AFTER_MS = 2_000

# UC-04-08 precondition and file_upload CHECK: at most 200 MB.
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
# UC-04-08 E1: macros and external links are dropped by the reader, so .xlsm is accepted.
UPLOAD_EXTENSIONS = {
    ".csv": "text/csv",
    ".xlsx": "",
    ".xlsm": "",
    ".xls": "",
    # DA-13: records exported as JSON or XML (libs/tabular/markup).
    ".json": "application/json",
    ".xml": "application/xml",
}
# BR-104: discarding more than 1% of a run's records needs the Data Space owner's approval.
DISCARD_APPROVAL_RATIO = 0.01
# Handled by worker-ingest (worker.handle_replay).
REPLAY_REQUESTED = "dlq_record.replay_requested"
# BR-105: a manual table expires after 90 days.
UPLOAD_TABLE_DAYS = 90

PAUSABLE = ("active", "failing", "schema_drift")
# A schema_drift job resumes only once the drift is resolved (A3: 409 invalid_state).
RESUMABLE = ("paused", "failing")
DELETABLE = ("draft", "paused")
EDITABLE_UPLOAD = ("uploaded", "analyzed", "mapped")
# The worker must have analysed the file (error_ratio set) before it can be written.
COMMITTABLE_UPLOAD = ("analyzed", "mapped")

R = TypeVar("R")

# FastAPI 0.115 rebuilds each field of a single JSON body model as Annotated[type, FieldInfo], and
# pydantic 2.14 warns there that `alias` has no effect (UnsupportedFieldAttributeWarning), although
# the model itself still reads "from". FastAPI caches that per model: build it once here, silenced,
# so the first :backfill request does not raise it (an error under the suite's -W error). Drop this
# when FastAPI stops rebuilding JSON body fields.
with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    get_cached_model_fields(Backfill)


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def _event(
    principal: Principal,
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    event_type: str,
    **payload: Any,
) -> ingest.Outbox:
    def plain(value: Any) -> Any:
        if isinstance(value, uuid.UUID | datetime.date | datetime.datetime):
            return str(value) if isinstance(value, uuid.UUID) else value.isoformat()
        return value

    return ingest.Outbox(
        id=uuid7(),
        org_id=principal.org_id,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        event_type=event_type,
        payload={k: plain(v) for k, v in payload.items()},
    )


def _after(page: PageRequest) -> tuple[datetime.datetime, uuid.UUID] | None:
    if not page.cursor:
        return None
    try:
        return datetime.datetime.fromisoformat(page.cursor["t"]), uuid.UUID(page.cursor["id"])
    except (KeyError, TypeError, ValueError) as exc:
        raise invalid_page_token() from exc


def _cut(
    rows: Sequence[R], page: PageRequest, key: Callable[[R], tuple[datetime.datetime, uuid.UUID]]
) -> tuple[list[R], str]:
    more = len(rows) > page.page_size
    kept = list(rows[: page.page_size])
    if not more:
        return kept, ""
    at, row_id = key(kept[-1])
    return kept, encode_page_token({"t": at.isoformat(), "id": str(row_id)})


# --- jobs ---------------------------------------------------------------------------------------


async def _job(
    session: AsyncSession,
    job_id: uuid.UUID,
    principal: Principal,
    data_space: uuid.UUID,
    *,
    lock: bool = False,
) -> ingest.IngestionJob:
    job = ingest.IngestionJob
    query = select(job).where(
        job.id == job_id,
        job.org_id == principal.org_id,
        job.data_space_id == data_space,
        job.deleted_at.is_(None),
    )
    if lock:
        query = query.with_for_update()
    row = await session.scalar(query)
    if row is None:
        raise Problem(404, "not_found", "Ingestion job not found.")
    return row


SOURCE_STATE = (
    catalog.Source.status,
    catalog.Source.deleted_at,
    catalog.Source.connection_id,
)


def _source_state(source: Row[Any]) -> JobSourceState:
    if source.deleted_at is not None:
        return "deleted"
    if source.status == "archived":
        return "archived"
    if source.status == "paused":
        return "paused"
    # A REST source has no connection and stays draft while its jobs load.
    if source.status == "draft" and source.connection_id is not None:
        return "untested"
    return "in_use"


async def _job_source_state(session: AsyncSession, job: ingest.IngestionJob) -> JobSourceState:
    query = select(*SOURCE_STATE).where(catalog.Source.id == job.source_id)
    return _source_state((await session.execute(query)).one())


async def _refuse_stopped_source(session: AsyncSession, job: ingest.IngestionJob) -> None:
    """worker-ingest refuses such a run too, but only after a failed run is on the record."""
    state = await _job_source_state(session, job)
    if state != "in_use":
        raise Problem(409, "invalid_state", f"The job's source is {state}.")


async def _dataset(
    session: AsyncSession, dataset_id: uuid.UUID, principal: Principal, data_space: uuid.UUID
) -> catalog.Dataset | None:
    ds = catalog.Dataset
    found: catalog.Dataset | None = await session.scalar(
        select(ds).where(
            ds.id == dataset_id,
            ds.org_id == principal.org_id,
            ds.data_space_id == data_space,
            ds.deleted_at.is_(None),
        )
    )
    return found


def _check_rest_job(source: catalog.Source, mode: str) -> None:
    """AC-04-06-01: a REST API source is loaded with the request and the field mapping its owner
    saved (PUT /v1/sources/{id}/api-config); an incremental job reads what changed since its last
    run, so its request says where that goes ({{last_run}}, worker-ingest's updated_since)."""
    api = (source.conn_options or {}).get("api") if isinstance(source.conn_options, dict) else None
    request = (api or {}).get("request") or {}
    if not request.get("url") or not (api or {}).get("mapping"):
        raise Problem(
            422,
            "business_rule_violated",
            "Save the source's API request and field mapping before making a job on it.",
        )
    asked = f"{request.get('url', '')}?{request.get('query') or ''}"
    if mode in ("incremental", "cdc") and "{{last_run}}" not in asked:
        raise Problem(
            422,
            "business_rule_violated",
            "An incremental REST job reads what changed since its last run: put {{last_run}} in"
            " the request's query (for example updated_since={{last_run}}).",
        )


def _job_view(row: ingest.IngestionJob) -> IngestionJobView:
    return IngestionJobView.model_validate(row, from_attributes=True)


def _apply_job_policies(row: ingest.IngestionJob, body: JobCreate | JobPatch) -> None:
    if getattr(body, "retry_policy", None) is not None:
        row.retry_policy = body.retry_policy  # type: ignore[assignment]
    if getattr(body, "on_schema_change", None) is not None:
        row.on_schema_change = body.on_schema_change  # type: ignore[assignment]
    if getattr(body, "on_invalid_record", None) is not None:
        row.on_invalid_record = body.on_invalid_record  # type: ignore[assignment]
        if body.on_invalid_record == "quarantine_30d" and body.dlq_retention_days is None:
            row.dlq_retention_days = 30
    if getattr(body, "skip_today", None) is not None:
        row.skip_today = bool(body.skip_today)
    if getattr(body, "merge_key_columns", None) is not None:
        row.merge_key_columns = list(body.merge_key_columns or []) or None


@router.post(
    "/v1/sources/{id}/jobs",
    response_model=IngestionJobView | Accepted,
    status_code=201,
    **endpoint("POST", "/v1/sources/{id}/jobs", operation_id="createIngestionJob"),
)
async def create_job(
    body: JobCreate,
    source_id: IdPath,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    response: Response,
    dry_run: Annotated[
        bool,
        Query(description="Sample up to 1,000 source rows via worker-ingest; returns 202 Accepted"),
    ] = False,
) -> IngestionJobView | Accepted:
    async with transaction(ROLE, principal) as session:
        ds = catalog.Dataset
        # UC-04-04 E1: a table of a source in another Data Space, assigned here (its dataset here
        # is enabled), is loaded into this one's schema.
        assigned_here = exists().where(
            ds.source_id == catalog.Source.id,
            ds.data_space_id == data_space,
            ds.enabled.is_(True),
            ds.deleted_at.is_(None),
            func.concat(ds.schema_name, ".", ds.table_name) == body.source_object,
        )
        source = await session.scalar(
            select(catalog.Source).where(
                catalog.Source.id == source_id,
                catalog.Source.org_id == principal.org_id,
                (catalog.Source.data_space_id == data_space) | assigned_here,
                catalog.Source.deleted_at.is_(None),
            )
        )
        if source is None:
            raise Problem(404, "not_found", "Source not found.")
        if source.mode != "ingest":
            # UC-04-06 precondition: only a source in ingest mode is loaded; federated ones are
            # queried in place (invariant 15).
            raise Problem(
                422, "business_rule_violated", "The source is queried in place, not ingested."
            )
        if source.kind not in INGESTABLE_KINDS and source.kind != "rest_api":
            raise Problem(
                422,
                "business_rule_violated",
                f"Source kind {source.kind} cannot be loaded as a table job.",
            )
        if source.kind == "rest_api":
            _check_rest_job(source, body.mode)
        if body.target_dataset_id is not None and not await _dataset(
            session, body.target_dataset_id, principal, data_space
        ):
            raise Problem(422, "validation_failed", "target_dataset_id is not a dataset here.")
        # Poll-CDC is incremental on a dense Temporal schedule (not log CDC): default every minute.
        schedule_cron = body.schedule_cron
        if body.mode == "cdc" and not (schedule_cron or "").strip():
            schedule_cron = "*/1 * * * *"
        if dry_run:
            # No job row: worker-ingest samples the source and fills ingest.job_sample.
            sample_id = uuid7()
            session.add(
                ingest.JobSample(
                    id=sample_id,
                    org_id=principal.org_id,
                    data_space_id=data_space,
                    source_id=source.id,
                    principal_id=principal.user_id,
                    name=body.name,
                    mode=body.mode,
                    source_object=body.source_object,
                    cursor_column=body.cursor_column,
                    status="running",
                )
            )
            session.add(
                _event(
                    principal,
                    "job_sample",
                    sample_id,
                    "ingestion_job.sample_requested",
                    sample_id=sample_id,
                    source_id=source.id,
                    principal_id=principal.user_id,
                    mode=body.mode,
                    source_object=body.source_object,
                    cursor_column=body.cursor_column,
                )
            )
            response.status_code = 202
            return Accepted(id=sample_id, status="running", poll_after_ms=POLL_AFTER_MS)
        row = ingest.IngestionJob(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=data_space,
            source_id=source.id,
            name=body.name,
            mode=body.mode,
            source_object=body.source_object,
            target_dataset_id=body.target_dataset_id,
            cursor_column=body.cursor_column,
            schedule_cron=schedule_cron,
            # BR-56: the job inherits the source's freshness deadline unless it sets its own.
            freshness_sla=body.freshness_sla or source.freshness_sla,
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        if body.dlq_retention_days is not None:
            row.dlq_retention_days = body.dlq_retention_days
        _apply_job_policies(row, body)
        session.add(row)
        await session.flush()
        await session.refresh(row)
        session.add(
            _event(
                principal,
                "ingestion_job",
                row.id,
                "ingestion_job.created",
                job_id=row.id,
                source_id=row.source_id,
                data_space_id=data_space,
                principal_id=principal.user_id,
                mode=row.mode,
                status=row.status,
            )
        )
        return _job_view(row)


@router.get(
    "/v1/job-samples/{id}",
    response_model=IngestionJobDryRun,
    **endpoint("GET", "/v1/job-samples/{id}", operation_id="getIngestionJobSample"),
)
async def get_job_sample(
    sample_id: IdPath, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> IngestionJobDryRun:
    async with transaction(ROLE, principal) as session:
        row = await session.scalar(
            select(ingest.JobSample).where(
                ingest.JobSample.id == sample_id,
                ingest.JobSample.org_id == principal.org_id,
                ingest.JobSample.data_space_id == data_space,
            )
        )
        if row is None:
            raise Problem(404, "not_found", "Job sample not found.")
        return IngestionJobDryRun(
            id=row.id,
            status=row.status,
            sample=list(row.sample or []),
            errors=list(row.errors or []),
            note=row.note or row.error,
            poll_after_ms=POLL_AFTER_MS if row.status == "running" else 0,
        )


@router.post(
    "/v1/uploads/{id}:commit",
    response_model=DatasetView,
    **endpoint("POST", "/v1/uploads/{id}:commit", operation_id="commitUpload"),
)
async def commit_upload(
    upload_id: IdPath,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    body: UploadCommit | None = None,
) -> DatasetView:
    return await _commit_upload_impl(upload_id, principal, data_space, body)


async def _retries_waiting(
    session: AsyncSession, job_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, tuple[uuid.UUID, datetime.datetime]]:
    """Each job's retry worker-ingest has queued for later: its run is already `running` in
    job_run, while its event is held until next_attempt_at."""
    outbox = ingest.Outbox
    job_id = outbox.payload["job_id"].astext
    rows = await session.execute(
        select(job_id, outbox.aggregate_id, outbox.next_attempt_at).where(
            outbox.event_type == "job_run.backfill_requested",
            outbox.payload.has_key("retry_of"),
            outbox.published_at.is_(None),
            outbox.dead_at.is_(None),
            outbox.next_attempt_at > func.now(),
            job_id.in_([str(i) for i in job_ids]),
        )
    )
    return {uuid.UUID(job): (run_id, at) for job, run_id, at in rows}


@router.get(
    "/v1/jobs",
    response_model=Page[IngestionJobSummary],
    **endpoint("GET", "/v1/jobs", operation_id="listIngestionJobs"),
)
async def list_jobs(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: Annotated[PageRequest, Depends(page_request)],
    order: Annotated[
        Order,
        Depends(
            order_by(
                "created_at", "updated_at", "name", "status", "mode", default="created_at desc"
            )
        ),
    ],
    status: JobStatus | None = None,
    source_id: uuid.UUID | None = None,
    deleted: Annotated[
        bool, Query(description="The deleted jobs instead: the tables they loaded are still there")
    ] = False,
) -> Page[IngestionJobSummary]:
    job = ingest.IngestionJob
    query = select(job).where(
        job.org_id == principal.org_id,
        job.data_space_id == data_space,
        job.deleted_at.is_not(None) if deleted else job.deleted_at.is_(None),
    )
    if status:
        query = query.where(job.status == status)
    if source_id:
        query = query.where(job.source_id == source_id)
    query = keyset(
        query,
        columns={
            "created_at": job.created_at,
            "updated_at": job.updated_at,
            "name": job.name,
            "status": job.status,
            "mode": job.mode,
        },
        tiebreak=job.id,
        order=order,
        page=page,
    )
    async with transaction(ROLE, principal) as session:
        jobs, token = next_page(list((await session.scalars(query)).all()), order=order, page=page)
        ids = [j.id for j in jobs]
        waiting = await _retries_waiting(session, ids)
        runs = {
            r.job_id: r
            for r in (
                await session.scalars(
                    select(ingest.JobRun)
                    .where(
                        ingest.JobRun.job_id.in_(ids),
                        ingest.JobRun.id.not_in([run_id for run_id, _ in waiting.values()]),
                    )
                    .distinct(ingest.JobRun.job_id)
                    .order_by(ingest.JobRun.job_id, ingest.JobRun.started_at.desc())
                )
            ).all()
        }
        pending = dict(
            (
                await session.execute(
                    select(ingest.DlqRecord.job_id, func.count())
                    .where(ingest.DlqRecord.job_id.in_(ids), ingest.DlqRecord.status == "pending")
                    .group_by(ingest.DlqRecord.job_id)
                )
            )
            .tuples()
            .all()
        )
        queued = dict(
            (
                await session.execute(
                    select(ingest.DlqRecord.job_id, func.count())
                    .where(
                        ingest.DlqRecord.job_id.in_(ids),
                        ingest.DlqRecord.status == "pending",
                        exists().where(*_replay_waiting(ingest.DlqRecord.id)),
                    )
                    .group_by(ingest.DlqRecord.job_id)
                )
            )
            .tuples()
            .all()
        )
        source = catalog.Source
        sources = {
            row.id: row
            for row in await session.execute(
                select(source.id, source.name, *SOURCE_STATE).where(
                    source.id.in_({j.source_id for j in jobs})
                )
            )
        }
    items = []
    for j in jobs:
        run = runs.get(j.id)
        origin = sources[j.source_id]
        items.append(
            IngestionJobSummary(
                **_job_view(j).model_dump(),
                last_run=JobRunView.model_validate(run, from_attributes=True) if run else None,
                retry_at=waiting[j.id][1] if j.id in waiting else None,
                lag_seconds=run.lag_seconds if run else None,
                dlq_pending=pending.get(j.id, 0),
                dlq_queued=queued.get(j.id, 0),
                source_name=origin.name,
                source_state=_source_state(origin),
            )
        )
    return Page(items=items, next_page_token=token)


NOT_CLEARED = ("name", "mode", "dlq_retention_days")


def _cursor_of(job: ingest.IngestionJob) -> str | None:
    """The column the job's runs move along; None for a job that reads the whole table."""
    return None if job.mode == "full" else job.cursor_column or ""


async def _load_again(
    session: AsyncSession, principal: Principal, job: ingest.IngestionJob
) -> None:
    """The cursor reached says nothing on another column: without one, worker-ingest replaces the
    table, now if the job runs, else on its first run after."""
    if _cursor_of(job) == "":
        raise Problem(
            422,
            "validation_failed",
            f"a {job.mode} job needs cursor_column",
            errors=[FieldError(field="cursor_column", code="missing", message="Required.")],
        )
    source = await session.get(catalog.Source, job.source_id)
    if source is not None and source.kind == "rest_api":
        _check_rest_job(source, job.mode)
    waiting = await _retries_waiting(session, [job.id])
    # The latest only: a run a dead worker left "running" has a later one behind it.
    latest = await session.scalar(
        select(ingest.JobRun.status)
        .where(
            ingest.JobRun.job_id == job.id,
            ingest.JobRun.id.not_in([run_id for run_id, _ in waiting.values()]),
        )
        .order_by(ingest.JobRun.started_at.desc())
        .limit(1)
    )
    if latest == "running":
        # It would write the old column's cursor over the cleared one.
        raise Problem(409, "invalid_state", "A run of the job is under way; change it once done.")
    job.cursor_value = None
    if job.status in ("active", "failing") and await _job_source_state(session, job) == "in_use":
        await _queue_run(session, principal, job)


async def _queue_run(
    session: AsyncSession, principal: Principal, job: ingest.IngestionJob, **payload: Any
) -> None:
    run = ingest.JobRun(id=uuid7(), org_id=principal.org_id, job_id=job.id)
    session.add(run)
    await session.flush()
    session.add(
        _event(
            principal,
            "job_run",
            run.id,
            "job_run.backfill_requested",
            job_id=job.id,
            job_run_id=run.id,
            principal_id=principal.user_id,
            **payload,
        )
    )


@router.patch(
    "/v1/jobs/{id}",
    response_model=IngestionJobView,
    **endpoint("PATCH", "/v1/jobs/{id}", operation_id="updateIngestionJob"),
)
async def update_job(
    body: JobPatch,
    job_id: IdPath,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> IngestionJobView:
    changes = body.model_dump(exclude_unset=True)
    if any(changes.get(field, "") is None for field in NOT_CLEARED):
        raise Problem(422, "validation_failed", f"{', '.join(NOT_CLEARED)} cannot be cleared.")
    async with transaction(ROLE, principal) as session:
        row = await _job(session, job_id, principal, data_space, lock=True)
        loaded_by = _cursor_of(row)
        for field, value in changes.items():
            setattr(row, field, value)
        if _cursor_of(row) != loaded_by:
            await _load_again(session, principal, row)
        row.updated_by, row.updated_at = principal.user_id, _now()
        # The scheduler re-reads the schedule and deadline from this event.
        session.add(
            _event(
                principal,
                "ingestion_job",
                row.id,
                "ingestion_job.updated",
                job_id=row.id,
                data_space_id=data_space,
                fields=sorted(changes),
                status=row.status,
            )
        )
        await session.flush()
        return _job_view(row)


@router.delete(
    "/v1/jobs/{id}",
    status_code=204,
    **endpoint("DELETE", "/v1/jobs/{id}", operation_id="deleteIngestionJob"),
)
async def delete_job(
    job_id: IdPath, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> Response:
    """Only a job that no longer runs: the loaded table and the run history stay."""
    async with transaction(ROLE, principal) as session:
        row = await _job(session, job_id, principal, data_space, lock=True)
        if row.status not in DELETABLE and await _job_source_state(session, row) == "in_use":
            raise Problem(409, "invalid_state", f"The job is {row.status}; pause it first.")
        row.deleted_at = row.updated_at = _now()
        row.updated_by = principal.user_id
        session.add(
            _event(
                principal,
                "ingestion_job",
                row.id,
                "ingestion_job.deleted",
                job_id=row.id,
                source_id=row.source_id,
                data_space_id=data_space,
                principal_id=principal.user_id,
            )
        )
    return Response(status_code=204)


async def _set_job_status(
    job_id: uuid.UUID,
    principal: Principal,
    data_space: uuid.UUID,
    *,
    allowed: tuple[str, ...],
    status: str,
    event_type: str,
    reason: str | None = None,
) -> IngestionJobView:
    async with transaction(ROLE, principal) as session:
        row = await _job(session, job_id, principal, data_space, lock=True)
        if row.status not in allowed:
            raise Problem(409, "invalid_state", f"The job is {row.status}.")
        if status == "active":
            await _refuse_stopped_source(session, row)
        now = _now()
        row.status = status
        row.paused_reason = reason
        row.paused_at = now if status == "paused" else None
        if status == "active":
            row.consecutive_failures = 0
        row.updated_by, row.updated_at = principal.user_id, now
        session.add(
            _event(
                principal,
                "ingestion_job",
                row.id,
                event_type,
                job_id=row.id,
                source_id=row.source_id,
                data_space_id=data_space,
                status=status,
            )
        )
        await session.flush()
        return _job_view(row)


@router.post(
    "/v1/jobs/{id}:pause",
    response_model=IngestionJobView,
    **endpoint("POST", "/v1/jobs/{id}:pause", operation_id="pauseIngestionJob"),
)
async def pause_job(
    body: Reason, job_id: IdPath, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> IngestionJobView:
    # BR-106: the reason is required (Reason refuses a blank one; the CHECK backs it up).
    return await _set_job_status(
        job_id,
        principal,
        data_space,
        allowed=PAUSABLE,
        status="paused",
        event_type="ingestion_job.paused",
        reason=body.reason,
    )


@router.post(
    "/v1/jobs/{id}:resume",
    response_model=IngestionJobView,
    **endpoint("POST", "/v1/jobs/{id}:resume", operation_id="resumeIngestionJob"),
)
async def resume_job(
    job_id: IdPath, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> IngestionJobView:
    # UC-04-07 step 5: the cursor carries on from where it stopped; cursor_value is untouched.
    return await _set_job_status(
        job_id,
        principal,
        data_space,
        allowed=RESUMABLE,
        status="active",
        event_type="ingestion_job.resumed",
    )


@router.post(
    "/v1/jobs/{id}:resolve-drift",
    response_model=IngestionJobView,
    **endpoint("POST", "/v1/jobs/{id}:resolve-drift", operation_id="resolveIngestionJobDrift"),
)
async def resolve_job_drift(
    body: JobDriftResolve,
    job_id: IdPath,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> IngestionJobView:
    """Clear schema_drift after the person accepts additive change, pauses, or asks a full rebuild."""
    if body.action == "accept_mapping" and not body.mapping:
        raise Problem(
            422,
            "validation_failed",
            "accept_mapping names the renamed columns.",
            errors=[FieldError(field="mapping", code="missing", message="{old: new}")],
        )
    async with transaction(ROLE, principal) as session:
        row = await _job(session, job_id, principal, data_space, lock=True)
        held_for_columns = row.status == "paused" and (row.paused_reason or "").startswith(
            "schema change"
        )
        if row.status != "schema_drift" and not (
            body.action == "accept_mapping" and held_for_columns
        ):
            raise Problem(409, "invalid_state", f"The job is {row.status}.")
        if body.action != "pause":
            await _refuse_stopped_source(session, row)
        now = _now()
        if body.action == "accept_mapping":
            # AC-04-07-01: worker-ingest makes the renamed version, loads the held rows and makes
            # the job active again (worker.handle_mapping); until then it stays as it is. The
            # policies on the old names cover the new ones first, so the renamed version is
            # never read unmasked.
            if row.target_dataset_id is not None:
                from services.api.modules.governance.public import cover_renamed_columns

                await cover_renamed_columns(principal, row.target_dataset_id, body.mapping or {})
            row.updated_by, row.updated_at = principal.user_id, now
            session.add(
                _event(
                    principal,
                    "ingestion_job",
                    row.id,
                    "ingestion_job.mapping_accepted",
                    job_id=row.id,
                    data_space_id=data_space,
                    mapping=body.mapping,
                    principal_id=principal.user_id,
                )
            )
            await session.flush()
            await session.refresh(row)
            return _job_view(row)
        if body.action == "pause":
            row.status = "paused"
            row.paused_reason = "schema drift resolved: paused"
            row.paused_at = now
        else:
            row.status = "active"
            row.paused_reason = None
            row.paused_at = None
            row.consecutive_failures = 0
        row.updated_by, row.updated_at = principal.user_id, now
        session.add(
            _event(
                principal,
                "ingestion_job",
                row.id,
                "ingestion_job.drift_resolved",
                job_id=row.id,
                source_id=row.source_id,
                data_space_id=data_space,
                action=body.action,
                status=row.status,
                principal_id=principal.user_id,
            )
        )
        if body.action == "rebuild_full":
            # Should the rebuild fail, its retry starts over too, not from the old cursor.
            row.cursor_value = None
            await _queue_run(session, principal, row, rebuild_full=True)
        await session.flush()
        await session.refresh(row)
        return _job_view(row)


@router.post(
    "/v1/jobs/{id}:backfill",
    response_model=Accepted,
    status_code=202,
    **endpoint("POST", "/v1/jobs/{id}:backfill", operation_id="backfillIngestionJob"),
)
async def backfill_job(
    body: Backfill,
    job_id: IdPath,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    response: Response,
) -> Accepted:
    if body.to > _now().date():
        raise Problem(
            422, "business_rule_violated", "A backfill cannot reach past today at the source."
        )
    async with transaction(ROLE, principal) as session:
        job = await _job(session, job_id, principal, data_space, lock=True)
        if job.status in ("draft", "paused"):
            raise Problem(409, "invalid_state", f"The job is {job.status}.")
        await _refuse_stopped_source(session, job)
        # UC-04-06 6a: a separate run over [from, to]; the job's own cursor is not moved.
        run = ingest.JobRun(
            id=uuid7(),
            org_id=principal.org_id,
            job_id=job.id,
            cursor_from=body.from_.isoformat(),
            cursor_to=body.to.isoformat(),
        )
        session.add(run)
        await session.flush()
        await session.refresh(run)
        session.add(
            _event(
                principal,
                "job_run",
                run.id,
                "job_run.backfill_requested",
                job_run_id=run.id,
                job_id=job.id,
                data_space_id=data_space,
                principal_id=principal.user_id,
                cursor_from=run.cursor_from,
                cursor_to=run.cursor_to,
                status=run.status,
            )
        )
    response.headers["Location"] = f"/v1/job-runs?job_id={job.id}"
    return Accepted(id=run.id, status=run.status, poll_after_ms=POLL_AFTER_MS)


@router.get(
    "/v1/job-runs",
    response_model=Page[JobRunView],
    **endpoint("GET", "/v1/job-runs", operation_id="listJobRuns"),
)
async def list_job_runs(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: Annotated[PageRequest, Depends(page_request)],
    order: Annotated[
        Order, Depends(order_by("started_at", "created_at", "status", default="started_at desc"))
    ],
    job_id: uuid.UUID | None = None,
    status: str | None = None,
    from_: Annotated[datetime.datetime | None, Query(alias="from")] = None,
    to: datetime.datetime | None = None,
) -> Page[JobRunView]:
    run, job = ingest.JobRun, ingest.IngestionJob
    query = (
        select(run)
        .join(job, job.id == run.job_id)
        .where(run.org_id == principal.org_id, job.data_space_id == data_space)
    )
    if job_id:
        query = query.where(run.job_id == job_id)
    if status:
        query = query.where(run.status == status)
    if from_:
        query = query.where(run.started_at >= from_)
    if to:
        query = query.where(run.started_at < to)
    query = keyset(
        query,
        columns={"started_at": run.started_at, "created_at": run.created_at, "status": run.status},
        tiebreak=run.id,
        order=order,
        page=page,
    )
    async with transaction(ROLE, principal) as session:
        rows, token = next_page(list((await session.scalars(query)).all()), order=order, page=page)
    return Page(
        items=[JobRunView.model_validate(r, from_attributes=True) for r in rows],
        next_page_token=token,
    )


# --- DLQ ----------------------------------------------------------------------------------------


@router.get(
    "/v1/jobs/{id}/dlq",
    response_model=Page[DlqRecordView],
    **endpoint("GET", "/v1/jobs/{id}/dlq", operation_id="listJobDlq"),
)
async def list_dlq(
    job_id: IdPath,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: Annotated[PageRequest, Depends(page_request)],
    order: Annotated[
        Order,
        Depends(
            order_by("created_at", "expires_at", "status", "error_kind", default="created_at desc")
        ),
    ],
    status: str | None = None,
    error_kind: str | None = None,
    replay_queued: bool | None = None,
) -> Page[DlqRecordView]:
    dlq = ingest.DlqRecord
    query = select(dlq).where(dlq.job_id == job_id, dlq.org_id == principal.org_id)
    if status:
        query = query.where(dlq.status == status)
    if error_kind:
        query = query.where(dlq.error_kind == error_kind)
    if replay_queued is not None:
        on_its_way = exists().where(*_replay_waiting(dlq.id))
        query = query.where(on_its_way if replay_queued else ~on_its_way)
    query = keyset(
        query,
        columns={
            "created_at": dlq.created_at,
            "expires_at": dlq.expires_at,
            "status": dlq.status,
            "error_kind": dlq.error_kind,
        },
        tiebreak=dlq.id,
        order=order,
        page=page,
    )
    async with transaction(ROLE, principal) as session:
        await _job(session, job_id, principal, data_space)
        rows, token = next_page(list((await session.scalars(query)).all()), order=order, page=page)
        queued = await _replays_waiting(session, [r.id for r in rows if r.status == "pending"])
    return Page(
        items=[_dlq_view(r, queued) for r in rows],
        next_page_token=token,
    )


def _replay_waiting(record_id: Any) -> tuple[Any, ...]:
    """The conditions of a replay event of `record_id` worker-ingest has not handled yet. The
    relay stamps published_at once the handler committed (RUNBOOK §10b), and an event that died
    is never handled: either way the record may be asked again. No column of dlq_record says
    "queued" (its status CHECK has pending, replayed, discarded, locked); the outbox row is that
    fact, written in the transaction that queued it."""
    outbox = ingest.Outbox
    return (
        outbox.aggregate_id == record_id,
        outbox.aggregate_type == "dlq_record",
        outbox.event_type == REPLAY_REQUESTED,
        outbox.published_at.is_(None),
        outbox.dead_at.is_(None),
    )


async def _replays_waiting(session: AsyncSession, ids: Sequence[uuid.UUID]) -> set[uuid.UUID]:
    if not ids:
        return set()
    outbox = ingest.Outbox
    found = await session.scalars(
        select(outbox.aggregate_id).where(
            *_replay_waiting(outbox.aggregate_id), outbox.aggregate_id.in_(ids)
        )
    )
    return set(found)


def _dlq_view(record: ingest.DlqRecord, queued: set[uuid.UUID]) -> DlqRecordView:
    view = DlqRecordView.model_validate(record, from_attributes=True)
    view.replay_queued = record.id in queued
    return view


def _replay_event(
    principal: Principal, record: ingest.DlqRecord, job: ingest.IngestionJob
) -> ingest.Outbox:
    return _event(
        principal,
        "dlq_record",
        record.id,
        REPLAY_REQUESTED,
        dlq_record_id=record.id,
        job_id=job.id,
        job_run_id=record.job_run_id,
        principal_id=principal.user_id,
        payload_ref=record.payload_ref,
    )


def _needs_owner(discarded: int, more: int, rows_read: int) -> bool:
    """BR-104: discarding past 1% of a run's records is the Data Space owner's (approve) call."""
    return discarded + more > DISCARD_APPROVAL_RATIO * rows_read


async def _dlq_record(
    session: AsyncSession, record_id: uuid.UUID, principal: Principal, data_space: uuid.UUID
) -> tuple[ingest.DlqRecord, ingest.IngestionJob]:
    dlq, job = ingest.DlqRecord, ingest.IngestionJob
    found = (
        await session.execute(
            select(dlq, job)
            .join(job, job.id == dlq.job_id)
            .where(
                dlq.id == record_id,
                dlq.org_id == principal.org_id,
                job.data_space_id == data_space,
                job.deleted_at.is_(None),
            )
            .with_for_update(of=dlq)
        )
    ).first()
    if found is None:
        raise Problem(404, "not_found", "DLQ record not found.")
    return found[0], found[1]


@router.post(
    "/v1/dlq/{id}:replay",
    response_model=Accepted,
    status_code=202,
    **endpoint("POST", "/v1/dlq/{id}:replay", operation_id="replayDlqRecord"),
)
async def replay_dlq(
    record_id: IdPath, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> Accepted:
    async with transaction(ROLE, principal) as session:
        record, job = await _dlq_record(session, record_id, principal, data_space)
        if record.status == "locked":
            # UC-04-07 E1: locked after three failed replays; A3 answers 409.
            raise Problem(409, "invalid_state", "The record is locked after three failed replays.")
        if record.status != "pending":
            raise Problem(409, "invalid_state", f"The record is already {record.status}.")
        # The record stays pending until worker-ingest loads it: a second click while its replay
        # is on its way answers the same 202 and queues nothing (the record's lock orders them).
        if not await _replays_waiting(session, [record.id]):
            session.add(_replay_event(principal, record, job))
        return Accepted(id=record.id, status="pending", poll_after_ms=POLL_AFTER_MS)


@router.post(
    "/v1/dlq/{id}:discard",
    response_model=DlqRecordView,
    **endpoint("POST", "/v1/dlq/{id}:discard", operation_id="discardDlqRecord"),
)
async def discard_dlq(
    body: Reason, record_id: IdPath, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> DlqRecordView:
    async with transaction(ROLE, principal) as session:
        record, job = await _dlq_record(session, record_id, principal, data_space)
        if record.status not in ("pending", "locked"):
            raise Problem(409, "invalid_state", f"The record is already {record.status}.")
        run = await session.scalar(
            select(ingest.JobRun).where(ingest.JobRun.id == record.job_run_id).with_for_update()
        )
        discarded = await session.scalar(
            select(func.count())
            .select_from(ingest.DlqRecord)
            .where(
                ingest.DlqRecord.job_run_id == record.job_run_id,
                ingest.DlqRecord.status == "discarded",
            )
        )
        rows_read = run.rows_read if run is not None else 0
        if _needs_owner(discarded or 0, 1, rows_read) and "approve" not in principal.capabilities:
            # BR-104: past 1% of the run the Data Space owner (approve) decides, not the engineer.
            raise Problem(
                422,
                "business_rule_violated",
                "Discarding more than 1% of a run's records needs the Data Space owner's approval (BR-104).",
            )
        record.status, record.discard_reason = "discarded", body.reason
        session.add(
            _event(
                principal,
                "dlq_record",
                record.id,
                "dlq_record.discarded",
                dlq_record_id=record.id,
                job_id=job.id,
                job_run_id=record.job_run_id,
                data_space_id=data_space,
                status=record.status,
                discarded_by=principal.user_id,
            )
        )
        await session.flush()
        return DlqRecordView.model_validate(record, from_attributes=True)


# A job may hold 10,000 pending records and a person may make 120 calls a minute
# (kernel/ratelimit.py): the screen's "Nạp lại" and "Bỏ" act on a job's records in one call.
# Each record is decided as its own route would decide it, and the answer counts what was done,
# what needed nothing (a second click, another tab) and what was refused, with the reason.


class _Refused:
    def __init__(self) -> None:
        self.by_code: dict[str, tuple[str, list[uuid.UUID]]] = {}

    def add(self, code: str, detail: str, *ids: uuid.UUID) -> None:
        self.by_code.setdefault(code, (detail, []))[1].extend(ids)

    def items(self) -> list[DlqRefusal]:
        return [
            DlqRefusal(code=code, detail=detail, record_ids=ids)
            for code, (detail, ids) in self.by_code.items()
        ]


async def _job_records(
    session: AsyncSession,
    job_id: uuid.UUID,
    principal: Principal,
    data_space: uuid.UUID,
    ids: list[uuid.UUID],
    refused: _Refused,
) -> tuple[ingest.IngestionJob, list[ingest.DlqRecord]]:
    """The job, locked: bulk calls on one job (a double click, two tabs) go one after the other,
    and the second sees what the first queued. Then the named records of that job, each locked in
    id order like the single-record routes and worker-ingest lock theirs, and read after the
    lock, so a record another call changed meanwhile is seen as it is now. In time order, the
    order the job loads them."""
    job = await _job(session, job_id, principal, data_space, lock=True)
    dlq = ingest.DlqRecord
    records = list(
        (
            await session.scalars(
                select(dlq)
                .where(dlq.id.in_(ids), dlq.job_id == job.id, dlq.org_id == principal.org_id)
                .order_by(dlq.id)
                .with_for_update()
            )
        ).all()
    )
    found = {r.id for r in records}
    missing = [i for i in ids if i not in found]
    if missing:
        refused.add("not_found", "Not a DLQ record of this job.", *missing)
    return job, sorted(records, key=lambda r: (r.created_at, r.id))


@router.post(
    "/v1/jobs/{id}/dlq:replay",
    response_model=DlqBulkReplay,
    status_code=202,
    **endpoint("POST", "/v1/jobs/{id}/dlq:replay", operation_id="replayJobDlq"),
)
async def replay_job_dlq(
    body: DlqBulk,
    job_id: IdPath,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    response: Response,
) -> DlqBulkReplay:
    """202 as a single record's :replay: queuing is done here, loading is worker-ingest's, and
    the job's DLQ list (Location) shows each record leave pending as it is loaded."""
    refused = _Refused()
    queued = skipped = 0
    async with transaction(ROLE, principal) as session:
        job, records = await _job_records(
            session, job_id, principal, data_space, list(dict.fromkeys(body.record_ids)), refused
        )
        # A separate statement after the locks: what a call that held them before committed.
        waiting = await _replays_waiting(session, [r.id for r in records if r.status == "pending"])
        to_queue: list[ingest.DlqRecord] = []
        for record in records:
            if record.status == "replayed" or record.id in waiting:
                skipped += 1
            elif record.status == "pending":
                to_queue.append(record)
            else:
                refused.add(
                    "invalid_state",
                    "Only a pending record is replayed: locked after three failed replays"
                    " (UC-04-07 E1), or discarded.",
                    record.id,
                )
        # worker-ingest claims replay events by created_at, which is now() for every row of
        # this transaction, and uuid7 ids are random within a millisecond: each event gets its
        # own instant, in the records' order of arrival, so a row's later version is not loaded
        # before an earlier one.
        base = datetime.datetime.now(datetime.UTC)
        for step, record in enumerate(sorted(to_queue, key=lambda r: (r.created_at, r.id))):
            event = _replay_event(principal, record, job)
            event.created_at = base + datetime.timedelta(microseconds=step)
            session.add(event)
        queued = len(to_queue)
    response.headers["Location"] = f"/v1/jobs/{job.id}/dlq"
    return DlqBulkReplay(
        id=job.id,
        status="pending",
        poll_after_ms=POLL_AFTER_MS,
        queued=queued,
        skipped=skipped,
        refused=refused.items(),
    )


@router.post(
    "/v1/jobs/{id}/dlq:discard",
    response_model=DlqBulkDiscarded,
    **endpoint("POST", "/v1/jobs/{id}/dlq:discard", operation_id="discardJobDlq"),
)
async def discard_job_dlq(
    body: DlqBulkDiscard, job_id: IdPath, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> DlqBulkDiscarded:
    """200: discarding is done in this transaction. BR-104 is judged per run on what this call
    would bring it to: past 1% the run's records are all left for the Data Space owner, as
    discarding them one by one would have stopped at the line."""
    refused = _Refused()
    skipped = discarded = 0
    async with transaction(ROLE, principal) as session:
        job, records = await _job_records(
            session, job_id, principal, data_space, list(dict.fromkeys(body.record_ids)), refused
        )
        by_run: dict[uuid.UUID, list[ingest.DlqRecord]] = {}
        for record in records:
            if record.status == "discarded":
                skipped += 1
            elif record.status in ("pending", "locked"):
                by_run.setdefault(record.job_run_id, []).append(record)
            else:
                refused.add("invalid_state", "The record is already replayed.", record.id)
        run, dlq = ingest.JobRun, ingest.DlqRecord
        rows_read: dict[uuid.UUID, int] = dict(
            (
                await session.execute(
                    select(run.id, run.rows_read)
                    .where(run.id.in_(list(by_run)))
                    .order_by(run.id)
                    .with_for_update()
                )
            )
            .tuples()
            .all()
        )
        before: dict[uuid.UUID, int] = dict(
            (
                await session.execute(
                    select(dlq.job_run_id, func.count())
                    .where(dlq.job_run_id.in_(list(by_run)), dlq.status == "discarded")
                    .group_by(dlq.job_run_id)
                )
            )
            .tuples()
            .all()
        )
        for run_id, batch in by_run.items():
            if (
                _needs_owner(before.get(run_id, 0), len(batch), rows_read.get(run_id) or 0)
                and "approve" not in principal.capabilities
            ):
                refused.add(
                    "business_rule_violated",
                    "Discarding more than 1% of a run's records needs the Data Space owner's"
                    " approval (BR-104).",
                    *(r.id for r in batch),
                )
                continue
            for record in batch:
                record.status, record.discard_reason = "discarded", body.reason
                session.add(
                    _event(
                        principal,
                        "dlq_record",
                        record.id,
                        "dlq_record.discarded",
                        dlq_record_id=record.id,
                        job_id=job.id,
                        job_run_id=record.job_run_id,
                        data_space_id=data_space,
                        status=record.status,
                        discarded_by=principal.user_id,
                    )
                )
                discarded += 1
    return DlqBulkDiscarded(discarded=discarded, skipped=skipped, refused=refused.items())


# --- uploads ------------------------------------------------------------------------------------


async def _measure(upload: UploadFile) -> int:
    size = 0
    while chunk := await upload.read(1 << 20):
        size += len(chunk)
        if size > MAX_UPLOAD_BYTES:
            raise Problem(413, "payload_too_large", "The file is larger than 200 MB.")
    await upload.seek(0)
    return size


# CSV cells arrive as text, so the first read recognises numbers, percents, dates and booleans
# in their written form too. Either separator may group or mark decimals ("1.234,5" and
# "1,234.5"); a code with a leading zero ("001") stays text.
_PLAIN_NUMBER = re.compile(r"[+-]?(?:0|[1-9]\d*)(?:[.,]\d+)?")
_GROUPED_NUMBER = re.compile(r"[+-]?[1-9]\d{0,2}(?:([.,])\d{3})(?:\1\d{3})*(?:[.,]\d+)?")
_TEXT_DATE = re.compile(r"\d{4}-\d{1,2}-\d{1,2}(?:[ T].*)?|\d{1,2}/\d{1,2}/\d{4}")
_TEXT_BOOLEAN = {"true", "false"}


def _is_number_text(text: str) -> bool:
    return bool(_PLAIN_NUMBER.fullmatch(text) or _GROUPED_NUMBER.fullmatch(text))


def _cell_type(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int | float | decimal.Decimal):
        return "number"
    if isinstance(value, datetime.date | datetime.datetime):
        return "date"
    text = str(value).strip()
    if text.lower() in _TEXT_BOOLEAN:
        return "boolean"
    if _is_number_text(text):
        return "number"
    if text.endswith("%") and _is_number_text(text[:-1].strip()):
        return "percent"
    if _TEXT_DATE.fullmatch(text):
        return "date"
    return "string"


def _column_type(values: list[Any]) -> str:
    kinds = {_cell_type(value) for value in values if value not in (None, "")}
    return kinds.pop() if len(kinds) == 1 else "string"


def _is_personal_column(name: str) -> bool:
    tokens = set(name.lower().replace("-", "_").split("_"))
    return bool(tokens & {"name", "email", "phone", "mobile", "cccd", "passport", "address"})


def _masked_example(value: Any, personal: bool) -> str:
    text = str(value)
    if not personal or not text:
        return text
    return f"{text[:8]}… (đã che)"


def _analyse_upload(
    content: bytes,
    file_name: str,
    requested_sheet: str | None,
    layout_options: dict[str, bool] | None = None,
) -> dict[str, Any]:
    """Derive the deterministic first read shown by P04 before the worker enriches it. A sheet
    laid out for reading (title rows, a header under merged cells, totals, periods across) is read
    as its table (DA-06, libs/tabular/layout.py) with `layout_options`, every operation on by
    default; what was found is kept in validation.layout for the screen, the preview and the
    worker's load, which read it the same way."""
    extension = os.path.splitext(file_name)[1].lower()
    sheet_name: str | None = requested_sheet
    if extension in {".xlsx", ".xlsm"}:
        from openpyxl import load_workbook

        try:
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        except BadZipFile:
            # Macro-enabled uploads are retained before worker analysis. A worker can inspect
            # them with the configured reader; the API must not turn a raw upload into a 500 just
            # because the lightweight preview reader cannot open its container yet.
            if extension == ".xlsm":
                return {
                    "sheet": requested_sheet,
                    "header_row": None,
                    "encoding": None,
                    "column_map": [],
                    "validation": {},
                }
            raise Problem(422, "validation_failed", "The Excel file is not readable.") from None
        sheet_name = requested_sheet or workbook.sheetnames[0]
        if sheet_name not in workbook.sheetnames:
            raise Problem(422, "validation_failed", "The selected sheet does not exist.")
        worksheet = workbook[sheet_name]
        row_count = max(0, (worksheet.max_row or 0) - 1)
        rows = [list(values) for values in worksheet.iter_rows(max_row=1001, values_only=True)]
        workbook.close()
        encoding: str | None = None
    elif extension == ".xls":
        try:
            import xlrd
        except ImportError as exc:
            raise Problem(
                503, "source_unavailable", "Legacy Excel analysis is not configured."
            ) from exc
        workbook = xlrd.open_workbook(file_contents=content, on_demand=True)
        sheet_name = requested_sheet or workbook.sheet_names()[0]
        if sheet_name not in workbook.sheet_names():
            raise Problem(422, "validation_failed", "The selected sheet does not exist.")
        worksheet = workbook.sheet_by_name(sheet_name)
        row_count = max(0, worksheet.nrows - 1)
        rows = [
            tabular.xls_row(worksheet, index, workbook.datemode)
            for index in range(min(worksheet.nrows, 1001))
        ]
        workbook.release_resources()
        encoding = None
    elif extension == ".csv":
        # UTF-8, UTF-16 or a Windows code page, found from the bytes and kept on the upload, which
        # the review screen may change (PATCH encoding). Vietnamese decides between code pages a
        # short file reads cleanly in, as the product's default locale.
        try:
            text, encoding = tabular.decode_text(content)
        except ValueError as exc:
            raise Problem(422, "validation_failed", "The file encoding is not readable.") from exc
        rows = tabular.csv_rows(text)
        row_count = max(0, len(rows) - 1)
    elif extension in MARKUP:
        encoding = None
        found_tables = _markup_tables(content, extension)
        options = _layout_options(layout_options)
        table = options["table"] if options["table"] is not None else 0
        table = table if 0 <= table < len(found_tables) else 0
        rows = found_tables[table].grid
        row_count = found_tables[table].total
    else:
        raise Problem(
            422, "validation_failed", "Only CSV, Excel, JSON and XML analysis is supported."
        )
    if not rows:
        raise Problem(422, "validation_failed", "The file has no readable rows.")
    options = _layout_options(layout_options)
    names, body, found = tabular_layout.apply(rows[:1001], **options)
    described: dict[str, Any] | None
    if extension in MARKUP:
        # A file's records have no title rows nor totals: no layout step runs on them (a record
        # equal to the sum of those before it is a record). Only the table is chosen.
        header, data = rows[0], rows[1:1001]
        header_row = 1
        described = (
            {
                "title_rows": 0,
                "first_row": 1,
                "joined_header": False,
                "totals": [],
                "fill_down": [],
                "periods": {},
                "sum_columns": [],
                "markup": True,
                "tables": [
                    {
                        "index": k,
                        "first_row": 1,
                        "last_row": t.total + 1,
                        "title": t.path or "bản ghi",
                    }
                    for k, t in enumerate(found_tables)
                ],
                "table": table,
                "apply": {**options, "table": table},
            }
            if len(found_tables) > 1
            else None
        )
    elif found.plain:
        header, data = rows[0], rows[1:1001]
        header_row = 1
        described = None
    else:
        header, data = names, body
        # The last header row, so a reader that knows no layout still starts at the table.
        header_row = found.offset + found.data_start
        # The table read is kept by its index: the load reads that one, not the largest again.
        described = {**found.describe(), "apply": {**options, "table": found.table}}
    columns = []
    for index, value in enumerate(header):
        name = str(value or "").strip() or f"column_{index + 1}"
        values = [row[index] if index < len(row) else None for row in data]
        example = next((item for item in values if item not in (None, "")), "")
        personal = _is_personal_column(name)
        columns.append(
            {
                "header": name,
                "name": name.lower().replace(" ", "_").replace(".", "_").replace("-", "_"),
                "type": _column_type(values),
                "unit": None,
                "example": _masked_example(example, personal),
                "personal": personal,
                "issue": None,
            }
        )
    return {
        "sheet": sheet_name,
        "header_row": header_row,
        "encoding": encoding,
        "column_map": columns,
        "validation": {
            "row_count": row_count,
            "sample_rows": len(data),
            **({"layout": described} if described else {}),
        },
    }


MARKUP = (".json", ".xml")


def _markup_tables(content: bytes, extension: str) -> list[tabular_markup.Table]:
    """The file's tables, built to the rows a first read and a preview show (the load reads all)."""
    try:
        return tabular_markup.tables(content, extension, max_rows=1_001)
    except tabular_markup.MarkupError as exc:
        raise Problem(
            422, "validation_failed", f"The file is not readable as records: {exc}"
        ) from exc


def _layout_options(given: dict[str, Any] | None) -> dict[str, Any]:
    """The layout operations to apply: each on unless the review screen turned it off; and the
    table of a sheet holding several (DA-14), the largest unless the screen chose one."""
    given = given or {}
    table = given.get("table")
    return {
        **{name: bool(given.get(name, True)) for name in ("drop_totals", "fill_down", "unpivot")},
        "table": table if isinstance(table, int) and not isinstance(table, bool) else None,
    }


@router.get(
    "/v1/uploads",
    response_model=Page[FileUploadView],
    **endpoint("GET", "/v1/uploads", operation_id="listUploads"),
)
async def list_uploads(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: Annotated[PageRequest, Depends(page_request)],
) -> Page[FileUploadView]:
    """Recent uploads for the current Data Space, so the upload screen can recover its history."""
    upload = ingest.FileUpload
    query = (
        select(upload)
        .where(
            upload.org_id == principal.org_id,
            upload.data_space_id == data_space,
            upload.deleted_at.is_(None),
        )
        .order_by(upload.created_at.desc(), upload.id.desc())
        .limit(page.page_size)
    )
    async with transaction(ROLE, principal) as session:
        rows = list((await session.scalars(query)).all())
    return Page(
        items=[FileUploadView.model_validate(row, from_attributes=True) for row in rows],
        next_page_token="",
    )


@router.post(
    "/v1/uploads",
    response_model=FileUploadView,
    status_code=201,
    **endpoint("POST", "/v1/uploads", operation_id="uploadFile"),
)
async def upload_file(
    file: Annotated[UploadFile, File()],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    store: Annotated[ObjectStore, Depends(object_store)],
    sheet: Annotated[str | None, Form(max_length=200)] = None,
) -> FileUploadView:
    name = os.path.basename(file.filename or "").strip()
    ext = os.path.splitext(name)[1].lower()
    if not name or ext not in UPLOAD_EXTENSIONS:
        raise Problem(
            422, "validation_failed", "Only CSV, Excel, JSON and XML files can be uploaded."
        )
    size = await _measure(file)
    if size == 0:
        raise Problem(422, "validation_failed", "The file is empty.")
    content = await file.read()
    await file.seek(0)
    analysis = _analyse_upload(content, name, sheet)
    upload_id = uuid7()
    key = f"{principal.org_id}/{data_space}/{upload_id}{ext}"
    await store.put(
        BUCKET,
        key,
        file.file,
        size,
        UPLOAD_EXTENSIONS[ext] or file.content_type or "application/octet-stream",
    )
    async with transaction(ROLE, principal) as session:
        row = ingest.FileUpload(
            id=upload_id,
            org_id=principal.org_id,
            data_space_id=data_space,
            uploader_id=principal.user_id,
            file_name=name,
            object_key=key,
            size_bytes=size,
            sheet=analysis["sheet"],
            header_row=analysis["header_row"],
            encoding=analysis["encoding"],
            column_map=analysis["column_map"],
            validation=analysis["validation"],
            # Upload only records the immutable original. The ingest worker owns analysis and
            # must advance the state after it has checked the bytes, schema and error ratio.
            error_ratio=None,
            status="uploaded",
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(row)
        await session.flush()
        await session.refresh(row)
        # UC-04-08 steps 2-3: worker-ingest detects the structure and checks it against existing
        # data, filling validation and error_ratio.
        session.add(
            _event(
                principal,
                "file_upload",
                row.id,
                "file_upload.uploaded",
                file_upload_id=row.id,
                data_space_id=data_space,
                object_key=key,
                status=row.status,
            )
        )
        return FileUploadView.model_validate(row, from_attributes=True)


@router.get(
    "/v1/uploads/{id}",
    response_model=FileUploadView,
    **endpoint("GET", "/v1/uploads/{id}", operation_id="getUpload"),
)
async def get_upload(
    upload_id: IdPath, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> FileUploadView:
    """Return one upload so the history can reopen its real analysis state."""
    async with transaction(ROLE, principal) as session:
        row = await _upload(session, upload_id, principal, data_space)
        return FileUploadView.model_validate(row, from_attributes=True)


@router.get(
    "/v1/uploads/{id}/preview",
    response_model=UploadPreview,
    **endpoint("GET", "/v1/uploads/{id}/preview", operation_id="previewUpload"),
)
async def preview_upload(
    upload_id: IdPath,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    store: Annotated[ObjectStore, Depends(object_store)],
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> UploadPreview:
    async with transaction(ROLE, principal) as session:
        row = await _upload(session, upload_id, principal, data_space)
    content = await store.get(BUCKET, row.object_key)
    extension = os.path.splitext(row.file_name)[1].lower()
    if extension in MARKUP:
        # DA-13: the table of the file the review chose, its records as they are.
        found_tables = _markup_tables(content, extension)
        layout = row.validation.get("layout") if isinstance(row.validation, dict) else None
        table = _layout_options(layout.get("apply") if isinstance(layout, dict) else None)["table"]
        grid = found_tables[table if table is not None and table < len(found_tables) else 0].grid
        return UploadPreview(
            file_name=row.file_name,
            columns=[str(c) for c in grid[0]],
            rows=[list(r) for r in grid[1 : 1 + limit]],
            truncated=found_tables[
                table if table is not None and table < len(found_tables) else 0
            ].total
            > limit,
        )
    if extension in {".xlsx", ".xlsm"}:
        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            raise Problem(503, "source_unavailable", "Excel preview is not configured.") from exc
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        sheet_name = row.sheet or workbook.sheetnames[0]
        if sheet_name not in workbook.sheetnames:
            raise Problem(422, "validation_failed", "The selected sheet does not exist.")
        values = workbook[sheet_name].iter_rows(values_only=True)
        rows = [list(item) for item in values]
        workbook.close()
    elif extension == ".xls":
        try:
            import xlrd
        except ImportError as exc:
            raise Problem(
                503, "source_unavailable", "Legacy Excel preview is not configured."
            ) from exc
        workbook = xlrd.open_workbook(file_contents=content, on_demand=True)
        sheet_name = row.sheet or workbook.sheet_names()[0]
        if sheet_name not in workbook.sheet_names():
            raise Problem(422, "validation_failed", "The selected sheet does not exist.")
        worksheet = workbook.sheet_by_name(sheet_name)
        rows = [
            tabular.xls_row(worksheet, index, workbook.datemode) for index in range(worksheet.nrows)
        ]
        workbook.release_resources()
    elif extension == ".csv":
        try:
            text, _ = tabular.decode_text(content, row.encoding)
        except ValueError as exc:
            raise Problem(422, "validation_failed", "The file encoding is not readable.") from exc
        rows = tabular.csv_rows(text, row.header_row, from_header=False)
    else:
        raise Problem(422, "validation_failed", "Only CSV and Excel previews are supported.")
    if not rows:
        return UploadPreview(file_name=row.file_name, columns=[], rows=[], truncated=False)
    found = row.validation.get("layout") if isinstance(row.validation, dict) else None
    if isinstance(found, dict):
        # DA-06: the table the load will make, with the operations the review chose.
        names, body, _ = tabular_layout.apply(rows, **_layout_options(found.get("apply")))
        return UploadPreview(
            file_name=row.file_name,
            columns=names,
            rows=[list(item) for item in body[:limit]],
            truncated=len(body) > limit,
        )
    header_index = max((row.header_row or 1) - 1, 0)
    if header_index >= len(rows):
        raise Problem(422, "validation_failed", "The configured header row is outside the file.")
    columns = [
        str(value or "").strip() or f"Cột {index + 1}"
        for index, value in enumerate(rows[header_index])
    ]
    data = rows[header_index + 1 : header_index + 1 + limit]
    return UploadPreview(
        file_name=row.file_name,
        columns=columns,
        rows=[list(item) for item in data],
        truncated=len(rows) > header_index + 1 + limit,
    )


async def _upload(
    session: AsyncSession, upload_id: uuid.UUID, principal: Principal, data_space: uuid.UUID
) -> ingest.FileUpload:
    up = ingest.FileUpload
    row = await session.scalar(
        select(up)
        .where(
            up.id == upload_id,
            up.org_id == principal.org_id,
            up.data_space_id == data_space,
            up.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if row is None:
        raise Problem(404, "not_found", "Upload not found.")
    return row


@router.patch(
    "/v1/uploads/{id}",
    response_model=FileUploadView,
    **endpoint("PATCH", "/v1/uploads/{id}", operation_id="updateUpload"),
)
async def update_upload(
    body: UploadPatch,
    upload_id: IdPath,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    store: Annotated[ObjectStore, Depends(object_store)],
) -> FileUploadView:
    changes = body.model_dump(exclude_unset=True)
    layout = changes.pop("layout", None)
    async with transaction(ROLE, principal) as session:
        row = await _upload(session, upload_id, principal, data_space)
        if row.status not in EDITABLE_UPLOAD:
            raise Problem(409, "invalid_state", f"The upload is {row.status}.")
        if layout is not None:
            # DA-06: other operations make other columns; the file is read again with them.
            await _relayout(row, layout, await store.get(BUCKET, row.object_key))
            changes.setdefault("column_map", row.column_map)
        target = changes.get("target_dataset_id")
        if target is not None:
            dataset = await _dataset(session, target, principal, data_space)
            # UC-04-08 4a: a file is merged only into a manual table that already exists.
            if dataset is None or dataset.origin != "upload":
                raise Problem(
                    422, "validation_failed", "target_dataset_id is not a manual table here."
                )
        for field, value in changes.items():
            setattr(row, field, value)
        if row.status == "analyzed" and changes:
            row.status = "mapped"
        row.updated_by, row.updated_at = principal.user_id, _now()
        # The worker re-checks the file with the new mapping and refreshes error_ratio.
        session.add(
            _event(
                principal,
                "file_upload",
                row.id,
                "file_upload.mapped",
                file_upload_id=row.id,
                data_space_id=data_space,
                fields=sorted(changes),
                status=row.status,
            )
        )
        await session.flush()
        return FileUploadView.model_validate(row, from_attributes=True)


async def _relayout(row: ingest.FileUpload, chosen: dict[str, Any], content: bytes) -> None:
    """The upload read again with the layout operations chosen (those not named keep their
    current choice); a column the person already edited keeps the edit when its header stays."""
    validation = dict(row.validation) if isinstance(row.validation, dict) else {}
    current = validation.get("layout") if isinstance(validation.get("layout"), dict) else {}
    kept = _layout_options(current.get("apply") if isinstance(current, dict) else None)
    options = {**kept, **{k: v for k, v in chosen.items() if v is not None}}
    analysis = _analyse_upload(content, row.file_name, row.sheet, options)
    edited = {
        c.get("header"): c
        for c in (row.column_map if isinstance(row.column_map, list) else [])
        if isinstance(c, dict)
    }
    row.column_map = [
        {
            **c,
            **{
                k: edited[c["header"]][k]
                for k in ("name", "type", "unit", "personal")
                if k in edited[c["header"]]
            },
        }
        if c["header"] in edited
        else c
        for c in analysis["column_map"]
    ]
    row.header_row = analysis["header_row"]
    validation.pop("layout", None)
    row.validation = {**validation, **analysis["validation"]}


@router.delete(
    "/v1/uploads/{id}",
    status_code=204,
    **endpoint("DELETE", "/v1/uploads/{id}", operation_id="deleteUpload"),
)
async def delete_upload(
    upload_id: IdPath,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> Response:
    """DF-19 (AUD-08): the upload is marked deleted and its raw file stays in da-ingest, which
    the bucket's object lock keeps until its retention ends; the dataset it made is disabled by
    worker-agent on file_upload.deleted."""
    async with transaction(ROLE, principal) as session:
        row = await _upload(session, upload_id, principal, data_space)
        row.deleted_at = _now()
        row.updated_by, row.updated_at = principal.user_id, _now()
        session.add(
            _event(
                principal,
                "file_upload",
                row.id,
                "file_upload.deleted",
                file_upload_id=row.id,
                data_space_id=data_space,
                object_key=row.object_key,
                target_dataset_id=row.target_dataset_id,
            )
        )
    return Response(status_code=204)


async def _commit_upload_impl(
    upload_id: IdPath,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    body: UploadCommit | None = None,
) -> DatasetView:
    body = body or UploadCommit()
    async with transaction(ROLE, principal) as session:
        row = await _upload(session, upload_id, principal, data_space)
        if row.status not in COMMITTABLE_UPLOAD:
            raise Problem(
                409, "invalid_state", f"The upload is {row.status}; it is written once analysed."
            )
        # error_ratio below is the check of the choices it records; one made before the check
        # stamped them (older uploads) is taken as is.
        checked = row.validation.get("inputs") if isinstance(row.validation, dict) else None
        if checked is not None and checked != upload_inputs(row):
            raise Problem(
                409,
                "invalid_state",
                "The upload is being checked again with its new mapping; write it once done.",
            )
        if row.error_ratio is not None and row.error_ratio > decimal.Decimal("0.05"):
            raise Problem(
                422,
                "business_rule_violated",
                "More than 5% of the upload rows are invalid; the file cannot be written.",
            )
        if body.column_map is not None:
            row.column_map = body.column_map
        expires_at = _now() + datetime.timedelta(days=UPLOAD_TABLE_DAYS)
        existing = None
        if row.target_dataset_id is not None:
            existing = await _dataset(session, row.target_dataset_id, principal, data_space)
            if existing is None:
                raise Problem(422, "validation_failed", "The target table no longer exists.")
        else:
            # A new manual table: catalog registers it under this id from file_upload.committed
            # (origin upload, authority level 3, BR-58), so the id is known now.
            row.target_dataset_id = uuid7()
        # UC-04-08 E2: more than 5% of rows in error refuses the write; the CHECK on file_upload
        # enforces it (422 business_rule_violated).
        row.status = "committed"
        row.updated_by, row.updated_at = principal.user_id, _now()
        await session.flush()
        session.add(
            _event(
                principal,
                "file_upload",
                row.id,
                "file_upload.committed",
                file_upload_id=row.id,
                data_space_id=data_space,
                target_dataset_id=row.target_dataset_id,
                new_table=existing is None,
                replace_mode=row.replace_mode,
                table_expires_at=expires_at,
                status=row.status,
            )
        )
    if existing is not None:
        return DatasetView(
            id=existing.id,
            data_space_id=existing.data_space_id,
            origin=existing.origin,
            registered=True,
            schema_name=existing.schema_name,
            table_name=existing.table_name,
            display_name=existing.display_name,
            scope=existing.scope,
            expires_at=existing.expires_at,
            current_version=existing.current_version,
            quality_state=existing.quality_state,
            enabled=existing.enabled,
        )
    return DatasetView(
        id=row.target_dataset_id,
        data_space_id=data_space,
        origin="upload",
        registered=False,
        display_name=row.file_name,
        expires_at=expires_at,
    )


# --- quality ------------------------------------------------------------------------------------


async def _rule(
    session: AsyncSession, rule_id: uuid.UUID, principal: Principal, data_space: uuid.UUID
) -> ingest.QualityRule:
    rule = ingest.QualityRule
    row = await session.scalar(
        select(rule)
        .where(
            rule.id == rule_id, rule.org_id == principal.org_id, rule.data_space_id == data_space
        )
        .with_for_update()
    )
    if row is None:
        raise Problem(404, "not_found", "Quality rule not found.")
    return row


RECENT_DAYS = 7


async def _rule_outcomes(
    session: AsyncSession, principal: Principal, rule_ids: list[uuid.UUID]
) -> tuple[dict[uuid.UUID, QualityRuleLastResult], dict[uuid.UUID, list[QualityRuleDay]]]:
    """The newest result of each rule and its checks per UTC day of the last week. A lateral
    LIMIT 1 per rule and a grouped count over at most a week, both on (rule_id, checked_at DESC):
    the screen read every result of the week, page after page, and called a rule last run before
    it "never run"."""
    if not rule_ids:
        return {}, {}
    rule, result = ingest.QualityRule, ingest.QualityResult
    newest = (
        select(result)
        .where(result.rule_id == rule.id, result.org_id == principal.org_id)
        .order_by(result.checked_at.desc(), result.id.desc())
        .limit(1)
        .lateral("newest")
    )
    last = aliased(result, newest)
    latest = {
        rule_id: QualityRuleLastResult.model_validate(row, from_attributes=True)
        for rule_id, row in (
            await session.execute(
                select(rule.id, last).join(last, true()).where(rule.id.in_(rule_ids))
            )
        ).all()
    }
    today = _now().date()
    start = datetime.datetime.combine(
        today - datetime.timedelta(days=RECENT_DAYS - 1), datetime.time(), datetime.UTC
    )
    # A literal zone, not a bound one: the select and the GROUP BY must be the same expression.
    day = cast(func.timezone(literal_column("'UTC'"), result.checked_at), Date)
    days: dict[uuid.UUID, list[QualityRuleDay]] = {}
    for rule_id, on, checks, failed in (
        await session.execute(
            select(
                result.rule_id,
                day,
                func.count(),
                func.count().filter(result.passed.is_(False)),
            )
            .where(
                result.rule_id.in_(rule_ids),
                result.org_id == principal.org_id,
                result.checked_at >= start,
            )
            .group_by(result.rule_id, day)
            .order_by(result.rule_id, day)
        )
    ).all():
        days.setdefault(rule_id, []).append(QualityRuleDay(day=on, checks=checks, failed=failed))
    return latest, days


@router.get(
    "/v1/quality-rules",
    response_model=Page[QualityRuleSummary],
    **endpoint("GET", "/v1/quality-rules", operation_id="listQualityRules"),
)
async def list_quality_rules(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: Annotated[PageRequest, Depends(page_request)],
    order: Annotated[
        Order,
        Depends(
            order_by(
                "created_at", "updated_at", "kind", "severity", "status", default="created_at desc"
            )
        ),
    ],
    dataset_id: uuid.UUID | None = None,
    severity: Severity | None = None,
    status: str | None = None,
) -> Page[QualityRuleSummary]:
    rule = ingest.QualityRule
    query = select(rule).where(rule.org_id == principal.org_id, rule.data_space_id == data_space)
    if dataset_id:
        query = query.where(rule.dataset_id == dataset_id)
    if severity:
        query = query.where(rule.severity == severity)
    if status:
        query = query.where(rule.status == status)
    query = keyset(
        query,
        columns={
            "created_at": rule.created_at,
            "updated_at": rule.updated_at,
            "kind": rule.kind,
            "severity": rule.severity,
            "status": rule.status,
        },
        tiebreak=rule.id,
        order=order,
        page=page,
    )
    async with transaction(ROLE, principal) as session:
        rows, token = next_page(list((await session.scalars(query)).all()), order=order, page=page)
        latest, days = await _rule_outcomes(session, principal, [r.id for r in rows])
    return Page(
        items=[
            QualityRuleSummary(
                **QualityRuleView.model_validate(r, from_attributes=True).model_dump(),
                last_result=latest.get(r.id),
                recent_days=days.get(r.id, []),
            )
            for r in rows
        ],
        next_page_token=token,
    )


def _check_rule(kind: str, column: str | None, params: dict[str, Any]) -> None:
    """DF-07: a rule's parameters make a check (libs/quality_vocab): `mostly` in (0, 1], a
    row_condition of columns compared with constants, the columns of a compound key, a regex that
    compiles. The seven older kinds keep accepting what they did."""
    try:
        quality_vocab.validate(kind, column, params)
    except quality_vocab.RuleInvalid as exc:
        raise Problem(
            422,
            "validation_failed",
            str(exc),
            errors=[FieldError(field="params", code="invalid", message=str(exc))],
        ) from exc


@router.post(
    "/v1/quality-rules",
    response_model=QualityRuleView,
    status_code=201,
    **endpoint("POST", "/v1/quality-rules", operation_id="createQualityRule"),
)
async def create_quality_rule(
    body: QualityRuleCreate, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> QualityRuleView:
    _check_rule(body.kind, body.column_name, body.params or {})
    async with transaction(ROLE, principal) as session:
        # UC-06-07 precondition: the table is in the catalog.
        if not await _dataset(session, body.dataset_id, principal, data_space):
            raise Problem(422, "validation_failed", "dataset_id is not a dataset here.")
        row = ingest.QualityRule(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=data_space,
            dataset_id=body.dataset_id,
            column_name=body.column_name,
            kind=body.kind,
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        if body.params is not None:
            row.params = body.params
        if body.severity is not None:
            row.severity = body.severity
        session.add(row)
        await session.flush()
        await session.refresh(row)
        # The data-quality agent runs it on the current data (step 2) and after every load.
        session.add(
            _event(
                principal,
                "quality_rule",
                row.id,
                "quality_rule.created",
                quality_rule_id=row.id,
                dataset_id=row.dataset_id,
                data_space_id=data_space,
                severity=row.severity,
                status=row.status,
            )
        )
        return QualityRuleView.model_validate(row, from_attributes=True)


@router.patch(
    "/v1/quality-rules/{id}",
    response_model=QualityRuleView,
    **endpoint("PATCH", "/v1/quality-rules/{id}", operation_id="updateQualityRule"),
)
async def update_quality_rule(
    body: QualityRulePatch,
    rule_id: IdPath,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> QualityRuleView:
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    async with transaction(ROLE, principal) as session:
        row = await _rule(session, rule_id, principal, data_space)
        if "params" in changes:
            _check_rule(row.kind, row.column_name, changes["params"])
        for field, value in changes.items():
            setattr(row, field, value)
        row.updated_by, row.updated_at = principal.user_id, _now()
        session.add(
            _event(
                principal,
                "quality_rule",
                row.id,
                "quality_rule.updated",
                quality_rule_id=row.id,
                dataset_id=row.dataset_id,
                data_space_id=data_space,
                fields=sorted(changes),
                severity=row.severity,
                status=row.status,
            )
        )
        await session.flush()
        return QualityRuleView.model_validate(row, from_attributes=True)


def _result_view(result: ingest.QualityResult, rule: ingest.QualityRule) -> QualityResultView:
    return QualityResultView(
        id=result.id,
        rule_id=result.rule_id,
        run_kind=result.run_kind,
        run_ref=result.run_ref,
        passed=result.passed,
        violations=result.violations,
        sample_ref=result.sample_ref,
        acknowledged_by=result.acknowledged_by,
        acknowledged_at=result.acknowledged_at,
        acknowledged_note=result.acknowledged_note,
        checked_at=result.checked_at,
        dataset_id=rule.dataset_id,
        severity=rule.severity,
        result=result.result,
    )


@router.get(
    "/v1/quality-results",
    response_model=Page[QualityResultView],
    **endpoint("GET", "/v1/quality-results", operation_id="listQualityResults"),
)
async def list_quality_results(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: Annotated[PageRequest, Depends(page_request)],
    dataset_id: uuid.UUID | None = None,
    passed: bool | None = None,
    from_: Annotated[datetime.datetime | None, Query(alias="from")] = None,
    to: datetime.datetime | None = None,
    rule_id: uuid.UUID | None = None,
) -> Page[QualityResultView]:
    result, rule = ingest.QualityResult, ingest.QualityRule
    query = (
        select(result, rule)
        .join(rule, rule.id == result.rule_id)
        .where(result.org_id == principal.org_id, rule.data_space_id == data_space)
    )
    if dataset_id:
        query = query.where(rule.dataset_id == dataset_id)
    if rule_id:
        query = query.where(result.rule_id == rule_id)
    if passed is not None:
        query = query.where(result.passed.is_(passed))
    if from_:
        query = query.where(result.checked_at >= from_)
    if to:
        query = query.where(result.checked_at < to)
    after = _after(page)
    if after:
        query = query.where(tuple_(result.checked_at, result.id) < after)
    query = query.order_by(result.checked_at.desc(), result.id.desc()).limit(page.page_size + 1)
    async with transaction(ROLE, principal) as session:
        rows, token = _cut(
            [(r[0], r[1]) for r in (await session.execute(query)).all()],
            page,
            lambda r: (r[0].checked_at, r[0].id),
        )
    return Page(items=[_result_view(res, rul) for res, rul in rows], next_page_token=token)


@router.post(
    "/v1/quality-results/{id}:acknowledge",
    response_model=QualityResultView,
    **endpoint(
        "POST", "/v1/quality-results/{id}:acknowledge", operation_id="acknowledgeQualityResult"
    ),
)
async def acknowledge_quality_result(
    body: Acknowledge, result_id: IdPath, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> QualityResultView:
    result, rule = ingest.QualityResult, ingest.QualityRule
    async with transaction(ROLE, principal) as session:
        found = (
            await session.execute(
                select(result, rule)
                .join(rule, rule.id == result.rule_id)
                .where(
                    result.id == result_id,
                    result.org_id == principal.org_id,
                    rule.data_space_id == data_space,
                )
                .with_for_update(of=result)
            )
        ).first()
        if found is None:
            raise Problem(404, "not_found", "Quality result not found.")
        res, rul = found[0], found[1]
        # BR-116: only a failed high-severity check blocks reports, so only it is acknowledged.
        if res.passed or rul.severity != "high":
            raise Problem(
                409, "invalid_state", "Only a failed high-severity check needs acknowledging."
            )
        if res.acknowledged_by is not None:
            raise Problem(409, "invalid_state", "The result is already acknowledged.")
        res.acknowledged_by = principal.user_id
        # BR-116: the reason to keep using the data is kept with the acknowledgement (12/10/2026);
        # the event carries ids only.
        res.acknowledged_at = _now()
        res.acknowledged_note = body.note.strip()
        session.add(
            _event(
                principal,
                "quality_result",
                res.id,
                "quality_result.acknowledged",
                quality_result_id=res.id,
                quality_rule_id=rul.id,
                dataset_id=rul.dataset_id,
                data_space_id=data_space,
                acknowledged_by=principal.user_id,
            )
        )
        await session.flush()
        return _result_view(res, rul)
