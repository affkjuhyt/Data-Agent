"""DF-28: a business condition is a typed-filter tree (AND/OR/NOT) compiled to a WHERE expression."""

from __future__ import annotations

import pytest
from sqlglot import exp

from services.worker_agent.semantic.compiler import (
    MAX_CONDITION_DEPTH,
    CompileError,
    Filter,
    _condition,
    compile_condition,
    condition_dimensions,
    condition_of,
)

pytestmark = [pytest.mark.unit]


def _leaf_expr(f: Filter) -> exp.Expr:
    return _condition(exp.column(f.dimension), f)


def _sql(node) -> str:
    return compile_condition(node, _leaf_expr).sql(dialect="postgres")


def test_and_or_not_compose() -> None:
    node = condition_of(
        {
            "op": "and",
            "children": [
                {"op": "leaf", "leaf": {"dimension": "scn", "op": "=", "values": ["Actual"]}},
                {
                    "op": "or",
                    "children": [
                        {
                            "op": "leaf",
                            "leaf": {"dimension": "region", "op": "in", "values": ["N", "S"]},
                        },
                        {
                            "op": "not",
                            "children": [
                                {"op": "leaf", "leaf": {"dimension": "active", "op": "is_null"}}
                            ],
                        },
                    ],
                },
            ],
        }
    )
    assert isinstance(compile_condition(node, _leaf_expr), exp.And)
    assert condition_dimensions(node) == {"scn", "region", "active"}
    sql = _sql(node)
    assert "AND" in sql and "OR" in sql and "NOT" in sql
    assert "'Actual'" in sql  # literal, quoted by sqlglot


def test_leaf_between_and_in_render() -> None:
    assert "BETWEEN 1 AND 10" in _sql(
        condition_of(
            {"op": "leaf", "leaf": {"dimension": "amt", "op": "between", "values": [1, 10]}}
        )
    )
    assert "IN ('a', 'b')" in _sql(
        condition_of({"op": "leaf", "leaf": {"dimension": "g", "op": "in", "values": ["a", "b"]}})
    )


def test_literal_is_quoted_not_spliced() -> None:
    sql = _sql(
        condition_of({"op": "leaf", "leaf": {"dimension": "n", "op": "=", "values": ["O'Brien"]}})
    )
    assert "O''Brien" in sql  # escaped, never spliced raw


def test_not_takes_exactly_one_child() -> None:
    with pytest.raises(CompileError):
        condition_of(
            {
                "op": "not",
                "children": [
                    {"op": "leaf", "leaf": {"dimension": "a", "op": "is_null"}},
                    {"op": "leaf", "leaf": {"dimension": "b", "op": "is_null"}},
                ],
            }
        )
    with pytest.raises(CompileError):
        condition_of({"op": "not", "children": []})


def test_and_needs_children() -> None:
    with pytest.raises(CompileError):
        condition_of({"op": "and", "children": []})


def test_unknown_op_rejected() -> None:
    with pytest.raises(CompileError):
        condition_of(
            {"op": "xor", "children": [{"op": "leaf", "leaf": {"dimension": "a", "op": "is_null"}}]}
        )


def test_empty_tree_rejected() -> None:
    with pytest.raises(CompileError):
        condition_of({})


def test_leaf_without_filter_rejected() -> None:
    with pytest.raises(CompileError):
        condition_of({"op": "leaf"})


def test_leaf_bad_filter_op_rejected() -> None:
    with pytest.raises(CompileError):
        condition_of({"op": "leaf", "leaf": {"dimension": "x", "op": "bogus", "values": [1]}})


def test_depth_limit() -> None:
    node: dict = {"op": "leaf", "leaf": {"dimension": "a", "op": "is_null"}}
    for _ in range(MAX_CONDITION_DEPTH + 2):
        node = {"op": "not", "children": [node]}
    with pytest.raises(CompileError):
        condition_of(node)
