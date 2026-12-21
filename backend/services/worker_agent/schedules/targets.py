"""What is scheduled, and what one firing of it does.

`wanted` lists, per organisation, the schedules the data says should exist; clock.py keeps one
Temporal Schedule per item. `fire` is what a Schedule runs when it comes due:
- an active ingestion job: a job_run and the job_run.backfill_requested event worker-ingest loads
  from (the same path as "Chạy lại ngay");
- an active pipeline: a scheduled pipeline_run, skipped as skipped_overlap while a run of it is
  still going and no_overlap is set (UC-06-03), as skipped_upstream while a pipeline it depends on
  has not succeeded that day (BR-112), and not run at all on a day its work calendar does not
  work, the days the schedule preview leaves out;
- an active report schedule: a report_run dated by its as_of_rule and the report_run.requested
  event (report_runs.py);
- an active monitor: its rule judged on the metric's last complete period, and an alert when it
  fires (monitor_runs.py, AL-10), its cron read where the organisation is;
- an organisation's quality pass, hourly: every active rule not checked in the last 24 hours;
- an active connected source's scan_cron and profile_cron: a scan_run (trigger schedule) of that
  kind and its scan_run.created event, as "Quét ngay" makes, not outside the source's scan window
  (peak hours, BR-103, AC-04-02-06), not on its work calendar's days off, not on top of a scan of
  that kind still running;
- an active crawl source: a crawl_run (trigger schedule) and the acquire.run.queued event the
  crawler claims, as the source screen's "Thu ngay" makes, read in Hà Nội time;
- an enabled schedule trigger of a running agent: an agent run of its current configuration as
  the agent's own account (runs.py), not on its work calendar's days off, not on top of a run
  still going when no_overlap is set, nor sooner than min_interval after the last scheduled one;
- an organisation's hourly housekeeping of ingested data (housekeeping.py): expired dead-letter
  records, hand-uploaded tables reminded, hidden and deleted as they expire, sources past their
  freshness SLA to needs_fix;
- an organisation's nightly knowledge lint (knowledge_lint.py, UC-07-11), at 01:30 where the
  organisation is, when it has a served knowledge page;
- an organisation's nightly skill-suggestion scan (skill_suggestions.py, UC-03-07), at 01:30 Hà
  Nội time, when it has analysis sessions;
- the nightly eval run of every active context eval set (nightly_evals.py), once for all
  organisations.

A firing re-reads its row first. A schedule paused, deleted or given another cron since clock.py
last synced fires into nothing, and a minute already served is recognised by the run it created,
so a retried activity does not fire twice.
"""

from __future__ import annotations

import datetime
import hashlib
import logging
import uuid
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, and_, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from libs import clock, cron
from libs.cron import window as scan_window
from libs.dataagent_db import scoped_session, unscoped_session, uuid7
from libs.dataagent_db.models import acquire, agent, catalog, ingest, monitor, org
from libs.dataagent_db.models import pipeline as pl
from libs.dataagent_db.models import workspace as ws
from services.worker_agent import (
    housekeeping,
    knowledge_lint,
    monitor_runs,
    nightly_evals,
    quality,
    report_runs,
    skill_suggestions,
)

logger = logging.getLogger(__name__)

QUALITY_EVERY = datetime.timedelta(hours=24)
QUALITY_CRON = "0 * * * *"
NIGHTLY_EVALS_CRON = "0 2 * * *"
SKILL_SUGGESTIONS_CRON = "30 1 * * *"
# Hourly: a one-hour freshness SLA is told within the hour (housekeeping.py).
HOUSEKEEPING_CRON = "20 * * * *"
UTC = "UTC"
CRAWL_ROLE = "svc_acquire"
AGENT_ROLE = "svc_agent"
# acquire/rules.RUNNING_RUN in the api: a run still going blocks another.
CRAWL_RUNNING = ("queued", "fetching", "extracting")
AGENT_DONE = ("succeeded", "failed", "cancelled")


