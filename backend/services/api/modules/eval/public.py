"""What other api modules may ask the eval module.

ADR-28: modules call each other through public interfaces, not through each other's tables. A
caller in another module (qa) has no grant on schema eval, so it asks here and the answer comes
from svc_eval's own connection.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, or_, select

from libs.dataagent_db import uuid7
from libs.dataagent_db.models import eval as evaluation
from libs.dataagent_db.models import org
from services.api.kernel.auth import Principal
from services.api.kernel.db import transaction
from services.api.modules.eval.schemas import ExpectedAction as ExpectedAction


async def eval_set_accepts_items(
    principal: Principal, data_space: uuid.UUID, eval_set_id: uuid.UUID
) -> bool:
    """True when the eval set is this organisation's, open, and the Data Space's or org-wide."""
    async with transaction("svc_eval", principal) as session:
        found = await session.scalar(
            select(evaluation.EvalSet.id).where(
                evaluation.EvalSet.id == eval_set_id,
                evaluation.EvalSet.org_id == principal.org_id,
                evaluation.EvalSet.status != "archived",
                or_(
                    evaluation.EvalSet.data_space_id == data_space,
                    evaluation.EvalSet.data_space_id.is_(None),
                ),
            )
        )
    return found is not None


@dataclass(frozen=True)
class EvalSummary:
    """What a data product's page shows of its eval set (SCR-67 Theo dõi)."""

    latest_run: dict[str, Any] | None
    open_error_book_entries: int


async def membership_gate(principal: Principal, data_space: uuid.UUID) -> tuple[str, float | None]:
    """Return the space status and latest context pass rate for membership policy (BR-122)."""
    async with transaction("svc_eval", principal) as session:
        result = await session.execute(
            select(org.DataSpace.status, evaluation.EvalRun.pass_rate)
            .outerjoin(
                evaluation.EvalSet,
                (evaluation.EvalSet.data_space_id == org.DataSpace.id)
                & (evaluation.EvalSet.subject_type == "context"),
            )
            .outerjoin(
                evaluation.EvalRun,
                (evaluation.EvalRun.eval_set_id == evaluation.EvalSet.id)
                & (evaluation.EvalRun.status == "completed"),
            )
            .where(org.DataSpace.id == data_space, org.DataSpace.org_id == principal.org_id)
            .order_by(evaluation.EvalRun.started_at.desc().nullslast())
            .limit(1)
        )
        status, rate = result.one_or_none() or (None, None)
    return str(status), float(rate) if rate is not None else None


async def data_product_eval_summary(
    principal: Principal, eval_set_id: uuid.UUID | None, data_product_id: uuid.UUID
) -> EvalSummary:
    """The latest run of the product's eval set and its open Error Book entries."""
    async with transaction("svc_eval", principal) as session:
        latest = None
        if eval_set_id is not None:
            run = await session.scalar(
                select(evaluation.EvalRun)
                .where(
                    evaluation.EvalRun.eval_set_id == eval_set_id,
                    evaluation.EvalRun.org_id == principal.org_id,
                )
                .order_by(evaluation.EvalRun.started_at.desc(), evaluation.EvalRun.id.desc())
                .limit(1)
            )
            if run is not None:
                latest = {
                    "id": str(run.id),
                    "status": run.status,
                    "item_count": run.item_count,
                    "passed": run.passed,
                    "failed": run.failed,
                    "pass_rate": float(run.pass_rate) if run.pass_rate is not None else None,
                    "started_at": run.started_at.isoformat(),
                    "finished_at": run.finished_at.isoformat() if run.finished_at else None,
                }
        open_entries = await session.scalar(
            select(func.count())
            .select_from(evaluation.ErrorBookEntry)
            .where(
                evaluation.ErrorBookEntry.org_id == principal.org_id,
                evaluation.ErrorBookEntry.data_product_id == data_product_id,
                evaluation.ErrorBookEntry.status == "open",
            )
        )
    return EvalSummary(latest_run=latest, open_error_book_entries=int(open_entries or 0))


async def eval_runs(principal: Principal, ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, Any]]:
    """Summaries of the named eval runs of this organisation, by id."""
    wanted = [i for i in ids if i is not None]
    if not wanted:
        return {}
    async with transaction("svc_eval", principal) as session:
        runs = (
            await session.scalars(
                select(evaluation.EvalRun).where(
                    evaluation.EvalRun.id.in_(wanted),
                    evaluation.EvalRun.org_id == principal.org_id,
                )
            )
        ).all()
    return {
        run.id: {
            "id": str(run.id),
            "status": run.status,
            "item_count": run.item_count,
            "passed": run.passed,
            "failed": run.failed,
            "regressions": run.regressions,
            "pass_rate": float(run.pass_rate) if run.pass_rate is not None else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        }
        for run in runs
    }


# As worker_agent/skill_evals.py makes a skill's set: BR-12's three passing cases to publish.
SKILL_SET_MIN_ITEMS = 3


async def add_skill_case(
    principal: Principal,
    data_space: uuid.UUID,
    skill_id: uuid.UUID,
    skill_name: str,
    params: dict[str, Any],
    expected: dict[str, Any],
    origin_ref: uuid.UUID,
) -> uuid.UUID:
    """A case of the skill's eval set, made from the session it was saved from (UC-03-03 step 5):
    the set is made when the skill has none. The caller owns the skill and writes the case, so
    the eval run runs it (skill_evals._owned). Returns the case's id."""
    async with transaction("svc_eval", principal) as session:
        eval_set = await session.scalar(
            select(evaluation.EvalSet)
            .where(
                evaluation.EvalSet.org_id == principal.org_id,
                evaluation.EvalSet.status == "active",
                evaluation.EvalSet.subject_type == "skill",
                evaluation.EvalSet.subject_id == skill_id,
                evaluation.EvalSet.data_space_id == data_space,
            )
            .limit(1)
        )
        if eval_set is None:
            eval_set = evaluation.EvalSet(
                id=uuid7(),
                org_id=principal.org_id,
                data_space_id=data_space,
                subject_type="skill",
                subject_id=skill_id,
                name=f"Ca kiểm thử · {skill_name}",
                min_items=SKILL_SET_MIN_ITEMS,
                created_by=principal.user_id,
                updated_by=principal.user_id,
            )
            session.add(eval_set)
            await session.flush()
        item = evaluation.EvalItem(
            id=uuid7(),
            org_id=principal.org_id,
            eval_set_id=eval_set.id,
            input={"params": params},
            expected=expected,
            origin="real_run",
            origin_ref=origin_ref,
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(item)
    return item.id
