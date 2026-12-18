"""The compose node: the answer's blocks, checked and rewritten."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from pydantic import BaseModel, Field

from libs import metrics
from libs.contracts.v1.errors import ErrorCode
from libs.language import causal
from services.worker_agent import (
    chart_proposals,
    turn_trace,
)
from services.worker_agent.agentic import blocks as b
from services.worker_agent.agentic import (
    narrate,
    present_gate,
    prompts,
    reconciled,
    signals,
    targets,
    verify,
)
from services.worker_agent.agentic import notes as space_notes
from services.worker_agent.agentic import plan as p
from services.worker_agent.agentic.grounded import unnamed
from services.worker_agent.agentic.tools.documents import PASSAGE_CHARS
from services.worker_agent.agentic.turn.figures import FETCHING, _append_caveats, _figures
from services.worker_agent.agentic.turn.planner import (
    _PERIOD_LABEL,
    _named_members,
    _progress,
    _situation,
)
from services.worker_agent.agentic.turn.state import MAX_GATE_RETRIES, MODEL_DOWN, State, _vocab
from services.worker_agent.agentic.workspace import (
    Dataset,
    Workspace,
    compared,
    number,
)
from services.worker_agent.answer import chart_check
from services.worker_agent.llm import ModelUnavailable
from services.worker_agent.progress import publish
from services.worker_agent.understand.packs import PACKS
from services.worker_agent.understand.resolver import metric_words, names_metric, quantity_words
from services.worker_agent.understand.text import norm

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------- compose


def _unnamed_quantity(s: State) -> list[str]:
    """The question's quantity words no certified reading covers.

    When the turn read certified metrics, those readings must name the quantity. A turn whose
    only readings are explore_sql is the space's tables: the catalogue not naming the quantity
    is not a gap to hand back.
    """
    assert s.ctx is not None and s.plan is not None
    if s.plan.mode != "analyze":
        return []
    datasets = list(s.ctx.ws.datasets.values())
    if datasets and all(d.tool == "explore_sql" for d in datasets):
        return []
    vocab = s.ctx.layer.vocabulary
    readings = [d.reading for d in datasets if d.reading]
    words = quantity_words(
        s.ctx.question,
        vocab,
        today=s.ctx.today,
        group_by=[g for r in readings for g in r.get("group_by", [])],
        filters={k: v for r in readings for k, v in (r.get("filters") or {}).items()},
    )
    if not readings:
        return []
    by_code = {m.code: m for m in vocab.metrics}
    # Only a metric's reading names a metric: a count over a collection's extracted rows (DI-17)
    # or a document's cell carries none, and read as one it raised KeyError and lost the turn.
    readings = [r for r in readings if r.get("metric")]
    if not readings:
        return []
    # Every reading's metric called by its name: the words left are how the question is said.
    if all(
        r["metric"] in by_code
        and names_metric(
            s.ctx.question, by_code[r["metric"]], vocab, member_named=bool(r.get("filters"))
        )
        for r in readings
    ):
        return []
    named: set[str] = set()
    for r in readings:
        if r["metric"] in by_code:
            named |= metric_words(by_code[r["metric"]], vocab)
    return unnamed(words, named)


def _dropped_members(s: State) -> list[str]:
    """Members the question names that no dataset took into account: not in a certified reading's
    filters, not a row of any dataset, not in the SQL the model wrote."""
    assert s.ctx is not None and s.plan is not None
    if s.plan.mode != "analyze":
        return []
    datasets = list(s.ctx.ws.datasets.values())
    named = _named_members(s)
    # One name may be a member of several cuts ("France": the sales territory, the country sold in,
    # the customer's country); taken into account along one of them, it is taken into account.
    # Read per cut, "Doanh số năm 2012 của vùng bán hàng France" filtered on the territory was sent
    # back four times for not filtering on the other two, and ended on another metric (DS-AW eval,
    # 02/12/2026). The cut it was filtered along need not be one value retrieval returned: it gave
    # "France" as the two countries only, and the territory filter was still sent back (03/12).
    filtered = {
        norm(str(v))
        for d in datasets
        for values in ((d.reading or {}).get("filters") or {}).values()
        for v in values
    }
    used = {
        label
        for _, code, label in named
        if {norm(code), norm(label)} & filtered
        or any(
            any(
                norm(str(v)) in {norm(code), norm(label)}
                for row in d.rows
                for v in row
                if v is not None
            )
            or (d.sql is not None and any(w in norm(d.sql) for w in {norm(code), norm(label)}))
            for d in datasets
        )
    }
    return list(dict.fromkeys(label for _, _, label in named if label not in used))


# Re-export for unit tests that asserted the old private helper (OP-5 moved it to present_gate).
_no_figure = present_gate.no_figure


def _facts_text(known: dict[str, verify.Fact]) -> str:
    return "\n".join(f"{{{{{k}}}}} = {f.shown} ({f.label})" for k, f in known.items())


async def _gate(s: State, hit: present_gate.GateHit) -> None:
    """A check compose cannot pass: the first time, its reason goes back to the replanner, which
    may still fetch what is missing (another period, a filter, another tool); after that the turn
    refuses with the check's reason and code (AGC-11). Empty feedback refuses at once (BR-178
    out-of-time)."""
    if hit.feedback and s.gate_retries < MAX_GATE_RETRIES:
        s.gate_retries += 1
        s.feedback = hit.feedback
        await turn_trace.record_step("recheck", target=hit.target, detail=hit.detail)
        return
    await turn_trace.record_step("refuse", target=hit.target, detail=hit.detail)
    s.refused = hit.target
    s.refusal_code = _code(hit.code)
    if s.model_lost and s.refusal_code is ErrorCode.INSUFFICIENT_EVIDENCE:
        # Nothing was read because the model went away (a replan, an executor), not because the
        # space has no evidence: said as the model being down, with retry.
        s.refused, s.refusal_code, s.failed_turn = MODEL_DOWN, ErrorCode.TOOL_UNAVAILABLE, True
    # What was published of the draft is not the answer: the refusal replaces it.
    s.composition = []


def _code(code: str) -> ErrorCode:
    try:
        return ErrorCode(code)
    except ValueError:
        return ErrorCode.INSUFFICIENT_EVIDENCE


async def compose(s: State) -> None:
    assert s.ctx is not None and s.plan is not None
    ws = s.ctx.ws
    # What an earlier attempt of the turn wrote was not kept (a gate sent it back): its sentences
    # are not "already said", or the next draft lost every one of them (Clothing 2013, 02/12).
    s.said = set()
    s.composition = []
    try:
        s.signals = await signals.read(s.ctx)
    except Exception:
        logger.exception("question %s: data signals not read", s.question_id)
    # Empty / out-of-time / no-figure first: they do not need the question text. Dropped members
    # and unnamed quantities do, and some unit fixtures only stub ws.
    hit = present_gate.before_write(
        mode=s.plan.mode,
        ws=ws,
        dropped_members=[],
        unnamed=[],
        out_of_time=list(s.signals.out_of_time),
        plan_steps=p.view(s.plan),
        denied=s.denied,
    )
    if hit is None:
        hit = present_gate.before_write(
            mode=s.plan.mode,
            ws=ws,
            dropped_members=_dropped_members(s),
            unnamed=_unnamed_quantity(s),
            out_of_time=[],
            plan_steps=p.view(s.plan),
        )
    if hit is None and s.gate_retries == 0:
        # Asked about once: a base with nothing in it may be the right one.
        hit = present_gate.empty_base(ws) if s.plan.mode == "analyze" else None
    if hit is not None:
        await _gate(s, hit)
        return
    if s.business_notes and targets.worth_asking(s.business_notes, ws):
        # AN-07: a figure read against the target a note sets for it, computed here, so the
        # answer says "đạt"/"chưa đạt" with tagged numbers instead of reading the figure blind.
        async with turn_trace.stepping(
            "compare_targets", title="So với mục tiêu", target="theo ghi chú nghiệp vụ"
        ) as handle:
            compared = await targets.compare(s.model, s.business_notes, ws, s.ctx.question)
            handle.detail = {
                "thought": f"{len(compared.rows)} chỉ tiêu có mục tiêu trong ghi chú"
                if compared
                else "Không ghi chú nào đặt mục tiêu cho số đã đọc",
            }
    known = verify.facts(ws)
    # The writer quotes from what it is shown, and the quote is checked against the passage the
    # search kept (its PASSAGE_CHARS): at 300 a meeting's decision past the middle of its passage
    # could be neither quoted nor kept (DA-15, DS-AW 13/12/2026).
    citations = "\n".join(
        f"[{c['index']}] {c['source']}: {c['snippet'][:PASSAGE_CHARS]}" for c in ws.citations
    )
    changes = _changes_text(s)
    # VALIDATE (docs/design/agent.md §10.4): deterministic, so the reporter writes around a verdict it
    # was given and never chooses between the document's number and the data's.
    s.reconciliation = reconciled.check(s.ctx)
    user = (
        f"{_situation(s)}\n\n{_progress(s)}\n\n<facts>\n{_facts_text(known) or '(không có)'}\n</facts>"
        + (f"\n\n<citations>\n{citations}\n</citations>" if citations else "")
        + (f"\n\n<changes>\n{changes}\n</changes>" if changes else "")
        + (f"\n\n{reconciled.prompt(s.reconciliation)}" if s.reconciliation else "")
    )
    # The period labels where the data is (data_coverage, the planning probe) may be named
    # untagged as a dataset's period cells may ("dữ liệu có từ 2010-12 đến 2013-12"); its figures
    # may not.
    periods = [
        " ".join(_PERIOD_LABEL.findall(text))
        for text in [
            s.coverage,
            *(st.observation for st in s.plan.steps if st.tool == "data_coverage"),
        ]
    ]
    # A note's own figure (a target) may be written as the note writes it (notes.py).
    allowed = verify.allowed_numbers(
        s.ctx.question,
        ws,
        [c["source"] for c in ws.citations] + periods + space_notes.texts(s.business_notes),
    )
    async with turn_trace.stepping(
        "write_answer",
        title="Soạn câu trả lời",
        # Live: what the answer is written from (a count read "7 bảng" where the reader saw two
        # steps: the analysis of a change keeps a table per cut it tried).
        target="từ số liệu đã đọc" if s.ctx and s.ctx.ws.datasets else "",
    ) as handle:
        drafts: list[b.BlockDraft] = []
        errors: list[str] = []
        for _ in range(2):
            try:
                reply = await s.model.json_chat(
                    "responder",
                    prompts.REPORTER,
                    user + (f"\n\nLỗi block lần trước: {errors}" if errors else ""),
                    b.Composition,
                    # Thinking is on for this alias; leave room before the JSON object.
                    max_tokens=8192,
                )
            except ModelUnavailable:
                s.model_lost = True
                break
            s.headline = reply.content.headline
            # A kpi with no figure in it is no block, not a wrong one: dropped, the answer's figure
            # is then shown from its reading (_data_block). Kept, it failed the column contract
            # and the turn was refused over a right reading (Clothing 2013, 02/12/2026).
            drafts = _blocks_kept(reply.content, ws)
            errors = _draft_errors(drafts, ws, s.ctx.question)
            if not errors:
                break
        # Every draft is reviewed, a one-number answer too: it was where the markdown and the
        # callout said the same thing (02/12/2026), and latency is not weighed against quality.
        if drafts and not errors:
            drafts = await _reviewed(s, user, drafts)
            lost = _all_text_lost(drafts, known, allowed, _quoted(drafts, ws))
            if lost:
                drafts = await _rewritten(s, user, drafts, lost, known, allowed)
        # The headline is the answer's text when no markdown is left, and its line in lists: it
        # was never filled nor checked (F0, 17/11), so a tag leaked ("{{F1}} USD") and a number the
        # model typed was shown untraced.
        s.headline = (
            narrate.plain_words(verify.fill(s.headline, known, allowed).text.strip(), _vocab(s))
            if s.headline
            else ""
        )
        made = 0
        for d in drafts:
            block = _checked(s, d, known, allowed)
            if block is None:
                continue
            # The next questions say nothing about this one: an answer of them alone was drawn as
            # an empty turn (every sentence dropped for an untraced number, no dataset).
            if block["type"] != "follow_ups":
                made += 1
            await publish(
                str(s.question_id), "block", {"question_id": str(s.question_id), "block": block}
            )
            noted = await _chart_said(s, block)
            if noted is not None:
                await publish(
                    str(s.question_id), "block", {"question_id": str(s.question_id), "block": noted}
                )
        # OP-5: figure drafts that all miss the column contract must not fall through to a
        # silent full-table PRESENT — replan once, then hand over.
        contract_hit = present_gate.after_drafts(mode=s.plan.mode, drafts=drafts, made=made, ws=ws)
        if contract_hit is not None:
            handle.detail = {
                "blocks": [x["type"] for x in s.composition],
                "dropped_sentences": s.dropped_sentences,
                "dropped_causes": s.dropped_causes,
                "contract": contract_hit.detail,
            }
            await _gate(s, contract_hit)
            return
        _drop_empty_shown(s)
        # A series read with a shown one and still left out after the writer's revision is shown
        # as its table: the text announced it (b.sibling_series_left_out).
        shown_ids = {_shown_dataset(blk) for blk in s.composition if blk["type"] in _DATA_BLOCKS}
        for ds in b.sibling_series_left_out(shown_ids, ws):
            try:
                block = b.materialize(
                    b.BlockDraft(type="table", dataset=ds.id), ws, f"b{len(s.composition) + 1}"
                )
            except b.BlockError:
                continue
            s.composition.append(block)
            await publish(
                str(s.question_id), "block", {"question_id": str(s.question_id), "block": block}
            )
        if made and not any(blk["type"] in _DATA_BLOCKS for blk in s.composition):
            # Numbers were read and only words were kept (a callout, sentences dropped for a
            # typed number): "Doanh thu năm 2013" was answered with a note and no figure (F0).
            shown = _data_block(s, f"b{len(s.composition) + 1}")
            if shown is not None:
                s.composition.insert(0, shown)
                await publish(
                    str(s.question_id), "block", {"question_id": str(s.question_id), "block": shown}
                )
        if made == 0:
            # No model, or nothing it wrote held: the datasets speak for themselves.
            # Only readings that hold a figure, when one does: the fallback showed the NULL row of
            # a period with no data beside the one asked (18/11).
            held = [d for d in ws.datasets.values() if _holds_figures(d)]
            for ds in (held or list(ws.datasets.values()))[-3:]:
                block = b.materialize(
                    b.BlockDraft(type="table", dataset=ds.id), ws, f"b{len(s.composition) + 1}"
                )
                s.composition.append(block)
                await publish(
                    str(s.question_id), "block", {"question_id": str(s.question_id), "block": block}
                )
            if not ws.datasets:
                s.refused = "Chưa tìm được dữ liệu để trả lời câu hỏi này."
                # Nothing the turn read stands behind an answer (every cited sentence unbacked,
                # or nothing read at all): the evidence is not enough, or the model went away.
                s.refusal_code = (
                    ErrorCode.TOOL_UNAVAILABLE if s.model_lost else ErrorCode.INSUFFICIENT_EVIDENCE
                )
                s.failed_turn = s.model_lost
                if s.composition:
                    # Its next questions are kept, so the refusal is said in a block of its own.
                    block = {
                        "type": "callout",
                        "id": f"b{len(s.composition) + 1}",
                        "composed": True,
                        "tone": "warning",
                        "content": s.refused,
                    }
                    s.composition.insert(0, block)
                    await publish(
                        str(s.question_id),
                        "block",
                        {"question_id": str(s.question_id), "block": block},
                    )
        _drop_empty_shown(s)
        if s.reconciliation is not None and s.composition:
            # The server's blocks, filled from the sources: a conflict's warning and the two
            # figures lead the answer (both shown, each with its own label); the note follows it.
            made_here = reconciled.blocks(s.ctx, s.reconciliation, len(s.composition) + 1)
            s.composition[:0] = [x for x in made_here if x["type"] != "reconciliation"]
            s.composition += [x for x in made_here if x["type"] == "reconciliation"]
            for block in made_here:
                await publish(
                    str(s.question_id), "block", {"question_id": str(s.question_id), "block": block}
                )
        handle.detail = {
            "blocks": [x["type"] for x in s.composition],
            "dropped_sentences": s.dropped_sentences,
            "dropped_causes": s.dropped_causes,
            **(
                {"reconciliation": s.reconciliation.verdict} if s.reconciliation is not None else {}
            ),
        }
    _append_caveats(s)


_DATA_BLOCKS = frozenset({"kpi", "table", "chart"})
# Tools whose result is the space itself (what it holds, a cut's members): an answer of them
# stands on that read, with no figure or passage.
_SPACE_TOOLS = frozenset({"describe_space", "list_members"})


def _grounded(s: State) -> bool:
    """Whether what the turn would answer stands on something it read: a figure, a document
    passage its text cites, or a read of the space itself. A turn that ran no step (a greeting, a
    question about the agent) answers from nothing and is not held to this; one that ran steps is,
    whatever its plan became (a replan that could not validate falls back to mode "answer")."""
    assert s.ctx is not None
    if s.plan is None or (s.step_runs == 0 and s.plan.mode == "answer"):
        return True
    if any(f.get("value") is not None for f in _figures(s)):
        return True
    if any(st.status == "done" and st.tool in _SPACE_TOOLS for st in s.plan.steps):
        return True
    said = s.headline + json.dumps(s.composition, ensure_ascii=False, default=str)
    cited = {int(n) for n in re.findall(r"\[(\d{1,2})\]", said)}
    return any(c.get("type") == "document" and int(c["index"]) in cited for c in s.ctx.ws.citations)


def _changes_text(s: State) -> str:
    """F3: the direction each change explain_change compared went, as structured input for the
    reporter (prompts.REPORTER rule 8), so it can say a question's premise is false. No number and
    no sentence: the reporter writes the answer, its numbers through the totals' figure tags."""
    assert s.ctx is not None
    lines = []
    for change in getattr(s.ctx, "changes", None) or []:
        now, then = float(change["now"]), float(change["then"])
        went = "tăng" if now > then else "giảm" if now < then else "không đổi"
        base = (
            "cùng kỳ năm trước" if change["compare_to"] == "same_period_last_year" else "kỳ trước"
        )
        lines.append(f"{change['name']} kỳ {change['period']} so với {base}: {went}")
    return "\n".join(lines)


