"""An organisation's hourly housekeeping of ingested data (schedules/targets.py, kind
housekeeping): what expires, and what is late.

* Dead-letter records past their expires_at (30 days by default, the job's dlq_retention_days)
  are deleted with their payloads, whatever their state; how many each job lost is logged and
  written as `dlq.expired` on ingest.outbox, the trail of what is gone (AC-04-07-04).
* A table uploaded by hand lives 90 days (expires_at, BR-105): its owner is told 7 days before;
  on the day it is disabled, out of the context layer and of every query; 30 days later it is
  deleted, as DELETE /v1/uploads/{id} deletes one (the raw file stays under the bucket's object
  lock) (AC-04-08-07).
* An ingest job past its freshness SLA (the job's, else its source's) puts its source in
  needs_fix saying since when the data has not been refreshed; back within it, the source is
  active again (BR-56, AC-04-06-06).
* A proposal still waiting past its expires_at (30 days, BR-29) is expired, its approval card
  closed, and the Data Space's steward (the team lead) told (AC-07-03-07).
* A request in the inbox past its due time is reminded to its assignee; still waiting an hour on,
  it goes to the Data Space's backup steward (hitl.reassigned). Nothing answers it in their
  place: what waits on it keeps waiting (AC-07-07-05). An agent's checkpoint keeps its own
  reminders and timeout (runs.py).
* A run its worker left behind is closed failed (WorkerInterrupted): an Ask turn's `running` run
  whose question is no longer open (the answer written, the trace not) or that started over an
  hour ago (its event dead, PL-02); an executor's run whose last run.status_changed is dead and
  that has no event still to come. A replayed event starts the turn again.

Every step runs again safely: a told owner is not told twice, a deleted record is gone.
"""

from __future__ import annotations

import datetime
import logging
import os
import uuid
from collections import Counter
from typing import Any

import aioboto3
from sqlalchemy import delete, func, select, update

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import agent, catalog, context, inbox, ingest, notify, org, qa
from services.worker_agent.semantic_review import marked
from services.worker_agent.uploads import store_config

logger = logging.getLogger(__name__)

INGEST_ROLE = "svc_ingest"
INBOX_ROLE = "svc_inbox"
WAITING = ("open", "evaluating", "pending_review")
CATALOG_ROLE = "svc_catalog"
NOTIFY_ROLE = "svc_notify"
DLQ_BUCKET = os.environ.get("INGEST_DLQ_BUCKET", "da-ingest")
REMIND_BEFORE = datetime.timedelta(days=7)
DELETE_AFTER = datetime.timedelta(days=30)
# How a source put in needs_fix for being late begins its reason: only such a reason is cleared
# when the data is fresh again, never one a person or a connection test wrote.
LATE = "Quá hạn độ mới"
REMIND = uuid.UUID("6f3c1a52-0d6e-4c7a-9a43-5e1b2c3d4e5f")
OVERDUE = uuid.UUID("0b1f6c39-6d1e-4d7e-8f62-1c3b9a7e2d40")
HAND_OVER_AFTER = datetime.timedelta(hours=1)
# Three times the longest turn (deep, 1200 s, agentic/budget.py).
TURN_ABANDONED_AFTER = datetime.timedelta(hours=1)


async def run(org_id: uuid.UUID, now: datetime.datetime | None = None) -> dict[str, int]:
    now = now or datetime.datetime.now(datetime.UTC)
    return {
        "dlq_deleted": await expire_dlq(org_id, now),
        **await expire_uploads(org_id, now),
        "late_sources": await check_freshness(org_id, now),
        "proposals_expired": await expire_proposals(org_id, now),
        **await overdue_requests(org_id, now),
        **await _expire_rules(org_id, now),
        **await abandoned_runs(org_id, now),
    }


async def _expire_rules(org_id: uuid.UUID, now: datetime.datetime) -> dict[str, int]:
    # UC-07-08 (AC-07-08-04): rules from decisions live 90 days (behavior_rules.expire).
    from services.worker_agent import behavior_rules

    return await behavior_rules.expire(org_id, now)


async def expire_dlq(org_id: uuid.UUID, now: datetime.datetime) -> int:
    d = ingest.DlqRecord
    async with scoped_session(INGEST_ROLE, org_id) as session:
        gone = (
            await session.execute(
                select(d.id, d.job_id, d.payload_ref).where(d.org_id == org_id, d.expires_at <= now)
            )
        ).all()
        if not gone:
            return 0
        await session.execute(delete(d).where(d.id.in_([g.id for g in gone])))
        per_job = Counter(g.job_id for g in gone)
        for job_id, count in per_job.items():
            # The lost records are counted where the job's other events are (AC-04-07-04).
            logger.info("housekeeping | job %s: %d dead-letter records expired", job_id, count)
            session.add(
                ingest.Outbox(
                    id=uuid.uuid4(),
                    org_id=org_id,
                    aggregate_type="ingestion_job",
                    aggregate_id=job_id,
                    event_type="dlq.expired",
                    payload={"job_id": str(job_id), "records": count, "at": now.isoformat()},
                )
            )
    await _remove_payloads([g.payload_ref for g in gone])
    return len(gone)


