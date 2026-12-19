"""The steps of an eval run, each one transaction: the items left, one item asked and scored, the
run closed. Every step may run again (a retried activity, a worker restarted): an item already
scored in the run is not asked again, a closed run is not closed again.

An item is asked as the job's asker, or, in a nightly run that nobody asked for, as the one who
last wrote it, so a steward of narrower scope cannot have the Data Space steward's rights answer a
question they wrote. An agent turn is not deterministic: an item that passed in the baseline and
fails here is asked once more, and fails only if it fails again.
"""

from __future__ import annotations

import datetime
import decimal
import uuid
from typing import Any

from sqlalchemy import func, literal, select

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import eval as ev
from libs.dataagent_db.models import notify, org
from services.worker_agent import eval_runs
from services.worker_agent.eval_jobs.workflow import EvalJob

ROLE = eval_runs.ROLE
COMPLETED = "eval_run.completed"
# The bar below which a Data Space that stood at it is told its eval dropped.
DROP_BAR = 0.90


def principal(job: EvalJob) -> uuid.UUID | None:
    who = job.context.get("actor") or job.asker
    return uuid.UUID(str(who)) if who else None


def _ids(job: EvalJob) -> tuple[uuid.UUID, uuid.UUID]:
    return uuid.UUID(job.org_id), uuid.UUID(job.run_id)


async def _scored(session: Any, run_id: uuid.UUID, item_id: uuid.UUID) -> bool:
    found = await session.scalar(
        select(ev.EvalResult.id).where(
            ev.EvalResult.eval_run_id == run_id, ev.EvalResult.eval_item_id == item_id
        )
    )
    return found is not None


async def items_left(job: EvalJob) -> list[str]:
    """The active items of the run's set not scored in it yet; none once the run is closed."""
    org_id, run_id = _ids(job)
    async with scoped_session(ROLE, org_id, principal(job)) as session:
        run = await session.get(ev.EvalRun, run_id)
        if run is None or run.status != "running":
            return []
        done = select(ev.EvalResult.eval_item_id).where(ev.EvalResult.eval_run_id == run_id)
        found = await session.scalars(
            select(ev.EvalItem.id)
            .where(
                ev.EvalItem.eval_set_id == run.eval_set_id,
                ev.EvalItem.status == "active",
                ev.EvalItem.id.not_in(done),
            )
            .order_by(ev.EvalItem.created_at, ev.EvalItem.id)
        )
        return [str(i) for i in found.all()]


async def _asker(session: Any, run: ev.EvalRun, item: ev.EvalItem, job: EvalJob) -> Any:
    """Whom the item is asked as, or why it cannot be asked."""
    if not eval_runs.question_text(item).strip():
        return None, "the item has no question"
    if run.trigger != "nightly":
        return (uuid.UUID(job.asker), None) if job.asker else (None, "nobody to answer it as")
    author = item.updated_by or item.created_by
    active = author is not None and await session.scalar(
        select(org.AppUser.id).where(org.AppUser.id == author, org.AppUser.status == "active")
    )
    return (author, None) if active else (None, "the item has no active author to answer it as")


async def score_item(job: EvalJob, item_id: str) -> None:
    org_id, run_id = _ids(job)
    async with scoped_session(ROLE, org_id, principal(job)) as session:
        run = await session.get(ev.EvalRun, run_id)
        item = await session.get(ev.EvalItem, uuid.UUID(item_id))
        if run is None or item is None or run.status != "running":
            return
        if await _scored(session, run_id, item.id):
            return
        before = await _baseline(session, run, item.id)
        asker, why = await _asker(session, run, item, job)
        space_id = await _space(session, run)
    if asker is None:
        await _record(job, item, (False, False, False, False, {}, why), before)
        return
    payload = {"eval_run_id": job.run_id, "remember": False, **job.payload}
    scored = await eval_runs.ask_and_score(org_id, space_id, asker, item, payload)
    if before and not scored[3]:
        scored = await eval_runs.ask_and_score(org_id, space_id, asker, item, payload)
    await _record(job, item, scored, before)


async def record_failure(job: EvalJob, item_id: str, cause: str) -> None:
    """An item that could not be asked at all (its last attempt raised): failed, with why."""
    org_id, run_id = _ids(job)
    async with scoped_session(ROLE, org_id, principal(job)) as session:
        run = await session.get(ev.EvalRun, run_id)
        item = await session.get(ev.EvalItem, uuid.UUID(item_id))
        if run is None or item is None:
            return
        before = await _baseline(session, run, item.id)
    await _record(job, item, (False, False, False, False, {}, cause), before)


async def _space(session: Any, run: ev.EvalRun) -> uuid.UUID:
    space_id: uuid.UUID = await session.scalar(
        select(ev.EvalSet.data_space_id).where(ev.EvalSet.id == run.eval_set_id)
    )
    return space_id


async def _baseline(session: Any, run: ev.EvalRun, item_id: uuid.UUID) -> bool | None:
    if run.baseline_run_id is None:
        return None
    passed: bool | None = await session.scalar(
        select(ev.EvalResult.passed).where(
            ev.EvalResult.eval_run_id == run.baseline_run_id, ev.EvalResult.eval_item_id == item_id
        )
    )
    return passed


