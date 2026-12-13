"""What the code writes into SQL in a source's dialect is read back, by the guard, as exactly what
it wrote (d028d20f: MySQL reads a backslash as an escape, so a doubled quote alone let a schema
name like a\\' OR 1=1 -- close its string; 717f12aa, 41d8b184, 67b02140: checks and snapshots
written in the wrong dialect).

Whatever the name or value and the dialect of a wired source:
- a table the compiler writes quoted is the one table sql_guard.tables_of sees, so the access and
  scope checks read the table that will be read;
- string literals rendered per dialect (source_meta._in_list) parse back to the same values, one
  literal each, and nothing else in the statement."""

from __future__ import annotations

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from sqlglot import exp, parse_one

from libs.sql_guard import check_read_only, dialect_of, tables_of
from services.worker_agent.source_meta import _in_list

pytestmark = [pytest.mark.unit]

DIALECTS = sorted({dialect_of(k) for k in ("postgresql", "mysql", "sqlserver", "clickhouse")})
# Names with what closes a string or an identifier in some dialect: quotes, backticks, brackets,
# backslashes, comment openers, and the letters people name tables with.
NASTY = st.text(
    alphabet=st.sampled_from(list("abcxyz_0129 đươ'\"`[]\\-;/*.")),
    min_size=1,
    max_size=16,
)


@settings(max_examples=400, deadline=None)
@given(schema=NASTY, name=NASTY, dialect=st.sampled_from(DIALECTS))
@example(schema="bank", name="a\\' OR 1=1 --", dialect="mysql")
@example(schema="dbo", name="x]; DROP TABLE y; --", dialect="tsql")
def test_the_guard_sees_the_one_table_the_compiler_wrote(
    schema: str, name: str, dialect: str
) -> None:
    table = exp.table_(name, db=schema, quoted=True)
    sql = exp.select("*").from_(table).sql(dialect=dialect)
    seen = tables_of(check_read_only(sql, dialect), dialect)
    # PostgreSQL keeps a quoted name's case; the other engines compare names without case, and
    # tables_of says so by lowering them (the allowlists are lowered the same way).
    expected = (schema, name) if dialect == "postgres" else (schema.lower(), name.lower())
    assert seen == {expected}, (sql, seen)


@settings(max_examples=400, deadline=None)
@given(values=st.lists(NASTY, min_size=1, max_size=4), dialect=st.sampled_from(DIALECTS))
@example(values=["a\\' OR 1=1 --"], dialect="mysql")
def test_literals_written_per_dialect_parse_back_to_the_values(
    values: list[str], dialect: str
) -> None:
    sql = f"SELECT 1 AS x WHERE s IN ({_in_list(values, dialect)})"
    tree = parse_one(sql, dialect=dialect)
    (found,) = list(tree.find_all(exp.In))
    literals = [e for e in found.expressions if isinstance(e, exp.Literal) and e.is_string]
    assert [lit.this for lit in literals] == values, sql
    assert len(found.expressions) == len(values), sql