def _holds_figures(ds: Dataset) -> bool:
    """Whether a dataset holds a figure at all: a sum over no rows is one row of NULL ("Số cuộc
    gọi tổng đài" read for 12/2013, where the call centre has May 2014 only)."""
    found = _measure(ds) if ds.rows else None
    return found is not None and any(number(r[found[0]]) is not None for r in ds.rows)


def _read_nothing(s: State) -> bool:
    """The turn read the data, no reading holds a figure, and the answer shows none."""
    assert s.ctx is not None
    fetched = [d for d in s.ctx.ws.datasets.values() if d.tool in FETCHING]
    return (
        bool(fetched)
        and not any(_holds_figures(d) for d in fetched)
        and all(f.get("value") is None for f in _figures(s))
    )


def _drop_empty_shown(s: State) -> None:
    """A table, chart or KPI of a reading that holds no figure, beside readings that do, is not
    the answer: "Số cuộc gọi tổng đài tháng 5/2014" read 12/2013 first (NULL) then May 2014
    (43.349), and the answer showed the first, "—" (18/11)."""
    assert s.ctx is not None
    datasets = s.ctx.ws.datasets
    if not any(_holds_figures(d) for d in datasets.values() if d.tool in FETCHING):
        return
    s.composition = [
        blk
        for blk in s.composition
        if blk["type"] not in _DATA_BLOCKS
        or (ds := datasets.get(_shown_dataset(blk))) is None
        or _holds_figures(ds)
    ]


