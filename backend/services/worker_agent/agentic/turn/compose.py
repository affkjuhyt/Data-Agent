"""The compose node: the answer's blocks, checked and rewritten."""

from __future__ import annotations

import dataclasses
import logging

from libs.contracts.v1.errors import ErrorCode
from services.worker_agent import (
    turn_trace,
)
from services.worker_agent.agentic import blocks as b
from services.worker_agent.agentic import (
    narrate,
    present_gate,
    prompts,
    read_contract,
    reconciled,
    signals,
    targets,
    verify,
)
from services.worker_agent.agentic import notes as space_notes
from services.worker_agent.agentic import plan as p
from services.worker_agent.agentic.tools.documents import PASSAGE_CHARS
from services.worker_agent.agentic.turn.drafts import (
    _all_text_lost,
    _blocks_kept,
    _draft_errors,
    _quoted,
    _reviewed,
    _rewritten,
)
from services.worker_agent.agentic.turn.figures import _append_caveats
from services.worker_agent.agentic.turn.grounding import (
    _DATA_BLOCKS,
    _changes_text,
    _data_block,
    _departures,
    _drop_empty_shown,
    _dropped_members,
    _holds_figures,
    _shown_dataset,
    _unnamed_quantity,
)
from services.worker_agent.agentic.turn.planner import (
    _PERIOD_LABEL,
    _progress,
    _situation,
)
from services.worker_agent.agentic.turn.state import MAX_GATE_RETRIES, MODEL_DOWN, State, _vocab
from services.worker_agent.agentic.turn.text_checks import _chart_said, _checked
from services.worker_agent.llm import ModelUnavailable
from services.worker_agent.progress import publish

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------- compose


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


async def _read_contract(s: State) -> present_gate.GateHit | None:
    """The answer reads what the question names (read_contract): sent back once with what was
    read instead; after that the answer says what it read, beside what was asked."""
    assert s.ctx is not None
    departures = _departures(s)
    if not departures:
        return None
    names = {d.code: d.name for d in s.ctx.layer.vocabulary.dimensions}
    detail = {"departures": [dataclasses.asdict(d) for d in departures]}
    if not s.contract_rechecked and s.gate_retries < MAX_GATE_RETRIES:
        s.contract_rechecked = True
        return present_gate.GateHit(
            target="Chưa đọc đúng phạm vi câu hỏi nêu",
            detail=detail,
            feedback=read_contract.feedback(departures, names),
            code="CONTRACT_MISMATCH",
        )
    said = [n for n in read_contract.said(departures, names) if n not in s.notes]
    if said:
        s.notes += said
        await turn_trace.record_step("read_contract", target=" ".join(said), detail=detail)
    return None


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
    if hit is None:
        hit = await _read_contract(s)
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
