"""The metric tree derived from metric expressions (libs.metric_tree, AN-07)."""

from __future__ import annotations

import pytest

from libs.metric_tree import (
    Definition,
    Identity,
    contributions,
    identities,
    of_metric,
    used_in,
    value_of,
)

pytestmark = pytest.mark.unit

# DS-AW's sales metrics, as deploy/docker/semantic/ds-aw.yaml defines them.
AW = [
    Definition("DOANH_THU", "Doanh thu", "doanh_thu_internet + doanh_thu_dai_ly"),
    Definition("DOANH_THU_INTERNET", "Doanh thu Internet", "doanh_thu_internet"),
    Definition("DOANH_THU_DAI_LY", "Doanh thu đại lý", "doanh_thu_dai_ly"),
    Definition("LAI_GOP_INTERNET", "Lãi gộp Internet", "lai_gop_internet"),
    Definition(
        "BIEN_GOP_INTERNET", "Biên gộp Internet", "lai_gop_internet / doanh_thu_internet * 100"
    ),
    Definition("SO_DON_INTERNET", "Số đơn Internet", "so_don_internet"),
    Definition("GIA_TRI_DON_TB_INTERNET", "Giá trị đơn TB", "doanh_thu_internet / so_don_internet"),
    Definition("TON_KHO", "Tồn kho", "so_ton", period_semantics="end_of_period"),
]
NAMES = {d.code: d.name for d in AW}


def test_the_tree_of_adventureworks() -> None:
    found = identities(AW)
    assert Identity("DOANH_THU", "sum", ("DOANH_THU_INTERNET", "DOANH_THU_DAI_LY")) in found
    assert (
        Identity("BIEN_GOP_INTERNET", "ratio", ("LAI_GOP_INTERNET", "DOANH_THU_INTERNET"), 100)
        in found
    )
    assert (
        Identity("DOANH_THU_INTERNET", "product", ("SO_DON_INTERNET", "GIA_TRI_DON_TB_INTERNET"))
        in found
    )
    assert (
        Identity("LAI_GOP_INTERNET", "product", ("DOANH_THU_INTERNET", "BIEN_GOP_INTERNET"), 0.01)
        in found
    )
    # A metric that is one measure has no parts of its own.
    assert of_metric(found, "TON_KHO") == []
    assert of_metric(found, "DOANH_THU_DAI_LY") == []
    assert [i.metric for i in used_in(found, "DOANH_THU_DAI_LY")] == ["DOANH_THU"]


def test_text_reads_as_the_definition() -> None:
    found = identities(AW)
    texts = {i.text(NAMES) for i in found}
    assert "Doanh thu = Doanh thu Internet + Doanh thu đại lý" in texts
    assert "Biên gộp Internet = (Lãi gộp Internet / Doanh thu Internet) \u00d7 100" in texts
    assert "Lãi gộp Internet = (Doanh thu Internet \u00d7 Biên gộp Internet) / 100" in texts


def test_scale_written_first_or_inside_the_numerator() -> None:
    for expression in ("100 * a / b", "a * 100 / b", "(a / b) * 100"):
        found = identities(
            [
                Definition("A", "A", "a"),
                Definition("B", "B", "b"),
                Definition("R", "R", expression),
            ]
        )
        assert Identity("R", "ratio", ("A", "B"), 100) in found, expression


def test_no_identity_across_populations() -> None:
    """A filtered metric is another population: Internet revenue of bikes times all orders is not
    a revenue of anything."""
    found = identities(
        [
            Definition("A", "A", "a", filters=[{"dimension": "nhom_hang", "value": "Bikes"}]),
            Definition("B", "B", "b"),
            Definition("R", "R", "a / b"),
            Definition("S", "S", "a + b"),
        ]
    )
    assert found == []


def test_an_expression_that_is_not_a_tree_is_left_alone() -> None:
    found = identities(
        [
            Definition("A", "A", "a"),
            Definition("B", "B", "b"),
            Definition("X", "X", "a - b"),
            Definition("Y", "Y", "a / (a + b)"),
            Definition("Z", "Z", "SUM(a) +"),
        ]
    )
    assert found == []


def test_contributions_add_up_to_the_change() -> None:
    found = identities(AW)
    revenue = next(i for i in found if i.metric == "DOANH_THU_INTERNET")
    now = {"SO_DON_INTERNET": 1200.0, "GIA_TRI_DON_TB_INTERNET": 550.0}
    then = {"SO_DON_INTERNET": 1000.0, "GIA_TRI_DON_TB_INTERNET": 600.0}
    parts = contributions(revenue, now, then)
    assert parts is not None
    change = value_of(revenue, now) - value_of(revenue, then)  # type: ignore[operator]
    assert change == pytest.approx(60_000)
    assert sum(p.contribution for p in parts) == pytest.approx(change)
    by = {p.part: p.contribution for p in parts}
    # More orders added revenue, a lower order value took some away.
    assert by["SO_DON_INTERNET"] == pytest.approx(115_000)
    assert by["GIA_TRI_DON_TB_INTERNET"] == pytest.approx(-55_000)


def test_ratio_and_scaled_product_add_up() -> None:
    found = identities(AW)
    margin = next(i for i in found if i.metric == "BIEN_GOP_INTERNET")
    gross = next(i for i in found if i.metric == "LAI_GOP_INTERNET" and i.kind == "product")
    now = {"LAI_GOP_INTERNET": 400.0, "DOANH_THU_INTERNET": 1000.0, "BIEN_GOP_INTERNET": 40.0}
    then = {"LAI_GOP_INTERNET": 300.0, "DOANH_THU_INTERNET": 900.0, "BIEN_GOP_INTERNET": 100 / 3}
    for identity in (margin, gross):
        parts = contributions(identity, now, then)
        assert parts is not None
        change = value_of(identity, now) - value_of(identity, then)  # type: ignore[operator]
        assert sum(p.contribution for p in parts) == pytest.approx(change)


def test_sum_and_undefined_values() -> None:
    found = identities(AW)
    total = next(i for i in found if i.metric == "DOANH_THU")
    parts = contributions(
        total,
        {"DOANH_THU_INTERNET": 10.0, "DOANH_THU_DAI_LY": 5.0},
        {"DOANH_THU_INTERNET": 4.0, "DOANH_THU_DAI_LY": 7.0},
    )
    assert [p.contribution for p in parts or []] == [6.0, -2.0]
    margin = next(i for i in found if i.metric == "BIEN_GOP_INTERNET")
    assert (
        contributions(
            margin,
            {"LAI_GOP_INTERNET": 1.0, "DOANH_THU_INTERNET": 0.0},
            {"LAI_GOP_INTERNET": 1.0, "DOANH_THU_INTERNET": 2.0},
        )
        is None
    )
    assert contributions(total, {"DOANH_THU_INTERNET": 1.0}, {}) is None