def _shown_dataset(block: dict[str, Any]) -> str:
    """The dataset a table or chart shows; a KPI names it on each of its items."""
    return block.get("dataset") or next(
        (it.get("dataset") or "" for it in block.get("items") or [] if isinstance(it, dict)), ""
    )


def _measure(ds: Dataset) -> tuple[int, list[int]] | None:
    """The column a dataset measures (the aggregate is written last, as _figures reads it) and
    the columns naming its rows."""
    numeric = [
        i
        for i in range(len(ds.columns))
        if ds.rows and all(number(r[i]) is not None for r in ds.rows if r[i] is not None)
    ]
    if not numeric:
        return None
    measure = numeric[-1]
    if (pair := compared(ds)) is not None:
        # A comparison: this period, not the period compared, which is written last.
        measure = pair[0]
    return measure, [i for i in range(len(ds.columns)) if i not in numeric]


def _numbers_read(ws: Workspace, last: Dataset) -> list[b.KpiDraft]:
    """What the turn's one-number results answer, when the writer showed none: the ratio a step
    computed of two metrics, else the metric read last for each of its periods. The last reading
    alone was the whole's revenue for "chiếm bao nhiêu phần trăm tổng doanh thu", and one year of
    "2012 so với 2011" (DS-AW eval, 03-04/12/2026)."""
    if b.one_value(last) is None:
        return []
    computed = next(
        (
            d
            for d in reversed(list(ws.datasets.values()))
            if d.tool == "analyze" and not d.inference
        ),
        None,
    )
    found = b.one_value(computed) if computed is not None else None
    if (
        computed is not None
        and found is not None
        and not b.is_change(found[1], b.period_changes(ws))
    ):
        return [b.KpiDraft(label=computed.title, dataset=computed.id, column=found[0])]
    metric = (last.reading or {}).get("metric")
    by_period: dict[str, tuple[Dataset, str]] = {}
    for d in ws.datasets.values():
        reading, one = d.reading or {}, b.one_value(d)
        if metric and one and reading.get("metric") == metric and reading.get("period"):
            # A period's filed figure beside its current one (BR-39) is a figure of its own: keyed
            # by the period alone, the filed one stood in for the current one (C4).
            filed = ", số đã nộp" if reading.get("filed") else ""
            by_period[f"{reading['period']}{filed}"] = (d, one[0])
    if len(by_period) < 2:
        return []
    return [
        b.KpiDraft(label=f"{column} {period}", dataset=d.id, column=column)
        for period, (d, column) in by_period.items()
    ]


