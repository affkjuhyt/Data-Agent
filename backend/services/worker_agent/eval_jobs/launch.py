"""Starting an eval run: the run made, then its job started on Temporal (task queue `evals`), so the
handler that asked for it returns in seconds and the outbox loop goes on while the items are asked.

Without TEMPORAL_ADDRESS (tests, a laptop) the job runs here, step by step, as the workflow would.
With it set and Temporal not answering, launching raises and the event is retried like any other:
never run inline there, or one run would hold the loop for hours again.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from typing import Any

from sqlalchemy import select
from temporalio.client import Client
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import eval as ev
from services.worker_agent import temporal
from services.worker_agent.eval_jobs.done import ROLE
from services.worker_agent.eval_jobs.workflow import EvalJob, EvalRun

logger = logging.getLogger(__name__)

TASK_QUEUE = "evals"

_client: Client | None = None
_connecting = asyncio.Lock()


def plain(value: Any) -> Any:
    """`value` as JSON reads it back: ids and dates as text, as Temporal and the outbox carry it."""
    return json.loads(json.dumps(value, default=str))


def job(
    run_id: uuid.UUID,
    org_id: uuid.UUID,
    *,
    actor: uuid.UUID,
    asker: uuid.UUID | None,
    then: str | None,
    payload: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
) -> EvalJob:
    return EvalJob(
        run_id=str(run_id),
        org_id=str(org_id),
        asker=str(asker) if asker else None,
        payload=plain(payload or {}),
        then=then,
        context=plain({**(context or {}), "actor": actor}),
        concurrency=int(os.environ.get("EVAL_ITEM_CONCURRENCY", "1")),
    )


async def start_run(
    *,
    org_id: uuid.UUID,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    trigger: str,
    trigger_ref: uuid.UUID | None,
    subject_version: str,
    run_id: uuid.UUID | None = None,
    eval_set_id: uuid.UUID | None = None,
) -> uuid.UUID | None:
    """A running eval_run on `eval_set_id`, else on the Data Space's active context set, compared
    with the set's last completed run that was not a proposal's (proposals run back to back, and
    each would be charged with what the one before it changed); None when there is no such set."""
    async with scoped_session(ROLE, org_id, user_id) as session:
        query = select(ev.EvalSet).where(ev.EvalSet.status == "active")
        if eval_set_id is not None:
            query = query.where(ev.EvalSet.id == eval_set_id)
        else:
            query = query.where(
                ev.EvalSet.data_space_id == space_id, ev.EvalSet.subject_type == "context"
            )
        eval_set = await session.scalar(query.order_by(ev.EvalSet.created_at).limit(1))
        if eval_set is None:
            return None
        if run_id is not None and await session.get(ev.EvalRun, run_id) is not None:
            return run_id  # the event came again: its run is made, and maybe running
        baseline = await session.scalar(
            select(ev.EvalRun.id)
            .where(
                ev.EvalRun.eval_set_id == eval_set.id,
                ev.EvalRun.status == "completed",
                ev.EvalRun.trigger != "proposal",
            )
            .order_by(ev.EvalRun.started_at.desc())
            .limit(1)
        )
        run = ev.EvalRun(
            id=run_id or uuid7(),
            org_id=org_id,
            eval_set_id=eval_set.id,
            subject_version=subject_version,
            trigger=trigger,
            trigger_ref=trigger_ref,
            baseline_run_id=baseline,
            status="running",
        )
        session.add(run)
        return run.id


async def _temporal(address: str) -> Client:
    global _client
    async with _connecting:
        if _client is None:
            _client = await Client.connect(address, namespace=temporal.namespace())
        return _client


async def launch(eval_job: EvalJob) -> None:
    address = temporal.address()
    if address is None:
        await run_here(eval_job)
        return
    client = await _temporal(address)
    try:
        await client.start_workflow(
            EvalRun.run,
            eval_job,
            id=f"eval-run-{eval_job.run_id}",
            task_queue=TASK_QUEUE,
            # A redelivered event finds its run's workflow and starts nothing; a failed one may
            # be started again.
            id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE_FAILED_ONLY,
        )
    except WorkflowAlreadyStartedError:
        logger.info("worker-agent | eval run %s already started", eval_job.run_id)


async def run_here(eval_job: EvalJob) -> None:
    """The workflow's steps in this process, one item after another."""
    from services.worker_agent.eval_jobs import scoring

    for item in await scoring.items_left(eval_job):
        try:
            await scoring.score_item(eval_job, item)
        except Exception as exc:
            logger.exception("worker-agent | eval item %s not asked", item)
            await scoring.record_failure(eval_job, item, f"could not be asked: {exc}")
    await scoring.finish(eval_job)
