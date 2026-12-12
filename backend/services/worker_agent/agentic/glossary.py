"""The Data Space's business glossary (context.glossary_term, UC-07-09), read by the planner.

A word of the question that the business defines its own way ("chuyến hợp lệ", "doanh thu ròng")
is not the model's to define: before 03/12/2026 the planner read "hợp lệ" as every trip and "ròng"
as the total collected, both numbers nobody asked for. The space's steward writes the term down
with its definition and, when it is read several ways, each meaning and which one is the default;
a person may pick their own reading of a term (PUT /v1/me/term-preferences, BR-123), for their
own questions only.

* load: the space's active terms, and the asker's own choice of meaning for each.
* readings: the chips that tell the asker which meaning their question was read with.
* render: the block the planner reads, the terms the question names first. The planner decides
  what follows (prompts.PLANNER rule 9): a defined term is read as defined, an ambiguous one with
  the asker's choice or a default is read that way and said, one with neither is asked back with
  its meanings as the options. Nothing here decides a reading.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db.models import context
from libs.language import norm
from services.worker_agent.model_profile import grown

# Terms shown at most (the 16k reference window's; grown with the planner's window). The terms
# the question names come first, so a long glossary loses only the ones it does not use.
MAX_TERMS = 30
# A definition or a meaning is cut here: the planner needs what the term means, not its history.
MAX_TEXT = 300


@dataclass(frozen=True)
class Term:
    term: str
    term_norm: str
    definition: str
    meanings: tuple[str, ...] = ()
    default: int | None = None
    # The meaning the asker picked for their own questions, when they did.
    chosen: int | None = None


def meaning_text(meaning: Any) -> str:
    """A meaning as the planner reads it: its label and what it maps to, whichever keys the
    route that wrote it used (the glossary screen's label/expression, the synonym review's
    target, a note)."""
    if isinstance(meaning, str):
        return meaning.strip()
    if not isinstance(meaning, dict):
        return ""
    parts = [
        str(meaning[key]).strip()
        for key in ("label", "expression", "note", "target_value", "target_kind")
        if meaning.get(key)
    ]
    return " — ".join(dict.fromkeys(p for p in parts if p))


async def load(
    session: AsyncSession, space_id: uuid.UUID, user_id: uuid.UUID, *, personal: bool = True
) -> list[Term]:
    """The space's active terms; with `personal`, the asker's own choice of meaning for each.
    Without it (a period close, a shared session, a report: AC-07-09-05) every term reads as the
    Data Space defines it."""
    rows = (
        await session.scalars(
            select(context.GlossaryTerm)
            .where(
                context.GlossaryTerm.data_space_id == space_id,
                context.GlossaryTerm.status == "active",
            )
            .order_by(context.GlossaryTerm.term)
        )
    ).all()
    if not rows:
        return []
    prefs = (
        {
            p.glossary_term_id: p.meaning_index
            for p in (
                await session.scalars(
                    select(context.UserTermPref).where(
                        context.UserTermPref.data_space_id == space_id,
                        context.UserTermPref.user_id == user_id,
                    )
                )
            ).all()
        }
        if personal
        else {}
    )
    terms = []
    for row in rows:
        meanings = tuple(m for m in (meaning_text(x) for x in (row.meanings or [])) if m)
        default = row.default_meaning
        chosen = prefs.get(row.id)
        terms.append(
            Term(
                term=row.term,
                term_norm=row.term_norm or norm(row.term),
                definition=" ".join((row.definition or "").split()),
                meanings=meanings,
                default=default if default is not None and default < len(meanings) else None,
                chosen=chosen if chosen is not None and chosen < len(meanings) else None,
            )
        )
    return terms


def named(question: str, terms: Sequence[Term]) -> list[Term]:
    """The terms whose words the question holds, as whole words, accents and case aside."""
    text = f" {norm(question)} "
    return [t for t in terms if t.term_norm and f" {t.term_norm} " in text]


def render(question: str, terms: Sequence[Term]) -> str:
    if not terms:
        return ""
    asked = named(question, terms)
    rest = [t for t in terms if t not in asked]
    shown = (asked + rest)[: grown(MAX_TERMS, up_to=200)]
    lines = []
    for t in shown:
        head = f"- {t.term}" + (" (câu hỏi dùng thuật ngữ này)" if t in asked else "")
        definition = t.definition[:MAX_TEXT]
        if len(t.meanings) < 2:
            lines.append(f"{head}: {definition or (t.meanings[0] if t.meanings else '')}")
            continue
        listed = "; ".join(f"{i + 1}) {m[:MAX_TEXT]}" for i, m in enumerate(t.meanings))
        if t.chosen is not None:
            reading = f"người hỏi đã chọn nghĩa {t.chosen + 1}"
        elif t.default is not None:
            reading = f"mặc định nghĩa {t.default + 1}"
        else:
            reading = "không có nghĩa mặc định"
        lines.append(f"{head}: {definition} — nhiều nghĩa: {listed} [{reading}]")
    return "<glossary>\n" + "\n".join(lines) + "\n</glossary>"


def readings(question: str, terms: Sequence[Term]) -> list[dict[str, Any]]:
    """AC-07-09-01: the chips that say which meaning a several-meaning term of the question is
    read with: the asker's choice, else the default. A term with neither is asked back instead."""
    chips = []
    for t in named(question, terms):
        if len(t.meanings) < 2:
            continue
        index = t.chosen if t.chosen is not None else t.default
        if index is None:
            continue
        chips.append(
            {
                "kind": "term",
                "label": f"{t.term}: {t.meanings[index][:MAX_TEXT]}",
                "value": t.meanings[index][:MAX_TEXT],
                "source": "chosen" if t.chosen is not None else "default",
            }
        )
    return chips
