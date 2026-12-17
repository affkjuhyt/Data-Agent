"""da_materialize_upload writes a batch with one INSERT ... SELECT (13/12/2026) instead of one
INSERT per row with the values spliced as literals. Whatever the batch, the new function and the
old one (materialize_row_by_row.sql, kept as the reference) either both refuse it or leave the
same rows: empty strings and JSON null are NULL, each type reads the text the way a quoted literal
was read, quotes and backslashes are data."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import psycopg2
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from psycopg2.extras import Json

from tests.integration.migrate._ddl import new_id

pytestmark = [pytest.mark.integration]

REFERENCE = (Path(__file__).parent / "materialize_row_by_row.sql").read_text()

# Per column type: what a file's cell becomes in the batch (always a JSON scalar or, for jsonb, a
# document), edges first: empty, null, spaces, signs, leap days, offsets, quotes and backslashes.
TEXT = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\x00"), max_size=12
)
VALUES: dict[str, st.SearchStrategy[Any]] = {
    "text": st.one_of(
        st.sampled_from(["", " ", "O'Brien", "a\\b", "null", "NULL", "'; DROP TABLE x; --"]),
        TEXT,
        st.none(),
        st.integers(-5, 5),
    ),
    "numeric": st.one_of(
        st.sampled_from(["", "0", "-0", "1.50", "1e3", " 7 ", "1,5", "abc", "NaN"]),
        st.integers(-(10**12), 10**12),
        st.decimals(allow_nan=False, allow_infinity=False, places=3).map(str),
        st.none(),
    ),
    "boolean": st.one_of(
        st.sampled_from(["", "true", "false", "t", "f", "yes", "no", "1", "0", "maybe"]),
        st.booleans(),
        st.none(),
    ),
    "date": st.sampled_from(
        ["", "2024-02-29", "2023-02-29", "2026-12-13", "13/12/2026", "2026-12-13T10:00:00", None]
    ),
    "timestamptz": st.sampled_from(
        ["", "2024-01-01T10:00:00Z", "2024-01-01 10:00:00+07", "2024-01-01", "tomorrow?", None]
    ),
    "jsonb": st.one_of(
        st.sampled_from(["", "abc", None]),
        st.dictionaries(st.sampled_from("abc"), st.integers(0, 3), max_size=2),
        st.lists(st.integers(0, 3), max_size=3),
        st.integers(0, 9),
    ),
}


@st.composite
def batches(draw: st.DrawFn) -> tuple[list[dict[str, str]], list[Any]]:
    types = draw(st.lists(st.sampled_from(sorted(VALUES)), min_size=1, max_size=5))
    columns = [{"name": f"c{i}", "type": t} for i, t in enumerate(types)]
    row = st.tuples(*(VALUES[t] for t in types)).map(list)
    rows: list[Any] = draw(st.lists(row, max_size=12))
    if rows and draw(st.integers(0, 9)) == 0:
        # A row with one value too many or too few: refused by both.
        broken = list(rows[0])
        rows[0] = broken[:-1] if draw(st.booleans()) else [*broken, "x"]
    return columns, rows


def _write(
    db: Any, function: str, table: str, columns: Any, rows: Any, replace: bool = True
) -> str | None:
    """The function's error, or None when it wrote the table."""
    with db.cursor() as cur:
        cur.execute("SAVEPOINT batch")
        try:
            cur.execute(
                f"SELECT {function}(%s, %s::jsonb, %s::jsonb, %s)",
                (table, Json(columns), Json(rows), replace),
            )
        except psycopg2.Error as exc:
            cur.execute("ROLLBACK TO SAVEPOINT batch")
            return exc.pgerror or str(exc)
        cur.execute("RELEASE SAVEPOINT batch")
    return None


def _rows(db: Any, table: str) -> list[str]:
    with db.cursor() as cur:
        cur.execute(f'SELECT to_jsonb(t)::text FROM workspace."{table}" AS t')
        return sorted(r[0] for r in cur.fetchall())


@settings(
    max_examples=200,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
@given(batch=batches())
def test_one_insert_for_the_batch_writes_what_one_insert_per_row_wrote(
    db: Any, batch: tuple[list[dict[str, str]], list[Any]]
) -> None:
    with db.cursor() as cur:
        cur.execute(REFERENCE)
    columns, rows = batch
    old, new = f"old_{new_id().hex[:10]}", f"new_{new_id().hex[:10]}"
    refused_old = _write(db, "pg_temp.materialize_row_by_row", old, columns, rows)
    refused_new = _write(db, "public.da_materialize_upload", new, columns, rows)
    assert (refused_old is None) == (refused_new is None), (refused_old, refused_new, rows)
    if refused_old is None:
        assert _rows(db, new) == _rows(db, old), json.dumps(rows, ensure_ascii=False)


@settings(
    max_examples=100,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
@given(batch=batches())
def test_an_append_sent_as_text_is_read_as_the_tables_types(
    db: Any, batch: tuple[list[dict[str, str]], list[Any]]
) -> None:
    """A held DLQ row comes back with every column as text: appended to the typed table, it is
    read as the row-by-row INSERT read its literals, the table's own types."""
    with db.cursor() as cur:
        cur.execute(REFERENCE)
    columns, rows = batch
    as_text = [{**c, "type": "text"} for c in columns]
    old, new = f"old_{new_id().hex[:10]}", f"new_{new_id().hex[:10]}"
    assert _write(db, "pg_temp.materialize_row_by_row", old, columns, []) is None
    assert _write(db, "public.da_materialize_upload", new, columns, []) is None
    refused_old = _write(db, "pg_temp.materialize_row_by_row", old, as_text, rows, replace=False)
    refused_new = _write(db, "public.da_materialize_upload", new, as_text, rows, replace=False)
    assert (refused_old is None) == (refused_new is None), (refused_old, refused_new, rows)
    if refused_old is None:
        assert _rows(db, new) == _rows(db, old), json.dumps(rows, ensure_ascii=False)


def test_an_append_adds_a_new_column_and_keeps_the_earlier_rows(db: Any) -> None:
    """RES-18 still holds: a column the source gained is added, earlier rows hold NULL."""
    table = f"append_{new_id().hex[:10]}"
    first = [{"name": "a", "type": "numeric"}]
    second = [{"name": "a", "type": "numeric"}, {"name": "b", "type": "text"}]
    with db.cursor() as cur:
        cur.execute(
            "SELECT public.da_materialize_upload(%s, %s::jsonb, %s::jsonb, true)",
            (table, Json(first), Json([["1"]])),
        )
        cur.execute(
            "SELECT public.da_materialize_upload(%s, %s::jsonb, %s::jsonb, false)",
            (table, Json(second), Json([["2", "x"]])),
        )
        cur.execute(f'SELECT a::text, b FROM workspace."{table}" ORDER BY a')
        assert cur.fetchall() == [("1", None), ("2", "x")]
