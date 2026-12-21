"""Eval items asked through the production QA handler and scored (UC-07-06); a requested run's
job started on Temporal (eval_jobs/)."""

from __future__ import annotations

import re
import uuid
from typing import Any

from sqlalchemy import select

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import eval as evaluation
from libs.dataagent_db.models import qa
from libs.dataagent_db.outbox_relay import Event
from services.worker_agent import asking
from services.worker_agent.eval_jobs import launch
from services.worker_agent.semantic.unmatched import EMPTY

HANDLER = "eval_run.requested"
ROLE = "svc_eval"


def question_text(item: evaluation.EvalItem) -> str:
    value = item.input or {}
    if isinstance(value, str):
        return value
    return str(value.get("question") or value.get("text") or "")


def _shown_text(answer: qa.Answer) -> str:
    """What the person reads: the answer's text and its blocks' words and cells. A ranking answered
    "Ba đại lý có doanh thu cao nhất là:" above a table of the three failed its names, read in the
    text alone (DS-AW, 02/12/2026)."""
    parts = [answer.text or ""]
    for block in answer.blocks if isinstance(getattr(answer, "blocks", None), list) else []:
        if not isinstance(block, dict):
            continue
        for key in ("content", "title", "label"):
            if isinstance(block.get(key), str):
                parts.append(block[key])
        for row in block.get("rows") or []:
            cells = row.values() if isinstance(row, dict) else row if isinstance(row, list) else []
            parts.append(" | ".join(str(c) for c in cells))
    return "\n".join(parts)


def history_turns(item: evaluation.EvalItem) -> list[str]:
    """What the person said before the item's question (a follow-up's "Tháng 4 thì sao?" after
    "Số chuyến taxi vàng tháng 3/2024"): the user turns of its input's history, in order."""
    value = item.input if isinstance(item.input, dict) else {}
    history = value.get("history")
    turns: list[Any] = history if isinstance(history, list) else []
    return [
        str(t.get("text")).strip()
        for t in turns
        if isinstance(t, dict) and t.get("role") == "user" and str(t.get("text") or "").strip()
    ]


async def ask_with_history(
    org_id: uuid.UUID,
    space_id: uuid.UUID,
    asker: uuid.UUID,
    item: evaluation.EvalItem,
    payload: dict[str, Any],
) -> uuid.UUID:
    """The item's question asked in a conversation of its own, its history's user turns asked and
    answered there first, each through the production handler with `payload`; the question's id.
    Asked without them, every follow-up of DS-TLC's multi-turn cases (16 of 60) was a question with
    nothing to follow (02/12/2026); the assistant's turns are the ones the replay itself writes."""
    conversation = await asking.open_conversation(org_id, space_id, asker)
    question_id = uuid7()
    for seq, text in enumerate([*history_turns(item), question_text(item)], start=1):
        question_id = await asking.ask(
            org_id, conversation, asker, seq, text, as_of=item.as_of, payload=payload
        )
    return question_id


def _values(figures: Any) -> list[float]:
    """The answer's own figures as numbers, in order. A figure's value is stored as text
    (Figure.as_json writes the Decimal with format "f"), so a filter on int/float would drop every
    one; the totals and changes derived from them (source.expr) are not what an item expects."""
    out: list[float] = []
    for figure in figures or []:
        if not isinstance(figure, dict) or "expr" in (figure.get("source") or {}):
            continue
        try:
            out.append(float(figure["value"]))
        except (KeyError, TypeError, ValueError):
            continue
    return out


# Without a tolerance on the item an expected value may be off by 0.5 %.
RELATIVE_TOLERANCE = 0.005


