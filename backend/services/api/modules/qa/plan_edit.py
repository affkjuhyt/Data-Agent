"""Edits of a question's plan (UC-01-03).

A chip that carries SQL, or a metric or dimension the Data Space's semantic layer does not
name, is refused before a new plan row is written. A client that still holds an older version
is told to load the current one: two people editing one shared question must not overwrite
each other.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from sqlalchemy import select

from libs.dataagent_db.models import context

# A statement, a comment, or a second statement. A label that merely contains the word
# "select" with nothing after it is a chip, not SQL.
_SQL = re.compile(
    r"(?is)(?:\b(?:select|insert|update|delete|drop|alter|truncate|union)\b\s+\S|--|/\*|;)"
)
_LAYER_KINDS = frozenset({"metric", "dimension"})


def plan_version(header: str | None) -> int | None:
    """The plan version the client last read, from If-Match. Absent or not a version: no check."""
    if not header:
        return None
    token = header.strip()
    if token.upper().startswith("W/"):
        token = token[2:].strip()
    token = token.strip('"')
    return int(token) if token.isdigit() else None


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        out: list[str] = []
        for item in value.values():
            out.extend(_strings(item))
        return out
    if isinstance(value, list):
        out = []
        for item in value:
            out.extend(_strings(item))
        return out
    return []


def chip_problem(chips: list[dict[str, Any]], terms: frozenset[str] | None = None) -> str | None:
    """Why these chips cannot be saved, or None.

    `terms` is the Data Space's metric and dimension codes. An empty set means the space has
    no layer yet, so a code cannot be "missing" from it; SQL is refused either way.
    """
    known = terms or frozenset()
    for chip in chips:
        if not isinstance(chip, dict):
            return "Giá trị không có trong lớp ngữ cảnh."
        if any(_SQL.search(text) for text in _strings(chip)):
            return "Giá trị không được là câu SQL."
        if known and str(chip.get("kind") or "") in _LAYER_KINDS:
            value = chip.get("value")
            if isinstance(value, str) and value not in known:
                return "Giá trị không có trong lớp ngữ cảnh."
    return None


async def layer_terms(session: Any, org_id: uuid.UUID, space_id: uuid.UUID) -> frozenset[str]:
    """Metric and dimension codes of the Data Space: the values a chip of those kinds may name."""
    metrics = await session.scalars(
        select(context.Metric.code).where(
            context.Metric.org_id == org_id,
            context.Metric.data_space_id == space_id,
        )
    )
    dimensions = await session.scalars(
        select(context.SemanticDimension.code).where(
            context.SemanticDimension.org_id == org_id,
            context.SemanticDimension.data_space_id == space_id,
        )
    )
    return frozenset(metrics.all()) | frozenset(dimensions.all())