@dataclass(frozen=True)
class Target:
    kind: str
    cron: str
    zone: str
    org_id: uuid.UUID | None = None
    entity_id: uuid.UUID | None = None

    @property
    def schedule_id(self) -> str:
        return ":".join(str(p) for p in (self.kind, self.org_id, self.entity_id) if p is not None)

    @property
    def fingerprint(self) -> str:
        """Changes when the Schedule must change; kept in its memo."""
        return hashlib.sha256(f"{self.cron}|{self.zone}".encode()).hexdigest()[:16]


KINDS = frozenset(
    {
        "job",
        "pipeline",
        "report",
        "monitor",
        "quality",
        "crawl",
        "agent",
        "nightly-evals",
        "skill-suggestions",
        "scan",
        "profile",
        "housekeeping",
        "knowledge-lint",
    }
)
# The source's scans are read and written as svc_catalog; its calendar as svc_context (org_read).
CATALOG_ROLE = "svc_catalog"
CALENDAR_ROLE = "svc_context"
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def _valid(expr: str | None) -> str | None:
    if not expr:
        return None
    try:
        return cron.check(expr)
    except cron.CronError:
        return None


async def organisations() -> list[uuid.UUID]:
    """Row-level security scopes every session to one organisation and no role may list them all,
    so the organisations are those the outbox relay has seen emit on the outbox of a module that
    schedules (every job, pipeline, report schedule, crawl source and agent was created through
    one)."""
    async with unscoped_session("svc_outbox_relay") as session:
        rows = await session.execute(
            text(
                "SELECT org_id FROM ingest.outbox UNION SELECT org_id FROM pipeline.outbox"
                " UNION SELECT org_id FROM monitor.outbox UNION SELECT org_id FROM acquire.outbox"
                " UNION SELECT org_id FROM agent.outbox UNION SELECT org_id FROM catalog.outbox"
            )
        )
        return [r[0] for r in rows]


def _source_in_use() -> ColumnElement[bool]:
    """A job loads only while its source is in use: a paused, archived or
    deleted source's jobs stop, and those of a connection's source wait for its test (a REST source has none and stays draft)."""
    return ingest.IngestionJob.source_id.in_(
        select(catalog.Source.id).where(
            catalog.Source.deleted_at.is_(None),
            catalog.Source.status.not_in(("paused", "archived")),
            or_(catalog.Source.connection_id.is_(None), catalog.Source.status != "draft"),
        )
    )


