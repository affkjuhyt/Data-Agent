"""Which engine answers a question (AE-01, ADR-50, docs/blueprint/ASK_ENGINE_SPEC.md §2): the agent
(agentic/engine.py), for every question.

Until 25/11/2026 this module read the question by rule (regex packs, the rule resolver, the
conversation's slots) and sent one it placed on a certified metric to the governed path. The
product owner decided that code no longer chooses the route, the reading of a question or whether
to answer, ask back or refuse: the agent does, with the guards (permissions, read-only SQL, the
compiler as a tool, number tracing, trust labels, plan validation, budgets) around it.

What is left is a label for the count (`dataagent_ask_route_total{path,reason}`) and the two
flags a request carries explicitly, which are engine modes, not readings: DEEP (the payload's
depth or a deep purpose, agentic/deep_skill.py) and INVESTIGATION (an alert's prepared plan,
AL-11). FORBIDDEN names an asker the agent will refuse before anything runs (invariant 13).

ASK_ENGINE chooses the policy: `router` (default) and `agentic` send every question to the agent;
`governed` is the operator's rollback to the rule path until wave 2 deletes it, and the comparison
engine of agentic/evaluate.py.
"""

from __future__ import annotations

import logging
import os
import uuid
from dataclasses import dataclass
from typing import Literal

from libs import metrics
from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import qa
from services.worker_agent.agentic import deep_skill, investigation
from services.worker_agent.events import Event
from services.worker_agent.query.scope import can_ask_data_space

logger = logging.getLogger(__name__)

ROLE = "svc_qa"
ENGINES = ("router", "agentic", "governed")

Path = Literal["governed", "agentic"]


def engine() -> str:
    value = os.environ.get("ASK_ENGINE", "router").strip().lower()
    return value if value in ENGINES else "router"


@dataclass(frozen=True)
class Route:
    path: Path
    # Short and bounded (a metric label): AGENT, DEEP, INVESTIGATION, FORBIDDEN, GONE, or the
    # ENGINE_* of a fixed policy.
    reason: str


async def decide(event: Event, question_id: uuid.UUID) -> Route:
    policy = engine()
    if policy == "governed":
        return Route("governed", "ENGINE_GOVERNED")
    async with scoped_session(ROLE, event.org_id, event.payload.get("user_id")) as session:
        question = await session.get(qa.Question, question_id)
        conversation = (
            await session.get(qa.Conversation, question.conversation_id)
            if question is not None
            else None
        )
        if question is None or conversation is None:
            return Route("agentic", "GONE")
        # Permissions before anything (invariant 13): the agent refuses with the reason.
        if not await can_ask_data_space(
            session, data_space_id=conversation.data_space_id, principal_id=conversation.user_id
        ):
            return Route("agentic", "FORBIDDEN")
        # An investigation of an alert has its plan already (AL-11): the agent runs it.
        if await investigation.prepared(event.org_id, conversation, question) is not None:
            return Route("agentic", "INVESTIGATION")
        if deep_skill.requested(event.payload, question.purpose):
            return Route("agentic", "DEEP")
    return Route("agentic", "ENGINE_AGENTIC" if policy == "agentic" else "AGENT")


def count(question_id: uuid.UUID, route: Route) -> None:
    metrics.ASK_ROUTES.labels(route.path, route.reason).inc()
    logger.info("question %s: routed to %s (%s)", question_id, route.path, route.reason)
