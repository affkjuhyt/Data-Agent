"""Answering a question (UC-01-01) and an edited plan (UC-01-03): the `question.received` and
`plan.edited` handlers.

Every question is answered by the agent (agentic/engine.py, the product decision of 25/11/2026):
it plans with tools, reads, and answers, asks back or refuses; the code around it keeps the guards
(permissions, read-only SQL on allowed tables, the compiler as a tool, number tracing, trust
labels, plan validation, quality gates, budgets). An edited plan is answered by it from the chips
the person corrected (agentic/edited.py); an agent version's eval run within its data_scope
(data_scope.py). A model that is down is a refusal with TOOL_UNAVAILABLE and retry: no rule answers
in its place. The rule path that answered before (the governed reading, its clarifications and
template answers) was deleted in wave 2.

What else lives here is what the worker's other readers share: the secret reader, the model
gateway, the provider registry, the document search services and the Data Space's internal
workspace source.
"""

from __future__ import annotations

import logging
import os
import uuid

from sqlalchemy import or_, select

from libs.contracts.v1.provider import ProviderRequest
from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import catalog
from libs.dataagent_db.outbox_relay import Event, Handler
from libs.sql_guard import dialect_of
from services.worker_agent import edit_patterns, turn_trace
from services.worker_agent.documents.search import SearchServices, services_from_env
from services.worker_agent.llm import Gateway, gateway_from_env
from services.worker_agent.providers.registry import ProviderRegistry
from services.worker_agent.query.secrets import SecretReader, StaticReader, reader_from_env

ROLE = "svc_qa"
logger = logging.getLogger(__name__)
QUERYABLE = ("active", "testing")
INTERNAL_WORKSPACE = "internal://workspace"

_secrets: SecretReader | None = None
_gateway: Gateway | None = None
_gateway_read = False
_search: SearchServices | None = None
_provider_registry: ProviderRegistry | None = None


def dialect_for_source(source_kind: str) -> str:
    """Return the SQL compiler dialect used by a catalog source kind."""
    return dialect_of(source_kind)


def secrets() -> SecretReader:
    global _secrets
    if _secrets is None:
        # Without OpenBao no source can be opened; the run then fails with that said, not a guess.
        _secrets = reader_from_env() or StaticReader({})
    return _secrets


async def source_for_provider(request: ProviderRequest) -> catalog.Source | None:
    """The source, for a principal of its org, when it is the Data Space's own or has a table
    enabled there that the principal may read."""
    if request.source_id == uuid.UUID("00000000-0000-0000-0000-000000000001"):
        return _internal_workspace_source(request.data_space_id, request.org_id)
    if request.principal_id is None:
        return None
    async with scoped_session(ROLE, request.org_id, request.principal_id) as session:
        source = await session.get(catalog.Source, request.source_id)
        if source is None:
            return None
        table = catalog.Dataset
        if source.data_space_id != request.data_space_id and not await session.scalar(
            select(table.id)
            .where(
                table.source_id == source.id,
                table.data_space_id == request.data_space_id,
                table.enabled.is_(True),
                table.deleted_at.is_(None),
                or_(table.scope != "personal", table.created_by == request.principal_id),
            )
            .limit(1)
        ):
            return None
        session.expunge(source)
        return source


def provider_registry() -> ProviderRegistry:
    """The registry the worker set at start (main.py); without one, a registry over the secret
    reader in force now. It is not kept: one built on the first call would keep that call's
    secret reader for every later turn."""
    if _provider_registry is not None:
        return _provider_registry
    from services.worker_agent.providers.registry import ProviderRegistry

    return ProviderRegistry.build_default(secrets=secrets(), source_loader=source_for_provider)


def set_provider_registry(registry: ProviderRegistry) -> None:
    global _provider_registry
    _provider_registry = registry


def gateway() -> Gateway | None:
    global _gateway, _gateway_read
    if not _gateway_read:
        _gateway, _gateway_read = gateway_from_env(), True
    return _gateway


def search_services() -> SearchServices:
    global _search
    if _search is None:
        _search = services_from_env()
    return _search


def _internal_workspace_source(data_space_id: uuid.UUID, org_id: uuid.UUID) -> catalog.Source:
    """Represent materialized workspace tables as the local query source."""
    return catalog.Source(
        id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
        org_id=org_id,
        data_space_id=data_space_id,
        name="Data Space workspace",
        kind="postgresql",
        host=os.environ.get("POSTGRES_HOST", "postgres"),
        port=int(os.environ.get("PGPORT", "8300")),
        database_name=os.environ.get("POSTGRES_DB", "dataagent"),
        conn_options={"schema": "workspace"},
        secret_ref=INTERNAL_WORKSPACE,
        mode="federated",
        status="active",
        max_concurrency=4,
        query_timeout_s=120,
    )


def _user_of(event: Event) -> uuid.UUID | None:
    user = event.payload.get("user_id")
    return uuid.UUID(str(user)) if user else None


async def answer_question(event: Event) -> None:
    question_id = uuid.UUID(str(event.payload["question_id"]))
    async with turn_trace.turn(event.org_id, question_id, _user_of(event)):
        await _run(event, question_id, edited_plan_id=None)


async def answer_edited_plan(event: Event) -> None:
    """UC-01-03: the person corrected the chips; the api wrote the new plan version without steps
    and set the question back to planning. Re-answer from those chips."""
    question_id = uuid.UUID(str(event.payload["question_id"]))
    plan_id = uuid.UUID(str(event.payload["plan_id"]))
    async with turn_trace.turn(event.org_id, question_id, _user_of(event)):
        await _run(event, question_id, edited_plan_id=plan_id)
    try:
        # AC-01-03-05: the third person to correct the question the same way proposes an example.
        await edit_patterns.propose(event.org_id, plan_id)
    except Exception:  # a proposal that fails must not fail the answer already given
        logger.exception("no example proposed from the edited plan %s", plan_id)


async def _run(event: Event, question_id: uuid.UUID, *, edited_plan_id: uuid.UUID | None) -> None:
    # Every question is the agent's (turn_mode.py, AE-01 as decided on 25/11/2026): it plans, reads
    # and answers, asks back or refuses; no rule answers before it (an approved query, an
    # overview, a listing are its tools) and none answers when it cannot (a model that is down is
    # said as such, agentic/engine.py). An edited plan is answered by it from the chips the person
    # corrected (agentic/edited.py), an agent version's eval run within its data_scope
    # (data_scope.py, enforced by the tools).
    from services.worker_agent import turn_mode
    from services.worker_agent.agentic import engine

    mode = await turn_mode.decide(event, question_id, edited=edited_plan_id is not None)
    turn_mode.count(question_id, mode)
    await engine.run(event, question_id, gateway(), edited_plan_id=edited_plan_id)


HANDLERS: dict[str, Handler] = {
    "question.received": answer_question,
    "plan.edited": answer_edited_plan,
}
