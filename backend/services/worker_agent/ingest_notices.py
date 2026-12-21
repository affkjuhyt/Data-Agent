"""What the owner of an ingestion job's source is told (UC-04-09 E1, AC-04-09-03; UC-04-06 E2,
AC-04-06-04): the `job.failed` and `job.columns_added` handlers.

worker-ingest writes job.failed on the third failure in a row of a job (never on the first two)
and again when a transient failure's retries (5, 15 and 60 minutes after it) ran out: the source
goes to needs_fix, its status_reason saying what failed and how to fix it, and its owner gets a
high-priority alert. It writes job.columns_added when a job set to continue_and_notify took new
source columns: its owner gets an alert of normal priority naming them.

The owner is libs/dataagent_db/owners.source_owner's. An alert holds no data, only the job, the
columns or the count and what to do; the owner's notification settings also send it to Teams,
email or the phone. Redelivered, nothing is told twice: the alert names the event it answers
(source_ref).
"""

from __future__ import annotations

import datetime
import logging
import uuid

from sqlalchemy import select

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import catalog, ingest, notify
from libs.dataagent_db.outbox_relay import Event, Handler
from libs.dataagent_db.owners import source_owner

logger = logging.getLogger(__name__)

EVENT_TYPE = "job.failed"
COLUMNS_ADDED = "job.columns_added"
# What to do about each kind of failure (worker_ingest.worker.failure_kind).
FIX = {
    "transient": "nguồn không phản hồi hoặc mất kết nối; kiểm tra mạng, máy chủ nguồn và tài khoản"
    " kết nối, rồi bấm Chạy lại",
    "config": "cấu hình kết nối không dùng được (bí mật OpenBao, TLS, tên bảng hoặc cột); sửa"
    " trong trang nguồn rồi Kiểm tra lại",
    "system": "lỗi phía nền tảng; báo quản trị viên kèm mã job",
}


async def _job(org_id: uuid.UUID, job_id: uuid.UUID) -> ingest.IngestionJob | None:
    async with scoped_session("svc_ingest", org_id) as session:
        return await session.get(ingest.IngestionJob, job_id)


async def _tell(
    event: Event,
    owner: uuid.UUID | None,
    space: uuid.UUID | None,
    source_id: uuid.UUID,
    *,
    priority: str,
    title: str,
    body: str,
) -> None:
    if owner is None:
        logger.warning("worker-agent | %s %s: no one to tell", event.event_type, event.event_id)
        return
    async with scoped_session("svc_notify", event.org_id) as session:
        told = await session.scalar(
            select(notify.Notification.id).where(
                notify.Notification.source_ref == event.event_id,
                notify.Notification.user_id == owner,
            )
        )
        if told is not None:
            return
        session.add(
            notify.Notification(
                id=uuid7(),
                org_id=event.org_id,
                user_id=owner,
                data_space_id=space,
                kind="alert",
                priority=priority,
                title=title,
                body=body,
                link=f"/data/source/{source_id}",
                source_ref=event.event_id,
            )
        )


async def job_failed(event: Event) -> None:
    p = event.payload
    source_id = uuid.UUID(str(p["source_id"]))
    failures = int(p.get("consecutive_failures") or 0)
    fix = FIX.get(str(p.get("failure_kind") or "system"), FIX["system"])
    job = await _job(event.org_id, uuid.UUID(str(p["job_id"])))
    if job is None:
        return
    what = (
        f"Job “{job.name}” đã thử lại 3 lần (sau 5, 15 và 60 phút) vẫn lỗi"
        if p.get("retries_exhausted")
        else f"Job “{job.name}” lỗi {failures} lần liên tiếp"
    )
    async with scoped_session("svc_catalog", event.org_id) as session:
        source = await session.get(catalog.Source, source_id, with_for_update=True)
        if source is None or source.deleted_at is not None:
            return
        if source.status in ("active", "needs_fix"):
            source.status, source.status_reason = "needs_fix", f"{what}: {fix}."[:500]
            source.updated_at = datetime.datetime.now(datetime.UTC)
        owner = await source_owner(session, source, job.created_by)
        space = source.data_space_id
    await _tell(
        event, owner, space, source_id, priority="high", title=what, body=f"Cách sửa: {fix}."
    )


async def columns_added(event: Event) -> None:
    p = event.payload
    source_id = uuid.UUID(str(p["source_id"]))
    job = await _job(event.org_id, uuid.UUID(str(p["job_id"])))
    if job is None:
        return
    async with scoped_session("svc_catalog", event.org_id) as session:
        source = await session.get(catalog.Source, source_id)
        if source is None or source.deleted_at is not None:
            return
        owner = await source_owner(session, source, job.created_by)
    await _tell(
        event,
        owner,
        source.data_space_id,
        source_id,
        priority="normal",
        title=f"Job “{job.name}”: nguồn thêm cột {', '.join(p['columns'])}; đã nạp tiếp",
        body="Cột mới có giá trị từ lượt này, dòng cũ để trống. Xem lại mô tả cột và các chỉ số"
        " dùng bảng này.",
    )


HANDLERS: dict[str, Handler] = {EVENT_TYPE: job_failed, COLUMNS_ADDED: columns_added}