async def _record(
    job: EvalJob, item: ev.EvalItem, scored: eval_runs.Scored, before: bool | None
) -> None:
    org_id, run_id = _ids(job)
    understanding_ok, value_ok, behavior_ok, passed, actual, cause = scored
    async with scoped_session(ROLE, org_id, principal(job)) as session:
        # The run's row is the lock: an item retried while its first attempt still runs is written once.
        run = await session.scalar(
            select(ev.EvalRun).where(ev.EvalRun.id == run_id).with_for_update()
        )
        if run is None or run.status != "running" or await _scored(session, run_id, item.id):
            return
        session.add(
            ev.EvalResult(
                id=uuid7(),
                org_id=org_id,
                eval_run_id=run_id,
                eval_item_id=item.id,
                understanding_ok=understanding_ok,
                value_ok=value_ok,
                behavior_ok=behavior_ok,
                passed=passed,
                actual=actual,
                cause=cause,
                changed_from_baseline=before is not None and before != passed,
            )
        )


def _refusal(category: str | None, expected: Any) -> bool:
    return category == "refusal" or (
        isinstance(expected, dict) and expected.get("behavior") == "refuse"
    )


async def finish(job: EvalJob) -> None:
    """The run's counts from its results, the run closed, and `eval_run.completed` for whoever
    takes it up, in the same transaction."""
    org_id, run_id = _ids(job)
    async with scoped_session(ROLE, org_id, principal(job)) as session:
        run = await session.scalar(
            select(ev.EvalRun).where(ev.EvalRun.id == run_id).with_for_update()
        )
        if run is None or run.status != "running":
            return
        rows = (
            await session.execute(
                select(
                    ev.EvalResult.passed,
                    ev.EvalResult.changed_from_baseline,
                    ev.EvalItem.category,
                    ev.EvalItem.expected,
                )
                .join(ev.EvalItem, ev.EvalItem.id == ev.EvalResult.eval_item_id)
                .where(ev.EvalResult.eval_run_id == run_id)
            )
        ).all()
        passed = sum(1 for r in rows if r.passed)
        run.item_count, run.passed, run.failed = len(rows), passed, len(rows) - passed
        run.correct_refusals = sum(1 for r in rows if r.passed and _refusal(r.category, r.expected))
        run.regressions = sum(1 for r in rows if r.changed_from_baseline and not r.passed)
        run.pass_rate = (
            (decimal.Decimal(passed) / len(rows)).quantize(decimal.Decimal("0.0001"))
            if rows
            else None
        )
        space_id = await _space(session, run)
        if run.trigger != "proposal":
            await _recorded(session, job, run, space_id)
        run.status, run.finished_at = "completed", datetime.datetime.now(datetime.UTC)
        session.add(
            ev.Outbox(
                id=uuid7(),
                org_id=org_id,
                aggregate_type="eval_run",
                aggregate_id=run_id,
                event_type=COMPLETED,
                payload={"eval_run_id": job.run_id, "then": job.then, "context": job.context},
            )
        )


async def _recorded(session: Any, job: EvalJob, run: ev.EvalRun, space_id: uuid.UUID) -> None:
    """The pass ratio as a metric, and the Data Space's stewards and compliance told when a set
    that stood at the bar drops below it."""
    org_id, run_id = _ids(job)
    baseline_rate = (
        await session.scalar(
            select(ev.EvalRun.pass_rate).where(ev.EvalRun.id == run.baseline_run_id)
        )
        if run.baseline_run_id
        else None
    )
    rate = float(run.pass_rate or 0)
    session.add(
        ev.Outbox(
            id=uuid7(),
            org_id=org_id,
            aggregate_type="eval_run",
            aggregate_id=run_id,
            event_type="eval.metric_recorded",
            payload={
                "eval_run_id": job.run_id,
                "data_space_id": str(space_id),
                "trigger": run.trigger,
                "metric_name": "da_eval_pass_ratio",
                "metric_value": rate,
                "baseline_value": float(baseline_rate) if baseline_rate is not None else None,
                "gate_passed": rate >= DROP_BAR
                and (baseline_rate is None or rate >= float(baseline_rate)),
            },
        )
    )
    space = await session.get(org.DataSpace, space_id)
    if (
        space is None
        or space.status != "active"
        or baseline_rate is None
        or float(baseline_rate) < DROP_BAR
        or rate >= DROP_BAR
    ):
        return
    recipients = {space.steward_id, space.backup_steward_id} - {None}
    compliance = await session.scalars(
        select(org.DataSpaceMember.principal_id)
        .join(org.Role, org.Role.id == org.DataSpaceMember.role_id)
        .where(
            org.DataSpaceMember.data_space_id == space_id,
            org.DataSpaceMember.principal_type == "user",
            literal("compliance") == func.any(org.Role.capabilities),
        )
    )
    recipients.update(compliance.all())
    async with scoped_session("svc_notify", org_id, principal(job)) as notify_session:
        for recipient in recipients:
            told = await notify_session.scalar(
                select(notify.Notification.id).where(
                    notify.Notification.source_ref == run_id,
                    notify.Notification.user_id == recipient,
                    notify.Notification.kind == "alert",
                )
            )
            if told is None:
                notify_session.add(
                    notify.Notification(
                        id=uuid7(),
                        org_id=org_id,
                        user_id=recipient,
                        data_space_id=space_id,
                        kind="alert",
                        title="Tỷ lệ eval của Data Space đã giảm",
                        body=f"Pass-rate giảm từ {float(baseline_rate):.1%} xuống {rate:.1%}.",
                        link=f"/data-spaces/{space_id}/eval-runs/{run_id}",
                        source_ref=run_id,
                        priority="high",
                    )
                )