def _data_block(s: State, block_id: str) -> dict[str, Any] | None:
    """The last dataset the turn read of the metric the question names, else the last it read,
    shown: a KPI for one number, else its table. The last alone was the calls read beside "Tỷ lệ
    sự cố trên 100 cuộc gọi", shown as its answer (DS-AW eval, 07/12/2026)."""
    assert s.ctx is not None
    ws = s.ctx.ws
    read = [d for d in ws.datasets.values() if d.tool in FETCHING and _holds_figures(d)]
    named = {d.id for d in b.named_readings(ws, s.ctx.question)}
    ds = next(
        (d for d in reversed(read) if d.id in named),
        read[-1] if read else None,
    )
    if ds is None or (found := _measure(ds)) is None:
        return None
    measure, names = found
    column = ds.columns[measure]
    kpis = _numbers_read(ws, ds)
    draft = (
        b.BlockDraft(type="kpi", kpis=kpis)
        if kpis
        else b.BlockDraft(type="kpi", kpis=[b.KpiDraft(label=column, dataset=ds.id, column=column)])
        if len(ds.rows) == 1 and not names and compared(ds) is None
        # A comparison shows both periods: a KPI of one row said this year alone (18/11).
        else b.BlockDraft(type="table", dataset=ds.id)
    )
    try:
        return b.materialize(draft, ws, block_id)
    except b.BlockError:
        return None


