"""The before/after evidence of a semantic proposal (UC-07-03), and of a data product (UC-07-13).

A run started from the api or the nightly schedule (eval_run.requested) is eval_runs.py's. This
module is called directly by the reviews that need a layer as a proposal would leave it
(semantic_review.evaluate_overlay, reviews.product_submitted).

Every active item of the set is asked of the agent as eval_runs asks it (eval_runs.ask_and_score),
with an `Overlay`: the layer as the proposal would leave it, a draft metric version or a pending
synonym counted as active. The run is compared with the set's last completed run that was not a
proposal's (proposals run back to back, and each was charged with what the one before it had
changed): an item that passed there and fails here is a regression, the number AC-07-03-06 holds a
reviewer to. An agent turn is not deterministic, so such an item is asked once more and is a
regression only if it fails again.
"""

from __future__ import annotations

import decimal
import logging
import uuid
from dataclasses import dataclass, field

from sqlalchemy import func, select, update

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import eval as ev
from services.worker_agent import eval_runs
from services.worker_agent.semantic.loader import Overlay

logger = logging.getLogger(__name__)

ROLE = "svc_eval"


@dataclass
class Summary:
    item_count: int = 0
    passed: int = 0
    failed: int = 0
    correct_refusals: int = 0
    regressions: int = 0
    changed: list[uuid.UUID] = field(default_factory=list)

    @property
    def pass_rate(self) -> decimal.Decimal | None:
        if not self.item_count:
            return None
        return (decimal.Decimal(self.passed) / self.item_count).quantize(decimal.Decimal("0.0001"))


async def run_set(
    *,
    org_id: uuid.UUID,
    space_id: uuid.UUID,
    run_id: uuid.UUID,
    user_id: uuid.UUID,
    overlay: Overlay | None = None,
) -> Summary:
    """Ask every active item of the run's set and record the results on the run."""
    async with scoped_session(ROLE, org_id, user_id) as session:
        run = await session.get(ev.EvalRun, run_id)
        if run is None or run.status != "running":
            return Summary()
        items = list(
            (
                await session.scalars(
                    select(ev.EvalItem)
                    .where(
                        ev.EvalItem.eval_set_id == run.eval_set_id, ev.EvalItem.status == "active"
                    )
                    .order_by(ev.EvalItem.created_at, ev.EvalItem.id)
                )
            ).all()
        )
        baseline: dict[uuid.UUID, bool] = {}
        if run.baseline_run_id is not None:
            found = await session.execute(
                select(ev.EvalResult.eval_item_id, ev.EvalResult.passed).where(
                    ev.EvalResult.eval_run_id == run.baseline_run_id
                )
            )
            baseline = dict(row.tuple() for row in found.all())
    payload = {
        "eval_run_id": str(run_id),
        "remember": False,
        **({"overlay": overlay.as_payload()} if overlay is not None else {}),
    }
    summary = Summary()
    results: list[ev.EvalResult] = []
    for item in items:
        if not eval_runs.question_text(item).strip():
            scored: eval_runs.Scored = (None, None, None, False, {}, "the item has no question")
        else:
            scored = await eval_runs.ask_and_score(org_id, space_id, user_id, item, payload)
            if baseline.get(item.id) and not scored[3]:
                scored = await eval_runs.ask_and_score(org_id, space_id, user_id, item, payload)
        understanding, value_ok, behavior, passed, actual, cause = scored
        changed = item.id in baseline and baseline[item.id] != passed
        summary.item_count += 1
        summary.passed += passed
        summary.failed += not passed
        summary.correct_refusals += bool(
            passed and (item.expected or {}).get("behavior") == "refuse"
        )
        summary.regressions += bool(changed and not passed)
        if changed:
            summary.changed.append(item.id)
        results.append(
            ev.EvalResult(
                id=uuid7(),
                org_id=org_id,
                eval_run_id=run_id,
                eval_item_id=item.id,
                understanding_ok=understanding,
                value_ok=value_ok,
                behavior_ok=behavior,
                passed=passed,
                actual=actual,
                cause=cause,
                changed_from_baseline=changed,
            )
        )
    async with scoped_session(ROLE, org_id, user_id) as session:
        session.add_all(results)
        await session.execute(
            update(ev.EvalRun)
            .where(ev.EvalRun.id == run_id, ev.EvalRun.status == "running")
            .values(
                item_count=summary.item_count,
                passed=summary.passed,
                failed=summary.failed,
                correct_refusals=summary.correct_refusals,
                pass_rate=summary.pass_rate,
                regressions=summary.regressions,
                status="completed",
                finished_at=func.now(),
            )
        )
    logger.info(
        "worker-agent | eval run %s: %d/%d passed, %d regressions",
        run_id,
        summary.passed,
        summary.item_count,
        summary.regressions,
    )
    return summary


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
    """A running eval_run on `eval_set_id`, else on the Data Space's active context set; None
    when there is no such set."""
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
