"""What a policy's columns are called in another dataset of its table (libs/dataagent_db/policies)."""

from __future__ import annotations

import pytest

from libs.dataagent_db.policies import _as_named, covered


@pytest.mark.parametrize(
    ("columns", "held", "read", "added"),
    [
        (["Order Date"], ["Order Date", "x"], ["order_date", "x"], ["order_date"]),
        (["order_date"], ["order_date", "x"], ["Order Date", "x"], ["Order Date"]),
        # Two source columns fold to one name: the copy numbers the second by its position, which
        # moves when the source drops a column before the copy is loaded again.
        (["Số lượng"], ["So luong", "Số lượng"], ["a", "so_luong", "so_luong_3"], None),
        (["部門"], ["部門"], ["id", "column_3"], ["column_3"]),
        (["部門"], [], ["id", "column_3"], ["column_3"]),
        # A numbered name the source itself has is a column of its own.
        (["phone"], ["phone", "phone_2"], ["phone", "phone_2"], []),
    ],
)
def test_a_policy_covers_the_column_by_the_name_the_dataset_read_gives_it(
    columns: list[str], held: list[str], read: list[str], added: list[str] | None
) -> None:
    expected = ["so_luong", "so_luong_3"] if added is None else added
    assert _as_named(columns, held, read) == [*columns, *expected]


def test_a_column_renamed_to_its_folded_spelling_stays_covered() -> None:
    assert covered(["Order Date"], {"Order Date": "order_date"}) == ["order_date"]
    assert covered(["order_date"], {"Order Date": "Ngày đặt"}) == ["Ngày đặt"]
