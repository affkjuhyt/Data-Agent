"""The Data Space's reusable business value-domains (context.data_element, DF-36), read by the planner.

A data element declares one value-domain once — its base type, unit, decimal places, format, range,
length, allowed values, a validation pattern and an example — so dimensions, measures and the glossary
share one definition instead of each repeating it. The planner reads the active ones as vocabulary: it
then knows "số tiền" is in đồng with no decimals and never negative, or that a status code is one of a
fixed set, when it reads a question and words an answer. Nothing here decides SQL; it is context only.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db.models import context
from libs.language import norm
from services.worker_agent.model_profile import grown

# At most this many elements in the block (grown with the planner's window); the ones the question
# names come first, so a long list loses only what it does not use.
MAX_ELEMENTS = 30
MAX_TEXT = 200


@dataclass(frozen=True)
class DataElement:
    code: str
    name: str
    match_norm: str
    description: str
    base_type: str
    unit: str | None
    decimals: int | None
    value_format: str | None
    min_value: str | None
    max_value: str | None
    min_length: int | None
    max_length: int | None
    validation_pattern: str | None
    allowed_values: tuple[str, ...]
    example_value: str | None


async def load(session: AsyncSession, space_id: uuid.UUID) -> list[DataElement]:
    """The Data Space's active data elements, by code."""
    rows = (
        await session.scalars(
            select(context.DataElement)
            .where(
                context.DataElement.data_space_id == space_id,
                context.DataElement.status == "active",
            )
            .order_by(context.DataElement.code)
        )
    ).all()
    return [
        DataElement(
            code=r.code,
            name=r.name,
            match_norm=f"{norm(r.code)} {norm(r.name)}",
            description=" ".join((r.description or "").split()),
            base_type=r.base_type,
            unit=r.unit,
            decimals=r.decimals,
            value_format=r.format,
            min_value=None if r.min_value is None else _trim(r.min_value),
            max_value=None if r.max_value is None else _trim(r.max_value),
            min_length=r.min_length,
            max_length=r.max_length,
            validation_pattern=r.validation_pattern,
            allowed_values=tuple(r.allowed_values or ()),
            example_value=r.example_value,
        )
        for r in rows
    ]


def _trim(value: object) -> str:
    # A numeric bound without trailing zeros: 1000.00 -> "1000".
    text = str(value)
    return text.rstrip("0").rstrip(".") if "." in text else text


def _named(question: str, elements: Sequence[DataElement]) -> list[DataElement]:
    text = f" {norm(question)} "
    return [
        e for e in elements if any(f" {w} " in text for w in e.match_norm.split() if len(w) > 2)
    ]


def _domain(e: DataElement) -> str:
    parts: list[str] = []
    if e.unit:
        parts.append(f"đơn vị {e.unit}")
    if e.decimals is not None:
        parts.append(f"{e.decimals} chữ số thập phân")
    if e.value_format:
        parts.append(f"định dạng {e.value_format}")
    if e.min_value is not None or e.max_value is not None:
        lo = e.min_value if e.min_value is not None else "-∞"
        hi = e.max_value if e.max_value is not None else "+∞"
        parts.append(f"khoảng {lo}…{hi}")
    if e.min_length is not None or e.max_length is not None:
        parts.append(
            f"độ dài {e.min_length or 0}…{e.max_length if e.max_length is not None else ''}"
        )
    if e.allowed_values:
        listed = ", ".join(e.allowed_values[:12])
        parts.append(f"giá trị: {listed}"[:MAX_TEXT])
    if e.validation_pattern:
        parts.append(f"mẫu {e.validation_pattern}"[:MAX_TEXT])
    if e.example_value:
        parts.append(f"ví dụ {e.example_value}"[:MAX_TEXT])
    return "; ".join(parts)


def render(question: str, elements: Sequence[DataElement]) -> str:
    if not elements:
        return ""
    asked = _named(question, elements)
    rest = [e for e in elements if e not in asked]
    shown = (asked + rest)[: grown(MAX_ELEMENTS, up_to=200)]
    lines = []
    for e in shown:
        head = f"- {e.code} ({e.name}): kiểu {e.base_type}"
        domain = _domain(e)
        definition = e.description[:MAX_TEXT]
        tail = " — ".join(p for p in (definition, domain) if p)
        lines.append(f"{head}{(' — ' + tail) if tail else ''}")
    return "<data_elements>\n" + "\n".join(lines) + "\n</data_elements>"
