"""AC-07-01-08: a ratio that does not add up (NPL_RATIO, additivity none) asked for the whole bank
is recomputed from its numerator and denominator over all rows, never summed or averaged from the
branches' ratios; run on SQLite with rows whose answer is known."""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Iterator

import pytest

from services.worker_agent.semantic.compiler import (
    Dimension,
    Layer,
    Measure,
    MetricVersion,
    Request,
    Table,
    compile_metric,
)

pytestmark = [pytest.mark.unit]

LOANS, LOAN = uuid.uuid4(), uuid.uuid4()
BRANCH = Dimension(uuid.uuid4(), "chi_nhanh", "Chi nhánh", "branch", LOAN)
BANK = Layer(
    measures={
        "no_xau": Measure("no_xau", "SUM(npl)", LOAN),
        "du_no": Measure("du_no", "SUM(balance)", LOAN),
    },
    dimensions={BRANCH.code: BRANCH},
    entity_tables={LOAN: Table(LOANS, None, "loan")},
    joins=(),
)
NPL_RATIO = MetricVersion(
    id=uuid.uuid4(),
    metric_code="NPL_RATIO",
    display_name="Tỷ lệ nợ xấu",
    expression="no_xau / du_no",
    filters=(),
    unit="%",
    decimals=4,
    period_semantics="sum_over_period",
    allowed_dimension_ids=frozenset({BRANCH.id}),
    certified=True,
)


@pytest.fixture
def db() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(":memory:")
    # HN: 1 of 10 bad (10%); SG: 30 of 90 bad (33.3%). The bank: 31 of 100, 31%.
    conn.executescript(
        """
        CREATE TABLE loan (branch TEXT, npl REAL, balance REAL);
        INSERT INTO loan VALUES ('HN', 1, 10), ('SG', 10, 30), ('SG', 20, 60);
        """
    )
    yield conn
    conn.close()


@pytest.mark.req("AC-07-01-08")
def test_the_whole_bank_ratio_is_recomputed_from_numerator_and_denominator(
    db: sqlite3.Connection,
) -> None:
    by_branch = compile_metric(Request(NPL_RATIO, group_by=["chi_nhanh"]), BANK, dialect="sqlite")
    branches = dict(db.execute(by_branch.sql).fetchall())
    assert branches == {"HN": pytest.approx(0.1), "SG": pytest.approx(1 / 3)}
    whole = compile_metric(Request(NPL_RATIO), BANK, dialect="sqlite")
    [(value,)] = db.execute(whole.sql).fetchall()
    # Σ bad / Σ loans, not the branches' ratios summed (0.433) or averaged (0.217).
    assert value == pytest.approx(0.31)
    assert value != pytest.approx(sum(branches.values()))
    assert value != pytest.approx(sum(branches.values()) / 2)
