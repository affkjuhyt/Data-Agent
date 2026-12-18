"""Writing SQL candidates with the on-prem model (docs/design/agent.md §9.1; ADR-41: never a frontier model
for SQL, the gateway's `text_to_sql` alias routes on-prem).

Three ways of writing, each sampled twice: skeleton first (the clauses, then the details), from
the Data Space's verified examples (context.example_query) with the question's literals masked,
and divide and conquer (the parts, then one query). About a tenth of the questions only one way
gets right, which is why the vote needs all three. A candidate the checker rejects is sent back
once with the checker's instructions: the checker decides, the model only fixes.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import BaseModel

from services.worker_agent.llm import Gateway, ModelUnavailable
from services.worker_agent.sqlgen.schema import Linked

ROLE = "text_to_sql"
METHODS = ("skeleton", "examples", "divide")
TEMPERATURES = (0.2, 0.7)
MAX_EXAMPLES = 3

RULES = """You write one read-only {dialect} SELECT statement answering the question, over the tables
below only. Qualify every table with its schema (schema.table). Name the columns you return; never
SELECT *. Use the values exactly as listed when the question names them. When a BUSINESS
DEFINITION below is the quantity the question asks for, compute it exactly as defined (its
tables, columns, aggregation, filters and period rule): never a similar-sounding column instead.
A period on a date-time column is col >= its first day AND col < the day after its last day, never
BETWEEN or <= with a bare last day (that keeps only the last day's midnight).
Give readable column aliases. Answer only JSON: {{"sql": "<the query>"}}."""

HOW = {
    "skeleton": "First decide the skeleton (SELECT … FROM … JOIN … WHERE … GROUP BY … ORDER BY), "
    "then fill in the columns and conditions.",
    "examples": "Follow the way the verified examples below are written.",
    "divide": "Split the question into its parts (what is measured, over which rows, grouped by "
    "what), write each, then combine them into one statement.",
}

_LITERAL = re.compile(r"\d+(?:[.,/]\d+)*|'[^']*'")


class Draft(BaseModel):
    sql: str


class Diagnosis(BaseModel):
    reasoning: str


# Diagnose, then correct (an idea also in WrenAI's AGPL service; independently written, none of its
# wording used): the model first says why the
# statement failed, in a sentence or two, and only then rewrites it with that reason in front of it.
DIAGNOSE = """You review a read-only {dialect} SELECT statement that failed when the source ran it.
From the tables below, the question and the error, say in one or two sentences what in the
statement is wrong (a column on the wrong table, a missing join, a type mismatch, a function the
dialect does not have, …). Do not write SQL. Answer only JSON: {{"reasoning": "<why it failed>"}}."""


@dataclass
class Candidate:
    method: str
    sql: str | None
    tokens: int = 0
    model: str | None = None
    error: str | None = None


def schema_text(linked: Linked) -> str:
    lines = [f"BUSINESS DEFINITION {text}" for text in linked.definitions]
    for t in linked.tables:
        lines.append(f"TABLE {t.qualified} -- {t.label}")
        for c in t.columns:
            note = f" -- {c.label}" + (f": {c.description}" if c.description else "")
            lines.append(f"  {c.name} {c.kind}{note}")
    by_id = {t.dataset_id: t for t in linked.tables}
    for fk in linked.fks:
        a, b = by_id[fk.from_table], by_id[fk.to_table]
        pairs = " AND ".join(
            f"{a.name}.{x} = {b.name}.{y}"
            for x, y in zip(fk.from_columns, fk.to_columns, strict=True)
        )
        lines.append(f"JOIN {a.qualified} TO {b.qualified} ON {pairs}")
    for table, column, value in linked.values:
        lines.append(f"VALUE {table}.{column} = '{value}'")
    return "\n".join(lines)


def _examples(examples: list[tuple[str, str]]) -> str:
    """Verified pairs with their literals masked, so the model copies the shape, not the numbers."""
    return "\n\n".join(
        f"Question: {_LITERAL.sub('…', q)}\nSQL: {sql}" for q, sql in examples[:MAX_EXAMPLES]
    )


def _system(method: str, dialect: str, examples: list[tuple[str, str]]) -> str:
    text = RULES.format(dialect=dialect) + "\n" + HOW[method]
    if method == "examples" and examples:
        text += "\n\nVerified examples:\n" + _examples(examples)
    return text


async def _ask(
    gateway: Gateway, method: str, system: str, user: str, temperature: float
) -> Candidate:
    try:
        reply = await gateway.json_chat(
            ROLE, system, user, Draft, max_tokens=900, temperature=temperature
        )
    except ModelUnavailable as exc:
        return Candidate(method, None, error=str(exc))
    sql = reply.content.sql.strip()
    if not sql:
        return Candidate(method, None, reply.tokens, reply.model, "the model gave no SQL")
    return Candidate(method, sql.rstrip(";"), reply.tokens, reply.model)


async def candidates(
    gateway: Gateway,
    question: str,
    linked: Linked,
    dialect: str,
    examples: list[tuple[str, str]],
    methods: Sequence[str] = METHODS,
    refuse: Sequence[str] = (),
    plain: Linked | None = None,
) -> list[Candidate]:
    """Six candidates, three ways twice, asked together. `methods` narrows the ways, for the
    ablation of the N-version (sqlgen/ablation.py). `refuse` are statements already audited as
    answering the wrong quantity or scope (RES-02): the model must not write them again.

    S3: `plain` is the question linked by its words alone. The second sample of each way reads
    it instead of the definitions: candidates that all see one context make one mistake six
    times (the 23/11 ablation: each question 6/6 or 0/6 right), so a definition and a plain
    reading that disagree now split the vote instead of agreeing on one wrong table."""

    def user_of(view: Linked) -> str:
        text = f"{schema_text(view)}\n\nQuestion: {question}"
        if refuse:
            listed = "\n".join(f"- {s}" for s in list(refuse)[:6])
            text += (
                "\n\nDo not write any of these refused statements again (they measured the wrong "
                f"quantity, channel, filter or period):\n{listed}"
            )
        return text

    seen = user_of(linked)
    other = (
        user_of(plain) if plain is not None and plain.definitions != linked.definitions else seen
    )
    return list(
        await asyncio.gather(
            *(
                _ask(gateway, m, _system(m, dialect, examples), seen if n == 0 else other, t)
                for m in methods
                for n, t in enumerate(TEMPERATURES)
            )
        )
    )


async def repair(
    gateway: Gateway,
    question: str,
    linked: Linked,
    dialect: str,
    candidate: Candidate,
    problems: list[str],
) -> Candidate:
    user = (
        f"{schema_text(linked)}\n\nQuestion: {question}\n\nYour SQL:\n{candidate.sql}\n\n"
        "It fails these checks; fix exactly these and keep the rest:\n- " + "\n- ".join(problems)
    )
    fixed = await _ask(gateway, candidate.method, RULES.format(dialect=dialect), user, 0.0)
    fixed.tokens += candidate.tokens
    return fixed


async def diagnose_and_repair(
    gateway: Gateway,
    question: str,
    linked: Linked,
    dialect: str,
    candidate: Candidate,
    error: str,
) -> Candidate:
    """A candidate the source refused: diagnosed, then rewritten with the diagnosis."""
    context = (
        f"{schema_text(linked)}\n\nQuestion: {question}\n\nSQL:\n{candidate.sql}\n\n"
        f"Error from the source: {error[:300]}"
    )
    try:
        diagnosis = await gateway.json_chat(
            ROLE, DIAGNOSE.format(dialect=dialect), context, Diagnosis, max_tokens=200
        )
    except ModelUnavailable as exc:
        return Candidate(candidate.method, None, candidate.tokens, candidate.model, str(exc))
    user = (
        f"{context}\n\nWhy it failed: {diagnosis.content.reasoning}\n\n"
        "Rewrite the statement to fix exactly that, keeping what answers the question."
    )
    fixed = await _ask(gateway, candidate.method, RULES.format(dialect=dialect), user, 0.0)
    fixed.tokens += candidate.tokens + diagnosis.tokens
    return fixed