async def wanted(org_id: uuid.UUID) -> list[Target]:
    """The schedules this organisation's data asks for; a row with an unreadable cron has none."""
    out: list[Target] = []
    async with scoped_session("svc_ingest", org_id) as session:
        for job_id, expr in await session.execute(
            select(ingest.IngestionJob.id, ingest.IngestionJob.schedule_cron).where(
                ingest.IngestionJob.status == "active",
                ingest.IngestionJob.deleted_at.is_(None),
                ingest.IngestionJob.schedule_cron.is_not(None),
                _source_in_use(),
            )
        ):
            if (checked := _valid(expr)) is not None:
                out.append(Target("job", checked, UTC, org_id, job_id))
        has_rules = await session.scalar(
            select(ingest.QualityRule.id).where(ingest.QualityRule.status == "active").limit(1)
        )
        if has_rules is not None:
            out.append(Target("quality", QUALITY_CRON, UTC, org_id))
    async with scoped_session("svc_pipeline", org_id) as session:
        for pipeline_id, expr, calendar_id in await session.execute(
            select(pl.Pipeline.id, pl.Pipeline.cron, pl.Pipeline.work_calendar_id).where(
                pl.Pipeline.status == "active",
                pl.Pipeline.deleted_at.is_(None),
                pl.Pipeline.cron.is_not(None),
            )
        ):
            if (checked := _valid(expr)) is not None:
                zone = await _calendar_zone(session, calendar_id)
                out.append(Target("pipeline", checked, zone, org_id, pipeline_id))
    async with scoped_session(report_runs.ROLE, org_id) as session:
        # A report or a crawl at 07:00 is 07:00 where the organisation is (GEN-21).
        org_zone = (await clock.org_zone(session, org_id)).key
        for schedule_id, expr in await session.execute(
            select(monitor.ReportSchedule.id, monitor.ReportSchedule.cron).where(
                monitor.ReportSchedule.status == "active",
                monitor.ReportSchedule.deleted_at.is_(None),
            )
        ):
            if (checked := _valid(expr)) is not None:
                out.append(Target("report", checked, org_zone, org_id, schedule_id))
        for monitor_id, expr in await session.execute(
            select(monitor.Monitor.id, monitor.Monitor.schedule_cron).where(
                monitor.Monitor.status == "active", monitor.Monitor.deleted_at.is_(None)
            )
        ):
            if (checked := _valid(expr)) is not None:
                out.append(Target("monitor", checked, org_zone, org_id, monitor_id))
    async with scoped_session(CRAWL_ROLE, org_id) as session:
        for source_id, expr in await session.execute(
            select(acquire.CrawlSource.id, acquire.CrawlSource.schedule_cron).where(
                acquire.CrawlSource.status == "active",
                acquire.CrawlSource.schedule_cron.is_not(None),
            )
        ):
            if (checked := _valid(expr)) is not None:
                out.append(Target("crawl", checked, org_zone, org_id, source_id))
    async with scoped_session(AGENT_ROLE, org_id) as session:
        for trigger_id, expr in await session.execute(
            select(agent.AgentTrigger.id, agent.AgentTrigger.cron)
            .join(agent.AgentDef, agent.AgentDef.id == agent.AgentTrigger.agent_id)
            .where(
                agent.AgentTrigger.kind == "schedule",
                agent.AgentTrigger.enabled.is_(True),
                agent.AgentTrigger.cron.is_not(None),
                agent.AgentDef.status == "running",
            )
        ):
            # In UTC, as the trigger's preview reads it (api agent/routes.py, UC-13-03).
            if (checked := _valid(expr)) is not None:
                out.append(Target("agent", checked, UTC, org_id, trigger_id))
    async with scoped_session(CALENDAR_ROLE, org_id) as session:
        for source_id, scan_expr, profile_expr, calendar_id in await session.execute(
            select(
                catalog.Source.id,
                catalog.Source.scan_cron,
                catalog.Source.profile_cron,
                catalog.Source.work_calendar_id,
            ).where(
                catalog.Source.status == "active",
                catalog.Source.deleted_at.is_(None),
                or_(
                    catalog.Source.scan_cron.is_not(None), catalog.Source.profile_cron.is_not(None)
                ),
            )
        ):
            zone = await _calendar_zone(session, calendar_id)
            for kind, expr in (("scan", scan_expr), ("profile", profile_expr)):
                if (checked := _valid(expr)) is not None:
                    out.append(Target(kind, checked, zone, org_id, source_id))
        if await session.scalar(knowledge_lint.served_pages().limit(1)) is not None:
            out.append(Target("knowledge-lint", knowledge_lint.LINT_CRON, org_zone, org_id))
    async with scoped_session(housekeeping.INGEST_ROLE, org_id) as session:
        ingests = await session.scalar(select(ingest.IngestionJob.id).limit(1))
    async with scoped_session(housekeeping.CATALOG_ROLE, org_id) as session:
        uploads = await session.scalar(
            select(catalog.Dataset.id).where(catalog.Dataset.origin == "upload").limit(1)
        )
    if ingests is not None or uploads is not None:
        out.append(Target("housekeeping", HOUSEKEEPING_CRON, UTC, org_id))
    async with scoped_session(skill_suggestions.WORKSPACE_ROLE, org_id) as session:
        has_sessions = await session.scalar(
            select(ws.Workspace.id).where(ws.Workspace.deleted_at.is_(None)).limit(1)
        )
    if has_sessions is not None:
        out.append(
            Target("skill-suggestions", SKILL_SUGGESTIONS_CRON, nightly_evals.ZONE.key, org_id)
        )
    return out


