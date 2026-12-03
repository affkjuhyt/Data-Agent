"""The metric tree of a Data Space ("cây chỉ số", AN-07): which metrics make up which.

Elton's input/output metrics (an output such as revenue moves because its inputs — orders, order
value — moved) need a tree, and a Data Space already holds one: its metrics' expressions. Nothing
is declared by hand, so nothing can drift from the definitions that answer questions:

- sum      DOANH_THU = DOANH_THU_INTERNET + DOANH_THU_DAI_LY   (expr `a + b`)
- ratio    GIA_TRI_DON_TB = DOANH_THU_INTERNET / SO_DON         (expr `a / b`, optionally `* k`)
- product  DOANH_THU_INTERNET = SO_DON * GIA_TRI_DON_TB         (a ratio read the other way)

A part is a metric whose whole expression is one measure. Every metric of an identity carries the
same filters (a filtered metric is another population) and period semantics, else the identity
does not hold and is not made.

`contributions` splits the change of a metric between two periods over the parts of one identity,
exactly: the parts' contributions add up to the change. A sum splits by each part's change; a
product or a ratio of two by the Shapley split of two factors (each factor's change taken at the
mean of the other's two values), which holds for any signs, unlike the log split. A contribution
is arithmetic, not a cause.

Pure: no I/O, the api and worker-agent both read it.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

import sqlglot
from sqlglot import exp

Kind = Literal["sum", "product", "ratio"]


@dataclass(frozen=True)
class Definition:
    code: str
    name: str
    expression: str
    filters: object = None
    period_semantics: str = "sum_over_period"


@dataclass(frozen=True)
class Identity:
    """metric = scale * (p0 + p1 + …) for a sum, scale * p0 * p1 for a product, scale * p0 / p1
    for a ratio."""

    metric: str
    kind: Kind
    parts: tuple[str, ...]
    scale: float = 1.0

    def text(self, names: Mapping[str, str]) -> str:
        sign = {"sum": " + ", "product": " \u00d7 ", "ratio": " / "}[self.kind]
        body = sign.join(names.get(p, p) for p in self.parts)
        if self.scale != 1:
            body = (
                f"({body}) / {1 / self.scale:g}"
                if abs(self.scale) < 1
                else f"({body}) \u00d7 {self.scale:g}"
            )
        return f"{names.get(self.metric, self.metric)} = {body}"


@dataclass(frozen=True)
class Contribution:
    part: str
    now: float
    then: float
    # How much of the metric's change this part accounts for, in the metric's unit.
    contribution: float


def _filters_key(filters: object) -> str:
    return json.dumps(filters or [], sort_keys=True, default=str)


def _unwrap(node: exp.Expr) -> exp.Expr:
    while isinstance(node, exp.Paren):
        node = node.this
    return node


def _column(node: exp.Expr) -> str | None:
    node = _unwrap(node)
    return node.name if isinstance(node, exp.Column) and not node.table else None


def _number(node: exp.Expr) -> float | None:
    node = _unwrap(node)
    if isinstance(node, exp.Literal) and not node.is_string:
        try:
            return float(node.this)
        except ValueError:
            return None
    return None


def _terms(node: exp.Expr) -> list[str] | None:
    """The measures of `a + b + …`, or None when it is anything else."""
    node = _unwrap(node)
    if isinstance(node, exp.Add):
        left, right = _terms(node.left), _terms(node.right)
        return None if left is None or right is None else left + right
    column = _column(node)
    return [column] if column else None


def _ratio(node: exp.Expr) -> tuple[str, str, float] | None:
    """(numerator, denominator, scale) of `a / b`, `a / b * k`, `k * a / b` or `a * k / b`."""
    node = _unwrap(node)
    scale = 1.0
    if isinstance(node, exp.Mul):
        left, right = _unwrap(node.left), _unwrap(node.right)
        k = _number(right)
        if k is not None:
            node, scale = left, k
        elif (k := _number(left)) is not None:
            node, scale = right, k
        else:
            return None
        node = _unwrap(node)
    if not isinstance(node, exp.Div):
        return None
    top, bottom = _unwrap(node.left), _column(node.right)
    if isinstance(top, exp.Mul) and scale == 1.0:
        k = _number(top.right) if _number(top.right) is not None else _number(top.left)
        column = _column(top.left) if _number(top.right) is not None else _column(top.right)
        if k is None or column is None:
            return None
        top_column: str | None = column
        scale = k
    else:
        top_column = _column(top)
    if top_column is None or bottom is None or top_column == bottom or scale == 0:
        return None
    return top_column, bottom, scale


def identities(definitions: Iterable[Definition]) -> list[Identity]:
    """Every identity the definitions hold, in a stable order."""
    defs = sorted(definitions, key=lambda d: d.code)
    parsed: dict[str, exp.Expr] = {}
    for d in defs:
        try:
            parsed[d.code] = sqlglot.parse_one(d.expression)
        except sqlglot.errors.ParseError:
            continue
    by_code = {d.code: d for d in defs}
    # The metric that is exactly one measure, per (measure, filters, period semantics); the first
    # by code when two are (the same quantity twice says nothing new).
    atoms: dict[tuple[str, str, str], str] = {}
    for d in defs:
        node = parsed.get(d.code)
        column = _column(node) if node is not None else None
        if column:
            atoms.setdefault((column, _filters_key(d.filters), d.period_semantics), d.code)

    def atom(measure: str, of: Definition) -> str | None:
        found = atoms.get((measure, _filters_key(of.filters), of.period_semantics))
        return found if found != of.code else None

    out: list[Identity] = []
    for d in defs:
        node = parsed.get(d.code)
        if node is None:
            continue
        terms = _terms(node)
        if terms and len(terms) > 1:
            parts = [atom(t, d) for t in terms]
            if all(parts) and len(set(parts)) == len(parts):
                out.append(Identity(d.code, "sum", tuple(p for p in parts if p)))
            continue
        ratio = _ratio(node)
        if ratio is None:
            continue
        top, bottom = atom(ratio[0], d), atom(ratio[1], d)
        if not top or not bottom:
            continue
        out.append(Identity(d.code, "ratio", (top, bottom), ratio[2]))
        # top = bottom * this / scale, when both sides are the same population.
        if by_code[top].period_semantics == d.period_semantics:
            out.append(Identity(top, "product", (bottom, d.code), 1 / ratio[2]))
    return out


def of_metric(all_identities: Sequence[Identity], code: str) -> list[Identity]:
    """The identities that break this metric down: its own expression first, then products."""
    order = {"sum": 0, "ratio": 1, "product": 2}
    return sorted((i for i in all_identities if i.metric == code), key=lambda i: order[i.kind])


def used_in(all_identities: Sequence[Identity], code: str) -> list[Identity]:
    """The identities this metric is a part of."""
    return [i for i in all_identities if code in i.parts]


def value_of(identity: Identity, values: Mapping[str, float]) -> float | None:
    """The metric's value from its parts' values, None when it is undefined (a zero divisor)."""
    parts = [values[p] for p in identity.parts]
    if identity.kind == "sum":
        return identity.scale * sum(parts)
    if identity.kind == "product":
        return identity.scale * parts[0] * parts[1]
    return identity.scale * parts[0] / parts[1] if parts[1] else None


def contributions(
    identity: Identity, now: Mapping[str, float], then: Mapping[str, float]
) -> list[Contribution] | None:
    """Each part's share of the metric's change from `then` to `now`; they add up to the change
    of the value the parts make. None when a part has no value or a divisor is zero."""
    if any(p not in now or p not in then for p in identity.parts):
        return None
    s = identity.scale
    if identity.kind == "sum":
        return [Contribution(p, now[p], then[p], s * (now[p] - then[p])) for p in identity.parts]
    a, b = identity.parts
    a1, a0, b1, b0 = now[a], then[a], now[b], then[b]
    if identity.kind == "product":
        return [
            Contribution(a, a1, a0, s * (a1 - a0) * (b1 + b0) / 2),
            Contribution(b, b1, b0, s * (b1 - b0) * (a1 + a0) / 2),
        ]
    if not b1 or not b0:
        return None
    return [
        Contribution(a, a1, a0, s * (a1 - a0) * (1 / b1 + 1 / b0) / 2),
        Contribution(b, b1, b0, s * (1 / b1 - 1 / b0) * (a1 + a0) / 2),
    ]
