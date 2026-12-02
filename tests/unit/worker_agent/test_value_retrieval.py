"""Semantic value retrieval: a keyword maps to the value the column stores (DeepEye-SQL §3.4)."""

from __future__ import annotations

import pytest

from services.worker_agent.understand.resolver import ValueEntry
from services.worker_agent.understand.value_retrieval import (
    FUZZY_AT,
    IndexDimension,
    ValueHit,
    dimension_column,
    index_entries,
    index_writes,
    matchable,
    profile_supplements,
    sem_value_retrieval,
    similarity,
    value_targets,
)

pytestmark = [pytest.mark.unit]


def test_a_keyword_resolves_to_the_stored_code() -> None:
    hits = sem_value_retrieval(
        "doanh thu Hải Phòng tháng trước",
        [ValueEntry("tinh", "HP01", "Hải Phòng")],
    )
    assert hits == [ValueHit("tinh", "HP01", "Hải Phòng", 1.0, "hai phong")]


def test_a_word_the_index_does_not_hold_is_not_invented() -> None:
    hits = sem_value_retrieval(
        "doanh thu Cần Thơ",
        [ValueEntry("tinh", "HP01", "Hải Phòng")],
    )
    assert hits == []


def test_the_longer_value_wins() -> None:
    hits = sem_value_retrieval(
        "biên lợi nhuận nhóm thời trang",
        [
            ValueEntry("nhom_hang", "TT", "Thời trang"),
            ValueEntry("nhom_hang", "T", "trang"),
        ],
    )
    assert [hit.value_code for hit in hits] == ["TT"]


BRANCHES = [
    ValueEntry("chi_nhanh", "TP. Hồ Chí Minh", "TP. Hồ Chí Minh"),
    ValueEntry("chi_nhanh", "Hà Nội", "Hà Nội"),
    ValueEntry("chi_nhanh", "Đà Nẵng", "Đà Nẵng"),
]


def test_a_value_said_in_part_is_found_by_its_trigrams() -> None:
    # R1-05: "Hồ Chí Minh" is "TP. Hồ Chí Minh" (similarity 0.80, the 01 §3.4 bar).
    [hit] = sem_value_retrieval("doanh thu Hồ Chí Minh tháng 9", BRANCHES)
    assert (hit.dimension_code, hit.value_code, hit.span) == (
        "chi_nhanh",
        "TP. Hồ Chí Minh",
        "ho chi minh",
    )
    assert FUZZY_AT <= hit.score < 1.0


def test_an_exact_value_and_a_near_one_are_both_found() -> None:
    hits = sem_value_retrieval("Hà Nội so với Hồ Chí Minh", BRANCHES)
    assert {(h.value_code, h.score == 1.0) for h in hits} == {
        ("Hà Nội", True),
        ("TP. Hồ Chí Minh", False),
    }


def test_a_typo_of_a_short_label_is_not_guessed() -> None:
    assert sem_value_retrieval("doanh thu Đà Nẵg", BRANCHES) == []
    assert sem_value_retrieval("doanh thu Hải Phòng", BRANCHES) == []


def test_a_near_match_never_picks_between_two_values() -> None:
    twins = [
        ValueEntry("kho", "K1", "Kho Hà Nội Một"),
        ValueEntry("kho", "K2", "Kho Hà Nội Hai"),
    ]
    assert sem_value_retrieval("tồn kho hà nội", twins) == []


def test_similarity_counts_trigrams_as_pg_trgm() -> None:
    assert similarity("ho chi minh", "tp ho chi minh") == pytest.approx(0.8)
    assert similarity("abc", "abc") == 1.0 and similarity("", "") == 0.0


def test_profile_values_become_index_entries() -> None:
    entries = index_entries(
        [
            {"value": "Hà Nội", "count": 40},
            {"value": "2026-09-30", "count": 10},
            {"value": "2026-09-30 08:15:00", "count": 2},
            {"value": "08:15", "count": 2},
            {"value": "100", "count": 3},
            {"value": "***", "count": 1},
            {"value": "-", "count": 1},
            "not-a-row",
        ]
    )
    assert [(entry.value_code, entry.label_norm, entry.row_count) for entry in entries] == [
        ("Hà Nội", "ha noi", 40),
        ("100", "100", 3),
    ]


def test_a_code_of_one_letter_and_a_number_are_members() -> None:
    # DS-AW 02/12: dim_customer.gender holds F / M and dim_date.fiscal_year 2011..2014; none of
    # them reached the index, so the agent saw no member of Giới tính nor Năm tài chính.
    gender = index_entries([{"value": "M", "count": 9351}, {"value": "F", "count": 9133}])
    years = index_entries([{"value": "2013", "count": 365}])
    assert [e.value_code for e in gender] == ["M", "F"]
    assert [e.value_code for e in years] == ["2013"]
    assert profile_supplements([], [("gioi_tinh", [{"value": "F", "count": 1}])]) == [
        ("gioi_tinh", "F", "F")
    ]


def test_a_member_too_short_or_a_bare_number_is_not_read_in_the_question() -> None:
    values = [
        ValueEntry("gioi_tinh", "F", "F"),
        ValueEntry("nam_tai_chinh", "2013", "2013"),
        ValueEntry("nhom_hang", "Bikes", "Bikes"),
    ]
    assert not matchable("F") and not matchable("2013") and matchable("Bikes")
    assert value_targets(values) == [("bikes", ("value", "nhom_hang", "Bikes"), 1.0)]
    hits = sem_value_retrieval("Doanh thu Bikes năm 2013 của khách hàng F", values)
    assert [(h.dimension_code, h.value_code) for h in hits] == [("nhom_hang", "Bikes")]


def test_a_dimension_expression_names_its_column() -> None:
    assert dimension_column("branch") == "branch"
    assert dimension_column('"branch"') == "branch"
    assert dimension_column("SUM(qty_on_hand)") is None


def test_empty_value_index_is_filled_from_column_profiles() -> None:
    # RES-03: DS-AW has no value_index rows; column profiles still hold "Bikes".
    added = profile_supplements(
        [],
        [
            (
                "nhom_hang",
                [
                    {"value": "Bikes", "count": 120},
                    {"value": "Components", "count": 80},
                    {"value": "***", "count": 3},
                ],
            )
        ],
    )
    assert added == [
        ("nhom_hang", "Bikes", "Bikes"),
        ("nhom_hang", "Components", "Components"),
    ]
    assert profile_supplements(
        [("nhom_hang", "Bikes")],
        [("nhom_hang", [{"value": "Bikes", "count": 1}, {"value": "Accessories", "count": 2}])],
    ) == [("nhom_hang", "Accessories", "Accessories")]


def test_a_profile_fills_only_the_dimension_on_that_column() -> None:
    writes = index_writes(
        [
            (
                "sales",
                "branch",
                [{"value": "Hà Nội", "count": 40}, {"value": "2026-09-30", "count": 6}],
            )
        ],
        [
            IndexDimension("chi_nhanh", "space", "sales", "branch", True, False),
            IndexDimension("ngay_ban", "space", "sales", "sold_on", True, True),
            IndexDimension("kho", "space", "stock", "branch", True, False),
            IndexDimension("doanh_thu", "space", "sales", "SUM(net_revenue)", True, False),
        ],
    )
    assert [(write.dimension_id, write.entry.value_code) for write in writes] == [
        ("chi_nhanh", "Hà Nội")
    ]