def _blocks_kept(reply: b.Composition, ws: Workspace) -> list[b.BlockDraft]:
    """The writer's blocks without the kpis that show no figure of their own."""
    drafts = [d for d in reply.blocks if d.type != "kpi" or d.kpis]
    return b.without_change_figures(b.without_repeats(drafts), ws)


def _draft_errors(drafts: list[b.BlockDraft], ws: Workspace, question: str) -> list[str]:
    """What the writer is told to fix in its draft; every draft is held to it, a revision too."""
    errors: list[str] = []
    for d in drafts:
        try:
            b.materialize(d, ws, "probe")
        except b.BlockError as exc:
            errors.append(f"{d.type}: {exc}")
        if why := b.one_number(d, ws):
            errors.append(f"{d.type}: {why}")
    if why := b.periods_left_out(drafts, ws):
        errors.append(f"kpi: {why}")
    if why := b.asked_left_out(drafts, ws, question):
        errors.append(f"kpi: {why}")
    if why := b.series_left_out(drafts, ws):
        errors.append(f"table: {why}")
    return errors


class AnswerReview(BaseModel):
    ok: bool = True
    problems: list[str] = Field(default_factory=list)


async def _reviewed(s: State, user: str, drafts: list[b.BlockDraft]) -> list[b.BlockDraft]:
    """The draft read once by a reviewer before it is sent, and rewritten once when the reviewer
    names problems (gpt-researcher's reviewer and revisor, with its ceiling: after one revision
    the draft goes out, so a picky reviewer cannot loop)."""
    assert s.ctx is not None
    draft = json.dumps([d.model_dump(exclude_defaults=True) for d in drafts], ensure_ascii=False)
    try:
        review = await s.model.json_chat(
            "planner",
            prompts.REVIEW_ANSWER,
            f"{user}\n\n<draft>\n{draft[:6000]}\n</draft>",
            AnswerReview,
            max_tokens=400,
        )
    except ModelUnavailable:
        return drafts
    problems = [p_ for p_ in review.content.problems if p_.strip()][:5]
    if review.content.ok or not problems:
        return drafts
    await turn_trace.record_step(
        "review_answer", target=problems[0][:160], detail={"problems": problems}
    )
    try:
        reply = await s.model.json_chat(
            "responder",
            prompts.REPORTER,
            f"{user}\n\nBản nháp trước:\n{draft[:6000]}\n\nNgười rà soát chỉ ra, hãy sửa đúng "
            "những điểm này:\n- " + "\n- ".join(problems),
            b.Composition,
            max_tokens=8192,
        )
    except ModelUnavailable:
        return drafts
    revised = _blocks_kept(reply.content, s.ctx.ws)
    if _draft_errors(revised, s.ctx.ws, s.ctx.question):
        # The draft passed these checks; a revision that lost a period's kpi went out in its place.
        return drafts
    s.headline = reply.content.headline or s.headline
    return revised or drafts


