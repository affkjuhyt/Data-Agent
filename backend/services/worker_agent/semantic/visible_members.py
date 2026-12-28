"""The members of a dimension an asker held to some rows may be shown (invariant 13).

The layer's values (value_index, column profiles) are the whole Data Space's. For an asker who
sees less (a row scope, an access policy), each dimension's known members are asked of its table
under their own limits (query/executor.run_query, recorded as a query run of the question), and
only those it returns stay: in the planner's hints, the resolver, the catalogue tools and the
exploratory SQL prompt. A dimension whose query does not run keeps no member."""

from __future__ import annotations

import asyncio
import uuid
from collections import defaultdict
from collections.abc import Container, Mapping

from sqlalchemy.ext.asyncio import AsyncSession
from sqlglot import exp, parse_one
from sqlglot.errors import ParseError

from libs.dataagent_db import space_schema
from libs.dataagent_db.models import catalog
from services.worker_agent import questions
from services.worker_agent.data_scope import DataScope
from services.worker_agent.query.executor import run_query
from services.worker_agent.query.scope import agent_owner
from services.worker_agent.semantic import compiler as c
from services.worker_agent.semantic.loader import SpaceLayer
from services.worker_agent.understand.value_retrieval import dimension_column

# Sources asked at once for one turn: a space of many dimensions does not open as many connections.
MAX_PARALLEL = 4


async def bound(
    session: AsyncSession,
    layer: SpaceLayer,
    space_id: uuid.UUID,
    principal_id: uuid.UUID,
    question_id: uuid.UUID,
    scope: DataScope | None = None,
) -> None:
    """Narrow `layer`'s members, and the synonyms naming one, to those the asker may read."""
    # ask/describe imports agentic/corpus, which reads the members this module leaves.
    from services.worker_agent.ask.describe import sees_less

    vocabulary = layer.vocabulary
    if scope is not None and scope.narrows_tables:
        # An agent version's eval run held to some tables: no member of another table's dimension.
        tables = layer.layer.entity_tables
        admitted = await scope.allowed(session, {t.dataset_id for t in tables.values()})
        _keep(
            layer,
            {
                code: None
                for code, d in layer.layer.dimensions.items()
                if d.entity_id in tables and tables[d.entity_id].dataset_id in admitted
            },
        )
    # An agent account reads no more than its owner (executor.bound_sql holds it to both).
    owner = await agent_owner(session, principal_id)
    readers = [principal_id, *([owner] if owner else [])]
    if not any([await sees_less(session, layer, space_id, reader) for reader in readers]):
        return
    layer.members_bounded = True
    known: dict[str, set[str]] = defaultdict(set)
    for value in vocabulary.values:
        known[value.dimension_code].add(value.value_code)
    asked: list[tuple[str, str, catalog.Source]] = []
    for code in known:
        sql, source = await _members_sql(session, layer, space_id, code)
        if sql is not None and source is not None:
            asked.append((code, sql, source))
    gate = asyncio.Semaphore(MAX_PARALLEL)

    async def visible(code: str, sql: str, source: catalog.Source) -> tuple[str, set[str]]:
        async with gate:
            outcome = await run_query(
                org_id=source.org_id,
                data_space_id=space_id,
                principal_id=principal_id,
                caller_kind="question",
                caller_id=question_id,
                source=source,
                sql=sql,
                secrets=questions.secrets(),
            )
        # Past the row cap a known member may be missing: it is left out, never kept unseen.
        return code, {str(row[0]) for row in outcome.rows} & known[code] if outcome.ok else set()

    _keep(layer, dict(await asyncio.gather(*(visible(*one) for one in asked))))


def _keep(layer: SpaceLayer, kept: Mapping[str, Container[str] | None]) -> None:
    """Only the members `kept` names of each dimension (None: all of them), in the values and in
    the synonyms that point at a member."""

    def stays(dimension: str, member: str) -> bool:
        if dimension not in kept:
            return False
        members = kept[dimension]
        return members is None or member in members

    vocabulary = layer.vocabulary
    vocabulary.values = [v for v in vocabulary.values if stays(v.dimension_code, v.value_code)]
    vocabulary.synonyms = {
        phrase: target
        for phrase, target in vocabulary.synonyms.items()
        if target[0] != "value" or stays(target[1], target[2])
    }


async def _members_sql(
    session: AsyncSession,
    layer: SpaceLayer,
    space_id: uuid.UUID,
    code: str,
) -> tuple[str | None, catalog.Source | None]:
    """`SELECT DISTINCT` of the dimension over its table, on the source the table is queried in
    place on; (None, None) when it cannot be asked. The members already known are not in it: the
    statement is recorded, and the asker may read their own runs."""
    dimension = layer.layer.dimensions.get(code)
    table = layer.layer.entity_tables.get(dimension.entity_id) if dimension else None
    dataset = layer.datasets.get(table.dataset_id) if table else None
    if dimension is None or table is None or dataset is None:
        return None, None
    if space_schema.platform_dataset(dataset):
        source: catalog.Source | None = questions._internal_workspace_source(
            space_id, dataset.org_id
        )
    else:
        source = await session.get(catalog.Source, dataset.source_id) if dataset.source_id else None
    # An ingest source is asked through its loaded copies, never in place.
    if source is None or source.mode != "federated" or source.status not in questions.QUERYABLE:
        return None, None
    try:
        member = parse_one(dimension.expression)
    except ParseError:
        return None, None
    for column in member.find_all(exp.Column):
        if not column.table:
            column.set("table", exp.to_identifier("t0"))
    select = (
        exp.select(exp.alias_(member, "member"))
        .distinct()
        .from_(exp.table_(table.name, db=table.schema, alias="t0", quoted=True))
    )
    return select.sql(dialect=questions.dialect_for_source(source.kind)), source


def samples(layer: SpaceLayer) -> dict[tuple[uuid.UUID, str], list[str]] | None:
    """The members bound() left, as the exploratory SQL path's known values of each column
    (sqlgen/space.load_space); None when the asker's members were not narrowed."""
    if not layer.members_bounded:
        return None
    by_code: dict[str, list[str]] = defaultdict(list)
    for value in layer.vocabulary.values:
        by_code[value.dimension_code].append(value.value_code)
    out: dict[tuple[uuid.UUID, str], list[str]] = defaultdict(list)
    for code, members in by_code.items():
        dimension: c.Dimension | None = layer.layer.dimensions.get(code)
        table = layer.layer.entity_tables.get(dimension.entity_id) if dimension else None
        column = dimension_column(dimension.expression) if dimension else None
        if table is not None and column is not None:
            out[(table.dataset_id, column)].extend(members)
    return out
