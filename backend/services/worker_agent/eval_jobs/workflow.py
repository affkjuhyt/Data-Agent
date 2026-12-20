"""The workflow of one eval run: its items, each asked as an activity, then the run closed.

Kept apart from the activities because Temporal replays workflow code in a sandbox that re-imports
its module: this one imports nothing but the SDK, and names the activities by string.
"""

from __future__ import annotations

import asyncio
import datetime
from dataclasses import dataclass, field
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

ITEMS = "eval_items"
ITEM = "eval_item"
FINISH = "eval_finish"
FAIL = "eval_item_failed"
# A turn is minutes at most; a worker that died is seen by its missing heartbeat, not the timeout.
ITEM_TIMEOUT = datetime.timedelta(minutes=20)
HEARTBEAT = datetime.timedelta(minutes=2)
ITEM_ATTEMPTS = 3
# The steps that only read and write the database wait out an outage, however long: a run of
# hours is not thrown away for a database restart at its last step.
STEADY: dict[str, Any] = {
    "start_to_close_timeout": datetime.timedelta(minutes=5),
    "retry_policy": RetryPolicy(maximum_attempts=0, maximum_interval=datetime.timedelta(minutes=5)),
}


@dataclass(frozen=True)
class EvalJob:
    """What a run is asked with and what follows it, all JSON: Temporal keeps it with the run.

    `asker` answers every item (a nightly run answers each as its author instead); `payload` goes
    with each question (overlay, data_scope); `then` names who takes the closed run up
    (eval_jobs.followups) with `context`."""

    run_id: str
    org_id: str
    asker: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    then: str | None = None
    context: dict[str, Any] = field(default_factory=dict)
    concurrency: int = 1


@workflow.defn(name="EvalRun")
class EvalRun:
    @workflow.run
    async def run(self, job: EvalJob) -> int:
        items: list[str] = await workflow.execute_activity(ITEMS, job, **STEADY)
        width = max(1, job.concurrency)
        for start in range(0, len(items), width):
            await asyncio.gather(*(self._ask(job, item) for item in items[start : start + width]))
        await workflow.execute_activity(FINISH, job, **STEADY)
        return len(items)

    async def _ask(self, job: EvalJob, item: str) -> None:
        try:
            await workflow.execute_activity(
                ITEM,
                args=[job, item],
                start_to_close_timeout=ITEM_TIMEOUT,
                heartbeat_timeout=HEARTBEAT,
                retry_policy=RetryPolicy(
                    maximum_attempts=ITEM_ATTEMPTS,
                    initial_interval=datetime.timedelta(seconds=30),
                ),
            )
        except ActivityError as exc:
            # Out of attempts (an error, or a worker that died under it each time): the item fails
            # and the run still closes. Only the kind of failure is kept: anyone who may ask reads
            # the cause, and an error's text may carry SQL or values; Temporal keeps the rest.
            kind = getattr(exc.cause, "type", None) or type(exc.cause or exc).__name__
            await workflow.execute_activity(
                FAIL, args=[job, item, f"could not be asked ({kind})"], **STEADY
            )
