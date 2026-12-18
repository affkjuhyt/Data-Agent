"""Run evaluation items through the production QA handler (UC-07-06)."""

from __future__ import annotations

import datetime
import decimal
import uuid
from typing import Any

from sqlalchemy import func, literal, select

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import eval as evaluation
from libs.dataagent_db.models import notify, org, qa
from services.worker_agent.events import Event
from services.worker_agent.questions import answer_question

HANDLER = "eval_run.requested"
ROLE = "svc_eval"


def _question_text(item: evaluation.EvalItem) -> str:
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
    conversation_id = uuid7()
    async with scoped_session("svc_qa", org_id, asker) as qa_session:
        qa_session.add(
            qa.Conversation(
                id=conversation_id,
                org_id=org_id,
                data_space_id=space_id,
                user_id=asker,
                channel="api",
                created_by=asker,
                updated_by=asker,
            )
        )
    question_id = uuid7()
    for seq, text in enumerate([*history_turns(item), _question_text(item)], start=1):
        question_id = uuid7()
        async with scoped_session("svc_qa", org_id, asker) as qa_session:
            qa_session.add(
                qa.Question(
                    id=question_id,
                    org_id=org_id,
                    conversation_id=conversation_id,
                    seq=seq,
                    text=text,
                    as_of=item.as_of,
                    received_at=func.now(),
                )
            )
        await answer_question(
            Event(
                uuid7(),
                org_id,
                "question.received",
                "question",
                question_id,
                {"question_id": str(question_id), "user_id": str(asker), **payload},
            )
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


# Without a tolerance on the item an expected value may be off by 0.5 %, as evaluation.py (the
# proposals' runs of the same sets) scores it, so a set passes or fails alike on either path.
RELATIVE_TOLERANCE = 0.005


def _score(
    item: evaluation.EvalItem,
    answer: qa.Answer | None,
    question: qa.Question | None,
    understood_metric: str | None = None,
) -> tuple[bool | None, bool | None, bool | None, bool, dict[str, Any], str | None]:
    """Score one answer against what its item expects. An item may be written either way the two
    eval paths accept: `kind`, `values`/`value`, `text_contains` (this module), or `behavior`
    ("refuse", "clarify"), `metric` (the code it must be read as), `value` (evaluation.py)."""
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
            # "Not answered with a number" (evaluation.py): a refusal, a question back, or an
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
        members = [str(e) for e in rest if _number(e) is None]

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
        value_ok = value_ok and all(m.casefold() in _shown_text(answer).casefold() for m in members)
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


async def run_eval(event: Event) -> None:
    run_id = uuid.UUID(str(event.payload["eval_run_id"]))
    user_id = uuid.UUID(str(event.payload["requested_by"]))
    space_id = uuid.UUID(str(event.payload["data_space_id"]))
    answer_as = uuid.UUID(str(event.payload.get("answer_as") or user_id))
    data_scope = event.payload.get("data_scope")
    async with scoped_session(ROLE, event.org_id, user_id) as session:
        run = await session.scalar(
            select(evaluation.EvalRun)
            .where(evaluation.EvalRun.id == run_id, evaluation.EvalRun.org_id == event.org_id)
            .with_for_update()
        )
        if run is None or run.status != "running":
            return
        items = list(
            (
                await session.scalars(
                    select(evaluation.EvalItem)
                    .where(
                        evaluation.EvalItem.eval_set_id == run.eval_set_id,
                        evaluation.EvalItem.status == "active",
                    )
                    .order_by(evaluation.EvalItem.id)
                )
            ).all()
        )
        baseline: dict[uuid.UUID, bool] = {}
        baseline_rate = None
        if run.baseline_run_id:
            baseline_rate = await session.scalar(
                select(evaluation.EvalRun.pass_rate).where(
                    evaluation.EvalRun.id == run.baseline_run_id
                )
            )
            baseline = dict(
                (
                    await session.execute(
                        select(
                            evaluation.EvalResult.eval_item_id, evaluation.EvalResult.passed
                        ).where(evaluation.EvalResult.eval_run_id == run.baseline_run_id)
                    )
                )
                .tuples()
                .all()
            )
        # A nightly run has no person who asked for it: each item is answered as the one who last
        # wrote it, so a steward of narrower scope cannot have the Data Space steward's rights
        # answer, and record, a question they wrote. A run someone started answers as them.
        nightly = run.trigger == "nightly"
        active_authors: set[uuid.UUID] = set()
        if nightly:
            authors = {a for i in items if (a := i.updated_by or i.created_by) is not None}
            active_authors = (
                set(
                    (
                        await session.scalars(
                            select(org.AppUser.id).where(
                                org.AppUser.id.in_(authors), org.AppUser.status == "active"
                            )
                        )
                    ).all()
                )
                if authors
                else set()
            )
        passed = failed = refusals = regressions = 0
        for item in items:
            # An agent version's run (agent_evals.py) answers as the agent's account, within its
            # config's data_scope, so the version passes on what it would itself be shown.
            asker = (item.updated_by or item.created_by) if nightly else answer_as
            understanding_ok: bool | None
            value_ok: bool | None
            behavior_ok: bool | None
            actual: dict[str, Any]
            cause: str | None
            if asker is None or (nightly and asker not in active_authors):
                understanding_ok = value_ok = behavior_ok = item_passed = False
                actual, cause = {}, "the item has no active author to answer it as"
            else:
                question_id = await ask_with_history(
                    event.org_id,
                    space_id,
                    asker,
                    item,
                    {
                        "eval_run_id": str(run_id),
                        **({"data_scope": data_scope} if data_scope else {}),
                    },
                )
                async with scoped_session("svc_qa", event.org_id, asker) as qa_session:
                    question = await qa_session.get(qa.Question, question_id)
                    answer = await qa_session.scalar(
                        select(qa.Answer).where(qa.Answer.question_id == question_id)
                    )
                    plan = (
                        await qa_session.get(qa.Plan, answer.plan_id)
                        if answer is not None
                        else None
                    )
                wants_metric = isinstance(item.expected, dict) and bool(item.expected.get("metric"))
                understood = (
                    await _understood_metric(event.org_id, asker, question_id)
                    if wants_metric
                    else None
                )
                understanding_ok, value_ok, behavior_ok, item_passed, actual, cause = _score(
                    item, answer, question, understood
                )
                # The api shows this answer only to whom it was answered as (routes._result_view).
                actual["answered_as"] = str(asker)
                # The reading's raw score beside understanding_ok, for calibrating it (EV-19).
                if wants_metric and plan is not None and plan.confidence is not None:
                    actual["confidence"] = {"understanding": float(plan.confidence)}
            changed = item.id in baseline and baseline[item.id] != item_passed
            regressions += int(changed and baseline[item.id] and not item_passed)
            passed += int(item_passed)
            failed += int(not item_passed)
            refusals += int(item_passed and item.category == "refusal")
            session.add(
                evaluation.EvalResult(
                    id=uuid7(),
                    org_id=event.org_id,
                    eval_run_id=run_id,
                    eval_item_id=item.id,
                    understanding_ok=understanding_ok,
                    value_ok=value_ok,
                    behavior_ok=behavior_ok,
                    passed=item_passed,
                    actual=actual,
                    cause=cause,
                    changed_from_baseline=changed,
                )
            )
        run.item_count, run.passed, run.failed, run.correct_refusals = (
            len(items),
            passed,
            failed,
            refusals,
        )
        # numeric column: written as a Decimal, as it is read back.
        run.pass_rate = decimal.Decimal(str(passed / len(items))) if items else decimal.Decimal(0)
        run.regressions, run.status, run.finished_at = (
            regressions,
            "completed",
            datetime.datetime.now(datetime.UTC),
        )
        nightly_gate = float(run.pass_rate or 0) >= 0.90 and (
            baseline_rate is None or float(run.pass_rate or 0) >= float(baseline_rate)
        )
        session.add(
            evaluation.Outbox(
                id=uuid7(),
                org_id=event.org_id,
                aggregate_type="eval_run",
                aggregate_id=run_id,
                event_type="eval.metric_recorded",
                payload={
                    "eval_run_id": str(run_id),
                    "data_space_id": str(space_id),
                    "trigger": event.payload.get("trigger", "manual"),
                    "metric_name": "da_eval_pass_ratio",
                    "metric_value": float(run.pass_rate or 0),
                    "baseline_value": float(baseline_rate) if baseline_rate is not None else None,
                    "gate_passed": nightly_gate,
                },
            )
        )
        space = await session.get(org.DataSpace, space_id)
        if (
            space is not None
            and space.status == "active"
            and baseline_rate is not None
            and float(baseline_rate) >= 0.90
            and float(run.pass_rate or 0) < 0.90
        ):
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
            async with scoped_session("svc_notify", event.org_id, user_id) as notify_session:
                for recipient in recipients:
                    exists = await notify_session.scalar(
                        select(notify.Notification.id).where(
                            notify.Notification.source_ref == run_id,
                            notify.Notification.user_id == recipient,
                            notify.Notification.kind == "alert",
                        )
                    )
                    if exists is None:
                        notify_session.add(
                            notify.Notification(
                                id=uuid7(),
                                org_id=event.org_id,
                                user_id=recipient,
                                data_space_id=space_id,
                                kind="alert",
                                title="Tỷ lệ eval của Data Space đã giảm",
                                body=f"Pass-rate giảm từ {float(baseline_rate):.1%} xuống {float(run.pass_rate or 0):.1%}.",
                                link=f"/data-spaces/{space_id}/eval-runs/{run_id}",
                                source_ref=run_id,
                                priority="high",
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
        name = str(member).casefold()
        found = None
        for i, f in enumerate(figures):
            value = _number(f.get("value"))
            if i in used or value is None or not near(value, number):
                continue
            cuts = [str(v).casefold() for v in (f.get("dimensions") or {}).values()]
            # A figure with no cut may name its member in its label: "Số chuyến taxi xanh
            # Q1/2023" beside "Q1/2024", the text saying "cùng kỳ năm trước" (re5, 10/12/2026).
            label = str(f.get("label") or "").casefold()
            if any(c == name or c.startswith(name) for c in cuts) or (
                not cuts and (name in text or name in label)
            ):
                found = i
                break
        if found is None:
            return False
        used.add(found)
    return True
