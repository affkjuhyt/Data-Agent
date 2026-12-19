"""The same correction of a plan, made by several people, proposed to the Data Space (AC-01-03-05).

A person who edits the chips of a plan (UC-01-03, PATCH /v1/questions/{id}/plan) says how the
question should have been read. One person may be wrong; three different people correcting the
same question to the same chips within 30 days say the Data Space lacks something (a synonym, an
example), and that goes to its steward rather than waiting for a fourth. Two never do.

What is proposed is an example question: the question as asked, with the SQL the corrected
reading ran (query_run.sql_generated: as compiled, before any asker's row policy was bound in), a
draft context.example_query (origin agent_suggested). example_query.created hands it to the
checker (semantic_review.example_changed), which runs it and opens the proposal in the inbox; a
person decides (invariant 5). A question the Data Space already has an example for, active or on
its way, is not proposed twice.

The agent's own plans carry no chips, so "the same correction" is the same question (trimmed,
case folded) edited to the same chips, whatever each person read before.
"""

from __future__ import annotations

import datetime
import json
import uuid
from typing import Any

from sqlalchemy import func, select

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import context, qa
from libs.dataagent_db.models import query as q

ROLE = "svc_context"
QUERY_ROLE = "svc_query"
PEOPLE = 3
WINDOW = datetime.timedelta(days=30)
_OPEN = ("draft", "pending_review", "active")
# What a chip says; the rest is who set it and how it is shown (api _stamp_chips).
_READING = ("kind", "value")


def reading(chips: Any) -> tuple[str, ...]:
    """The chips as the reading they ask for, in an order that does not matter."""
    if not isinstance(chips, list):
        return ()
    return tuple(
        sorted(
            json.dumps({k: c.get(k) for k in _READING}, sort_keys=True, default=str)
            for c in chips
            if isinstance(c, dict)
        )
    )


def _run_of(figure: dict[str, Any]) -> str | None:
    """A figure's query run, flat or under "source" (G5.15)."""
    nested = figure.get("source")
    return figure.get("query_run_id") or (
        nested.get("query_run_id") if isinstance(nested, dict) else None
    )


async def propose(org_id: uuid.UUID, plan_id: uuid.UUID) -> uuid.UUID | None:
    """The example proposed once this edit makes the third person's; None otherwise."""
    async with scoped_session(ROLE, org_id) as session:
        plan = await session.get(qa.Plan, plan_id)
        if plan is None or not plan.edited_by_user:
            return None
        question = await session.get(qa.Question, plan.question_id)
        conversation = (
            await session.get(qa.Conversation, question.conversation_id) if question else None
        )
        if question is None or conversation is None:
            return None
        space_id, editor = conversation.data_space_id, conversation.user_id
        text = question.text.strip()
        key = reading(plan.chips)
        since = datetime.datetime.now(datetime.UTC) - WINDOW
        edits = (
            await session.execute(
                select(qa.Plan.chips, qa.Conversation.user_id)
                .join(qa.Question, qa.Question.id == qa.Plan.question_id)
                .join(qa.Conversation, qa.Conversation.id == qa.Question.conversation_id)
                .where(
                    qa.Plan.edited_by_user.is_(True),
                    qa.Plan.created_at >= since,
                    qa.Conversation.data_space_id == space_id,
                    func.lower(func.trim(qa.Question.text)) == text.lower(),
                )
            )
        ).all()
        people = {user for chips, user in edits if reading(chips) == key}
        if len(people) < PEOPLE:
            return None
        taken = await session.scalar(
            select(context.ExampleQuery.id).where(
                context.ExampleQuery.data_space_id == space_id,
                func.lower(context.ExampleQuery.question) == text.lower(),
                context.ExampleQuery.status.in_(_OPEN),
            )
        )
        if taken is not None:
            return None
        # The runs the corrected answer's figures were read from (a turn also runs probes and
        # checks, which are not the reading).
        answer = await session.scalar(
            select(qa.Answer)
            .where(qa.Answer.plan_id == plan.id, qa.Answer.kind == "data")
            .order_by(qa.Answer.created_at.desc())
            .limit(1)
        )
        run_ids = list(
            dict.fromkeys(
                str(ref)
                for f in (answer.figures or [] if answer is not None else [])
                if isinstance(f, dict) and (ref := _run_of(f))
            )
        )
    if not run_ids:
        # The corrected reading did not answer with data: there is no SQL to propose with it.
        return None
    async with scoped_session(QUERY_ROLE, org_id) as session:
        run = await session.scalar(
            select(q.QueryRun).where(
                q.QueryRun.id == uuid.UUID(run_ids[0]), q.QueryRun.status == "succeeded"
            )
        )
        if run is None:
            return None
        sql, version_ids = run.sql_generated, list(run.metric_version_ids)
    async with scoped_session(ROLE, org_id, editor) as session:
        metric_ids = list(
            dict.fromkeys(
                (
                    await session.scalars(
                        select(context.MetricVersion.metric_id).where(
                            context.MetricVersion.id.in_(version_ids)
                        )
                    )
                ).all()
            )
        )
        row = context.ExampleQuery(
            id=uuid7(),
            org_id=org_id,
            data_space_id=space_id,
            question=text,
            sql=sql,
            metric_ids=metric_ids,
            origin="agent_suggested",
            status="draft",
            created_by=editor,
            sql_changed_by=editor,
            updated_by=editor,
        )
        session.add(row)
        await session.flush()
        session.add(
            context.Outbox(
                id=uuid7(),
                org_id=org_id,
                aggregate_type="example_query",
                aggregate_id=row.id,
                event_type="example_query.created",
                payload={
                    "example_query_id": str(row.id),
                    "data_space_id": str(space_id),
                    "status": row.status,
                    "origin": "agent_suggested",
                    "edited_by": [str(p) for p in sorted(people, key=str)],
                },
            )
        )
        return row.id
