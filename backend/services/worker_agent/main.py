"""worker-agent: the agent-execution block of ADR-28.

Run: `python -m services.worker_agent.main` with backend/ on PYTHONPATH.

Polls the outboxes in three lanes (`LANES`), each its own loop, so an agent turn or a snapshot never
waits on, or holds up, the short events: each event is leased, handled and acked on its own
(libs/dataagent_db/outbox_relay.py; handlers are idempotent).

It handles `question.received` from qa.outbox, `hitl.resolved` from inbox.outbox,
`writeback.submitted` from pipeline.outbox, and `hitl.requested` from the outbox of every
schema that has one, in the main database and in the audit database (whose outbox is read
through its own connection key, svc_outbox_relay_audit).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import time
import uuid
from collections.abc import Mapping
from functools import partial

from sqlalchemy import select, text

from libs import language, metrics
from libs.contracts import events
from libs.dataagent_db import outbox_relay, scoped_session, unscoped_session
from libs.dataagent_db.models import org
from libs.dataagent_db.outbox_relay import EventSource, Handler, OutboxTableSource
from services.worker_agent import (
    agent_evals,
    alert_delivery,
    audit_exports,
    audit_requests,
    background_tasks,
    crawl_schemas,
    dead_letter,
    derived,
    dictionary,
    eval_runs,
    exports,
    feedback_reviews,
    feedback_to_eval,
    forecasting,
    hitl,
    ingest_notices,
    knowledge_composer,
    knowledge_lint,
    liked,
    marts,
    metric_changes,
    monitor_backtests,
    monitor_versions,
    notebook_agent,
    periods,
    pipelines,
    policy_backtests,
    prep,
    product_scope,
    product_use,
    proposals,
    quality,
    query_runs,
    questions,
    replay,
    report_runs,
    resolutions,
    rest_tries,
    reviews,
    runs,
    schema_scans,
    semantic_review,
    session_reports,
    skill_evals,
    skill_retire,
    skill_runs,
    snapshots,
    source_tests,
    telemetry,
    tiles,
    uploads,
    writeback_diffs,
    writeback_exec,
)
from services.worker_agent.channels import actions as channel_actions
from services.worker_agent.channels import gateway as channels
from services.worker_agent.documents import extracted_dataset, extraction, indexed
from services.worker_agent.documents import sync as document_sync
from services.worker_agent.eval_jobs import followups as eval_followups
from services.worker_agent.providers.registry import ProviderRegistry
from services.worker_agent.schedules import clock

logger = logging.getLogger(__name__)

POLL_SECONDS = float(os.environ.get("WORKER_AGENT_POLL_SECONDS", "0.5"))
BATCH = int(os.environ.get("WORKER_AGENT_BATCH", "10"))


# The organisations' locales, read once per process lifetime and kept LOCALE_TTL_S: a locale
# changes seldom, and an event should not pay a query for it.
LOCALE_TTL_S = 600.0
_locales: dict[uuid.UUID, tuple[float, str | None]] = {}


async def org_locale(org_id: uuid.UUID | None) -> str | None:
    if org_id is None:
        return None
    cached = _locales.get(org_id)
    if cached is not None and time.monotonic() - cached[0] < LOCALE_TTL_S:
        return cached[1]
    try:
        async with scoped_session("svc_qa", org_id) as session:
            locale = await session.scalar(
                select(org.Organization.locale).where(org.Organization.id == org_id)
            )
    except Exception:  # noqa: BLE001 - presentation only: the default locale, never a lost event
        logger.warning("worker-agent | locale of org %s unread, using the default", org_id)
        return None
    _locales[org_id] = (time.monotonic(), locale)
    return locale


SERVICE = "worker-agent"


async def _in_locale(event: outbox_relay.Event, handler: Handler) -> None:
    # What the handler writes for a person (a number, a chip, a refusal's sentence) is in the
    # organisation's locale (GEN-41).
    with language.use_locale(await org_locale(event.org_id)):
        await metrics.timed_event(SERVICE, event.event_type, partial(handler, event))


async def run_once(source: EventSource, handlers: Mapping[str, Handler], batch: int = BATCH) -> int:
    """Claim one batch and handle it; returns how many events were claimed."""
    return await outbox_relay.relay(source, handlers, batch=batch, run=_in_locale)


async def acknowledge(event: outbox_relay.Event) -> None:
    """A record (libs/contracts/events.RECORD_ONLY): claimed only so it leaves the pending rows."""


HANDLERS: dict[str, Handler] = {
    **dict.fromkeys(events.RECORD_ONLY, acknowledge),
    **channels.HANDLERS,
    **channel_actions.HANDLERS,
    **questions.HANDLERS,
    **replay.HANDLERS,
    **report_runs.HANDLERS,
    **hitl.HANDLERS,
    **resolutions.HANDLERS,
    **source_tests.HANDLERS,
    **schema_scans.HANDLERS,
    **dictionary.HANDLERS,
    **query_runs.HANDLERS,
    **tiles.HANDLERS,
    **session_reports.HANDLERS,
    **uploads.HANDLERS,
    **ingest_notices.HANDLERS,
    **proposals.HANDLERS,
    **exports.HANDLERS,
    **liked.HANDLERS,
    **notebook_agent.HANDLERS,
    **feedback_reviews.HANDLERS,
    **feedback_to_eval.HANDLERS,
    **runs.HANDLERS,
    **dead_letter.HANDLERS,
    **agent_evals.HANDLERS,
    **skill_runs.HANDLERS,
    **skill_retire.HANDLERS,
    **policy_backtests.HANDLERS,
    **eval_runs.HANDLERS,
    **eval_followups.HANDLERS,
    **metric_changes.HANDLERS,
    **derived.HANDLERS,
    **snapshots.HANDLERS,
    **semantic_review.HANDLERS,
    **reviews.HANDLERS,
    **pipelines.HANDLERS,
    **prep.HANDLERS,
    **marts.HANDLERS,
    **quality.HANDLERS,
    **periods.HANDLERS,
    **forecasting.HANDLERS,
    **indexed.HANDLERS,
    **extraction.HANDLERS,
    **extracted_dataset.HANDLERS,
    **document_sync.HANDLERS,
    **product_use.HANDLERS,
    **monitor_backtests.HANDLERS,
    **audit_exports.HANDLERS,
    **audit_requests.HANDLERS,
    **skill_evals.HANDLERS,
    **writeback_diffs.HANDLERS,
    **writeback_exec.HANDLERS,
    **crawl_schemas.HANDLERS,
    **knowledge_lint.HANDLERS,
    **knowledge_composer.HANDLERS,
    **product_scope.HANDLERS,
    **monitor_versions.HANDLERS,
    **alert_delivery.HANDLERS,
    **background_tasks.HANDLERS,
}
AUDIT_RELAY = "svc_outbox_relay_audit"

# Bulkheads: each lane is its own loop, one event at a time, so a minutes-long agent turn or a
# 20-million-row snapshot never holds up an approval, an alert or another lane's work. A type not
# named here is `default`.
ASK_LANE = frozenset(questions.HANDLERS) | set(replay.HANDLERS) | set(notebook_agent.HANDLERS)
HEAVY_LANE = frozenset(
    event_type
    for module in (
        audit_exports,
        crawl_schemas,
        derived,
        document_sync,
        exports,
        extracted_dataset,
        extraction,
        forecasting,
        marts,
        monitor_backtests,
        pipelines,
        policy_backtests,
        prep,
        query_runs,
        report_runs,
        runs,
        schema_scans,
        skill_runs,
        snapshots,
        source_tests,
        uploads,
        writeback_diffs,
        writeback_exec,
    )
    for event_type in module.HANDLERS
)
LANE_BATCH = {"ask": 1, "heavy": 1, "default": BATCH}


def lane_of(event_type: str) -> str:
    if event_type in ASK_LANE:
        return "ask"
    return "heavy" if event_type in HEAVY_LANE else "default"


def by_lane(found: list[OutboxTableSource]) -> dict[str, list[OutboxTableSource]]:
    """Each source split into one per lane its event types fall in."""
    lanes: dict[str, list[OutboxTableSource]] = {lane: [] for lane in LANE_BATCH}
    for source in found:
        for lane in LANE_BATCH:
            types = frozenset(t for t in source.event_types if lane_of(t) == lane)
            if types:
                lanes[lane].append(
                    OutboxTableSource(schema=source.schema, event_types=types, role=source.role)
                )
    return lanes


async def _outbox_schemas(role: str) -> list[str]:
    """The schemas whose outbox this connection may claim from (its grants decide)."""
    async with unscoped_session(role) as session:
        rows = await session.execute(
            text(
                "SELECT table_schema FROM information_schema.tables "
                "WHERE table_name = 'outbox' ORDER BY table_schema"
            )
        )
        return [r[0] for r in rows]


async def sources() -> list[OutboxTableSource]:
    found: list[OutboxTableSource] = []
    for schema in await _outbox_schemas("svc_outbox_relay"):
        # Any module may ask for an audit record (audit_requests.py), and write a record.
        types = {hitl.EVENT_TYPE} | set(audit_requests.HANDLERS) | events.RECORD_ONLY
        if schema == "qa":
            types |= set(questions.HANDLERS) | set(replay.HANDLERS) | set(exports.HANDLERS)
            # A liked exploratory answer proposed as a verified query (liked.py, R1-08).
            types |= set(liked.HANDLERS)
            # The reporter told how their report was decided (feedback_reviews.py, UC-01-05).
            types |= set(feedback_reviews.HANDLERS)
            # A confirmed report sent to an eval set becomes its item (feedback_to_eval.py).
            types |= set(feedback_to_eval.HANDLERS)
        if schema == "inbox":
            # Claiming stamps published_at, so this worker is the one consumer of hitl.resolved
            # until Debezium gives each consumer its own group (ADR-06).
            types |= set(resolutions.HANDLERS) | {proposals.DECIDED}
            # The channel gateway tells a request's assignee outside the app (channels/).
            types |= channels.INBOX_EVENTS
        if schema == "notify":
            types |= channels.NOTIFY_EVENTS
            # AC-08-06-05: a decision taken on a card outside the app, resolved and audited.
            types |= set(channel_actions.HANDLERS)
        if schema == "catalog":
            types |= set(source_tests.HANDLERS) | set(schema_scans.HANDLERS) | set(derived.HANDLERS)
            # AN-07: a scan's new tables get their descriptions drafted for the steward.
            types |= set(dictionary.HANDLERS)
            # DF-05: a version written whole becomes its Parquet snapshot.
            types |= set(snapshots.HANDLERS)
            # AC-07-13-04: a dataset version's certification revoked suspends its data products.
            types |= {product_scope.DATASET_REVOKED}
        if schema == "query":
            types |= set(query_runs.HANDLERS)
        if schema == "governance":
            types |= set(policy_backtests.HANDLERS)
        if schema == "eval":
            # A closed run handed to whoever started it (eval_jobs/followups.py).
            types |= set(eval_runs.HANDLERS) | set(eval_followups.HANDLERS)
        if schema == "integration":
            # PL-02: the relay's notice of an event that died (dead_letter.py).
            types |= set(dead_letter.HANDLERS)
        if schema == "workspace":
            # session_report.status_changed is claimed whatever its status (publish, approval):
            # nothing else consumes it yet, and session_reports acts on `checking` alone.
            types |= set(tiles.HANDLERS) | set(session_reports.HANDLERS)
            # UC-02-06: an agent asked in a notebook tile (notebook_agent.py).
            types |= set(notebook_agent.HANDLERS)
        if schema == "skill":
            types |= {proposals.PUBLISH, proposals.SHARE} | set(skill_runs.HANDLERS)
            # A version's :test (skill_evals.py, UC-03-04).
            types |= set(skill_evals.HANDLERS)
            # UC-03-06: a retired version's sessions move on and its owners are told.
            types |= set(skill_retire.HANDLERS)
        if schema == "pipeline":
            types |= {proposals.WRITEBACK} | set(pipelines.HANDLERS) | set(prep.HANDLERS)
            types |= set(marts.HANDLERS)
            # A writeback's preview diff (writeback_diffs.py, UC-06-04 step 2), and its execution
            # once approved, in its window (writeback_exec.py).
            types |= set(writeback_diffs.HANDLERS) | set(writeback_exec.HANDLERS)
        if schema == "ingest":
            types |= set(uploads.HANDLERS)
            # A job that keeps failing (its source to needs_fix) or took new columns: its owner told.
            types |= set(ingest_notices.HANDLERS)
        if schema == "context":
            # One handler per event: metric_changes previews a metric version (with the eval run
            # semantic_review's overlay makes), semantic_review the other drafts, reviews a
            # submitted data product.
            types |= set(metric_changes.HANDLERS) | set(semantic_review.HANDLERS)
            types |= {reviews.PRODUCT, proposals.KNOWLEDGE_SUBMITTED}
            # UC-07-11: a lint asked for, and a handled finding closing its card (knowledge_lint.py).
            types |= set(knowledge_lint.HANDLERS)
            # AC-07-13-04: a metric retired or decertified suspends its data products.
            types |= set(product_scope.CONTEXT_EVENTS)
            # AC-08-01-03: a new certified version pauses the monitors of its metric.
            types |= set(monitor_versions.HANDLERS)
            # The access request a data product's use asks for, opened as svc_org (product_use.py).
            types |= set(product_use.HANDLERS)
        if schema == "document":
            # worker-document claims its own types from the same outbox; this is the ready one.
            types |= set(indexed.HANDLERS)
            # A schema's test on sample documents (documents/extraction.py, BR-110).
            types |= set(extraction.HANDLERS)
            # DI-17: an activated schema run over its collection, a document that left or a fixed
            # value reloads the collection's extracted dataset (documents/extracted_dataset.py).
            types |= set(extracted_dataset.HANDLERS)
            # A document source's sync (documents/sync.py, UC-05-01 1a): object stores only.
            types |= set(document_sync.HANDLERS)
        if schema == "agent":
            # The one consumer of run.status_changed: the run executor (runs.py, ADR-37 stand-in).
            types |= set(runs.HANDLERS)
            # An agent version's eval run, the gate before it is deployed (agent_evals.py).
            types |= set(agent_evals.HANDLERS)
            types |= set(uploads.HANDLERS) | set(quality.HANDLERS)
            # UC-08-05: a background task asks its requester to confirm (background_tasks.py).
            types |= set(background_tasks.AGENT_EVENTS)
        if schema == "org":
            # AC-08-05-05: a member removed from a Data Space loses the tasks running there.
            types |= set(background_tasks.ORG_EVENTS)
        if schema == "monitor":
            # Run now and the scheduler both request a report run here (report_runs.py).
            types |= set(report_runs.HANDLERS)
            # A rule's backtest (monitor_backtests.py): this worker is the one consumer of
            # monitor.created/updated, whose pending backtest it runs.
            types |= set(monitor_backtests.HANDLERS)
            # AC-08-02-01: an alert told to its watchers, in the app and on their channels.
            types |= set(alert_delivery.HANDLERS)
        if schema == "period":
            types |= set(periods.HANDLERS)
        if schema == "forecast":
            # A queued job is trained here; a submitted version opens the owner's proposal.
            types |= set(forecasting.HANDLERS)
        if schema == "acquire":
            # KB-04: the crawler asks for a proposed schema; it claims the other acquire events.
            types |= set(crawl_schemas.HANDLERS)
            # UC-07-10: a consolidated dataset version published updates the pages citing it.
            types |= set(knowledge_composer.HANDLERS)
        if schema == "conflict":
            types |= {reviews.AUTHORITY}
        if schema == "document":
            types |= {reviews.VALIDITY}
        found.append(OutboxTableSource(schema=schema, event_types=frozenset(types)))
    try:
        audit = await _outbox_schemas(AUDIT_RELAY)
    except RuntimeError:
        # No URL for the audit database: requests raised by the audit module wait until it is set.
        logger.warning("worker-agent | DATAAGENT_DB_URL__%s is not set", AUDIT_RELAY.upper())
        audit = []
    # The audit database's requests, and its exports to write (audit_exports.py).
    audit_types = frozenset({hitl.EVENT_TYPE} | set(audit_exports.HANDLERS))
    found += [OutboxTableSource(schema=s, event_types=audit_types, role=AUDIT_RELAY) for s in audit]
    return found


def _said_if_failed(task: asyncio.Task[None]) -> None:
    if not task.cancelled() and task.exception() is not None:
        logger.error(
            "worker-agent | Temporal worker stopped: no schedule fires, no eval run goes on",
            exc_info=task.exception(),
        )


async def _serve(lane: str, claimed_from: list[OutboxTableSource], stop: asyncio.Event) -> None:
    while not stop.is_set():
        handled = 0
        for source in claimed_from:
            try:
                handled += await run_once(source, HANDLERS, batch=LANE_BATCH[lane])
            except Exception:
                logger.exception("worker-agent | %s lane: batch failed; retrying", lane)
        metrics.polled(SERVICE)
        if not handled:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=POLL_SECONDS)


async def run(stop: asyncio.Event) -> None:
    lanes = by_lane(await sources())
    # The REST connector's try waits on Redis, answered while its form waits (rest_tries.py).
    redis = rest_tries.redis_from_env()
    tries_loop = asyncio.create_task(rest_tries.run(redis, stop)) if redis is not None else None
    # Every schedule fires from Temporal (schedules/clock.py), not from this loop.
    schedules = asyncio.create_task(clock.serve(stop))
    # The schedules and the eval runs stop with it: said at once, not when the worker stops.
    schedules.add_done_callback(_said_if_failed)
    await asyncio.gather(*(_serve(lane, found, stop) for lane, found in lanes.items()))
    if tries_loop is not None:
        await tries_loop
    await schedules


def main() -> None:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
    # ADR-40: model-call spans over OTLP, only where an endpoint is set (telemetry.py).
    telemetry.setup()
    # PL-05: /metrics on its own port for Prometheus (deploy/docker/monitoring/prometheus.yml).
    metrics.serve(int(os.environ.get("METRICS_PORT", "0")))
    questions.set_provider_registry(
        ProviderRegistry.build_default(
            secrets=questions.secrets(), source_loader=questions.source_for_provider
        )
    )
    stop = asyncio.Event()
    loop = asyncio.new_event_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    loop.run_until_complete(run(stop))


if __name__ == "__main__":
    main()
