"""A closed eval run as whoever asked for it reads it: its counts, the items that changed against
the baseline, and the context the asker handed its job."""

from __future__ import annotations

import decimal
import uuid
from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy import select

from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import eval as ev
from libs.dataagent_db.outbox_relay import Event

ROLE = "svc_eval"
# What a proposal says when its Data Space has no standard set to run.
NO_SET = {"note": "Data Space chưa có bộ câu hỏi chuẩn; chưa đo được ảnh hưởng."}


@dataclass(frozen=True)
class Done:
    run_id: uuid.UUID
    status: str
    item_count: int
    passed: int
    pass_rate: decimal.Decimal | None
    regressions: int
    changed: list[uuid.UUID]
    context: dict[str, Any]

    @property
    def actor(self) -> uuid.UUID:
        return self.ref("actor")

    def ref(self, key: str) -> uuid.UUID:
        return uuid.UUID(str(self.context[key]))

    def proposing(self, event: Event) -> Event:
        """`event` as the proposal's opener: under the id the job was started with."""
        return replace(event, payload={"proposal_id": self.context["proposal_id"]})

    def impact(self) -> dict[str, Any]:
        """The run as a proposal's evidence (AC-07-03-06 holds a reviewer to its regressions)."""
        return {
            "items": self.item_count,
            "passed": self.passed,
            "pass_rate": None if self.pass_rate is None else str(self.pass_rate),
            "regressions": self.regressions,
            "changed_items": [str(i) for i in self.changed],
        }


async def read(org_id: uuid.UUID, run_id: uuid.UUID, context: dict[str, Any]) -> Done | None:
    actor = context.get("actor")
    async with scoped_session(ROLE, org_id, uuid.UUID(str(actor)) if actor else None) as session:
        run = await session.get(ev.EvalRun, run_id)
        if run is None:
            return None
        changed = await session.scalars(
            select(ev.EvalResult.eval_item_id)
            .join(ev.EvalItem, ev.EvalItem.id == ev.EvalResult.eval_item_id)
            .where(ev.EvalResult.eval_run_id == run_id, ev.EvalResult.changed_from_baseline)
            .order_by(ev.EvalItem.created_at, ev.EvalItem.id)
        )
        return Done(
            run_id=run.id,
            status=run.status,
            item_count=run.item_count,
            passed=run.passed,
            pass_rate=run.pass_rate,
            regressions=run.regressions,
            changed=list(changed.all()),
            context=context,
        )
