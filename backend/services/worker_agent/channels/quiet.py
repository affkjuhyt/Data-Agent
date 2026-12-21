"""Quiet hours (UC-08-07, BR-127, AC-08-07-04).

A person's preference for a kind of notification may name quiet hours, `{"from": "22:00",
"to": "06:00"}`, read where the organisation is. A card due on an external channel inside them
is held until they end. The notification is in the app at once, and only the channel copy waits.
A high-risk request is the exception: it goes now, since its deadline may fall inside the quiet
hours.

The hold is a notify.outbox row (`channel.held`) due when the quiet hours end (next_attempt_at),
so a worker restarted in the night still sends it in the morning.
"""

from __future__ import annotations

import datetime
import logging
import uuid
from typing import Any

from libs import clock
from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import notify
from libs.dataagent_db.outbox_relay import Event, Handler
from services.worker_agent.channels.cards import Message

logger = logging.getLogger(__name__)

HELD = "channel.held"


def _at(text: Any) -> datetime.time | None:
    try:
        hours, minutes = str(text).split(":", 1)
        return datetime.time(int(hours), int(minutes))
    except (ValueError, TypeError):
        return None


def quiet_until(quiet: Any, now: datetime.datetime) -> datetime.datetime | None:
    """When the quiet hours `now` falls in end (in now's zone); None outside them."""
    if not isinstance(quiet, dict):
        return None
    start, end = _at(quiet.get("from")), _at(quiet.get("to"))
    if start is None or end is None or start == end:
        return None
    t = now.timetz().replace(tzinfo=None)
    overnight = start > end
    inside = (t >= start or t < end) if overnight else (start <= t < end)
    if not inside:
        return None
    day = now.date() if t < end else now.date() + datetime.timedelta(days=1)
    return datetime.datetime.combine(day, end, tzinfo=now.tzinfo)


def urgent(kind: str, risk: str | None) -> bool:
    """A high-risk request goes out whatever the hour."""
    return kind == "hitl" and risk == "high"


async def held_until(
    org_id: uuid.UUID, quiet: Any, kind: str, risk: str | None = None
) -> datetime.datetime | None:
    """When the card may go out, if it must wait; None to send now."""
    if quiet is None or urgent(kind, risk):
        return None
    async with scoped_session("svc_notify", org_id) as session:
        zone = await clock.org_zone(session, org_id)
    return quiet_until(quiet, datetime.datetime.now(zone))


async def hold(
    org_id: uuid.UUID,
    user: uuid.UUID,
    wanted: list[str],
    card: Message,
    until: datetime.datetime,
    *,
    notification_id: uuid.UUID | None,
    hitl_request_id: uuid.UUID | None,
) -> None:
    async with scoped_session("svc_notify", org_id, user) as session:
        session.add(
            notify.Outbox(
                id=uuid7(),
                org_id=org_id,
                aggregate_type="notification",
                aggregate_id=notification_id or hitl_request_id or user,
                event_type=HELD,
                payload={
                    "user_id": str(user),
                    "wanted": wanted,
                    "card": {
                        "subject": card.subject,
                        "title": card.title,
                        "text": card.text,
                        "link": card.link,
                    },
                    "notification_id": str(notification_id) if notification_id else None,
                    "hitl_request_id": str(hitl_request_id) if hitl_request_id else None,
                    "until": until.isoformat(),
                },
                next_attempt_at=until.astimezone(datetime.UTC),
            )
        )
    logger.info("card for %s held until %s (quiet hours)", user, until.isoformat())


async def on_held(event: Event) -> None:
    """The quiet hours ended: the held card goes on the channels it was for."""
    from services.worker_agent.channels import gateway

    p = event.payload
    user = uuid.UUID(str(p["user_id"]))
    card = Message(**p["card"])
    await gateway.deliver(
        event.org_id,
        user,
        list(p.get("wanted") or []),
        await gateway.bindings(event.org_id, user),
        card,
        notification_id=uuid.UUID(p["notification_id"]) if p.get("notification_id") else None,
        hitl_request_id=uuid.UUID(p["hitl_request_id"]) if p.get("hitl_request_id") else None,
    )


HANDLERS: dict[str, Handler] = {HELD: on_held}
