"""What the agent earns on a Data Space's eval set: each item is asked as a question would be
(POST /v1/questions does the same two inserts) and answered by the production handler, then scored
by the eval runs' own scorer (eval_runs._score), so a pass here is a pass there.

Every question is the agent's since 25/11/2026 and the rule path is gone (wave 2): `router` (the
production handler) and `agentic` are the same path, kept as two labels so a run can be repeated
against itself; there is no `governed` engine any more.

Per engine the report gives how many items passed, how many had the right values in any order
(the agent may sort a breakdown its own way), how many were answered at all, and the steps, model
tokens and seconds each took. Its first line, and each summary's `models` in --json, name the
model profile (model_profile.py) the planner and the responder ran on, so runs on two models
compare.

It writes what asking writes: a conversation, a question, its answer and its run per item and
engine, as the person named. In the worker pod:
    make agent-eval AGENT_EVAL_ORG=<org id> AGENT_EVAL_AS=<username> \\
         AGENT_EVAL_ARGS="--limit 10"
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field, replace

from sqlalchemy import select

from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import agent, qa
from libs.dataagent_db.models import eval as ev
from services.worker_agent import eval_runs, model_profile
from services.worker_agent.sqlgen.ablation import _items, _who

QA_ROLE = "svc_qa"
AGENT_ROLE = "svc_agent"
ENGINES = ("router", "agentic")


@dataclass
class Outcome:
    item_id: str
    question: str
    engine: str
    path: str  # agentic, none
    kind: str | None
    passed: bool
    values_any_order: bool | None
    cause: str | None
    steps: int
    tokens: int
    seconds: float
    answer: str = ""
    # What calibrating the reading of a question needs (EV-19, CONFIDENCE_SPEC §3): the metric
    # the item expects, the one the answer was read as, and the reading's raw score (the plan's
    # confidence; None when the path writes none).
    expected_metric: str | None = None
    understood: str | None = None
    confidence: float | None = None
    # AL-09: everything the answer says outside a hypothesis (its text, and the markdown, callouts,
    # insights and recommendations it is composed of), for the causal scorer on real answers.
    said: str = ""


# The blocks whose words are the answer's claims; a hypothesis is the one place a cause may be.
_SAYING = ("markdown", "callout", "insights", "recommendation")


def said_of(answer: qa.Answer | None) -> str:
    """What an answer says, for model/eval/scorers/causal.score_answers."""
    if answer is None:
        return ""
    blocks = answer.blocks if isinstance(answer.blocks, list) else []
    # The text is the markdown blocks joined (turn/figures._text): read once, from the blocks, when
    # there are some; read twice it made every answer look said twice in the report (02/12/2026).
    marked = any(isinstance(blk, dict) and blk.get("type") == "markdown" for blk in blocks)
    parts = [] if marked else [answer.text or ""]
    for block in blocks:
        if not isinstance(block, dict) or block.get("type") not in _SAYING:
            continue
        parts.append(str(block.get("content") or ""))
        for item in block.get("items") or []:
            if isinstance(item, dict):
                parts += [str(item.get(k) or "") for k in ("text", "action", "condition")]
            else:
                parts.append(str(item))
    return "\n".join(p for p in parts if p.strip())


@dataclass
class Summary:
    engine: str
    items: int
    passed: int
    values_any_order: int
    by_path: dict[str, int]
    mean_steps: float
    mean_tokens: float
    mean_seconds: float
    outcomes: list[Outcome] = field(default_factory=list)
    # role → the profile it ran on ("qwen3-14b-awq (16384 ctx)"), read after the run, once the
    # gateway has loaded the profiles.
    models: dict[str, str] = field(default_factory=dict)


def _expected_metric(item: ev.EvalItem) -> str | None:
    expected = item.expected if isinstance(item.expected, dict) else {}
    return str(expected["metric"]) if expected.get("metric") else None


def _any_order(item: ev.EvalItem, answer: qa.Answer | None) -> bool | None:
    expected = item.expected if isinstance(item.expected, dict) else {}
    wanted = expected.get("values")
    if wanted is None and "value" in expected:
        wanted = [expected["value"]]
    if wanted is None or answer is None:
        return None
    # A member ("Midtown Center") is checked by _score in the text; only the numbers are compared.
    # A pair [member, number] (DS-TLC's breakdowns) counts its number.
    flat = [v[1] if isinstance(v, list | tuple) and len(v) == 2 else v for v in wanted]
    numbers = [n for n in (eval_runs._number(v) for v in flat) if n is not None]
    return same_values(eval_runs._values(answer.figures), numbers)


def same_values(
    got: Sequence[float], want: Sequence[float], tolerance: float = eval_runs.RELATIVE_TOLERANCE
) -> bool:
    """The same numbers in any order, duplicates counted: as many, each within `tolerance` of its
    partner once both are sorted. The golden tier's set_equality (model/eval/scorers/golden.py)
    compares a breakdown this way too, so the two harnesses agree on what "same values" is."""
    a, e = sorted(got), sorted(want)
    return len(a) == len(e) and all(
        abs(x - y) <= abs(y) * tolerance for x, y in zip(a, e, strict=True)
    )


async def _trace(org_id: uuid.UUID, user: uuid.UUID, question_id: uuid.UUID) -> tuple[int, int]:
    """Steps (model calls left out) and tokens of the turn."""
    async with scoped_session(AGENT_ROLE, org_id, user) as session:
        run = await session.scalar(
            select(agent.AgentRun)
            .where(agent.AgentRun.trigger_ref == f"question:{question_id}")
            .order_by(agent.AgentRun.created_at.desc())
            .limit(1)
        )
        if run is None:
            return 0, 0
        names = list(
            (
                await session.scalars(
                    select(agent.AgentStep.name).where(agent.AgentStep.run_id == run.id)
                )
            ).all()
        )
    return sum(1 for n in names if n != "model_call"), run.tokens or 0


async def _ask(
    org_id: uuid.UUID,
    space: uuid.UUID,
    user: uuid.UUID,
    item: ev.EvalItem,
    engine: str,
    audience: str | None = None,
) -> Outcome:
    text = eval_runs._question_text(item)
    started = time.monotonic()
    # A follow-up is asked after its history's turns, in one conversation (eval_runs).
    question_id = await eval_runs.ask_with_history(
        org_id,
        space,
        user,
        item,
        {
            # Asked as the person, not by them: nothing is kept in their memory.
            "remember": False,
            # As the api would set it for the person (AE-03); the agent's budget and clarify
            # policy read it (AE-02). Without --audience, the worker's default.
            **({"audience": audience} if audience else {}),
        },
    )
    seconds = time.monotonic() - started
    async with scoped_session(QA_ROLE, org_id, user) as session:
        question = await session.get(qa.Question, question_id)
        answer = await session.scalar(select(qa.Answer).where(qa.Answer.question_id == question_id))
        plan = await session.get(qa.Plan, answer.plan_id) if answer is not None else None
    plan_steps = plan.steps if plan is not None else None
    # The metric the answer was read as, which an item may expect: the agent's first dataset
    # that read one.
    datasets = plan_steps.get("datasets") if isinstance(plan_steps, dict) else None
    understood = next(
        (
            d.get("metric")
            for d in (datasets or {}).values()
            if isinstance(d, dict) and d.get("metric")
        ),
        None,
    )
    _, _, _, passed, _, cause = eval_runs._score(item, answer, question, understood)
    steps, tokens = await _trace(org_id, user, question_id)
    path = "none" if answer is None else "agentic"
    return Outcome(
        str(item.id),
        text,
        engine,
        path,
        answer.kind if answer else None,
        passed,
        _any_order(item, answer),
        cause,
        steps,
        tokens,
        round(seconds, 1),
        (answer.text or "")[:160] if answer else "",
        expected_metric=_expected_metric(item),
        understood=understood,
        confidence=float(plan.confidence)
        if plan is not None and plan.confidence is not None
        else None,
        said=said_of(answer),
    )


def summarize(engine: str, outcomes: Sequence[Outcome]) -> Summary:
    n = len(outcomes) or 1
    paths: dict[str, int] = {}
    for o in outcomes:
        paths[o.path] = paths.get(o.path, 0) + 1
    return Summary(
        engine=engine,
        items=len(outcomes),
        passed=sum(o.passed for o in outcomes),
        values_any_order=sum(bool(o.values_any_order) for o in outcomes),
        by_path=paths,
        mean_steps=round(sum(o.steps for o in outcomes) / n, 1),
        mean_tokens=round(sum(o.tokens for o in outcomes) / n),
        mean_seconds=round(sum(o.seconds for o in outcomes) / n, 1),
        outcomes=list(outcomes),
    )


async def run(
    org_id: uuid.UUID,
    space_code: str,
    username: str,
    set_name: str,
    engines: Sequence[str],
    limit: int | None,
    offset: int,
    audience: str | None = None,
    match: str | None = None,
    concurrency: int = 1,
) -> list[Summary]:
    space, user = await _who(org_id, space_code, username)
    items = await _items(org_id, user, space, set_name)
    if match:
        # A slice of the set by question, to measure one change on the items it bears on.
        wanted = re.compile(match, re.IGNORECASE)
        items = [i for i in items if wanted.search(eval_runs._question_text(i))]
    items = items[offset:][:limit]
    # Items are independent conversations: up to `concurrency` are asked at once, so the model
    # server batches their calls instead of idling between one turn's steps. The report keeps the
    # set's order whatever finishes first; 1 asks one at a time as before.
    gate = asyncio.Semaphore(max(1, concurrency))

    async def asked(item: ev.EvalItem, engine: str) -> Outcome:
        async with gate:
            outcome = await _ask(org_id, space, user, item, engine, audience)
        # One line per answer as it comes, so a long run shows its progress.
        print(
            f"[{engine}] {'PASS' if outcome.passed else 'fail'} {outcome.path:<8} "
            f"{outcome.steps:>2} steps {outcome.seconds:>5}s  {outcome.question[:70]}",
            file=sys.stderr,
            flush=True,
        )
        return outcome

    pairs = [(item, engine) for item in items for engine in engines]
    outcomes = await asyncio.gather(*(asked(item, engine) for item, engine in pairs))
    found: dict[str, list[Outcome]] = {e: [] for e in engines}
    for (_, engine), outcome in zip(pairs, outcomes, strict=True):
        found[engine].append(outcome)
    models = model_profile.current().names()
    return [replace(summarize(e, found[e]), models=models) for e in engines]


def _table(summaries: Sequence[Summary]) -> str:
    models = summaries[0].models if summaries else {}
    lines = [
        "models: " + (", ".join(f"{r}={m}" for r, m in models.items()) or "-"),
        "engine     items  passed  any-order  answered  steps  tokens  seconds",
    ]
    for s in summaries:
        lines.append(
            f"{s.engine:<10} {s.items:>5}  {s.passed:>6}  {s.values_any_order:>9}"
            f"  {s.by_path.get('agentic', 0):>8}  {s.mean_steps:>5}  {s.mean_tokens:>6}"
            f"  {s.mean_seconds:>7}"
        )
    for s in summaries:
        lines.append(f"\n{s.engine}: what did not pass")
        lines += [
            f"  {o.path:<8} {o.kind or '-':<13} {o.question[:60]} → {o.answer[:90]}"
            for o in s.outcomes
            if not o.passed
        ]
    return "\n".join(lines)


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--org", required=True, type=uuid.UUID)
    parser.add_argument("--space", default="DS-AW")
    parser.add_argument("--as", dest="username", required=True)
    parser.add_argument("--set", dest="set_name", default="Câu hỏi AdventureWorks")
    parser.add_argument("--engines", default="router")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--audience", choices=("executive", "analyst"), default=None, help="as AE-03 would set it"
    )
    parser.add_argument("--match", default=None, help="only the items whose question matches")
    parser.add_argument(
        "--concurrency", type=int, default=1, help="items asked at once (1: one at a time)"
    )
    args = parser.parse_args(argv)
    engines = [e for e in args.engines.split(",") if e in ENGINES]
    if not engines:
        raise SystemExit(f"--engines takes {', '.join(ENGINES)}")
    summaries = asyncio.run(
        run(
            args.org,
            args.space,
            args.username,
            args.set_name,
            engines,
            args.limit,
            args.offset,
            args.audience,
            args.match,
            args.concurrency,
        )
    )
    if args.json:
        print(json.dumps([asdict(s) for s in summaries], ensure_ascii=False, indent=2))
    else:
        print(_table(summaries))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