async def _remove_payloads(keys: list[str]) -> None:
    """The records' payloads; a failure leaves an object the bucket's lifecycle removes."""
    try:
        endpoint, access_key, secret_key = store_config()
        async with aioboto3.Session().client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
        ) as client:
            for start in range(0, len(keys), 1000):
                await client.delete_objects(
                    Bucket=DLQ_BUCKET,
                    Delete={"Objects": [{"Key": k} for k in keys[start : start + 1000]]},
                )
    except Exception:  # noqa: BLE001 - the records are gone either way; say so and go on
        logger.warning("housekeeping | %d dead-letter payloads not removed", len(keys))


async def expire_uploads(org_id: uuid.UUID, now: datetime.datetime) -> dict[str, int]:
    ds = catalog.Dataset
    reminded = hidden = deleted = 0
    async with scoped_session(CATALOG_ROLE, org_id) as session:
        rows = (
            await session.scalars(
                select(ds)
                .where(
                    ds.org_id == org_id,
                    ds.origin == "upload",
                    ds.deleted_at.is_(None),
                    ds.expires_at <= now + REMIND_BEFORE,
                )
                .with_for_update()
            )
        ).all()
        soon = []
        for row in rows:
            assert row.expires_at is not None  # the query asked for one
            if now >= row.expires_at + DELETE_AFTER:
                row.deleted_at, row.enabled, row.updated_at = now, False, now
                deleted += 1
            elif now >= row.expires_at:
                if row.enabled:
                    row.enabled, row.updated_at = False, now
                    hidden += 1
            else:
                soon.append(
                    (
                        row.id,
                        row.created_by,
                        row.data_space_id,
                        row.display_name or row.table_name,
                        row.expires_at,
                    )
                )
        gone = [row.id for row in rows if row.deleted_at == now]
    if gone:
        async with scoped_session(INGEST_ROLE, org_id) as session:
            for upload in (
                await session.scalars(
                    select(ingest.FileUpload).where(
                        ingest.FileUpload.target_dataset_id.in_(gone),
                        ingest.FileUpload.deleted_at.is_(None),
                    )
                )
            ).all():
                upload.deleted_at = now
    for dataset_id, owner, space, name, expires in soon:
        if owner is not None and await _tell_once(
            org_id,
            owner,
            space,
            uuid.uuid5(REMIND, str(dataset_id)),
            f"Bảng tải tay “{name}” sẽ bị ẩn ngày {expires:%d/%m/%Y}",
            "Sau ngày đó bảng không còn trong ngữ cảnh và truy vấn; 30 ngày sau bị xoá. Tải lại"
            " hoặc đưa vào nguồn chính thức nếu còn cần.",
        ):
            reminded += 1
    return {"uploads_reminded": reminded, "uploads_hidden": hidden, "uploads_deleted": deleted}


async def _tell_once(
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    space: uuid.UUID | None,
    ref: uuid.UUID,
    title: str,
    body: str,
) -> bool:
    async with scoped_session(NOTIFY_ROLE, org_id) as session:
        told = await session.scalar(
            select(notify.Notification.id).where(
                notify.Notification.source_ref == ref, notify.Notification.user_id == user_id
            )
        )
        if told is not None:
            return False
        session.add(
            notify.Notification(
                id=uuid7(),
                org_id=org_id,
                user_id=user_id,
                data_space_id=space,
                kind="system",
                title=title,
                body=body,
                source_ref=ref,
            )
        )
    return True


