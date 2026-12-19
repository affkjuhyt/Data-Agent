"""An eval run's job (eval_jobs/): started on Temporal once per run, here without it; the workflow
asks every item, records one out of attempts as failed, and closes the run either way."""

from __future__ import annotations

import dataclasses
import uuid
from typing import Any

import pytest
from temporalio import activity
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from services.worker_agent.eval_jobs import launch
from services.worker_agent.eval_jobs.workflow import FAIL, FINISH, ITEM, ITEMS, EvalJob, EvalRun

pytestmark = [pytest.mark.unit]

JOB = EvalJob(run_id=str(uuid.uuid4()), org_id=str(uuid.uuid4()), asker=None)


class Temporal:
    def __init__(self, started: bool = False) -> None:
        self.started, self.calls = started, []  # type: ignore[var-annotated]

    async def start_workflow(self, run: Any, job: EvalJob, **kw: Any) -> None:
        self.calls.append((job, kw))
        if self.started:
            raise WorkflowAlreadyStartedError("eval-run", "EvalRun")


def test_a_job_carries_only_json() -> None:
    actor, ref = uuid.uuid4(), uuid.uuid4()
    job = launch.job(
        uuid.uuid4(), uuid.uuid4(), actor=actor, asker=None, then="x", context={"r": ref}
    )
    assert job.context == {"r": str(ref), "actor": str(actor)} and job.asker is None


async def test_without_temporal_the_job_runs_here(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[EvalJob] = []
    monkeypatch.delenv("TEMPORAL_ADDRESS", raising=False)

    async def here(job: EvalJob) -> None:
        ran.append(job)

    monkeypatch.setattr(launch, "run_here", here)
    await launch.launch(JOB)
    assert ran == [JOB]


@pytest.mark.parametrize("started", [False, True])
async def test_with_temporal_a_run_is_started_once_on_the_evals_queue(
    monkeypatch: pytest.MonkeyPatch, started: bool
) -> None:
    temporal = Temporal(started)
    monkeypatch.setenv("TEMPORAL_ADDRESS", "temporal:7233")

    async def client(address: str) -> Temporal:
        return temporal

    monkeypatch.setattr(launch, "_temporal", client)
    await launch.launch(JOB)  # a redelivered event finds its workflow and raises nothing
    [(job, kw)] = temporal.calls
    assert (job, kw["id"], kw["task_queue"], kw["id_reuse_policy"]) == (
        JOB,
        f"eval-run-{JOB.run_id}",
        "evals",
        WorkflowIDReusePolicy.ALLOW_DUPLICATE_FAILED_ONLY,
    )


async def _workflow(failing: set[str]) -> tuple[int, list[str]]:
    """EvalRun on a time-skipping Temporal, with activities that note what they were asked."""
    steps: list[str] = []

    @activity.defn(name=ITEMS)
    async def items(job: EvalJob) -> list[str]:
        return ["a", "b", "c"]

    @activity.defn(name=ITEM)
    async def item(job: EvalJob, item_id: str) -> None:
        if item_id in failing:
            raise RuntimeError("model away")
        steps.append(item_id)

    @activity.defn(name=FAIL)
    async def failed(job: EvalJob, item_id: str, cause: str) -> None:
        steps.append(f"{item_id} failed: {cause}")

    @activity.defn(name=FINISH)
    async def finish(job: EvalJob) -> None:
        steps.append("finish")

    async with (
        await WorkflowEnvironment.start_time_skipping() as env,
        Worker(
            env.client,
            task_queue="evals",
            workflows=[EvalRun],
            activities=[items, item, failed, finish],
        ),
    ):
        asked = await env.client.execute_workflow(
            EvalRun.run,
            dataclasses.replace(JOB, concurrency=2),
            id=f"eval-run-{uuid.uuid4()}",
            task_queue="evals",
        )
    return asked, steps


async def test_the_workflow_asks_every_item_then_closes_the_run() -> None:
    asked, steps = await _workflow(set())
    assert (asked, sorted(steps[:3]), steps[3:]) == (3, ["a", "b", "c"], ["finish"])


async def test_an_item_out_of_attempts_is_recorded_failed_and_the_run_still_closes() -> None:
    _, steps = await _workflow({"b"})
    assert [s for s in steps if s.startswith("b")] == [
        "b failed: could not be asked: RuntimeError: model away"
    ]
    assert steps[-1] == "finish"
