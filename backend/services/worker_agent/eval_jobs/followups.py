"""eval_run.completed: the closed run handed to whoever started it, by the job's `then`."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable

from libs.dataagent_db.outbox_relay import Event, Handler
from services.worker_agent import agent_evals, metric_changes, reviews, semantic_review
from services.worker_agent.eval_jobs import done
from services.worker_agent.eval_jobs.scoring import COMPLETED

FOLLOWUPS: dict[str, Callable[[Event, done.Done], Awaitable[None]]] = {
    agent_evals.THEN: agent_evals.evaluated,
    metric_changes.THEN: metric_changes.evaluated,
    reviews.PRODUCT_EVALUATED: reviews.product_evaluated,
    semantic_review.THEN: semantic_review.evaluated,
}


async def completed(event: Event) -> None:
    follow = FOLLOWUPS.get(str(event.payload.get("then") or ""))
    if follow is None:
        return  # a run nobody waits on (the nightly one, one started from the api)
    run = await done.read(
        event.org_id, uuid.UUID(str(event.payload["eval_run_id"])), event.payload["context"]
    )
    if run is not None:
        await follow(event, run)


HANDLERS: dict[str, Handler] = {COMPLETED: completed}
