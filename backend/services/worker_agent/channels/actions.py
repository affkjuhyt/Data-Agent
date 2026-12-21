"""A decision taken on a card outside the app (UC-08-06 steps 4 and 5, AC-08-06-05).

The api's channel callback checks the card, its sender and what may be decided outside the app,
marks the delivery acted and writes `channel_delivery.acted` (notify.outbox). Here:
* the request is resolved for the linked person, as the inbox resolves it, with the channel in its
  response. hitl.resolved follows on inbox.outbox, so what waited on the request goes on;
* the card's other copies are marked handled (expired), so nobody decides it twice;
* audit_log gets a row naming the channel (audit.requested), as every decision in the app does.
"""

from __future__ import annotations

import datetime
import logging
import uuid

from sqlalchemy import select, update

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import inbox, notify
from libs.dataagent_db.outbox_relay import Event, Handler

logger = logging.getLogger(__name__)

ACTED = "channel_delivery.acted"
PENDING = ("open", "reassigned")
# The api's inbox mapping of a decision to the request's status (inbox/routes.py HITL_STATUS).
STATUS = {"answer": "answered", "approve": "approved", "reject": "rejected"}


async def acted(event: Event) -> None:
    p = event.payload
    request_id = uuid.UUID(str(p["hitl_request_id"]))
    user = uuid.UUID(str(p["user_id"]))
    delivery = uuid.UUID(str(p["delivery_id"]))
    channel, decision, option = str(p.get("channel")), str(p.get("decision")), p.get("option")
    status = STATUS.get(decision)
    now = datetime.datetime.now(datetime.UTC)
    async with scoped_session("svc_inbox", event.org_id, user) as session:
        row = await session.scalar(
            select(inbox.HitlRequest).where(inbox.HitlRequest.id == request_id).with_for_update()
        )
        if row is None or status is None or row.status not in PENDING:
            return
        before = row.status
        row.status, row.resolved_by, row.resolved_at = status, user, now
        row.response = {"decision": decision, "option": option, "channel": channel}
        row.updated_by, row.updated_at = user, now
        session.add(
            inbox.Outbox(
                id=uuid7(),
                org_id=event.org_id,
                aggregate_type="hitl_request",
                aggregate_id=row.id,
                event_type="hitl.resolved",
                payload={
                    "hitl_request_id": str(row.id),
                    "data_space_id": str(row.data_space_id) if row.data_space_id else None,
                    "kind": row.kind,
                    "status": row.status,
                    "decision": decision,
                    "option": option,
                    "remember_as_rule": False,
                    "source_service": row.source_service,
                    "source_ref": str(row.source_ref) if row.source_ref else None,
                    "resolved_by": str(user),
                    "channel": channel,
                },
            )
        )
        session.add(
            inbox.Outbox(
                id=uuid7(),
                org_id=event.org_id,
                aggregate_type="hitl_request",
                aggregate_id=row.id,
                event_type="audit.requested",
                payload={
                    "action": "hitl.resolve",
                    "object_kind": "hitl_request",
                    "object_id": str(row.id),
                    "actor_id": str(user),
                    "client_id": None,
                    "before": {"status": before},
                    "after": {
                        "status": row.status,
                        "decision": decision,
                        "option": option,
                        "channel": channel,
                    },
                },
            )
        )
    async with scoped_session("svc_notify", event.org_id, user) as session:
        await session.execute(
            update(notify.ChannelDelivery)
            .where(
                notify.ChannelDelivery.hitl_request_id == request_id,
                notify.ChannelDelivery.id != delivery,
                notify.ChannelDelivery.status.in_(("queued", "sent", "delivered")),
            )
            .values(status="expired")
        )
    logger.info("hitl %s %s on %s by %s", request_id, status, channel, user)


HANDLERS: dict[str, Handler] = {ACTED: acted}