def global_targets() -> list[Target]:
    """Schedules of no one organisation: nightly_evals finds the eval sets itself."""
    return [Target("nightly-evals", NIGHTLY_EVALS_CRON, nightly_evals.ZONE.key)]


async def _calendar_zone(session: AsyncSession, calendar_id: uuid.UUID | None) -> str:
    """The zone a pipeline's cron is read in: its work calendar's, as the schedule preview reads it,
    else UTC."""
    if calendar_id is None:
        return UTC
    zone = await session.scalar(
        select(org.WorkCalendar.time_zone).where(org.WorkCalendar.id == calendar_id)
    )
    return zone or UTC


async def _working(session: AsyncSession, calendar_id: uuid.UUID, day: datetime.date) -> bool:
    calendar = await session.scalar(
        select(org.WorkCalendar).where(org.WorkCalendar.id == calendar_id)
    )
    if calendar is None:
        return True
    kind = await session.scalar(
        select(org.WorkCalendarDay.kind).where(
            org.WorkCalendarDay.calendar_id == calendar_id, org.WorkCalendarDay.day == day
        )
    )
    if kind == "holiday":
        return False
    if kind == "working_override":
        return True
    return day.isoweekday() not in (calendar.weekend_days or [])


async def fire(
    kind: str, org_id: uuid.UUID | None, entity_id: uuid.UUID | None, at: datetime.datetime
) -> str:
    """One firing of a schedule for the minute of `at`; returns what it did, for the workflow's
    result in the Temporal UI."""
    minute = at.astimezone(datetime.UTC).replace(second=0, microsecond=0)
    if kind == "nightly-evals":
        requested = await nightly_evals.request_all(minute)
        return f"requested {len(requested)}"
    if org_id is None:
        raise ValueError(f"a {kind} schedule belongs to an organisation")
    if kind == "quality":
        return f"checked {await _quality(org_id)}"
    if kind == "housekeeping":
        done = await housekeeping.run(org_id, minute)
        return ", ".join(f"{k} {v}" for k, v in done.items())
    if kind == "knowledge-lint":
        return f"linted {await knowledge_lint.nightly(org_id, minute)}"
    if kind == "skill-suggestions":
        return f"suggested {await skill_suggestions.scan(org_id, minute)}"
    if entity_id is None:
        raise ValueError(f"a {kind} schedule names its row")
    if kind in ("scan", "profile"):
        return await _scan(org_id, entity_id, minute, kind)
    if kind == "job":
        return await _job(org_id, entity_id, minute)
    if kind == "pipeline":
        return await _pipeline(org_id, entity_id, minute)
    if kind == "report":
        return await _report(org_id, entity_id, minute)
    if kind == "monitor":
        return await monitor_runs.evaluate(org_id, entity_id, minute)
    if kind == "crawl":
        return await _crawl(org_id, entity_id, minute)
    if kind == "agent":
        return await _agent(org_id, entity_id, minute)
    raise ValueError(f"unknown schedule kind {kind}")


def _due(expr: str | None, local: datetime.datetime) -> bool:
    """Whether the row's current cron fires at this local minute: a Schedule not yet synced to a
    changed cron fires into nothing instead of at the old time."""
    try:
        return expr is not None and cron.matches(expr, local)
    except ValueError:
        return False


