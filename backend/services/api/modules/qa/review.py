"""Which answers are under review ("đang kiểm tra", UC-01-05): reported wrong, or turned down by
DOWN_VOTES_FOR_REVIEW people within DOWN_VOTE_WINDOW, and not decided yet.

A report wrong is under review while it is open or in review. Thumbs-down open one review
together; it is over once one of them is decided (confirmed or rejected), as the reviewer decides
the triggering one. Everyone who reads the answer sees the label, in the session and a report
built on it too, and a report built on one is not published (AC-01-05-01, AC-01-05-07).
"""

from __future__ import annotations

import datetime
import uuid
from collections import defaultdict
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db.models import qa

DOWN_VOTES_FOR_REVIEW = 3
DOWN_VOTE_WINDOW = datetime.timedelta(days=7)
_UNDECIDED = ("open", "in_review")


async def under_review(session: AsyncSession, answer_ids: Iterable[uuid.UUID]) -> set[uuid.UUID]:
    ids = set(answer_ids)
    if not ids:
        return set()
    rows = (
        await session.execute(
            select(
                qa.Feedback.answer_id,
                qa.Feedback.user_id,
                qa.Feedback.rating,
                qa.Feedback.status,
                qa.Feedback.created_at,
            ).where(
                qa.Feedback.answer_id.in_(ids),
                qa.Feedback.rating.in_(("wrong", "down")),
                # A changed mind is neither a vote nor a decision.
                qa.Feedback.status != "superseded",
            )
        )
    ).all()
    since = datetime.datetime.now(datetime.UTC) - DOWN_VOTE_WINDOW
    found: set[uuid.UUID] = set()
    voters: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    decided_down: set[uuid.UUID] = set()
    for answer_id, user_id, rating, status, created_at in rows:
        if rating == "wrong" and status in _UNDECIDED:
            found.add(answer_id)
        elif rating == "down":
            if status not in _UNDECIDED:
                decided_down.add(answer_id)
            elif created_at > since:
                voters[answer_id].add(user_id)
    found |= {
        a
        for a, who in voters.items()
        if len(who) >= DOWN_VOTES_FOR_REVIEW and a not in decided_down
    }
    return found