async def check_freshness(org_id: uuid.UUID, now: datetime.datetime) -> int:
    """Sources whose ingest jobs are past their freshness SLA: needs_fix, saying since when."""
    j, r = ingest.IngestionJob, ingest.JobRun
    async with scoped_session(INGEST_ROLE, org_id) as session:
        jobs = (
            await session.execute(
                select(
                    j.source_id,
                    j.name,
                    j.freshness_sla,
                    select(func.max(r.finished_at))
                    .where(r.job_id == j.id, r.status == "succeeded")
                    .scalar_subquery(),
                    j.created_at,
                ).where(j.org_id == org_id, j.status == "active", j.deleted_at.is_(None))
            )
        ).all()
    late: dict[uuid.UUID, str] = {}
    watched: set[uuid.UUID] = set()
    async with scoped_session(CATALOG_ROLE, org_id) as session:
        sources = {
            s.id: s
            for s in (
                await session.scalars(
                    select(catalog.Source)
                    .where(catalog.Source.id.in_({row[0] for row in jobs}))
                    .with_for_update()
                )
            ).all()
        }
        for source_id, name, job_sla, last_ok, created in jobs:
            source = sources.get(source_id)
            sla = job_sla or (source.freshness_sla if source is not None else None)
            if source is None or sla is None:
                continue
            watched.add(source_id)
            since = last_ok or created
            if now - since > sla:
                late.setdefault(
                    source_id,
                    f"{LATE}: job “{name}” nạp thành công lần cuối lúc {since:%H:%M %d/%m/%Y} (UTC),"
                    f" quá hạn {_hours(sla)}; câu trả lời dùng nguồn này ghi rõ dữ liệu tới lúc đó.",
                )
        for source_id in watched:
            source = sources[source_id]
            if source_id in late and source.status == "active":
                source.status, source.status_reason, source.updated_at = (
                    "needs_fix",
                    late[source_id],
                    now,
                )
            elif (
                source_id not in late
                and source.status == "needs_fix"
                and (source.status_reason or "").startswith(LATE)
            ):
                source.status, source.status_reason, source.updated_at = "active", None, now
    return len(late)


async def expire_proposals(org_id: uuid.UUID, now: datetime.datetime) -> int:
    """Proposals still waiting at their expires_at: expired, with the approval card that asked
    for them, and an entity's change waiting on one ends with it; each Data Space's steward is
    told, once per proposal."""
    p = inbox.Proposal
    async with scoped_session(INBOX_ROLE, org_id) as session:
        rows = (
            await session.scalars(
                select(p)
                .where(p.org_id == org_id, p.status.in_(WAITING), p.expires_at <= now)
                .with_for_update(skip_locked=True)
            )
        ).all()
        if not rows:
            return 0
        gone = [(row.id, row.title, row.data_space_id) for row in rows]
        entities = [
            (row.target_ref, row.id) for row in rows if row.kind == "entity" and row.target_ref
        ]
        for row in rows:
            row.status, row.updated_at = "expired", now
        for card in (
            await session.scalars(
                select(inbox.HitlRequest).where(
                    inbox.HitlRequest.kind == "approve_proposal",
                    inbox.HitlRequest.source_ref.in_([g[0] for g in gone]),
                    inbox.HitlRequest.status.in_(("open", "reassigned")),
                )
            )
        ).all():
            card.status, card.resolved_at, card.updated_at = "expired", now, now
    spaces = {space for _, _, space in gone if space is not None}
    async with scoped_session("svc_context", org_id) as session:
        for entity_id, pid in entities:
            await session.execute(
                update(context.SemanticEntity)
                .where(marked(entity_id, "proposal_id", pid))
                .values(pending_change=None)
            )
        stewards = dict(
            (
                await session.execute(
                    select(org.DataSpace.id, org.DataSpace.steward_id).where(
                        org.DataSpace.id.in_(spaces)
                    )
                )
            )
            .tuples()
            .all()
        )
    for proposal_id, title, space in gone:
        lead = stewards.get(space) if space is not None else None
        if lead is not None:
            await _tell_once(
                org_id,
                lead,
                space,
                proposal_id,
                f"Đề xuất “{title}” đã hết hạn sau 30 ngày chưa được duyệt",
                "Không ai quyết định trong 30 ngày nên đề xuất không còn hiệu lực; người đề xuất"
                " tạo lại nếu thay đổi vẫn cần.",
            )
    logger.info("housekeeping | %d proposals expired", len(gone))
    return len(gone)