async def _job(org_id: uuid.UUID, job_id: uuid.UUID, minute: datetime.datetime) -> str:
    async with scoped_session("svc_ingest", org_id) as session:
        job = await session.scalar(
            select(ingest.IngestionJob).where(
                ingest.IngestionJob.id == job_id,
                ingest.IngestionJob.status == "active",
                ingest.IngestionJob.deleted_at.is_(None),
                _source_in_use(),
            )
        )
        if job is None or not _due(job.schedule_cron, minute):
            return "not due"
        served = await session.scalar(
            select(ingest.JobRun.id).where(
                ingest.JobRun.job_id == job.id, ingest.JobRun.started_at >= minute
            )
        )
        actor = job.updated_by or job.created_by
        if served is not None or actor is None:
            return "already served" if served is not None else "no actor"
        run = ingest.JobRun(id=uuid7(), org_id=org_id, job_id=job.id, status="running")
        session.add(run)
        session.add(
            ingest.Outbox(
                id=uuid7(),
                org_id=org_id,
                aggregate_type="job_run",
                aggregate_id=run.id,
                event_type="job_run.backfill_requested",
                payload={
                    "job_run_id": str(run.id),
                    "job_id": str(job.id),
                    "data_space_id": str(job.data_space_id),
                    "principal_id": str(actor),
                    "scheduled": True,
                },
            )
        )
        return f"job_run {run.id}"


async def _pipeline(org_id: uuid.UUID, pipeline_id: uuid.UUID, minute: datetime.datetime) -> str:
    async with scoped_session("svc_pipeline", org_id) as session:
        row = await session.scalar(
            select(pl.Pipeline).where(
                pl.Pipeline.id == pipeline_id,
                pl.Pipeline.status == "active",
                pl.Pipeline.deleted_at.is_(None),
            )
        )
        if row is None:
            return "not due"
        zone = ZoneInfo(await _calendar_zone(session, row.work_calendar_id))
        local = minute.astimezone(zone).replace(tzinfo=None)
        if not _due(row.cron, local):
            return "not due"
        if row.work_calendar_id is not None and not await _working(
            session, row.work_calendar_id, local.date()
        ):
            return "not a working day"
        served = await session.scalar(
            select(pl.PipelineRun.id).where(
                pl.PipelineRun.pipeline_id == row.id,
                pl.PipelineRun.mode == "scheduled",
                pl.PipelineRun.started_at >= minute,
            )
        )
        if served is not None:
            return "already served"
        # BR-112, AC-06-03-04: a pipeline runs for a period only when every pipeline it depends
        # on succeeded for that period (its working day, in its calendar's zone). Otherwise the
        # run is recorded as skipped, naming what it waited for, and nothing runs.
        waiting = await _upstream_waiting(session, row, local.date(), zone)
        if waiting:
            run = pl.PipelineRun(
                id=uuid7(),
                org_id=org_id,
                pipeline_id=row.id,
                mode="scheduled",
                status="skipped_upstream",
                finished_at=_now(),
                error=(
                    f"Pipeline gốc {', '.join(waiting)} chưa chạy thành công cho kỳ"
                    f" {local.date():%d/%m/%Y}: lượt này không chạy."
                )[:2000],
            )
            session.add(run)
            return f"pipeline_run {run.id} skipped_upstream"
        running = await session.scalar(
            select(pl.PipelineRun.id).where(
                pl.PipelineRun.pipeline_id == row.id,
                pl.PipelineRun.mode != "preview",
                pl.PipelineRun.status == "running",
            )
        )
        skipped = running is not None and row.no_overlap
        run = pl.PipelineRun(
            id=uuid7(),
            org_id=org_id,
            pipeline_id=row.id,
            mode="scheduled",
            status="skipped_overlap" if skipped else "running",
            finished_at=_now() if skipped else None,
        )
        session.add(run)
        if not skipped:
            # A pipeline saved as a table refreshes that table (its next version); one without a
            # table is measured. A failure keeps the table as it was (pipelines._after_failure).
            refresh = row.target_dataset_id is not None
            session.add(
                pl.Outbox(
                    id=uuid7(),
                    org_id=org_id,
                    aggregate_type="pipeline_run",
                    aggregate_id=run.id,
                    event_type=(
                        "pipeline.materialize_requested" if refresh else "pipeline_run.requested"
                    ),
                    payload={
                        "pipeline_run_id": str(run.id),
                        "pipeline_id": str(row.id),
                        "data_space_id": str(row.data_space_id),
                        "mode": "scheduled",
                        "requested_by": str(row.owner_id),
                        **(
                            {
                                "overwrite_dataset_id": str(row.target_dataset_id),
                                "table_name": row.name,
                            }
                            if refresh
                            else {}
                        ),
                    },
                )
            )
        return f"pipeline_run {run.id} {run.status}"


