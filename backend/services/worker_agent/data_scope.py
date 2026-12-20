"""agent_config.data_scope read as an allow-list, shared by an agent's runs (runs.py) and the agent
when it answers for an agent version's eval run (agent_evals.py → agentic/engine.py): there the
scope is a guard on what the tools read (a metric outside it is withheld as a denied one is, a
table or source outside it is refused), never an instruction to the model."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db.models import catalog

if TYPE_CHECKING:
    from services.worker_agent.semantic.loader import SpaceLayer
    from services.worker_agent.sqlgen.space import Space


# What each grant of an agent's config (agent.agent_tool.tool) lets its turns use of the agent's
# tools (agentic/tools/); a grant not listed here opens none. Asking back is always open.
_CATALOGUE = {
    "describe_space",
    "search_catalog",
    "describe_metric",
    "list_members",
    "search_values",
}
GRANTED_TOOLS: dict[str, frozenset[str]] = {
    "query.semantic": frozenset(
        {
            *_CATALOGUE,
            "data_coverage",
            "query_metric",
            "run_verified_query",
            "explain_change",
            "insights",
            "rollup_hierarchy",
            "forecast_metric",
            "investigate_numbers",
        }
    ),
    "query.sql": frozenset(
        {"explore_sql", "group_by_meaning", "filter_by_meaning", "match_by_meaning"}
    ),
    "compute.run": frozenset({"analyze"}),
    "doc.search": frozenset(
        {
            "search_documents",
            "document_changes",
            "count_documents",
            "sum_document_tables",
            "investigate_documents",
        }
    ),
}
_GRANT_ALIASES = {"query": "query.semantic", "metric.query": "query.semantic"}


def tools_granted(grants: Iterable[str]) -> list[str]:
    """The agent's tools a config's grants open, as a data_scope's `tools` names them."""
    opened = {"ask_user"}
    for grant in grants:
        opened |= GRANTED_TOOLS.get(_GRANT_ALIASES.get(grant, grant), frozenset())
    return sorted(opened)


@dataclass(frozen=True)
class DataScope:
    """agent_config.data_scope as an allow-list (BR: never more than the owner may read): the
    metrics (code or id), tables (schema.table or id) and sources (name or id) a run may use, and
    the agent's tools its config's grants open (tools_granted); None is no narrowing."""

    metrics: frozenset[str] | None = None
    tables: frozenset[str] | None = None
    sources: frozenset[str] | None = None
    tools: frozenset[str] | None = None

    @classmethod
    def of(cls, raw: Mapping[str, Any] | None) -> DataScope:
        def names(key: str) -> frozenset[str] | None:
            values = (raw or {}).get(key)
            return frozenset(str(v) for v in values) if values else None

        return cls(
            metrics=names("metrics"),
            tables=names("tables"),
            sources=names("sources"),
            tools=names("tools"),
        )

    def admits_tool(self, name: str) -> bool:
        return self.tools is None or name in self.tools

    @property
    def narrows_tables(self) -> bool:
        return self.tables is not None or self.sources is not None

    def admits_metric(self, code: str, metric_id: uuid.UUID | None = None) -> bool:
        return self.metrics is None or bool({code, str(metric_id)} & self.metrics)

    def bound(self, layer: SpaceLayer) -> None:
        """The metrics outside the scope withheld for the turn as a denied metric is
        (layer.blocked_metric_ids): left out of every catalogue, refused by every tool."""
        if self.metrics is None:
            return
        outside = {
            m.metric_id
            for m in layer.vocabulary.metrics
            if not self.admits_metric(m.code, m.metric_id)
        }
        layer.blocked_metric_ids = frozenset(layer.blocked_metric_ids | outside)

    async def allowed(
        self, session: AsyncSession, dataset_ids: Iterable[uuid.UUID]
    ) -> set[uuid.UUID]:
        """Those of `dataset_ids` whose table and source the scope admits."""
        ids = set(dataset_ids)
        if not self.narrows_tables or not ids:
            return ids
        datasets = (
            await session.scalars(select(catalog.Dataset).where(catalog.Dataset.id.in_(ids)))
        ).all()
        source_ids = {d.source_id for d in datasets if d.source_id is not None}
        sources = (
            {
                s.id: s
                for s in (
                    await session.scalars(
                        select(catalog.Source).where(catalog.Source.id.in_(source_ids))
                    )
                ).all()
            }
            if source_ids
            else {}
        )
        return {
            d.id
            for d in datasets
            if self.allows(d, sources.get(d.source_id) if d.source_id else None)
        }

    async def narrow_space(self, session: AsyncSession, space: Space) -> Space:
        """The tables the SQL path shows and may read (sqlgen/check.py holds a statement to them),
        cut to the scope, with the joins between those left."""
        if not self.narrows_tables:
            return space
        kept = await self.allowed(session, (t.dataset_id for t in space.schema.tables))
        schema = replace(
            space.schema,
            tables=[t for t in space.schema.tables if t.dataset_id in kept],
            fks=[fk for fk in space.schema.fks if fk.from_table in kept and fk.to_table in kept],
        )
        return replace(
            space, schema=schema, source_of={k: v for k, v in space.source_of.items() if k in kept}
        )

    def allows(self, dataset: catalog.Dataset, source: catalog.Source | None) -> bool:
        table = self.tables is None or bool(
            {f"{dataset.schema_name}.{dataset.table_name}", str(dataset.id)} & self.tables
        )
        origin = self.sources is None or (
            source is not None and bool({source.name, str(source.id)} & self.sources)
        )
        return table and origin