async def overdue_requests(org_id: uuid.UUID, now: datetime.datetime) -> dict[str, int]:
    """Requests past their due time: their assignee reminded once, then, an hour on, the request
    handed to the Data Space's backup steward. Never answered in anyone's place."""
    h = inbox.HitlRequest
    async with scoped_session(INBOX_ROLE, org_id) as session:
        rows = (
            await session.scalars(
                select(h).where(
                    h.org_id == org_id,
                    h.status.in_(("open", "reassigned")),
                    h.due_at <= now,
                    h.kind != "checkpoint",
                    h.assignee_id.is_not(None),
                )
            )
        ).all()
        due = [(r.id, r.title, r.assignee_id, r.data_space_id, r.due_at) for r in rows]
    reminded = handed = 0
    for request_id, title, assignee, space, due_at in due:
        assert assignee is not None and due_at is not None  # the query asked for both
        if await _tell_once(
            org_id,
            assignee,
            space,
            uuid.uuid5(OVERDUE, str(request_id)),
            f"Nhắc: “{title}” đã quá hạn trả lời",
            "Yêu cầu chờ bạn đã quá hạn; nếu chưa trả lời sau 1 giờ, yêu cầu được chuyển"
            " cho người phụ trách dự phòng.",
        ):
            reminded += 1
            continue
        if now < due_at + HAND_OVER_AFTER or space is None:
            continue
        async with scoped_session("svc_context", org_id) as session:
            backup = await session.scalar(
                select(org.DataSpace.backup_steward_id).where(org.DataSpace.id == space)
            )
        if backup is None or backup == assignee:
            continue
        async with scoped_session(INBOX_ROLE, org_id) as session:
            row = await session.get(h, request_id, with_for_update=True)
            if (
                row is None
                or row.status not in ("open", "reassigned")
                or row.assignee_id != assignee
            ):
                continue
            context = dict(row.context or {})
            if str(backup) in {str(x) for x in context.get("excluded_approver_ids") or []}:
                continue
            context["handed_over_from"] = str(assignee)
            row.status, row.assignee_id, row.context, row.updated_at = (
                "reassigned",
                backup,
                context,
                now,
            )
            session.add(
                inbox.Outbox(
                    id=uuid7(),
                    org_id=org_id,
                    aggregate_type="hitl_request",
                    aggregate_id=request_id,
                    event_type="hitl.reassigned",
                    payload={
                        "hitl_request_id": str(request_id),
                        "data_space_id": str(space),
                        "status": "reassigned",
                        "assignee_id": str(backup),
                        "reason": "overdue",
                    },
                )
            )
        handed += 1
    return {"requests_reminded": reminded, "requests_handed_over": handed}


async def abandoned_runs(org_id: uuid.UUID, now: datetime.datetime) -> dict[str, int]:
    from services.worker_agent import background_tasks, runs, turn_trace

    run, o = agent.AgentRun, agent.Outbox
    async with scoped_session(turn_trace.AGENT_ROLE, org_id) as session:
        turns = (
            await session.execute(
                select(run.id, run.trigger_ref, run.started_at).where(
                    run.org_id == org_id,
                    run.status == "running",
                    run.trigger_ref.like("question:%"),
                )
            )
        ).all()
    asked = {row.id: _question_of(row.trigger_ref) for row in turns}
    async with scoped_session(turn_trace.QA_ROLE, org_id) as session:
        still_open = set(
            await session.scalars(
                select(qa.Question.id).where(
                    qa.Question.id.in_({q for q in asked.values() if q is not None}),
                    qa.Question.status.in_(turn_trace.OPEN),
                )
            )
        )
    left = [
        row.id
        for row in turns
        if asked[row.id] not in still_open or row.started_at < now - TURN_ABANDONED_AFTER
    ]
    last_event_dead = (
        select(o.dead_at)
        .where(o.aggregate_id == run.id, o.event_type == runs.EVENT_TYPE)
        .order_by(o.created_at.desc(), o.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    still_to_come = select(o.id).where(
        o.aggregate_id == run.id, o.published_at.is_(None), o.dead_at.is_(None)
    )
    async with scoped_session(turn_trace.AGENT_ROLE, org_id) as session:
        closed = 0
        if left:
            result: Any = await session.execute(turn_trace.interrupted(now, run.id.in_(left)))
            closed = result.rowcount
        stranded = (
            await session.scalars(
                select(run)
                .where(
                    run.org_id == org_id,
                    run.status.in_(("queued", "planning", "running")),
                    last_event_dead.is_not(None),
                    ~still_to_come.exists(),
                )
                .with_for_update(skip_locked=True)
            )
        ).all()
        for row in stranded:
            previous = row.status
            for name, value in turn_trace.INTERRUPTED.items():
                setattr(row, name, value)
            row.finished_at = now
            session.add(runs.status_event(row, previous))
    for row in stranded:
        await background_tasks.finished(org_id, row.id)
    return {
        "turns_abandoned": closed,
        "runs_abandoned": len(stranded),
    }


def _question_of(trigger_ref: str | None) -> uuid.UUID | None:
    try:
        return uuid.UUID((trigger_ref or "").removeprefix("question:"))
    except ValueError:
        return None


def _hours(sla: datetime.timedelta) -> str:
    hours = sla.total_seconds() / 3600
    return f"{hours:g} giờ" if hours < 48 else f"{hours / 24:g} ngày"
