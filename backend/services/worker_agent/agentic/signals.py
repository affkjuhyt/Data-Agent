"""What the reader should know about the data behind an answer, read from the catalogue, never
from the model (RES-07, after OpenMetadata's AI context envelope): for each source table a
governed figure was read from,

* its quality, as the one gate every path asks (worker_agent/quality_gate, DF-08): a table held
  back (a high-severity rule failing, unacknowledged, or a broken contract) is not stated from:
  present_gate refuses the turn naming it; a failing lower rule or an acknowledged block is a
  caveat;
* its freshness against the data product it belongs to (data_product_member.freshness_state):
  `overdue` or `missing` means the data is not in time, which BR-178 does not let an answer state
  a figure from;
* whether the job that loads it reads a source past its freshness SLA (housekeeping.py put that
  source in needs_fix): the answer says how far the data goes (AC-04-06-06);
* whether the pipeline that writes it failed its last run: the table holds the last successful
  run's data, and the answer says it is old data and from when (AC-06-03-03);
* whether its structure moved after the metric version was certified (the current
  dataset_version's valid_from later than the version's certified_at): the definition was checked
  against a table that is no longer quite the one read.

Each signal becomes a caveat in plain words; a table out of time hands the turn to the governed
path, which masks its figures (BR-178). AE-21: a table read with a quality warning does not only
add a caveat, it caps the answer's trust at EXPLORATORY (engine.persist).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sqlalchemy import func, select

from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import catalog, context, ingest
from services.worker_agent import quality_gate
from services.worker_agent.agentic.tools.base import ToolContext

ROLE = "svc_qa"


@dataclass
class Signals:
    caveats: list[str] = field(default_factory=list)
    # Tables whose data is not in time: no figure of theirs may be stated (BR-178).
    out_of_time: list[str] = field(default_factory=list)
    # AE-21: tables read with a quality warning; the answer is at most EXPLORATORY for them.
    quality_warned: list[str] = field(default_factory=list)


async def read(ctx: ToolContext) -> Signals:
    found = Signals()
    sources: dict[uuid.UUID, set[uuid.UUID]] = {}  # catalog dataset → metric ids read from it
    for ds in ctx.ws.datasets.values():
        metric_id = (ds.reading or {}).get("metric_id")
        for source in ds.sources:
            sources.setdefault(uuid.UUID(source), set()).update(
                {uuid.UUID(metric_id)} if metric_id else set()
            )
    if not sources:
        return found
    names = {
        i: (ctx.layer.datasets[i].display_name or ctx.layer.datasets[i].table_name)
        if i in ctx.layer.datasets
        else str(i)
        for i in sources
    }
    # DF-08: one gate for every path (worker_agent/quality_gate). A held-back table is not
    # stated from: present_gate refuses the turn naming it; a failing lower rule or an
    # acknowledged block is a caveat.
    held = await quality_gate.check(ctx.org_id, list(sources), ctx.user_id)
    for h in held.blocked:
        found.out_of_time.append(names.get(h.dataset_id, h.name))
    found.caveats.extend(held.caveats)
    found.quality_warned.extend(names.get(h.dataset_id, h.name) for h in held.warnings)
    async with scoped_session(ROLE, ctx.org_id, ctx.user_id) as session:
        members = (
            await session.scalars(
                select(context.DataProductMember).where(
                    context.DataProductMember.member_kind == "dataset",
                    context.DataProductMember.member_ref.in_(list(sources)),
                )
            )
        ).all()
        for m in members:
            if m.freshness_state in ("overdue", "missing"):
                found.out_of_time.append(names.get(m.member_ref, str(m.member_ref)))
        current = (
            await session.scalars(
                select(catalog.DatasetVersion).where(
                    catalog.DatasetVersion.dataset_id.in_(list(sources)),
                    catalog.DatasetVersion.valid_to.is_(None),
                )
            )
        ).all()
    for v in current:
        for metric_id in sources.get(v.dataset_id, set()):
            row = ctx.layer.version_rows.get(metric_id)
            certified = getattr(row, "certified_at", None)
            if certified is not None and v.valid_from > certified and v.version > 1:
                found.caveats.append(
                    f"Bảng {names[v.dataset_id]} đã đổi cấu trúc sau khi chỉ số được chứng nhận"
                    f" (phiên bản bảng {v.version}): định nghĩa nên được người phụ trách xem lại."
                )
    found.caveats.extend(await late_data(ctx.org_id, list(sources), names))
    found.caveats.extend(await stale_pipeline_tables(ctx.org_id, list(sources), names))
    found.caveats = list(dict.fromkeys(found.caveats))
    found.out_of_time = list(dict.fromkeys(found.out_of_time))
    found.quality_warned = list(dict.fromkeys(found.quality_warned))
    return found


async def late_data(
    org_id: uuid.UUID, dataset_ids: list[uuid.UUID], names: dict[uuid.UUID, str]
) -> list[str]:
    """For each table an ingest job loads from a source past its freshness SLA, how far its data
    goes: the end of the job's last successful load (AC-04-06-06)."""
    from services.worker_agent.housekeeping import LATE

    j, r = ingest.IngestionJob, ingest.JobRun
    async with scoped_session("svc_ingest", org_id) as session:
        jobs = (
            await session.execute(
                select(
                    j.target_dataset_id,
                    j.source_id,
                    select(func.max(r.finished_at))
                    .where(r.job_id == j.id, r.status == "succeeded")
                    .scalar_subquery(),
                ).where(j.target_dataset_id.in_(dataset_ids), j.deleted_at.is_(None))
            )
        ).all()
    if not jobs:
        return []
    async with scoped_session("svc_catalog", org_id) as session:
        late = {
            s.id: s.name
            for s in (
                await session.scalars(
                    select(catalog.Source).where(
                        catalog.Source.id.in_({row[1] for row in jobs}),
                        catalog.Source.status == "needs_fix",
                        catalog.Source.status_reason.startswith(LATE),
                    )
                )
            ).all()
        }
    return [
        f"Dữ liệu của bảng {names.get(dataset_id, str(dataset_id))} chỉ tới"
        f" {last:%H:%M %d/%m/%Y} (UTC): nguồn {late[source_id]} đang quá hạn độ mới."
        if last is not None
        else f"Bảng {names.get(dataset_id, str(dataset_id))} chưa nạp được lần nào: nguồn"
        f" {late[source_id]} đang quá hạn độ mới."
        for dataset_id, source_id, last in jobs
        if source_id in late
    ]


