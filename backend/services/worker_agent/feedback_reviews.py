"""A reported answer's review, decided in the inbox or on the feedback itself (UC-01-05).

POST /v1/answers/{id}/feedback opens a `data_review` request for the Data Space's steward (or a
data admin when the steward may not read all of it, AC-01-05-05). Deciding it in the inbox comes
back here as `hitl.resolved` (resolutions.ROUTES): approved confirms the report, rejected rejects
it with the reviewer's note, as PATCH /v1/feedback/{id} would, and the same feedback.confirmed /
feedback.rejected event is written to qa.outbox. A report already decided on the feedback is not
touched again.

feedback.confirmed / feedback.rejected, from either path, tell the reporter in the app
(AC-01-05-02): a title and nothing of the data (BR-68).
"""

from __future__ import annotations

import datetime
import logging
import uuid

from sqlalchemy import select

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import inbox, notify, qa
from libs.dataagent_db.outbox_relay import Event, Handler

logger = logging.getLogger(__name__)

ROLE = "svc_qa"
INBOX_ROLE = "svc_inbox"
NOTIFY_ROLE = "svc_notify"
CONFIRMED = "feedback.confirmed"
REJECTED = "feedback.rejected"
_DECIDABLE = ("open", "in_review")
_TOLD = {
    CONFIRMED: "Báo sai của bạn đã được xác nhận",
    REJECTED: "Báo sai của bạn không được chấp nhận",
}


async def decided(event: Event) -> None:
    """hitl.resolved of a `data_review` the qa module opened."""
    p = event.payload
    feedback_id = uuid.UUID(str(p["source_ref"]))
    status = {"approved": "confirmed", "rejected": "rejected"}.get(str(p.get("status")))
    reviewer = uuid.UUID(str(p["resolved_by"])) if p.get("resolved_by") else None
    if status is None or reviewer is None:
        # Answered, sent back or reassigned: the report waits for a decision.
        return
    # The reviewer's note stays on the request: free text does not travel on the event.
    async with scoped_session(INBOX_ROLE, event.org_id) as session:
        request = await session.get(inbox.HitlRequest, uuid.UUID(str(p["hitl_request_id"])))
    response = (
        request.response if request is not None and isinstance(request.response, dict) else {}
    )
    note = str(response.get("note") or "").strip()
    async with scoped_session(ROLE, event.org_id, reviewer) as session:
        feedback = await session.scalar(
            select(qa.Feedback).where(qa.Feedback.id == feedback_id).with_for_update()
        )
        if feedback is None or feedback.status not in _DECIDABLE:
            return
        now = datetime.datetime.now(datetime.UTC)
        feedback.status = status
        feedback.reviewer_id, feedback.decided_at = reviewer, now
        if note:
            feedback.reason = note
        feedback.updated_by, feedback.updated_at = reviewer, now
        session.add(
            qa.Outbox(
                id=uuid7(),
                org_id=event.org_id,
                aggregate_type="feedback",
                aggregate_id=feedback.id,
                event_type=CONFIRMED if status == "confirmed" else REJECTED,
                payload={
                    "feedback_id": str(feedback.id),
                    "answer_id": str(feedback.answer_id),
                    "data_space_id": p.get("data_space_id"),
                    "reporter_id": str(feedback.user_id),
                    "reviewer_id": str(reviewer),
                    "status": status,
                },
            )
        )
    logger.info("worker-agent | feedback %s %s in the inbox", feedback_id, status)


async def tell_reporter(event: Event) -> None:
    p = event.payload
    reporter = uuid.UUID(str(p["reporter_id"]))
    feedback_id = uuid.UUID(str(p["feedback_id"]))
    async with scoped_session(NOTIFY_ROLE, event.org_id, reporter) as session:
        told = await session.scalar(
            select(notify.Notification.id).where(
                notify.Notification.source_ref == feedback_id,
                notify.Notification.user_id == reporter,
            )
        )
        if told is not None:
            return
        session.add(
            notify.Notification(
                id=uuid7(),
                org_id=event.org_id,
                user_id=reporter,
                data_space_id=uuid.UUID(str(p["data_space_id"]))
                if p.get("data_space_id")
                else None,
                kind="task_done",
                title=_TOLD[event.event_type],
                source_ref=feedback_id,
            )
        )


HANDLERS: dict[str, Handler] = {CONFIRMED: tell_reporter, REJECTED: tell_reporter}
