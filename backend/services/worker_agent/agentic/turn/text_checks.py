"""The answer's last checks: callouts with nothing after the lead-in, causal wording, chart
findings, and the follow-up chips worth offering."""

from __future__ import annotations

import logging
import re
from typing import Any

from libs import metrics
from libs.language import causal
from services.worker_agent import (
    chart_proposals,
)
from services.worker_agent.agentic import blocks as b
from services.worker_agent.agentic import (
    narrate,
    verify,
)
from services.worker_agent.agentic.turn.state import State, _vocab
from services.worker_agent.answer import chart_check
from services.worker_agent.understand.packs import PACKS
from services.worker_agent.understand.text import norm

logger = logging.getLogger(__name__)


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