# What the reporter is told of a draft of tables with no sentence.
NO_TEXT = (
    "(bản nháp không có câu chữ nào: câu đầu phải trả lời thẳng câu hỏi bằng con số chính, rồi "
    "mới đến bảng)"
)
# At most this many dropped sentences are quoted back to the reporter, each cut to this length.
MAX_LOST_QUOTED = 8
LOST_CHARS = 300


def _draft_texts(drafts: list[b.BlockDraft]) -> list[str]:
    return [d.content for d in drafts if d.type in ("markdown", "callout") and d.content] + [
        item.text for d in drafts if d.type == "insights" for item in d.insights if item.text
    ]


def _quoted(drafts: list[b.BlockDraft], ws: Any) -> dict[int, set[str]]:
    """By passage, the numbers of the drafts' verbatim quotes found in it: a meeting's "tăng ngân
    sách quảng cáo thêm 15%", quoted from the recording's transcript, was dropped as a number
    traced to nothing and the answer refused (DA-15, DS-AW 13/12/2026). verify.fill lets only a
    sentence citing that passage hold them."""
    quotes = [(q.cite, q.quote) for d in drafts for q in d.quotes]
    return verify.quoted_numbers(quotes, verify.passages(ws)) if quotes else {}


def _all_text_lost(
    drafts: list[b.BlockDraft],
    known: dict[str, verify.Fact],
    allowed: set[str],
    quoted: dict[int, set[str]] | None = None,
) -> list[str]:
    """The sentences dropped, with why, when the number check keeps none of the draft's text;
    empty when some text holds or the draft wrote none."""
    texts = _draft_texts(drafts)
    if not texts and any(d.type in _DATA_BLOCKS for d in drafts):
        # Tables and no word: "Vì sao doanh thu taxi vàng tháng 3/2024 khác tháng 2/2024?" was
        # answered with three tables of contributions and no sentence (re5, 10/12/2026).
        return [NO_TEXT]
    lost: list[str] = []
    for text in texts:
        checked = verify.fill(text, known, allowed, quoted)
        if checked.text.strip():
            return []
        lost += checked.lost
    return lost


