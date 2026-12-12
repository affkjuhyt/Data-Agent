"""An ingest job that keeps failing (UC-04-09 E1, AC-04-09-03; UC-04-06 E2, AC-04-06-04): the
`job.failed` handler.

worker-ingest writes job.failed on the third failure in a row of a job (never on the first two)
and again when a transient failure's retries (5, 15 and 60 minutes after it) ran out. Here:

* the source the job reads goes to needs_fix, its status_reason saying what failed and how to fix
  it (the source list shows "Cần sửa" with that sentence);
* the source's owner (who registered it, else the Data Space's steward, else whoever made the
  job) gets a high-priority alert in the app, which their notification settings also send to
  Teams, email or the phone; it holds no data, only the job, the count and what to do.

Redelivered, nothing is told twice: the alert names the event it answers (source_ref).
"""

from __future__ import annotations

import datetime
import logging
import uuid

from sqlalchemy import select

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import catalog, ingest, notify, org
from services.worker_agent.events import Event, Handler

logger = logging.getLogger(__name__)

EVENT_TYPE = "job.failed"
# What to do about each kind of failure (worker_ingest.worker.failure_kind).
FIX = {
    "transient": "nguồn không phản hồi hoặc mất kết nối; kiểm tra mạng, máy chủ nguồn và tài khoản"
    " kết nối, rồi bấm Chạy lại",
    "config": "cấu hình kết nối không dùng được (bí mật OpenBao, TLS, tên bảng hoặc cột); sửa"
    " trong trang nguồn rồi Kiểm tra lại",
    "system": "lỗi phía nền tảng; báo quản trị viên kèm mã job",
}


async def job_failed(event: Event) -> None:
    p = event.payload
    org_id = event.org_id
    job_id = uuid.UUID(str(p["job_id"]))
    source_id = uuid.UUID(str(p["source_id"]))
    failures = int(p.get("consecutive_failures") or 0)
    kind = str(p.get("failure_kind") or "system")
    exhausted = bool(p.get("retries_exhausted"))
    fix = FIX.get(kind, FIX["system"])

    async with scoped_session("svc_ingest", org_id) as session:
        job = await session.get(ingest.IngestionJob, job_id)
    if job is None:
        return
    what = (
        f"Job “{job.name}” đã thử lại 3 lần (sau 5, 15 và 60 phút) vẫn lỗi"
        if exhausted
        else f"Job “{job.name}” lỗi {failures} lần liên tiếp"
    )
    reason = f"{what}: {fix}."
    async with scoped_session("svc_catalog", org_id) as session:
        source = await session.get(catalog.Source, source_id, with_for_update=True)
        if source is None or source.deleted_at is not None:
            return
        if source.status in ("active", "needs_fix"):
            source.status, source.status_reason = "needs_fix", reason[:500]
            source.updated_at = datetime.datetime.now(datetime.UTC)
        owner = source.created_by
        space = source.data_space_id
    if owner is None:
        async with scoped_session("svc_context", org_id) as session:
            owner = await session.scalar(
                select(org.DataSpace.steward_id).where(org.DataSpace.id == space)
            )
    owner = owner or job.created_by
    if owner is None:
        logger.warning("job %s failed %d times; no one to tell", job_id, failures)
        return
    async with scoped_session("svc_notify", org_id) as session:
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
                org_id=org_id,
                user_id=owner,
                data_space_id=space,
                kind="alert",
                priority="high",
                title=what,
                body=f"Cách sửa: {fix}.",
                link=f"/data/sources/{source_id}",
                source_ref=event.event_id,
            )
        )
    logger.info("worker-agent | job %s failed %d times: owner told", job_id, failures)


HANDLERS: dict[str, Handler] = {EVENT_TYPE: job_failed}
