"""What a cut leaves without a member (AN-07, after Elton's "keys that do not match").

The compiler joins a dimension's table with a LEFT JOIN, so a row whose key is empty or matches
no row there is still counted, under an empty member. Nothing said so: "doanh thu theo loại giá
cước" on DS-TLC put 7% of yellow trips' fares (no ratecode_id) in a blank row the reader could
not tell from a rounding line, and a breakdown that loses value to a key two systems spell
differently is Elton's first lesson of wiring data together.

`note` names that share for a metric whose values add up (a share of a ratio means nothing), and
says where the empty member comes from: the column is empty on the metric's own table, or the key
to the dimension's table is empty or matches nothing there. Pure: it reads the layer and the rows
the query returned, no other query.
"""

from __future__ import annotations

import decimal
from collections.abc import Sequence
from typing import Any

from sqlglot import exp, parse_one
from sqlglot.errors import ParseError

from libs import language
from services.worker_agent.semantic.analysis import is_additive
from services.worker_agent.semantic.compiler import Dimension, Layer, MetricVersion

# Below this share of the total (in %) an empty member is not worth a caveat.
MIN_SHARE = 0.1
# What an empty member of a cut is called in the table, the chart and what the model reads: left
# as None it reached the answer as "Mã 'None' (không xác định)" (DS-TLC, 10/12).
EMPTY = "(trống)"


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float | decimal.Decimal):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _metric_tables(metric: MetricVersion, layer: Layer) -> set[object]:
    try:
        tree = parse_one(metric.expression)
    except ParseError:
        return set()
    codes = {col.name for col in tree.find_all(exp.Column)}
    return {
        layer.entity_tables[m.entity_id].dataset_id
        for code, m in layer.measures.items()
        if code in codes and m.entity_id in layer.entity_tables
    }


def _why(metric: MetricVersion, layer: Layer, dim: Dimension) -> str:
    own = _metric_tables(metric, layer)
    table = layer.entity_tables.get(dim.entity_id)
    if table is None:
        return ""
    if table.dataset_id in own:
        return f" (cột của chiều trống ở bảng {table.name})"
    hop = next(
        (
            j
            for j in layer.joins
            if j.to_dataset_id == table.dataset_id and j.from_dataset_id in own
        ),
        None,
    )
    if hop is None:
        return f" (dòng không nối được tới bảng {table.name})"
    return (
        f" (khoá {', '.join(hop.from_columns)} trống hoặc không khớp dòng nào ở bảng {table.name})"
    )


def note(
    layer: Layer,
    metric: MetricVersion,
    columns: Sequence[str],
    rows: Sequence[Sequence[Any]],
    locale: str | None = None,
) -> str | None:
    """The caveat for the share of the metric under an empty member of each cut, or None.

    `columns` are the compiled query's own (dimension codes and "value"); `rows` must be every
    member, not a top N: the share is of the sum of the rows."""
    if "value" not in columns or not rows or not is_additive(metric, layer):
        return None
    v = list(columns).index("value")
    total = sum(_number(r[v]) or 0.0 for r in rows)
    if not total:
        return None
    said: list[str] = []
    for i, code in enumerate(columns):
        dim = layer.dimensions.get(code)
        if dim is None or dim.is_time:
            continue
        empty = sum(_number(r[v]) or 0.0 for r in rows if r[i] is None)
        share = empty / total * 100
        if not empty or abs(share) < MIN_SHARE:
            continue
        said.append(
            f"{language.number(share, 1, locale)}% {metric.display_name} không gắn được"
            f" {dim.name}{_why(metric, layer, dim)}; dòng {EMPTY} trong bảng là phần này"
        )
    return ". ".join(said) + "." if said else None


def label_empty(layer: Layer, columns: Sequence[str], rows: list[list[Any]]) -> list[list[Any]]:
    """`rows` with the empty member of each non-time cut called EMPTY, in place. Both periods of a
    comparison are labelled before they are set side by side, so the member keys still meet."""
    cuts = [
        i
        for i, code in enumerate(columns)
        if (dim := layer.dimensions.get(code)) is not None and not dim.is_time
    ]
    for row in rows:
        for i in cuts:
            if row[i] is None:
                row[i] = EMPTY
    return rows
