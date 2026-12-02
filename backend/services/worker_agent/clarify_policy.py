"""Central clarify policy for Ask (OP-1 / docs/research/agent-ops-from-system-prompts.md, AE-10).

The planner may propose mode=ask; this module decides whether that ask is allowed, how many
options it may carry, and when a second clarify round must become an assumption instead.
C-level / executive: at most one round and three options (01 §2.1, F6). Analyst: up to three
rounds and five options. Soft "shall we go deeper?" asks are refused: ask only when ≥2
interpretations would change metric, period, or scope.

Every way out to a clarification goes through here (AE-10, ASK_ENGINE_SPEC §9): the planner's
mode=ask through `apply`, and a Clarify made anywhere else (the ask_user tool, the governed
path's choice of metric) through `gate`. Shared by the governed path and the agent since
23/11/2026 (it lived in agentic/). The asks the engine made by rule before any plan (a missing
period, an unnamed quantity, a same-named metric, an unknown cut, out of scope) were removed on
25/11/2026: the planner decides them.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import func, select

from libs.dataagent_db.models import qa
from services.worker_agent.agentic import plan as p
from services.worker_agent.agentic.tools.base import Clarify

Audience = Literal["executive", "analyst"]

# Default Ask surface is analyst-steerable; callers may pass executive when the product knows.
DEFAULT_AUDIENCE: Audience = "analyst"

_ASSUME = (
    "Giả định hợp lý sau khi đã hỏi làm rõ đủ số vòng cho phép; chạy với giả định đó, "
    "không hỏi lại."
)


@dataclass(frozen=True)
class ClarifyLimits:
    max_rounds: int
    max_options: int


_LIMITS: dict[Audience, ClarifyLimits] = {
    "executive": ClarifyLimits(max_rounds=1, max_options=3),
    "analyst": ClarifyLimits(max_rounds=3, max_options=5),
}


def limits_for(audience: Audience | str | None) -> ClarifyLimits:
    key: Audience = "executive" if audience == "executive" else "analyst"
    return _LIMITS[key]


def apply(
    plan: p.Plan,
    *,
    audience: Audience | str | None = None,
    prior_rounds: int = 0,
) -> p.Plan:
    """Return a plan whose ask mode (if any) respects the audience's clarify budget.

    A plan that is not asking is returned unchanged. An ask with no clarification text is
    demoted to answer. After the audience's round budget is spent, ask becomes analyze when
    there are steps, otherwise answer, with the assumption recorded on thought.
    """
    if plan.mode != "ask":
        return plan

    limits = limits_for(audience)
    clarification = (plan.clarification or "").strip()
    options = [o.strip() for o in plan.options if isinstance(o, str) and o.strip()][
        : limits.max_options
    ]

    if not clarification:
        return plan.model_copy(
            update={
                "mode": "answer",
                "clarification": None,
                "options": [],
                "thought": join_thought(plan.thought, "Bỏ hỏi làm rõ vì thiếu nội dung câu hỏi."),
            }
        )

    if prior_rounds >= limits.max_rounds:
        mode: Literal["analyze", "answer"] = "analyze" if plan.steps else "answer"
        return plan.model_copy(
            update={
                "mode": mode,
                "clarification": None,
                "options": [],
                "thought": join_thought(plan.thought, _ASSUME),
            }
        )

    return plan.model_copy(update={"clarification": clarification, "options": options})


def gate(
    clarify: Clarify | None, *, audience: Audience | str | None, prior_rounds: int
) -> Clarify | None:
    """A clarification as the audience's budget allows it: at most its options, or None once its
    rounds are spent, and the caller goes on with its best reading instead of asking again."""
    if clarify is None:
        return None
    limits = limits_for(audience)
    if prior_rounds >= limits.max_rounds:
        return None
    return Clarify(clarify.question, list(clarify.options)[: limits.max_options])


async def prior_rounds(session: Any, question: qa.Question) -> int:
    """How many clarification answers already sit earlier in this conversation (OP-1 budget)."""
    earlier = select(qa.Question.id).where(
        qa.Question.conversation_id == question.conversation_id,
        qa.Question.seq < question.seq,
    )
    return int(
        await session.scalar(
            select(func.count())
            .select_from(qa.Answer)
            .where(qa.Answer.question_id.in_(earlier), qa.Answer.kind == "clarification")
        )
        or 0
    )


# A quantity no certified metric measures is asked back with this many metrics to choose from.
def spoken_period(start: datetime.date, end: datetime.date) -> str:
    """A period as a question says it: "năm 2013", "quý 4/2013", "tháng 12/2013"."""
    months = (end.year - start.year) * 12 + end.month - start.month
    if start.day == 1 and end.day == 1:
        if months == 12 and start.month == 1:
            return f"năm {start.year}"
        if months == 3 and start.month % 3 == 1:
            return f"quý {(start.month - 1) // 3 + 1}/{start.year}"
        if months == 1:
            return f"tháng {start.month}/{start.year}"
    last = end - datetime.timedelta(days=1)
    return f"từ {start:%d/%m/%Y} đến {last:%d/%m/%Y}"


def join_thought(existing: str, note: str) -> str:
    existing = (existing or "").strip()
    return f"{existing} {note}".strip() if existing else note