async def _upstream_waiting(
    session: AsyncSession, row: pl.Pipeline, day: datetime.date, zone: ZoneInfo
) -> list[str]:
    """The names of the pipelines `row` depends on that have no succeeded run (not a preview)
    started on `day` in `zone`: their period is not done, so `row`'s is not either."""
    upstream = list(row.depends_on_pipeline_ids or [])
    if not upstream:
        return []
    start = datetime.datetime.combine(day, datetime.time(), zone)
    end = start + datetime.timedelta(days=1)
    done = set(
        (
            await session.scalars(
                select(pl.PipelineRun.pipeline_id).where(
                    pl.PipelineRun.pipeline_id.in_(upstream),
                    pl.PipelineRun.mode != "preview",
                    pl.PipelineRun.status == "succeeded",
                    pl.PipelineRun.started_at >= start,
                    pl.PipelineRun.started_at < end,
                )
            )
        ).all()
    )
    missing = [p for p in upstream if p not in done]
    if not missing:
        return []
    names: dict[uuid.UUID, str] = dict(
        (
            await session.execute(
                select(pl.Pipeline.id, pl.Pipeline.name).where(pl.Pipeline.id.in_(missing))
            )
        )
        .tuples()
        .all()
    )
    return [f"“{names.get(p, str(p))}”" for p in missing]


async def _report(org_id: uuid.UUID, schedule_id: uuid.UUID, minute: datetime.datetime) -> str:
    async with scoped_session(report_runs.ROLE, org_id) as session:
        local = minute.astimezone(await clock.org_zone(session, org_id))
        row = await session.scalar(
            select(monitor.ReportSchedule).where(
                monitor.ReportSchedule.id == schedule_id,
                monitor.ReportSchedule.status == "active",
                monitor.ReportSchedule.deleted_at.is_(None),
            )
        )
        if row is None or not _due(row.cron, local.replace(tzinfo=None)):
            return "not due"
        served = await session.scalar(
            select(monitor.ReportRun.id).where(
                monitor.ReportRun.report_schedule_id == row.id,
                monitor.ReportRun.trigger == "schedule",
                monitor.ReportRun.created_at >= minute,
            )
        )
        if served is not None:
            return "already served"
        as_of = report_runs.as_of_for(row.as_of_rule, local.date())
        run = monitor.ReportRun(
            id=uuid7(),
            org_id=org_id,
            report_schedule_id=row.id,
            kind=row.kind,
            as_of=as_of or local.date(),
            trigger="schedule",
            # A rule this worker cannot read fails the run instead of dating it wrongly.
            status="running" if as_of is not None else "failed",
            checks={}
            if as_of is not None
            else {"error": f"Không hiểu quy tắc ngày {row.as_of_rule}"},
            finished_at=None if as_of is not None else _now(),
        )
        session.add(run)
        if as_of is not None:
            session.add(
                monitor.Outbox(
                    id=uuid7(),
                    org_id=org_id,
                    aggregate_type="report_run",
                    aggregate_id=run.id,
                    event_type=report_runs.EVENT_TYPE,
                    payload={
                        "report_run_id": str(run.id),
                        "report_schedule_id": str(row.id),
                        "data_space_id": str(row.data_space_id),
                        "kind": row.kind,
                        "as_of": as_of.isoformat(),
                        "trigger": "schedule",
                        "status": "running",
                        "requested_by": str(row.owner_id),
                    },
                )
            )
        return f"report_run {run.id} {run.status}"


