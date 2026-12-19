"""The eval run's activities and the Temporal worker that runs them, in this process beside the
outbox loop: an item waits on the model, so the loop goes on meanwhile."""

from __future__ import annotations

import asyncio
import contextlib
import os
from collections.abc import Awaitable
from typing import TypeVar

from temporalio import activity
from temporalio.client import Client
from temporalio.worker import Worker

from services.worker_agent.eval_jobs import scoring
from services.worker_agent.eval_jobs.launch import TASK_QUEUE
from services.worker_agent.eval_jobs.workflow import FAIL, FINISH, ITEM, ITEMS, EvalJob, EvalRun

T = TypeVar("T")
BEAT_SECONDS = 30.0


async def _beating(work: Awaitable[T]) -> T:
    """`work` awaited while the activity tells Temporal it is alive: a worker that died is seen
    by the missing beat in minutes, not when the item's timeout runs out."""

    async def beat() -> None:
        while True:
            activity.heartbeat()
            await asyncio.sleep(BEAT_SECONDS)

    beats = asyncio.create_task(beat())
    try:
        return await work
    finally:
        beats.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await beats


@activity.defn(name=ITEMS)
async def eval_items(job: EvalJob) -> list[str]:
    return await scoring.items_left(job)


@activity.defn(name=ITEM)
async def eval_item(job: EvalJob, item_id: str) -> None:
    await _beating(scoring.score_item(job, item_id))


@activity.defn(name=FAIL)
async def eval_item_failed(job: EvalJob, item_id: str, cause: str) -> None:
    await scoring.record_failure(job, item_id, cause)


@activity.defn(name=FINISH)
async def eval_finish(job: EvalJob) -> None:
    await scoring.finish(job)


def worker(client: Client) -> Worker:
    return Worker(
        client,
        task_queue=TASK_QUEUE,
        workflows=[EvalRun],
        activities=[eval_items, eval_item, eval_item_failed, eval_finish],
        max_concurrent_activities=int(os.environ.get("EVAL_ACTIVITIES", "1")),
    )