async def _rewritten(
    s: State,
    user: str,
    drafts: list[b.BlockDraft],
    lost: list[str],
    known: dict[str, verify.Fact],
    allowed: set[str],
) -> list[b.BlockDraft]:
    """The draft written once more when every sentence of it was dropped for a number that traced
    to no fact: the reporter typed "109%" for a ratio of 1,09 and "chênh lệch 1,35 triệu", and
    the answer was a table with no text (question 9490c8fd, 02/12/2026). It is told which
    sentences went and why; the second draft is kept only if some of its text holds."""
    assert s.ctx is not None
    quoted = [x[:LOST_CHARS] for x in lost[:MAX_LOST_QUOTED]]
    await turn_trace.record_step("rewrite_answer", target=quoted[0][:160], detail={"lost": quoted})
    draft = json.dumps([d.model_dump(exclude_defaults=True) for d in drafts], ensure_ascii=False)
    try:
        reply = await s.model.json_chat(
            "responder",
            prompts.REPORTER,
            f"{user}\n\nBản nháp trước:\n{draft[:6000]}\n\n"
            + (
                "Bản nháp này chỉ có bảng, không có câu chữ nào."
                if lost == [NO_TEXT]
                else "Mọi câu chữ của bản nháp này đều bị bỏ vì có số không truy được về "
                "<facts>:\n- " + "\n- ".join(quoted)
            )
            + "\nViết lại: câu đầu trả lời thẳng câu hỏi; mỗi số là một thẻ {{Fn}} có trong "
            '<facts>; một tỷ lệ viết theo phần trăm dùng thẻ có nhãn "(theo %)"; số do một đoạn '
            "tài liệu nói thì viết như đoạn viết, trong câu trích [n] của đoạn đó, có số ấy trong "
            "`quote`; số không có thẻ và không do đoạn nào nói thì nói bằng lời, không gõ số.",
            b.Composition,
            max_tokens=8192,
        )
    except ModelUnavailable:
        return drafts
    revised = _blocks_kept(reply.content, s.ctx.ws)
    if _draft_errors(revised, s.ctx.ws, s.ctx.question):
        return drafts
    if not _draft_texts(revised) or _all_text_lost(
        revised, known, allowed, _quoted(revised, s.ctx.ws)
    ):
        return drafts
    s.headline = reply.content.headline or s.headline
    return revised


def _label_only(text: str) -> bool:
    """A lead-in and nothing after it ("Lưu ý:"): what is left of a callout whose sentence was
    dropped for an untraced number, drawn as an empty warning box on the dev cluster."""
    bare = text.strip().strip("*_#> ").strip()
    return bare.endswith(":") and len(bare.split()) <= 3


# At most this many next questions under an answer (E5).
MAX_FOLLOW_UPS = 3


def _cut_exists(key: str, cuts: list[str]) -> bool:
    """A next question cut "theo X" names a cut there is: a dimension's name or a grain. "Biến
    động doanh thu theo từng dịch vụ Internet" named none (17/11)."""
    for pack in PACKS:
        if m := pack.unplaced_cut.search(key):
            after = key[m.start(1) :]
            unit = after.split(" ", 1)[0]
            return unit in pack.grain_units or any(after.startswith(c) for c in cuts if c)
    return True


def runnable_follow_ups(items: list[str], question: str, vocab: Any) -> list[str]:
    """The next questions worth a chip (E5): each once, not the question just asked, and naming a
    metric of the catalogue, so a click asks something the data answers on its own. The model
    also offered "Liệu có cần thu thập dữ liệu bổ sung cho kỳ này không?" (17/11)."""
    names = [norm(m.name) for m in getattr(vocab, "metrics", [])] if vocab is not None else []
    cuts = [norm(d.name) for d in getattr(vocab, "dimensions", [])] if vocab is not None else []
    seen = {norm(question)}
    kept: list[str] = []
    for item in items:
        text = item.strip()
        key = norm(text)
        if not text or key in seen:
            continue
        if names and not any(f" {n} " in f" {key} " for n in names):
            continue
        if cuts and not _cut_exists(key, cuts):
            continue
        seen.add(key)
        kept.append(text)
    return kept[:MAX_FOLLOW_UPS]


