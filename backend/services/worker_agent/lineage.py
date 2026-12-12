"""Lineage edges from an object to its inputs (UC-06-05, AC-06-05-04): every metric, tile and
skill has at least one edge to what it is made from, as a saved table (pipelines.py, derived.py)
and a session report (session_reports.py) already do.

- a certified metric version: dataset -> metric, for each table its definition reads (via
  semantic, via_ref the version);
- a tile refreshed with an ok snapshot: metric -> tile for each certified metric version its runs
  used, dataset -> tile for each table their SQL reads (via query, via_ref the snapshot);
- a published skill version: metric -> skill for each metric version it names (via skill,
  via_ref the version).

An edge already open (valid_to null) between the same two objects is not written again. A
failure here is logged, never the object's: lineage records what happened, it does not decide it.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable

from sqlalchemy import select

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import catalog, context, skill
from libs.dataagent_db.models import pipeline as pl
from libs.dataagent_db.models import query as q

logger = logging.getLogger(__name__)

ROLE = "svc_pipeline"


async def link(
    org_id: uuid.UUID,
    data_space_id: uuid.UUID,
    actor: uuid.UUID | None,
    inputs: Iterable[tuple[str, uuid.UUID]],
    to_kind: str,
    to_id: uuid.UUID,
    via: str,
    via_ref: uuid.UUID | None = None,
) -> int:
    """Edges input -> (to_kind, to_id) not already open; how many were written."""
    wanted = list(dict.fromkeys(inputs))
    if not wanted:
        return 0
    written = 0
    async with scoped_session(ROLE, org_id, actor) as session:
        open_now = set(
            (
                await session.execute(
                    select(pl.LineageEdge.from_kind, pl.LineageEdge.from_id).where(
                        pl.LineageEdge.to_kind == to_kind,
                        pl.LineageEdge.to_id == to_id,
                        pl.LineageEdge.valid_to.is_(None),
                    )
                )
            )
            .tuples()
            .all()
        )
        for from_kind, from_id in wanted:
            if (from_kind, from_id) in open_now:
                continue
            session.add(
                pl.LineageEdge(
                    id=uuid7(),
                    org_id=org_id,
                    data_space_id=data_space_id,
                    from_kind=from_kind,
                    from_id=from_id,
                    to_kind=to_kind,
                    to_id=to_id,
                    via=via,
                    via_ref=via_ref,
                )
            )
            written += 1
    return written


async def metric_certified(
    org_id: uuid.UUID, actor: uuid.UUID, version_id: uuid.UUID, metric_id: uuid.UUID
) -> None:
    """dataset -> metric for the tables a certified version's definition reads."""
    from services.worker_agent.semantic import compiler as c
    from services.worker_agent.semantic.loader import load

    try:
        async with scoped_session("svc_qa", org_id, actor) as session:
            row = await session.get(context.MetricVersion, version_id)
            metric = await session.get(context.Metric, metric_id)
            if row is None or metric is None:
                return
            space = await load(session, metric.data_space_id)
            version = next(
                (v for v in space.versions.values() if v.id == version_id),
                None,
            )
            if version is None:
                return
            compiled = c.compile_metric(c.Request(version), space.layer, dialect="postgres")
        await link(
            org_id,
            metric.data_space_id,
            actor,
            [("dataset", d) for d in compiled.dataset_ids],
            "metric",
            metric_id,
            "semantic",
            version_id,
        )
    except Exception:
        logger.exception("lineage of metric version %s not recorded", version_id)


async def tile_refreshed(
    org_id: uuid.UUID,
    actor: uuid.UUID,
    data_space_id: uuid.UUID,
    tile_id: uuid.UUID,
    snapshot_id: uuid.UUID,
    run_ids: list[uuid.UUID],
) -> None:
    """metric -> tile and dataset -> tile for what the snapshot's runs read."""
    from services.worker_agent.query.executor import ROLE as QUERY_ROLE
    from services.worker_agent.query.scope import datasets_read
    from services.worker_agent.session_reports import tables_of_sql

    if not run_ids:
        return
    try:
        inputs: list[tuple[str, uuid.UUID]] = []
        async with scoped_session(QUERY_ROLE, org_id, actor) as session:
            runs = (
                await session.scalars(select(q.QueryRun).where(q.QueryRun.id.in_(run_ids)))
            ).all()
            versions = {v for r in runs for v in (r.metric_version_ids or [])}
            for run in runs:
                source = await session.get(catalog.Source, run.source_id) if run.source_id else None
                if source is None or not run.sql_generated:
                    continue
                for ds in await datasets_read(
                    session,
                    data_space_id=run.data_space_id,
                    principal_id=actor,
                    source=source,
                    tables=tables_of_sql(run.sql_generated, source),
                ):
                    inputs.append(("dataset", ds.id))
        if versions:
            async with scoped_session("svc_context", org_id, actor) as session:
                inputs += [
                    ("metric", m)
                    for m in (
                        await session.scalars(
                            select(context.MetricVersion.metric_id).where(
                                context.MetricVersion.id.in_(versions)
                            )
                        )
                    ).all()
                ]
        await link(org_id, data_space_id, actor, inputs, "tile", tile_id, "query", snapshot_id)
    except Exception:
        logger.exception("lineage of tile %s not recorded", tile_id)


async def skill_published(org_id: uuid.UUID, actor: uuid.UUID, version_id: uuid.UUID) -> None:
    """metric -> skill for the metric versions a published skill version names."""
    try:
        async with scoped_session("svc_skill", org_id, actor) as session:
            version = await session.get(skill.SkillVersion, version_id)
            row = await session.get(skill.Skill, version.skill_id) if version else None
            if version is None or row is None or version.status != "published":
                return
            named = list(version.metric_version_ids or [])
            skill_id, space = row.id, row.data_space_id
        if not named or space is None:
            return
        async with scoped_session("svc_context", org_id, actor) as session:
            metrics = (
                await session.scalars(
                    select(context.MetricVersion.metric_id).where(
                        context.MetricVersion.id.in_(named)
                    )
                )
            ).all()
        await link(
            org_id,
            space,
            actor,
            [("metric", m) for m in metrics],
            "skill",
            skill_id,
            "skill",
            version_id,
        )
    except Exception:
        logger.exception("lineage of skill version %s not recorded", version_id)
