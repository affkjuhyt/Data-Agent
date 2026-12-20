"""Which answers are under review ("đang kiểm tra", UC-01-05): reported wrong, or turned down by
DOWN_VOTES_FOR_REVIEW people within DOWN_VOTE_WINDOW, and not decided yet.

A report wrong is under review while it is open or in review. The thumbs-down that reaches the
threshold opens the review and is put in review itself (routes.create_feedback); the answer is
under review until that vote is decided. Everyone who reads the answer sees the label, in the
session and a report built on it too, and a report built on one is not published (AC-01-05-01,
AC-01-05-07).
"""

from __future__ import annotations

import datetime
import uuid
from collections.abc import Iterable

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db.models import qa

DOWN_VOTES_FOR_REVIEW = 3
DOWN_VOTE_WINDOW = datetime.timedelta(days=7)


async def under_review(session: AsyncSession, answer_ids: Iterable[uuid.UUID]) -> set[uuid.UUID]:
    ids = set(answer_ids)
    if not ids:
        return set()
    rows = await session.scalars(
        select(qa.Feedback.answer_id)
        .where(
            qa.Feedback.answer_id.in_(ids),
            or_(
                and_(qa.Feedback.rating == "wrong", qa.Feedback.status.in_(("open", "in_review"))),
                and_(qa.Feedback.rating == "down", qa.Feedback.status == "in_review"),
            ),
        )
        .distinct()
    )
    return set(rows)
