"""The mode a question's turn runs in (docs/design/agent.md §1); every
question is the agent's (agentic/engine.py).

Until 25/11/2026 this module read the question by rule (regex packs, the rule resolver, the
conversation's slots) and sent one it placed on a certified metric to the governed path. The
product owner decided that code no longer chooses the route, the reading of a question or whether
to answer, ask back or refuse: the agent does, with the guards (permissions, read-only SQL, the
compiler as a tool, number tracing, trust labels, plan validation, budgets) around it.

What is left is a label for the count (`dataagent_ask_route_total{path,reason}`) and the flags a
request carries explicitly, which are engine modes, not readings: DEEP (the asker chose Kỹ,
agentic/deep_skill.py), INVESTIGATION (an alert's prepared plan, AL-11), EDITED (a
plan the person corrected, UC-01-03) and SCOPED (an agent version's eval run, or a question asked
of an agent, held to that version's data_scope). FORBIDDEN names an asker the agent will refuse
before anything runs (invariant 13).
Since wave 2 (25/11/2026) there is no other engine: the rule path and ASK_ENGINE are gone.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from typing import Literal

from libs import metrics
from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import qa
from libs.dataagent_db.outbox_relay import Event
from services.worker_agent.agentic import deep_skill, investigation
from services.worker_agent.query.scope import can_ask_data_space

logger = logging.getLogger(__name__)

ROLE = "svc_qa"


@dataclass(frozen=True)
class TurnMode:
    path: Literal["agentic"]
    # Short and bounded (a metric label): AGENT, DEEP, INVESTIGATION, EDITED, SCOPED, FORBIDDEN,
    # GONE.
    reason: str


async def decide(event: Event, question_id: uuid.UUID, *, edited: bool = False) -> TurnMode:
    async with scoped_session(ROLE, event.org_id, event.payload.get("user_id")) as session:
        question = await session.get(qa.Question, question_id)
        conversation = (
            await session.get(qa.Conversation, question.conversation_id)
            if question is not None
            else None
        )
        if question is None or conversation is None:
            return TurnMode("agentic", "GONE")
        # Permissions before anything (invariant 13): the agent refuses with the reason.
        if not await can_ask_data_space(
            session, data_space_id=conversation.data_space_id, principal_id=conversation.user_id
        ):
            return TurnMode("agentic", "FORBIDDEN")
        # An investigation of an alert has its plan already (AL-11): the agent runs it.
        if await investigation.prepared(event.org_id, conversation, question) is not None:
            return TurnMode("agentic", "INVESTIGATION")
        if edited:
            return TurnMode("agentic", "EDITED")
        if event.payload.get("data_scope") or question.agent_id is not None:
            return TurnMode("agentic", "SCOPED")
        if deep_skill.requested(question):
            return TurnMode("agentic", "DEEP")
    return TurnMode("agentic", "AGENT")


def count(question_id: uuid.UUID, mode: TurnMode) -> None:
    metrics.ASK_ROUTES.labels(mode.path, mode.reason).inc()
    logger.info("question %s: routed to %s (%s)", question_id, mode.path, mode.reason)