async def stale_pipeline_tables(
    org_id: uuid.UUID, dataset_ids: list[uuid.UUID], names: dict[uuid.UUID, str]
) -> list[str]:
    """For each table a pipeline writes whose last finished run (not a preview, not a skipped
    one) failed: it holds the data of the last successful run, old data (AC-06-03-03)."""
    from libs.dataagent_db.models import pipeline as pl

    r = pl.PipelineRun
    out: list[str] = []
    async with scoped_session("svc_pipeline", org_id) as session:
        writers = (
            await session.execute(
                select(pl.Pipeline.id, pl.Pipeline.name, pl.Pipeline.target_dataset_id).where(
                    pl.Pipeline.target_dataset_id.in_(dataset_ids),
                    pl.Pipeline.deleted_at.is_(None),
                )
            )
        ).all()
        for pipeline_id, name, dataset_id in writers:
            last = (
                await session.execute(
                    select(r.status, r.finished_at)
                    .where(
                        r.pipeline_id == pipeline_id,
                        r.mode != "preview",
                        r.status.in_(("succeeded", "failed")),
                    )
                    .order_by(r.finished_at.desc().nulls_last(), r.started_at.desc())
                    .limit(1)
                )
            ).first()
            if last is None or last.status != "failed":
                continue
            ok = await session.scalar(
                select(func.max(r.finished_at)).where(
                    r.pipeline_id == pipeline_id, r.mode != "preview", r.status == "succeeded"
                )
            )
            table = names.get(dataset_id, str(dataset_id))
            out.append(
                f"Dữ liệu cũ: bảng {table} giữ dữ liệu lần chạy thành công cuối"
                + (f" lúc {ok:%H:%M %d/%m/%Y} (UTC)" if ok else "")
                + f", pipeline “{name}” lần chạy gần nhất bị lỗi."
            )
    return out