def _score(
    item: evaluation.EvalItem,
    answer: qa.Answer | None,
    question: qa.Question | None,
    understood_metric: str | None = None,
) -> tuple[bool | None, bool | None, bool | None, bool, dict[str, Any], str | None]:
    """Score one answer against what its item expects. An item may be written either way the two
    eval paths accept: `kind`, `values`/`value`, `text_contains` (this module), or `behavior`
    ("refuse", "clarify"), `metric` (the code it must be read as), `value`."""
    expected = item.expected if isinstance(item.expected, dict) else {}
    actual = {
        "kind": answer.kind if answer else None,
        "status": question.status if question else None,
        "text": answer.text if answer else None,
        "figures": answer.figures if answer else [],
    }
    if answer is None or question is None:
        return False, False, False, False, actual, "QA handler did not produce an answer"
    behavior = expected.get("behavior")
    # DS-TLC's golden items say it as a kind ("refusal", "clarify"), where the answer's kind is
    # "clarification": read as kinds, its six clarify items failed whatever was asked back, and its
    # refusals failed a question back (02/12/2026). The same behaviour either way it is written.
    as_kind = behavior is None and expected.get("kind") in ("refusal", "clarify", "clarification")
    if as_kind:
        behavior = "refuse" if expected["kind"] == "refusal" else "clarify"
    if behavior in ("refuse", "clarify"):
        numbers = _values(answer.figures)
        if behavior == "clarify":
            # Asking back, or answering every reading the question leaves open ("Lãi gộp năm
            # 2013": the Internet's and the resellers'), so the asker is not asked at all: the
            # human in the loop is kept as small as it can be (the user, 02/12/2026).
            every = expected.get("or_values")
            ok = answer.kind == "clarification" or (
                answer.kind == "data" and every is not None and _same(numbers, every)
            )
        else:
            # "Not answered with a number": a refusal, a question back, or an
            # answer that says there is no data and what can be asked instead, with no figure
            # (the user's decision of 02/12/2026 on periods outside the data).
            ok = answer.kind in ("refusal", "clarification") or (
                answer.kind == "data" and not numbers
            )
        got = "answered instead" if answer.kind == "data" else f"got {answer.kind}"
        cause = None if ok else f"expected to {behavior}, {got}"
        if as_kind:
            # Written as a kind, it is scored on understanding as a kind always was.
            return ok, True, ok, ok, actual, cause
        return None, None, ok, ok, actual, cause
    expected_kind = expected.get("kind") or ("refusal" if item.category == "refusal" else None)
    understanding_ok = expected_kind is None or answer.kind == expected_kind
    if expected.get("metric"):
        understanding_ok = understanding_ok and understood_metric == expected["metric"]
    expected_values = expected.get("values")
    if expected_values is None and "value" in expected:
        expected_values = [expected["value"]]
    if expected_values is None:
        value_ok: bool | None = True
    else:
        actual_values = _values(answer.figures)
        tolerance = item.tolerance if item.tolerance is not None else expected.get("tolerance")
        # An expected value may be a member, not a number (DS-TLC: "Midtown Center" for the busiest
        # zone): it must be said in the answer, and only the numbers are compared as figures. Read
        # as a float it raised ValueError and ended the whole run (02/12).
        # A pair [member, number] (DS-TLC's breakdowns: "Manhattan", 8556749) is a figure of that
        # member, in any order: read as a member's text it failed every right breakdown (02/12).
        pairs = [e for e in expected_values if isinstance(e, list | tuple) and len(e) == 2]
        rest = [e for e in expected_values if not isinstance(e, list | tuple)]
        numbers = [e for e in rest if _number(e) is not None]
        members = [e for e in rest if _number(e) is None]

        def near(a: float, e: object) -> bool:
            want = float(e)  # type: ignore[arg-type]
            bound = float(tolerance) if tolerance is not None else abs(want) * RELATIVE_TOLERANCE
            return abs(a - want) <= bound

        if pairs:
            value_ok = (
                len(actual_values) == len(pairs) + len(numbers)
                and _pairs_said(pairs, answer, near)
                and all(any(near(a, e) for a in actual_values) for e in numbers)
            )
        elif not numbers:
            # Only members expected ("Midtown Center" for the busiest zone): the figure said with
            # it is no extra answer (DS-TLC, 02/12/2026); the members are checked below.
            value_ok = True
        elif expected.get("ordered") or expected.get("text_contains"):
            # A ranking (its names listed) or an item that says its order matters: in order.
            value_ok = len(actual_values) == len(numbers) and all(
                near(a, e) for a, e in zip(actual_values, numbers, strict=True)
            )
        elif len(numbers) == 1:
            # One value: the totals beside it ("Tỷ trọng … thẻ" with both counts it divided) are
            # what it was computed from, not a second answer.
            value_ok = any(near(a, numbers[0]) for a in actual_values)
        else:
            # A breakdown's order is how the answer shows it (by value, by name): "Doanh thu
            # Internet theo khu vực" held the three right figures sorted by value and failed
            # against the gold's order by name (02/12/2026). The same numbers, each matched once.
            left = [float(e) for e in numbers]
            value_ok = len(actual_values) == len(numbers)
            for a in actual_values if value_ok else []:
                match = next((e for e in left if near(a, e)), None)
                if match is None:
                    value_ok = False
                    break
                left.remove(match)
        shown_text = _shown_text(answer).casefold()
        value_ok = value_ok and all(any(w in shown_text for w in _ways(m)) for m in members)
    shown = _shown_text(answer)
    contains = expected.get("text_contains")
    # A part may be a list of the ways it is said ("France" or "Pháp": the reporter writes in the
    # asker's language, 02/12/2026); one of them is enough.
    behavior_ok = contains is None or all(
        any(str(way) in shown for way in (part if isinstance(part, list) else [part]))
        for part in contains
    )
    passed = bool(understanding_ok and (value_ok is not False) and behavior_ok)
    # Which part missed, never the values: anyone who may ask reads the cause, while the answer
    # was computed with its asker's rights (routes._result_view shows that to them alone).
    missed = [
        name
        for name, ok in (
            ("understanding", understanding_ok),
            ("value", value_ok),
            ("behavior", behavior_ok),
        )
        if ok is False
    ]
    cause = (
        None
        if passed
        else f"the answer's {', '.join(missed) or 'result'} is not what the item expects"
    )
    return understanding_ok, value_ok, behavior_ok, passed, actual, cause