async def _scan(
    org_id: uuid.UUID, source_id: uuid.UUID, minute: datetime.datetime, kind: str
) -> str:
    """A scheduled scan of a source (UC-04-05): a schema scan on scan_cron, a profile on
    profile_cron. Not outside the source's scan window, its peak hours (AC-04-02-06), nor on a
    day off of its calendar; a profile reads a large table by sampling it (schema_scans)."""
    kind_of_run = "schema" if kind == "scan" else "profile"
    async with scoped_session(CALENDAR_ROLE, org_id) as session:
        row = await session.scalar(
            select(catalog.Source).where(
                catalog.Source.id == source_id,
                catalog.Source.status == "active",
                catalog.Source.deleted_at.is_(None),
            )
        )
        if row is None:
            return "not due"
        local = minute.astimezone(ZoneInfo(await _calendar_zone(session, row.work_calendar_id)))
        local = local.replace(tzinfo=None)
        if not _due(row.scan_cron if kind == "scan" else row.profile_cron, local):
            return "not due"
        if row.work_calendar_id is not None and not await _working(
            session, row.work_calendar_id, local.date()
        ):
            return "not a working day"
        try:
            allowed = scan_window.in_window(
                row.scan_window, WEEKDAYS[local.weekday()], local.hour * 60 + local.minute
            )
        except scan_window.WindowInvalid:
            allowed = False
        if not allowed:
            return "outside the scan window"
    async with scoped_session(CATALOG_ROLE, org_id) as session:
        source = await session.scalar(
            select(catalog.Source).where(catalog.Source.id == source_id).with_for_update()
        )
        if source is None:
            return "not due"
        served = await session.scalar(
            select(catalog.ScanRun.id).where(
                catalog.ScanRun.source_id == source_id,
                catalog.ScanRun.kind == kind_of_run,
                or_(
                    catalog.ScanRun.status == "running",
                    and_(
                        catalog.ScanRun.trigger == "schedule",
                        catalog.ScanRun.started_at >= minute,
                    ),
                ),
            )
        )
        if served is not None:
            return "a scan of this kind is running or this minute was served"
        run = catalog.ScanRun(
            id=uuid7(), org_id=org_id, source_id=source_id, kind=kind_of_run, trigger="schedule"
        )
        session.add(run)
        await session.flush()
        session.add(
            catalog.Outbox(
                id=uuid7(),
                org_id=org_id,
                aggregate_type="scan_run",
                aggregate_id=run.id,
                event_type="scan_run.created",
                payload={
                    "scan_run_id": str(run.id),
                    "source_id": str(source_id),
                    "data_space_id": str(source.data_space_id),
                    "kind": kind_of_run,
                    "trigger": "schedule",
                    "tables": None,
                    "requested_by": None,
                },
            )
        )
        return f"scan_run {run.id}"


async def _crawl(org_id: uuid.UUID, source_id: uuid.UUID, minute: datetime.datetime) -> str:
    async with scoped_session(CRAWL_ROLE, org_id) as session:
        local = minute.astimezone(await clock.org_zone(session, org_id))
        # The source row first, as the api's run-now locks it: two firings never both start one.
        source = await session.scalar(
            select(acquire.CrawlSource)
            .where(acquire.CrawlSource.id == source_id, acquire.CrawlSource.status == "active")
            .with_for_update()
        )
        if source is None or not _due(source.schedule_cron, local.replace(tzinfo=None)):
            return "not due"
        # BR-174, as the api checks it before a run and the crawler again when it claims one.
        due_at = source.legal_review_due_at
        if source.legal_status != "approved" or due_at is None or due_at <= minute:
            return "legal review not in force"
        running = await session.scalar(
            select(acquire.CrawlRun.id).where(
                acquire.CrawlRun.source_id == source.id,
                acquire.CrawlRun.status.in_(CRAWL_RUNNING),
            )
        )
        if running is not None:
            return "a run is still going"
        run = acquire.CrawlRun(
            id=uuid7(),
            org_id=org_id,
            source_id=source.id,
            schema_version_id=source.active_schema_version_id,
            trigger="schedule",
        )
        session.add(run)
        await session.flush()
        await session.refresh(run)
        session.add(
            acquire.Outbox(
                id=uuid7(),
                org_id=org_id,
                aggregate_type="crawl_run",
                aggregate_id=run.id,
                event_type="acquire.run.queued",
                payload={
                    "run_id": str(run.id),
                    "source_id": str(source.id),
                    "data_space_id": str(source.data_space_id),
                    "trigger": run.trigger,
                    "schema_version_id": str(run.schema_version_id)
                    if run.schema_version_id
                    else None,
                    "status": run.status,
                },
            )
        )
        return f"crawl_run {run.id}"


