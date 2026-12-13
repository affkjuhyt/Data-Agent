"""C4 (13/12/2026): a metric asked as known at a time reads every table as recorded by then, and a
joined table that keeps versions of its rows is read on one version per key. Run on DuckDB (the
worker's own engine) against a reference computed in Python from the same rows.

Counterexamples before the fix: only the fact table was filtered by knowledge_at, so a branch
moved to another region after the time asked was counted in its new region; an SCD2 branch table
joined by its code counted every loan once per version of its branch; and the last day of a
balance was looked for among rows recorded after the time asked."""

from __future__ import annotations

import datetime
import uuid
from collections import defaultdict
from collections.abc import Iterator
from typing import Any

import duckdb
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from services.worker_agent.semantic.compiler import (
    CompileError,
    Dimension,
    Join,
    Layer,
    Measure,
    MetricVersion,
    Period,
    Request,
    Table,
    compile_metric,
)

pytestmark = [pytest.mark.unit, pytest.mark.req("AC-10-01-03")]

LOANS, BRANCHES = uuid.uuid4(), uuid.uuid4()
LOAN, BRANCH = uuid.uuid4(), uuid.uuid4()
REGION = Dimension(uuid.uuid4(), "vung", "Vùng", "region_name", BRANCH)
DAY = Dimension(uuid.uuid4(), "ngay", "Ngày", "as_of_date", LOAN, is_time=True)
CODES = ("A", "B", "C", "D")
T0 = datetime.datetime(2026, 7, 1)


def _layer(branch_history: str = "scd2", branch_time: str | None = "recorded_at") -> Layer:
    return Layer(
        measures={"du_no": Measure("du_no", "SUM(balance)", LOAN)},
        dimensions={d.code: d for d in (REGION, DAY)},
        entity_tables={
            LOAN: Table(LOANS, None, "loan", "temporal", "recorded_at"),
            BRANCH: Table(BRANCHES, None, "branch", branch_history, branch_time),
        },
        joins=(Join(LOANS, ("branch_code",), BRANCHES, ("code",)),),
    )


def _metric(semantics: str = "sum_over_period") -> MetricVersion:
    return MetricVersion(
        id=uuid.uuid4(),
        metric_code="DU_NO",
        display_name="Dư nợ",
        expression="du_no",
        filters=(),
        unit=None,
        decimals=0,
        period_semantics=semantics,
        allowed_dimension_ids=frozenset({REGION.id}),
        certified=True,
    )


def _day(n: int) -> datetime.datetime:
    return T0 + datetime.timedelta(days=n)


@pytest.fixture
def db() -> Iterator[duckdb.DuckDBPyConnection]:
    conn = duckdb.connect(":memory:")
    yield conn
    conn.close()


def _load(
    conn: duckdb.DuckDBPyConnection,
    branches: list[tuple[str, str, int]],
    loans: list[tuple[str, int, int, datetime.date]],
) -> None:
    conn.execute("DROP TABLE IF EXISTS branch; DROP TABLE IF EXISTS loan")
    conn.execute("CREATE TABLE branch (code TEXT, region_name TEXT, recorded_at TIMESTAMP)")
    conn.execute(
        "CREATE TABLE loan (branch_code TEXT, balance INTEGER, recorded_at TIMESTAMP,"
        " as_of_date DATE)"
    )
    for code, region, day in branches:
        conn.execute("INSERT INTO branch VALUES (?, ?, ?)", [code, region, _day(day)])
    for code, balance, day, on in loans:
        conn.execute("INSERT INTO loan VALUES (?, ?, ?, ?)", [code, balance, _day(day), on])


def _run(conn: duckdb.DuckDBPyConnection, request: Request, layer: Layer) -> dict[Any, float]:
    sql = compile_metric(request, layer, dialect="duckdb").sql
    rows = conn.execute(sql).fetchall()
    return {(r[0] if len(r) > 1 else "total"): float(r[-1] or 0) for r in rows}


# A branch's versions, at most one per day each (two versions recorded at the same instant are
# a broken table, not a history); the loans that point at the branches by code.
VERSIONS = st.lists(
    st.tuples(st.sampled_from(CODES[:3]), st.sampled_from("NST"), st.integers(0, 20)),
    max_size=8,
    unique_by=lambda v: (v[0], v[2]),
)
LOANS_DRAWN = st.lists(
    st.tuples(st.sampled_from(CODES), st.integers(1, 100), st.integers(0, 20)),
    min_size=1,
    max_size=8,
)


@settings(max_examples=150, deadline=None)
@given(versions=VERSIONS, loans=LOANS_DRAWN, at=st.one_of(st.none(), st.integers(0, 21)))
def test_a_metric_cut_by_a_versioned_table_counts_each_row_once_in_the_version_known_then(
    versions: list[tuple[str, str, int]],
    loans: list[tuple[str, int, int]],
    at: int | None,
) -> None:
    conn = duckdb.connect(":memory:")
    try:
        _load(conn, versions, [(c, b, d, datetime.date(2026, 9, 30)) for c, b, d in loans])
        known_at = _day(at) if at is not None else None
        metric = _metric()

        known = [(c, b) for c, b, d in loans if at is None or d <= at]
        region: dict[str, str] = {}
        for code, name, day in sorted(versions, key=lambda v: v[2]):
            if at is None or day <= at:
                region[code] = name
        by_region: dict[Any, float] = defaultdict(float)
        for code, balance in known:
            by_region[region.get(code)] += balance

        total = _run(conn, Request(metric, knowledge_at=known_at), _layer())
        assert total == {"total": float(sum(b for _, b in known))}
        cut = _run(conn, Request(metric, group_by=["vung"], knowledge_at=known_at), _layer())
        assert cut == dict(by_region)
    finally:
        conn.close()


def test_a_balance_is_read_on_the_last_day_recorded_by_the_time_asked(
    db: duckdb.DuckDBPyConnection,
) -> None:
    sep = Period(datetime.date(2026, 9, 1), datetime.date(2026, 10, 1))
    _load(
        db,
        [("A", "N", 0)],
        [
            ("A", 700, 2, datetime.date(2026, 9, 29)),
            # The 30th's balance was recorded on the 15th day: not yet known on the 10th.
            ("A", 900, 15, datetime.date(2026, 9, 30)),
        ],
    )
    balance = _metric("end_of_period")
    asked = Request(balance, period=sep, knowledge_at=_day(10))
    assert _run(db, asked, _layer()) == {"total": 700.0}
    assert _run(db, Request(balance, period=sep), _layer()) == {"total": 900.0}


def test_a_versioned_table_with_no_recording_time_is_not_read_as_known_then() -> None:
    with pytest.raises(CompileError) as raised:
        compile_metric(
            Request(_metric(), group_by=["vung"], knowledge_at=_day(3)),
            _layer(branch_time=None),
            dialect="duckdb",
        )
    assert raised.value.code == "CONTRACT_MISMATCH"


def test_a_table_without_history_is_joined_as_it_is(db: duckdb.DuckDBPyConnection) -> None:
    _load(db, [("A", "N", 0)], [("A", 5, 0, datetime.date(2026, 9, 30))])
    plain = _layer(branch_history="none", branch_time=None)
    sql = compile_metric(Request(_metric(), group_by=["vung"]), plain, dialect="duckdb").sql
    assert "t1_v" not in sql
    assert _run(db, Request(_metric(), group_by=["vung"], knowledge_at=_day(1)), plain) == {
        "N": 5.0
    }