def _checked(
    s: State, d: b.BlockDraft, known: dict[str, verify.Fact], allowed: set[str]
) -> dict[str, Any] | None:
    assert s.ctx is not None
    cited = {int(c["index"]) for c in s.ctx.ws.citations}
    shown = verify.passages(s.ctx.ws)
    quotes: dict[int, list[str]] = {}
    for q in d.quotes:
        quotes.setdefault(q.cite, []).append(q.quote)
    quoted = verify.quoted_numbers([(q.cite, q.quote) for q in d.quotes], shown)
    used: dict[int, int] = {}

    def backed(text: str) -> str:
        # AC-05-04-04: a sentence citing a passage is backed by a quote found in it, or dropped.
        kept, unbacked = verify.backed(verify.repair_citations(text, cited), quotes, shown, used)
        s.unbacked += unbacked
        s.dropped_sentences += unbacked
        return kept

    if d.type in ("markdown", "callout") and d.content:
        checked = verify.fill(backed(d.content), known, allowed, quoted)
        s.numbers += checked.numbers
        s.dropped_sentences += checked.dropped
        text, repeated = verify.unsaid(
            narrate.plain_words(_no_cause(s, checked.text), _vocab(s)), s.said
        )
        s.dropped_sentences += repeated
        if not text.strip() or _label_only(text):
            return None
        d = d.model_copy(update={"content": text})
    if d.type == "follow_ups":
        kept_questions = runnable_follow_ups(
            [narrate.plain_words(i, _vocab(s)) for i in d.items], s.ctx.question, _vocab(s)
        )
        if not kept_questions:
            return None
        d = d.model_copy(update={"items": kept_questions})
    if d.type == "insights":
        kept = []
        for item in d.insights:
            checked = verify.fill(backed(item.text), known, allowed, quoted)
            s.numbers += checked.numbers
            s.dropped_sentences += checked.dropped
            text, repeated = verify.unsaid(
                narrate.plain_words(_no_cause(s, checked.text), _vocab(s)), s.said
            )
            s.dropped_sentences += repeated
            if text.strip():
                kept.append(item.model_copy(update={"text": text}))
        if not kept:
            return None
        d = d.model_copy(update={"insights": kept})
    if d.type == "hypothesis":
        # The one place a cause may be named; unchecked, it carries no number.
        hypotheses = [h for h in d.hypotheses if not re.search(r"\d", h.text)]
        if not hypotheses:
            return None
        d = d.model_copy(update={"hypotheses": hypotheses})
    if d.type == "recommendation":
        recommendations = []
        for r in d.recommendations:
            fields: dict[str, str | None] = {}
            for name in ("action", "condition", "watch"):
                value = getattr(r, name)
                if not value:
                    fields[name] = value
                    continue
                checked = verify.fill(value, known, allowed)
                s.numbers += checked.numbers
                s.dropped_sentences += checked.dropped
                fields[name] = (
                    narrate.plain_words(_no_cause(s, checked.text), _vocab(s)).strip() or None
                )
            if fields["action"]:
                recommendations.append(r.model_copy(update=fields))
        if not recommendations:
            return None
        d = d.model_copy(update={"recommendations": recommendations})
    try:
        block = b.materialize(d, s.ctx.ws, f"b{len(s.composition) + 1}")
    except b.BlockError:
        return None
    s.composition.append(block)
    return block


def _no_cause(s: State, text: str) -> str:
    """AL-08: the text without the sentences that word a cause; a cause is a hypothesis, said in
    its own block where the reader can check it."""
    kept, dropped = causal.without_causes(text)
    s.dropped_causes += dropped
    metrics.CAUSAL_DROPPED.inc(dropped)
    return kept


async def _chart_said(s: State, block: dict[str, Any]) -> dict[str, Any] | None:
    """AL-03: what the chart validator found, said beside the block: a chart it blocked was
    drawn as its table, and the callout says why; a chart it warned about is drawn with the
    note. A block caused by a declaration (a measure declared additive whose SQL is not) is filed
    for the steward in the Review Inbox."""
    found = block.get("chart_blocked") or block.get("chart_notes")
    if not found:
        return None
    assert s.ctx is not None
    chart_check.record(found["issues"])
    for issue in found["issues"]:
        if issue.get("proposal"):
            try:
                await chart_proposals.file(
                    org_id=s.ctx.org_id,
                    data_space_id=s.ctx.space_id,
                    user_id=s.ctx.user_id,
                    proposal=issue["proposal"],
                    reason=issue["detail"],
                )
            except Exception:
                logger.exception("chart_check proposal not filed")
    said = {
        "type": "callout",
        "id": f"b{len(s.composition) + 1}",
        "composed": True,
        "tone": "warning" if block.get("chart_blocked") else "info",
        "content": found["reason"],
    }
    s.composition.append(said)
    return said
