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

from libs.dataagent_db.models import org as org_models
from libs.dataagent_db.models import qa
from libs.dataagent_db.policies import PolicyInForce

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


async def restricted(session: AsyncSession, data_space: uuid.UUID, user_id: uuid.UUID) -> bool:
    """Whether an active access policy of the Data Space is aimed at this person (by name, role or
    group, for what a person reads): they may not see every figure an answer there can hold. A
    policy aimed at everyone does not count, since no one in the space sees more than they do."""
    policies = (
        await session.scalars(
            select(PolicyInForce.applies_to).where(
                PolicyInForce.data_space_id == data_space,
                PolicyInForce.status == "active",
            )
        )
    ).all()
    if not policies:
        return False
    roles = {
        str(r)
        for r in (
            await session.scalars(
                select(org_models.UserRole.role_id).where(org_models.UserRole.user_id == user_id)
            )
        ).all()
    }
    roles |= {
        str(r)
        for r in (
            await session.scalars(
                select(org_models.DataSpaceMember.role_id).where(
                    org_models.DataSpaceMember.data_space_id == data_space,
                    org_models.DataSpaceMember.principal_type == "user",
                    org_models.DataSpaceMember.principal_id == user_id,
                )
            )
        ).all()
    }
    groups = {
        str(g)
        for g in (
            await session.scalars(
                select(org_models.UserGroupMember.group_id).where(
                    org_models.UserGroupMember.user_id == user_id
                )
            )
        ).all()
    }
    for raw in policies:
        applies = raw if isinstance(raw, dict) else {}
        actors = {str(a) for a in applies.get("actors", [])}
        if actors and "person" not in actors:
            continue
        if (
            str(user_id) in {str(u) for u in applies.get("user_ids", [])}
            or roles & {str(r) for r in applies.get("role_ids", [])}
            or groups & {str(g) for g in applies.get("group_ids", [])}
        ):
            return True
    return False