async def _understood_metric(org: uuid.UUID, user: uuid.UUID, question_id: uuid.UUID) -> str | None:
    """The metric code the question was read as: the first dataset of the agent's plan that read
    a metric (agentic/turn/persist.py writes each dataset's metric code)."""
    async with scoped_session("svc_qa", org, user) as session:
        steps = await session.scalar(
            select(qa.Plan.steps)
            .where(qa.Plan.question_id == question_id)
            .order_by(qa.Plan.version.desc())
            .limit(1)
        )
    datasets = steps.get("datasets") if isinstance(steps, dict) else None
    return next(
        (
            str(d["metric"])
            for d in (datasets or {}).values()
            if isinstance(d, dict) and d.get("metric")
        ),
        None,
    )


Scored = tuple[bool | None, bool | None, bool | None, bool, dict[str, Any], str | None]


async def ask_and_score(
    org_id: uuid.UUID,
    space_id: uuid.UUID,
    asker: uuid.UUID,
    item: evaluation.EvalItem,
    payload: dict[str, Any],
) -> Scored:
    """The item asked through the production handler as `asker` (ask_with_history) and scored:
    (understanding_ok, value_ok, behavior_ok, passed, actual, cause)."""
    question_id = await ask_with_history(org_id, space_id, asker, item, payload)
    async with scoped_session("svc_qa", org_id, asker) as qa_session:
        question = await qa_session.get(qa.Question, question_id)
        answer = await qa_session.scalar(
            select(qa.Answer).where(qa.Answer.question_id == question_id)
        )
        plan = await qa_session.get(qa.Plan, answer.plan_id) if answer is not None else None
    wants_metric = isinstance(item.expected, dict) and bool(item.expected.get("metric"))
    understood = await _understood_metric(org_id, asker, question_id) if wants_metric else None
    scored = _score(item, answer, question, understood)
    actual = scored[4]
    # The api shows this answer only to whom it was answered as (routes._result_view).
    actual["answered_as"] = str(asker)
    # The reading's raw score beside understanding_ok, for calibrating it (EV-19).
    if wants_metric and plan is not None and plan.confidence is not None:
        actual["confidence"] = {"understanding": float(plan.confidence)}
    return scored


async def run_eval(event: Event) -> None:
    """eval_run.requested (the api, the nightly schedule): the run's job started (eval_jobs/)."""
    run_id = uuid.UUID(str(event.payload["eval_run_id"]))
    user_id = uuid.UUID(str(event.payload["requested_by"]))
    async with scoped_session(ROLE, event.org_id, user_id) as session:
        run = await session.get(evaluation.EvalRun, run_id)
        if run is None or run.status != "running":
            return
    await launch.launch(
        launch.job(
            run_id,
            event.org_id,
            actor=user_id,
            asker=uuid.UUID(str(event.payload.get("answer_as") or user_id)),
            then=None,
        )
    )


HANDLERS = {HANDLER: run_eval}


def _number(value: object) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _same(got: list[float], want: list[Any]) -> bool:
    """The same numbers in any order, each within RELATIVE_TOLERANCE of its partner once both are
    sorted (evaluate.same_values, the golden tier's set_equality)."""
    numbers = [n for n in (_number(w) for w in want) if n is not None]
    a, e = sorted(got), sorted(numbers)
    return len(a) == len(e) and all(
        abs(x - y) <= abs(y) * RELATIVE_TOLERANCE for x, y in zip(a, e, strict=True)
    )


def _ways(member: object) -> list[str]:
    """How an answer may write an expected member, folded: the empty member as its table shows it,
    an ISO month or day as the person reads it ("Tháng 1/2024", "09/03/2024")."""
    if member is None:
        return [EMPTY.casefold()]
    name = str(member).casefold()
    if m := re.fullmatch(r"(\d{4})-(\d{2})", name):
        return [name, f"tháng {int(m[2])}/{m[1]}"]
    if m := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", name):
        return [name, f"{m[3]}/{m[2]}/{m[1]}"]
    return [name]


def _pairs_said(pairs: list[Any], answer: qa.Answer, near: Any) -> bool:
    """Each [member, number] is a figure of that member: a figure whose value is near the number
    and that names the member among its dimensions (a period's label may be its first day,
    "2024-01" for "2024-01-01"), or, cut by nothing, in its label or the answer's text. One
    figure answers one pair."""
    text = (answer.text or "").casefold()
    figures = [
        f
        for f in answer.figures or []
        if isinstance(f, dict) and "expr" not in (f.get("source") or {})
    ]
    used: set[int] = set()
    for member, number in pairs:
        if _number(number) is None:
            return False
        ways = _ways(member)
        found = None
        for i, f in enumerate(figures):
            value = _number(f.get("value"))
            if i in used or value is None or not near(value, number):
                continue
            cuts = [str(v).casefold() for v in (f.get("dimensions") or {}).values()]
            # A figure with no cut may name its member in its label: "Số chuyến taxi xanh
            # Q1/2023" beside "Q1/2024", the text saying "cùng kỳ năm trước" (re5, 10/12/2026).
            label = str(f.get("label") or "").casefold()
            if any(c == w or c.startswith(w) for c in cuts for w in ways) or (
                not cuts and any(w in text or w in label for w in ways)
            ):
                found = i
                break
        if found is None:
            return False
        used.add(found)
    return True
