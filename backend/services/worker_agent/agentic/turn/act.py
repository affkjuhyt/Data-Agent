"""The act node (steps and tools), replan and the review."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import re
import time
from typing import Any

from pydantic import ValidationError

from libs import metrics
from services.worker_agent import (
    clarify_policy,
    turn_trace,
)
from services.worker_agent.agentic import edited as edits
from services.worker_agent.agentic import (
    narrate,
    prompts,
    reconciled,
)
from services.worker_agent.agentic import plan as p
from services.worker_agent.agentic.tools import TOOLS, Tool, ToolContext, ToolResult
from services.worker_agent.agentic.turn.planner import (
    _ask_plan,
    _catalog,
    _planner_system,
    _progress,
    _situation,
    tool_cards,
)
from services.worker_agent.agentic.turn.planning import _check_args, _declined
from services.worker_agent.agentic.turn.prepare import _bind_clarify, _validated
from services.worker_agent.agentic.turn.state import (
    ACTION_OF,
    MAX_REPLANS,
    MAX_REVIEWS,
    MAX_STEP_RUNS,
    ExecutorReply,
    ReviewReply,
    State,
    _vocab,
)
from services.worker_agent.llm import ModelUnavailable

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------- act


async def _arguments(s: State, step: p.PlanStep, error: str) -> Any:
    """The tool's arguments: the planner's own when they validate and the step needs nothing
    computed from earlier results; else written by the executor model."""
    tool = TOOLS[step.tool]
    planned, dropped = step.args, []
    if step.tool != "analyze":
        try:
            valid = tool.Args.model_validate(step.args)
            if not error:
                return valid
        except ValidationError as exc:
            # The planner's invalid fields ("analysis": "luy_ke", a period as compare_to) were
            # handed to the executor as the plan's arguments, and it wrote them back three times.
            # It gets the fields that validate, and the names of those left out.
            dropped = sorted({str(e["loc"][0]) for e in exc.errors() if e.get("loc")})
            planned = {k: v for k, v in step.args.items() if k not in dropped}
    # A tool that reads a metric gets the catalogue, where its description says how it may be
    # read ("chỉ có nghĩa khi tách theo tài khoản") and what it may be cut by (AGC-09).
    catalog = (
        f"<catalog>\n{_catalog(s)}\n</catalog>\n\n" if "metric" in tool.Args.model_fields else ""
    )
    user = (
        f"{catalog}{_situation(s)}\n\n{_progress(s)}\n\n"
        f"<step id={step.id} tool={step.tool}>\n{step.instruction}\nTham số kế hoạch: "
        f"{json.dumps(planned, ensure_ascii=False)}\n</step>\n\n"
        + (
            f"Đã bỏ các tham số kế hoạch sai schema: {', '.join(dropped)}; viết lại chúng chỉ khi"
            " câu hỏi cần, đúng schema.\n\n"
            if dropped
            else ""
        )
        + f"Schema tham số: {json.dumps(tool.schema(), ensure_ascii=False)}"
        + (f"\n\nLần trước lỗi: {error}" if error else "")
    )
    reply = await s.model.json_chat(
        "planner", prompts.EXECUTOR, user, ExecutorReply, max_tokens=1500
    )
    try:
        return tool.Args.model_validate(reply.content.args)
    except ValidationError as exc:
        raise ValueError(f"tham số sai schema: {exc.errors()[:3]}") from exc


# Steps that need nothing of each other run together, this many at most.
MAX_PARALLEL = 3
# A step's tries in place, shared by writing its arguments and running its tool (AGC-02): one
# budget, where the executor's, the step's and the tool's loops used to multiply. The model
# gateway's own retries (llm.HTTP_RETRIES, OUTPUT_RETRIES) stay below this: they repeat one call.
STEP_ATTEMPTS = 3
# A transient failure (a timeout, a source that dropped the connection) runs again once, after this.
TRANSIENT_PAUSE_SECONDS = 2.0


async def act(s: State) -> None:
    assert s.ctx is not None and s.plan is not None
    # A failure the planner was not asked about (replans spent) is on the step's record already.
    s.failed = None
    if not await _plan_holds(s):
        return
    steps = p.ready(s.plan, MAX_PARALLEL)
    if not steps:
        return
    s.step_runs += len(steps)
    for step in steps:
        step.status = "running"
    results = await asyncio.gather(*(_run_step(s, step) for step in steps))
    for step, result in zip(steps, results, strict=True):
        step.observation = result.observation
        step.datasets = result.datasets
        step.status = "done" if result.ok else "failed"
        if result.clarify is not None:
            # The ask_user tool asks within the same budget as the planner (A-3): spent, the
            # turn goes on with what it has.
            s.clarify = (
                clarify_policy.gate(
                    result.clarify, audience=s.audience, prior_rounds=s.prior_clarify_rounds
                )
                or s.clarify
            )
        # A step the asker may not read is not replanned: the planner must not look for another
        # way to the same data (invariant 13). Steps that depend on it are skipped.
        if not result.ok and s.failed is None and result.failure != "forbidden":
            s.failed = step
        if result.failure == "forbidden":
            s.denied = True


async def _plan_holds(s: State) -> bool:
    """AE-20 (AUD-11): no step runs from a plan that does not validate, wherever the plan came from
    (the planner, a replan, the review's added steps), nor from a plan that is not an analysis.
    A failure is a structured PLANNER_ERROR on the trace; it goes back to the planner while
    replans last, after that the steps not run are skipped and the turn composes from what it
    has."""
    assert s.plan is not None
    try:
        if s.plan.mode != "analyze" and any(st.status == "pending" for st in s.plan.steps):
            # validate() passes any plan that is not an analysis, and only an analysis has its
            # figures held by present_gate. A replan that kept "answer" with fresh steps ran a
            # tool not in the registry (KeyError) or a cycle of steps until the graph's 64 steps;
            # the relay ran the turn again and the question stayed received (C3, 13/12/2026).
            raise p.PlanInvalid(
                f"kế hoạch ở chế độ {s.plan.mode} không chạy bước nào: "
                "cần chạy bước thì viết mode analyze"
            )
        _validated(s, s.plan)
        return True
    except p.PlanInvalid as exc:
        invalid = exc
    error = invalid.error()
    await turn_trace.record_step(
        "plan_check",
        title="Kiểm kế hoạch",
        target=str(invalid)[:160],
        detail=error,
        status="failed",
    )
    logger.info("question %s: plan refused before act: %s", s.question_id, error)
    if s.replans < MAX_REPLANS:
        s.feedback = f"{error['code']} ({error['check']}): {invalid}"
        return False
    for st in s.plan.steps:
        if st.status == "pending":
            st.status, st.observation = "skipped", f"{error['code']}: {invalid}"
    return False


def _with_instruction(step: p.PlanStep, args: Any) -> Any:
    """An exploratory SQL step's question with the plan's instruction beside it: the executor
    wrote "Tổng tiền thu taxi vàng theo khu trả khách" of a step that said to join the zones on
    do_location_id, the SQL joined the pickup zone, its audit refused it twice for that, and the
    answer was read by another cut (re7, 11/12/2026)."""
    question = getattr(args, "question", None)
    instruction = (step.instruction or "").strip()
    if step.tool != "explore_sql" or not isinstance(question, str) or not instruction:
        return args
    if instruction in question:
        return args
    return args.model_copy(update={"question": f"{question}\nYêu cầu của bước: {instruction}"})


async def _run_step(s: State, step: p.PlanStep) -> ToolResult:
    """One step: its arguments, its tool, and the tries in place its failure allows (DataAgent
    retries SQL and Python in place): wrong arguments are written again with the error, a
    transient failure runs again once; every other failure goes back to the planner as it is.
    Its own context, so steps run together keep their own step id."""
    assert s.ctx is not None
    tool = TOOLS[step.tool]
    if tool.name in s.down:
        return s.down[tool.name]
    ctx = dataclasses.replace(s.ctx, step_id=step.id)
    result: ToolResult | None = None
    async with turn_trace.stepping(
        ACTION_OF.get(tool.name, tool.name), title=tool.title, target=step.instruction[:160]
    ) as handle:
        error, rerun = "", False
        args: Any = None
        for _ in range(STEP_ATTEMPTS):
            if args is None or error:
                try:
                    args = _with_instruction(step, await _arguments(s, step, error))
                except ModelUnavailable as exc:
                    s.model_lost = True
                    result = ToolResult(
                        False, f"không viết được tham số: {exc}", failure="unavailable"
                    )
                    break
                except ValueError as exc:
                    error = str(exc)
                    result = ToolResult(
                        False, f"không viết được tham số: {exc}", failure="arguments"
                    )
                    continue
            broken = (
                s.edited.holds(args)
                if s.edited is not None and tool.name == edits.QUERY_TOOL
                else None
            )
            result = (
                ToolResult(False, broken, failure="arguments")
                if broken is not None
                else await _run_tool(s, tool, ctx, args)
            )
            step.args = args.model_dump(mode="json") if hasattr(args, "model_dump") else step.args
            if result.ok:
                break
            if result.failure == "arguments":
                error = result.observation
            elif result.failure == "transient" and not rerun:
                error, rerun = "", True
                await asyncio.sleep(TRANSIENT_PAUSE_SECONDS)
            else:
                break
        assert result is not None
        handle.detail = {
            **result.detail,
            # AL-15: which tool the step ran, also when its action is another name (analyze is
            # run_python on the timeline).
            "tool": tool.name,
            "args": _shown_args(step),
            # What the step found, said from its result for the live timeline (narrate.py).
            "said": narrate.said(tool.name, result, s.ctx.ws, _vocab(s)),
        }
        if not result.ok:
            handle.status, handle.summary = "failed", result.observation[:200]
            if tool.name in reconciled.RECONCILED_TOOLS and result.failure in (
                "transient",
                "unavailable",
            ):
                s.lost.append(result.observation[:200])
        # Only a tool that says it is down itself: "unavailable" also names one metric or one
        # source the tool cannot read, and its other reads still work.
        if result.failure == "unavailable" and result.detail.get("down"):
            s.down[tool.name] = result
    return result


async def _run_tool(s: State, tool: Tool, ctx: ToolContext, args: Any) -> ToolResult:
    """One run of `tool`, stopped at its timeout. A timeout is transient; a crash goes back to the
    planner as it is, since running the same code again would crash the same way."""
    started = time.perf_counter()
    try:
        result = await asyncio.wait_for(tool.call(ctx, args), tool.timeout_seconds)
    except TimeoutError:
        result = ToolResult(
            False, f"công cụ chạy quá {tool.timeout_seconds:.0f} giây", failure="transient"
        )
    except Exception as exc:  # a tool's failure is feedback for the planner
        logger.exception("question %s: tool %s failed", s.question_id, tool.name)
        result = ToolResult(False, f"công cụ lỗi: {type(exc).__name__}")
    # AL-15: tool names are the TOOLS registry's, a bounded label.
    metrics.AGENT_TOOL_SECONDS.labels(tool.name).observe(time.perf_counter() - started)
    outcome = "ok" if result.ok else result.failure
    metrics.AGENT_TOOL_RUNS.labels(tool.name, outcome).inc()
    return result


def _shown_args(step: p.PlanStep) -> dict[str, Any]:
    """Arguments as the timeline shows them: the code of an analysis is shown; nothing holds SQL."""
    return {k: v for k, v in step.args.items() if k != "sql"}


def over_budget(s: State) -> bool:
    """Whether the turn has spent its budget (AE-02): it then composes from what it found."""
    if s.budget is None:
        return False
    first = s.budget.stopped is None
    reason = s.budget.spent(s.step_runs)
    if reason is None:
        return False
    if first:
        turn_trace.stopped(reason)
        logger.info(
            "question %s: %s after %d tokens, %.1f s, %d steps",
            s.question_id,
            reason,
            s.budget.tokens(),
            s.budget.seconds(),
            s.step_runs,
        )
    return True


def after_act(s: State) -> str:
    assert s.plan is not None
    if s.cancelled:
        return "persist"
    if s.clarify is not None:
        return "persist"
    if over_budget(s):
        return "compose"
    if s.feedback is not None:
        # The plan did not validate before act (AE-20): the planner is told why.
        return "replan"
    if s.failed is not None:
        return "replan" if s.replans < MAX_REPLANS else "act"
    if s.step_runs >= MAX_STEP_RUNS:
        return "compose"
    if any(st.status == "pending" for st in s.plan.steps):
        return "act"
    return "review"


# ---------------------------------------------------------------- replan / review


def _nothing_to_run(s: State, new: p.Plan, done: list[p.PlanStep]) -> bool:
    """A replan with no step left to run while no step done has read anything, that neither asks
    back nor declines (an "answer" with no decline is that too: an empty analyze is refused by
    plan.validate)."""
    if new.mode == "ask" or (new.mode == "answer" and new.decline):
        return False
    kept = {st.id for st in done}
    if any(st.id not in kept and st.status == "pending" for st in new.steps):
        return False
    assert s.ctx is not None
    return not any(d.rows for d in s.ctx.ws.datasets.values()) and not s.ctx.ws.citations


def _renumber_retry(fresh: list[p.PlanStep], failed_id: str, next_id: int) -> None:
    """A replanned step written under the failed step's id gets a new one. The failed step stays
    on the record under its id, so the two collided and the plan was refused as a duplicate: the
    replanner's right fix of "luỹ kế đến hết tháng 6/2013" (the period alone, no running_total)
    never ran and the turn ended INSUFFICIENT_EVIDENCE (DS-AW, 03/12/2026). The step is the
    model's; only its id changes, and the new steps' references to it follow."""
    if not any(st.id == failed_id for st in fresh):
        return
    taken = {st.id for st in fresh}
    while f"s{next_id}" in taken:
        next_id += 1
    new_id = f"s{next_id}"
    for st in fresh:
        if st.id == failed_id:
            st.id = new_id
        st.depends_on = [new_id if d == failed_id else d for d in st.depends_on]


def _next_id(steps: list[p.PlanStep]) -> int:
    """The number a new step may take. Counted by length, it was a done step's once an earlier
    failed step had left the plan, and the step the replanner wrote under it was dropped."""
    numbers = [int(m.group(1)) for st in steps if (m := re.fullmatch(r"s(\d+)", st.id))]
    return max([len(steps), *numbers]) + 1


async def replan(s: State) -> None:
    assert s.plan is not None and (s.failed is not None or s.feedback is not None)
    failed, s.failed = s.failed, None
    feedback, s.feedback = s.feedback, None
    s.replans += 1
    done = [st for st in s.plan.steps if st.status == "done"]
    system = _planner_system(s)
    if failed is not None:
        ask = prompts.REPLAN.format(
            failed=failed.id, why=failed.observation[:500], next_id=_next_id(s.plan.steps)
        )
        why = narrate.reader(failed.observation.split(";")[0], _vocab(s))[:160]
    else:
        ask = prompts.REPLAN_CHECK.format(why=feedback, next_id=_next_id(s.plan.steps))
        why = str(feedback)[:160]
    user = f"{_situation(s)}\n\n{_progress(s)}\n\n" + ask
    async with turn_trace.stepping("replan", title="Điều chỉnh kế hoạch", target=why) as handle:
        try:
            new = await _ask_plan(s, system, user)
            if _nothing_to_run(s, new, done):
                # The replanner said what to do in its thought ("cần dùng explore_sql trên
                # yellow_trip…") and wrote no step, with nothing read yet: the turn ended as
                # INSUFFICIENT_EVIDENCE on six DS-TLC questions (03/12/2026). Asked once more to
                # write it as a step; what the step is stays the model's.
                new = await _ask_plan(s, system, user + "\n\n" + prompts.REPLAN_EMPTY)
        except (ModelUnavailable, p.PlanInvalid) as exc:
            s.model_lost = s.model_lost or isinstance(exc, ModelUnavailable)
            handle.status, handle.summary = "failed", "Giữ kế hoạch cũ."
            return
        kept = {st.id: st for st in done}
        fresh = [st for st in new.steps if st.id not in kept and st.status == "pending"]
        if failed is not None:
            _renumber_retry(fresh, failed.id, _next_id(s.plan.steps))
        steps = [*done, *fresh]
        for st in steps[len(done) :]:
            st.depends_on = [d for d in st.depends_on if d in {x.id for x in steps}]
        assert s.ctx is not None
        read = bool(done) and any(d.rows for d in s.ctx.ws.datasets.values())
        rebuilt = p.Plan(
            goal=new.goal or s.plan.goal,
            thought=new.thought,
            # "Answer from what was read" is still an analysis: the gates hold its figures. So is
            # an "answer" that writes steps to run: kept as "answer", validate() passed it
            # unchecked and present_gate let its figures through (C3, 13/12/2026).
            mode="analyze"
            if new.mode == "answer" and not new.decline and (read or fresh)
            else new.mode,
            clarification=new.clarification,
            options=new.options,
            decline=new.decline,
            steps=[*steps],
        )
        if failed is not None and len(steps) < p.MAX_STEPS:
            # The failed step stays on the record, after the ones that are done.
            rebuilt.steps.insert(len(done), failed.model_copy())
        s.plan = _bind_clarify(s, rebuilt)
        _declined(s)
        await _check_args(s)
        handle.detail = {
            "steps": p.view(s.plan),
            "thought": narrate.reader(new.thought, _vocab(s)),
        }


# Tools that only look up or read one governed figure: a plan made of them alone is a simple
# question, which needs neither the sufficiency review nor the reviewer of the draft (RES-05):
# its numbers are checked by rule (verify.py, grounded.py) whatever the model writes.
SIMPLE_TOOLS = frozenset({"search_catalog", "describe_metric", "search_values", "query_metric"})


def simple(s: State) -> bool:
    if s.plan is None or s.plan.mode != "analyze" or s.ctx is None:
        return False
    queried = [st for st in s.plan.steps if st.tool == "query_metric"]
    return (
        all(st.tool in SIMPLE_TOOLS for st in s.plan.steps)
        and len(queried) <= 1
        and len(s.ctx.ws.datasets) <= 1
    )


async def review(s: State) -> None:
    assert s.plan is not None
    if s.reviews >= MAX_REVIEWS or not s.ctx or not s.ctx.ws.datasets or simple(s):
        s.reviews = MAX_REVIEWS
        return
    s.reviews += 1
    system = prompts.REVIEW.replace("{tools}", tool_cards(getattr(s.ctx, "scope", None)))
    try:
        reply = await s.model.json_chat(
            "planner", system, f"{_situation(s)}\n\n{_progress(s)}", ReviewReply, max_tokens=1200
        )
    except ModelUnavailable:
        s.model_lost = True
        return
    if reply.content.enough or not reply.content.steps:
        return
    known = {st.id for st in s.plan.steps}
    added = []
    for st in reply.content.steps[: p.MAX_STEPS - len(s.plan.steps)]:
        if st.tool not in TOOLS or st.id in known:
            continue
        st.status = "pending"
        st.depends_on = [d for d in st.depends_on if d in known]
        known.add(st.id)
        added.append(st)
    if added:
        s.plan.steps.extend(added)
        await turn_trace.record_step(
            "review",
            title="Rà soát",
            target=reply.content.reason[:160],
            detail={"added": [st.instruction for st in added]},
        )


def after_review(s: State) -> str:
    assert s.plan is not None
    if over_budget(s):
        return "compose"
    return "act" if any(st.status == "pending" for st in s.plan.steps) else "compose"
