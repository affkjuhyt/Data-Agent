"""Asking the agent from code (a workspace tile, a notebook agent, an eval item): a conversation of
the asker's, its questions, each answered by the production handler as a person's turn is."""

from __future__ import annotations

import datetime
import uuid
from typing import Any

from sqlalchemy import func, select

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import agent, qa
from libs.dataagent_db.outbox_relay import Event
from services.worker_agent import questions, turn_trace
from services.worker_agent.data_scope import tools_granted
from services.worker_agent.questions import ROLE, answer_question


async def open_conversation(
    org: uuid.UUID,
    space: uuid.UUID,
    asker: uuid.UUID,
    *,
    title: str | None = None,
    workspace_id: uuid.UUID | None = None,
    channel: str = "api",
) -> uuid.UUID:
    conversation = uuid7()
    async with scoped_session(ROLE, org, asker) as session:
        session.add(
            qa.Conversation(
                id=conversation,
                org_id=org,
                data_space_id=space,
                user_id=asker,
                workspace_id=workspace_id,
                channel=channel,
                title=title[:200] if title else None,
                created_by=asker,
                updated_by=asker,
            )
        )
    return conversation


async def add_question(
    org: uuid.UUID,
    conversation: uuid.UUID,
    asker: uuid.UUID,
    seq: int,
    text: str,
    as_of: datetime.date | None = None,
) -> uuid.UUID:
    question = uuid7()
    async with scoped_session(ROLE, org, asker) as session:
        session.add(
            qa.Question(
                id=question,
                org_id=org,
                conversation_id=conversation,
                seq=seq,
                text=text,
                as_of=as_of,
                received_at=func.now(),
            )
        )
    return question


def received(
    org: uuid.UUID, question: uuid.UUID, asker: uuid.UUID, payload: dict[str, Any] | None = None
) -> Event:
    """The `question.received` event the api would have written for this question."""
    return Event(
        uuid7(),
        org,
        "question.received",
        "question",
        question,
        {"question_id": str(question), "user_id": str(asker), **(payload or {})},
    )


async def ask(
    org: uuid.UUID,
    conversation: uuid.UUID,
    asker: uuid.UUID,
    seq: int,
    text: str,
    *,
    as_of: datetime.date | None = None,
    payload: dict[str, Any] | None = None,
) -> uuid.UUID:
    question = await add_question(org, conversation, asker, seq, text, as_of)
    await answer_question(received(org, question, asker, payload))
    return question


async def ask_in_run(
    org: uuid.UUID,
    conversation: uuid.UUID,
    asker: uuid.UUID,
    text: str,
    *,
    as_of: datetime.date | None = None,
    payload: dict[str, Any] | None = None,
) -> tuple[uuid.UUID, turn_trace.Trace]:
    """`ask` for an agent run, which records the turn as its own step: the question and what the
    turn spent, the turn not written as a run of its own."""
    question = await add_question(org, conversation, asker, 1, text, as_of)
    async with turn_trace.collected(org, question, asker) as trace:
        await questions._run(received(org, question, asker, payload), question, edited_plan_id=None)
    return question, trace


async def answer_of(org: uuid.UUID, asker: uuid.UUID, question: uuid.UUID) -> qa.Answer | None:
    async with scoped_session(ROLE, org, asker) as session:
        answer: qa.Answer | None = await session.scalar(
            select(qa.Answer)
            .where(qa.Answer.question_id == question)
            .order_by(qa.Answer.created_at.desc())
            .limit(1)
        )
    return answer


def figure_runs(figures: Any) -> list[str]:
    """The query runs an answer's figures were read from, in order, once each."""
    runs: dict[str, None] = {}
    for figure in figures or []:
        if not isinstance(figure, dict):
            continue
        nested = figure.get("source")
        ref = figure.get("query_run_id") or (
            nested.get("query_run_id") if isinstance(nested, dict) else None
        )
        if ref:
            runs[str(ref)] = None
    return list(runs)


def answered_runs(answer: qa.Answer | None) -> list[str]:
    """`figure_runs` of an answer given with data; none for a refusal or a question back."""
    if answer is None or answer.kind in ("refusal", "clarification"):
        return []
    return figure_runs(answer.figures)


def refusal_code(answer: qa.Answer | None) -> str | None:
    refusal = ((answer.number_check or {}) if answer is not None else {}).get("refusal")
    code = refusal.get("code") if isinstance(refusal, dict) else None
    return str(code) if code else None


async def config_scope(session: Any, config: agent.AgentConfig) -> dict[str, Any]:
    """A config's data_scope with the tools its grants open: what its runs, evals and notebook
    turns may use."""
    grants = await session.scalars(
        select(agent.AgentTool.tool).where(agent.AgentTool.agent_config_id == config.id)
    )
    return {**(config.data_scope or {}), "tools": tools_granted(grants.all())}


async def asked_scope(
    org_id: uuid.UUID, user_id: uuid.UUID, agent_id: uuid.UUID, version: int
) -> dict[str, Any] | None:
    """The scope of the agent version a question was asked of; None when that version is gone."""
    async with scoped_session(turn_trace.AGENT_ROLE, org_id, user_id) as session:
        config = await session.scalar(
            select(agent.AgentConfig)
            .join(agent.AgentDef, agent.AgentDef.id == agent.AgentConfig.agent_id)
            .where(
                agent.AgentConfig.agent_id == agent_id,
                agent.AgentConfig.version == version,
                agent.AgentDef.org_id == org_id,
            )
        )
        return None if config is None else await config_scope(session, config)
