"""A figure that names its run but not its cell is confirmed only by a cell holding it."""

from __future__ import annotations

import decimal
import uuid

import pytest

from services.worker_agent import replay
from services.worker_agent.query.executor import QueryOutcome

pytestmark = pytest.mark.unit


def _rows(*rows: list[object]) -> QueryOutcome:
    return QueryOutcome(uuid.uuid4(), "succeeded", rows=[list(r) for r in rows])


def test_a_value_the_rows_hold_is_found_at_the_receipts_precision() -> None:
    rows = _rows(["Miền Bắc", 2000.0], ["Miền Nam", 1000.1234567])
    assert replay._found(rows, decimal.Decimal("2000.000000")) == decimal.Decimal("2000.000000")
    assert replay._found(rows, decimal.Decimal("1000.123457")) == decimal.Decimal("1000.123457")


def test_a_value_no_cell_holds_stays_unconfirmed() -> None:
    rows = _rows(["Miền Bắc", 2000.0], ["Miền Nam", 1000.0])
    # A share, a sum or a wrong figure the answer stated: not copied from the receipt.
    assert replay._found(rows, decimal.Decimal("3000.000000")) is None
    assert replay._found(rows, None) is None
    # A label is not a number, nor is a flag.
    assert replay._found(_rows([True, "x"]), decimal.Decimal("1")) is None
