"""The writer's draft: reviewed once before it is sent, and written again when the number
check drops all of its text."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from services.worker_agent import (
    turn_trace,
)
from services.worker_agent.agentic import blocks as b
from services.worker_agent.agentic import (
    prompts,
    verify,
)
from services.worker_agent.agentic.turn.grounding import _DATA_BLOCKS
from services.worker_agent.agentic.turn.state import State
from services.worker_agent.agentic.workspace import (
    Workspace,
)
from services.worker_agent.llm import ModelUnavailable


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
