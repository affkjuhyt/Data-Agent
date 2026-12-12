"""The dimensions whose table is a parent-child tree (DA-11): a self-relationship of the semantic
layer, one column naming the parent row's key. Shared by rollup_hierarchy, which adds a metric up
the tree, and query_metric, which says so when a filter on such a dimension finds nothing."""

from __future__ import annotations

from typing import Any


def trees(layer: Any) -> dict[str, tuple[Any, Any, str, str]]:
    """dimension code → (dimension, its table, the parent column, the key column)."""
    out: dict[str, tuple[Any, Any, str, str]] = {}
    for d in getattr(layer, "dimensions", {}).values():
        table = getattr(layer, "entity_tables", {}).get(d.entity_id)
        if table is None or d.is_time:
            continue
        for j in getattr(layer, "joins", ()):
            if (
                j.from_dataset_id == table.dataset_id == j.to_dataset_id
                and len(j.from_columns) == len(j.to_columns) == 1
            ):
                out[d.code] = (d, table, j.from_columns[0], j.to_columns[0])
                break
    return out