async def _agent(org_id: uuid.UUID, trigger_id: uuid.UUID, minute: datetime.datetime) -> str:
    async with scoped_session(AGENT_ROLE, org_id) as session:
        trigger = await session.scalar(
            select(agent.AgentTrigger).where(
                agent.AgentTrigger.id == trigger_id,
                agent.AgentTrigger.kind == "schedule",
                agent.AgentTrigger.enabled.is_(True),
            )
        )
        if trigger is None or not _due(trigger.cron, minute):
            return "not due"
        # The agent row locked: its runs are counted and one added under that lock.
        owner = await session.scalar(
            select(agent.AgentDef)
            .where(agent.AgentDef.id == trigger.agent_id, agent.AgentDef.status == "running")
            .with_for_update()
        )
        if owner is None or owner.current_config_version is None:
            return "agent not running"
        if trigger.work_calendar_id is not None and not await _working(
            session, trigger.work_calendar_id, minute.date()
        ):
            return "not a working day"
        scheduled = select(agent.AgentRun.id).where(
            agent.AgentRun.agent_id == owner.id,
            agent.AgentRun.trigger_kind == "schedule",
            agent.AgentRun.trigger_ref == str(trigger.id),
        )
        if await session.scalar(scheduled.where(agent.AgentRun.created_at >= minute)):
            return "already served"
        if trigger.min_interval is not None and await session.scalar(
            scheduled.where(agent.AgentRun.created_at > minute - trigger.min_interval)
        ):
            return "within min_interval"
        if trigger.no_overlap and await session.scalar(
            select(agent.AgentRun.id).where(
                agent.AgentRun.agent_id == owner.id,
                agent.AgentRun.is_test.is_(False),
                agent.AgentRun.status.not_in(AGENT_DONE),
            )
        ):
            return "a run is still going"
        # No initiator: runs.py runs it as the agent's own account (owner.account_user_id).
        run = agent.AgentRun(
            id=uuid7(),
            org_id=org_id,
            agent_id=owner.id,
            config_version=owner.current_config_version,
            data_space_id=owner.data_space_id,
            trigger_kind="schedule",
            trigger_ref=str(trigger.id),
            is_test=False,
        )
        session.add(run)
        await session.flush()
        await session.refresh(run)
        session.add(
            agent.Outbox(
                id=uuid7(),
                org_id=org_id,
                aggregate_type="agent_run",
                aggregate_id=run.id,
                event_type="run.status_changed",
                payload={
                    "run_id": str(run.id),
                    "agent_id": str(owner.id),
                    "config_version": run.config_version,
                    "is_test": False,
                    "previous_status": None,
                    "status": run.status,
                },
            )
        )
        return f"agent run {run.id}"


async def _quality(org_id: uuid.UUID) -> int:
    due_before = _now() - QUALITY_EVERY
    async with scoped_session("svc_ingest", org_id) as session:
        rules = (
            await session.scalars(
                select(ingest.QualityRule).where(ingest.QualityRule.status == "active")
            )
        ).all()
        due = []
        for rule in rules:
            last = await session.scalar(
                select(ingest.QualityResult.checked_at)
                .where(ingest.QualityResult.rule_id == rule.id)
                .order_by(ingest.QualityResult.checked_at.desc())
                .limit(1)
            )
            if last is None or last < due_before:
                due.append(rule.id)
    for rule_id in due:
        # Each rule runs with its own author's rights (quality.evaluate).
        await quality.evaluate(org_id, rule_id, run_kind="scheduled", run_ref=None)
    return len(due)
