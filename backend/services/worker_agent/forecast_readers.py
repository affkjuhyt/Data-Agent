"""Whether the asker may read a model version's figures, by the rule of libs/forecast_release/readers:
their row scope and the access policies that hold for them, as the agent, on the tables the
version's series read."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import catalog, context
from libs.dataagent_db.models import forecast as fc
from libs.forecast_release import readers
from services.worker_agent.query.scope import OutOfScope, active_policies, active_row_scopes

# The agent answering a question; a policy written for the agent holds for it.
CALLER = "question"


async def may_read(
    org: uuid.UUID, space: uuid.UUID, reader: uuid.UUID, version: fc.ModelVersion, metric_code: str
) -> bool:
    card = version.model_card
    tables = readers.series_tables(card)
    async with scoped_session("svc_qa", org, reader) as session:
        owner = await session.scalar(
            select(context.Metric.owner_id).where(
                context.Metric.data_space_id == space, context.Metric.code == metric_code
            )
        )
        if reader == readers.read_as(card, owner):
            return True
        try:
            scoped = await active_row_scopes(session, data_space_id=space, principal_id=reader)
        except OutOfScope:
            return False
        query = select(catalog.Dataset).where(catalog.Dataset.data_space_id == space)
        if tables is not None:
            query = query.where(catalog.Dataset.id.in_(tables))
        datasets = list((await session.scalars(query)).all())
        held = await active_policies(
            session, principal_id=reader, datasets=datasets, caller_kind=CALLER
        )
    return readers.may_read(
        card,
        reader=reader,
        metric_owner=owner,
        row_scoped=scoped is not None,
        policies=[readers.policy(p.id, p.version, p.condition_expr) for p in held],
    )
