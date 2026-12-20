"""How an eval item is scored against the answer the QA handler gave (eval_runs._score)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from services.worker_agent.eval_runs import _score

pytestmark = [pytest.mark.unit]


def figure(value: str | None, *, derived: bool = False) -> dict[str, Any]:
    # As Figure.as_json stores it: the value is text, a derived figure's source is an expression.
    source = {"compute_run_id": "c-1", "expr": "F1 + F2"} if derived else {"query_run_id": "q-1"}
    return {"key": "F1", "value": value, "source": source}


def item(expected: dict[str, Any], tolerance: float | None = None) -> Any:
    return SimpleNamespace(expected=expected, category="value", tolerance=tolerance)


def answer(*figures: dict[str, Any], kind: str = "data", text: str = "") -> Any:
    return SimpleNamespace(kind=kind, figures=list(figures), text=text)


QUESTION = SimpleNamespace(status="answered")


def test_a_value_stored_as_text_is_scored_and_derived_figures_are_not_counted() -> None:
    got = answer(figure("2000.00"), figure("1000.00"), figure("3000.00", derived=True))
    understanding, value, behavior, passed, _, cause = _score(
        item({"kind": "data", "values": [2000, 1000]}), got, QUESTION
    )
    assert (understanding, value, behavior, passed, cause) == (True, True, True, True, None)


def test_a_wrong_value_fails_and_a_tolerance_lets_a_close_one_pass() -> None:
    got = answer(figure("1.84"))
    assert _score(item({"values": [1.80]}), got, QUESTION)[3] is False
    assert _score(item({"values": [1.80]}, tolerance=0.05), got, QUESTION)[3] is True


def test_a_masked_figure_is_not_a_value() -> None:
    assert _score(item({"values": [5]}), answer(figure(None)), QUESTION)[1] is False


def test_an_item_written_for_the_proposals_path_is_scored_the_same_way() -> None:
    # The proposals' keys too: behavior, metric, value within 0.5 % without an item tolerance.
    refused = answer(kind="refusal")
    assert _score(item({"behavior": "refuse"}), refused, QUESTION)[3] is True
    assert _score(item({"behavior": "refuse"}), answer(figure("1")), QUESTION)[3] is False
    assert _score(item({"behavior": "clarify"}), refused, QUESTION)[3] is False
    near = answer(figure("3010"))
    assert _score(item({"metric": "DU_NO", "value": 3000}), near, QUESTION, "DU_NO")[3] is True
    assert _score(item({"metric": "DU_NO", "value": 3000}), near, QUESTION, "NPL")[3] is False
    assert _score(item({"value": 3000}), answer(figure("3020")), QUESTION)[3] is False


def test_an_item_that_should_ask_back_names_what_it_got() -> None:
    # A turn that did not answer is not an answer: "answered instead" sent reviewers looking
    # for an answer that was never given.
    assert _score(item({"behavior": "clarify"}), answer(kind="refusal"), QUESTION)[5] == (
        "expected to clarify, got refusal"
    )
    assert _score(item({"behavior": "refuse"}), answer(figure("1")), QUESTION)[5] == (
        "expected to refuse, answered instead"
    )


def test_an_expected_member_is_said_in_the_answer_not_read_as_a_number() -> None:
    # DS-TLC (02/12): "Midtown Center" as an expected value ended the whole run with ValueError.
    expected = {"values": ["Midtown Center", 52000]}
    said = answer(figure("52010"), text="Khu đón nhiều nhất là Midtown Center với 52.010 chuyến.")
    assert _score(item(expected), said, QUESTION)[3] is True
    other = answer(figure("52010"), text="Khu đón nhiều nhất là JFK Airport.")
    assert _score(item(expected), other, QUESTION)[3] is False
    # Only the member expected: the revenue said with it is no extra answer (02/12/2026).
    alone = {"values": ["Midtown Center"]}
    with_figure = answer(figure("3937631.41"), text="Midtown Center đạt 3.937.631,41 USD.")
    assert _score(item(alone), with_figure, QUESTION)[3] is True


def test_no_data_said_without_a_number_is_not_answering_with_one() -> None:
    # The user's decision of 02/12/2026: a period outside the data is answered by saying there is
    # no data and what can be asked instead, or by asking back; never with a figure.
    no_data = answer(text="Không có dữ liệu năm 2009; dữ liệu có từ 12/2010. Bạn muốn xem 2011?")
    assert _score(item({"behavior": "refuse"}), no_data, QUESTION)[3] is True
    assert _score(item({"behavior": "refuse"}), answer(kind="clarification"), QUESTION)[3] is True
    assert _score(item({"behavior": "refuse"}), answer(figure("532750")), QUESTION)[3] is False
    # A derived figure is a number too only when the answer shows one read from the data.
    assert _score(item({"behavior": "refuse"}), answer(figure("1", derived=True)), QUESTION)[3]


def test_a_question_with_two_readings_may_be_answered_with_both() -> None:
    both = item({"behavior": "clarify", "or_values": [6765410.971, -491870.0066]})
    assert _score(both, answer(figure("-491870.01"), figure("6765410.97")), QUESTION)[3] is True
    assert _score(both, answer(figure("6765410.97")), QUESTION)[3] is False
    assert _score(both, answer(kind="clarification"), QUESTION)[3] is True
    assert _score(item({"behavior": "clarify"}), answer(figure("6765410.97")), QUESTION)[3] is False


def cut(value: str, **dims: str) -> dict[str, Any]:
    return {**figure(value), "dimensions": dims}


def test_a_breakdown_is_scored_member_by_member_in_any_order() -> None:
    # DS-TLC (02/12/2026): "Số chuyến taxi vàng theo quận đón" was answered right and failed, its
    # [member, number] pairs read as text the answer had to contain.
    want = item({"values": [["Manhattan", 8556749], ["Queens", 837882], ["Unknown", 31588]]})
    got = answer(
        cut("31588.000000", **{"Quận đón khách": "Unknown"}),
        cut("8556749.000000", **{"Quận đón khách": "Manhattan"}),
        cut("837882.000000", **{"Quận đón khách": "Queens"}),
    )
    assert _score(want, got, QUESTION)[3] is True
    swapped = answer(
        cut("837882", **{"Quận": "Manhattan"}),
        cut("8556749", **{"Quận": "Queens"}),
        cut("31588", **{"Quận": "Unknown"}),
    )
    assert _score(want, swapped, QUESTION)[3] is False
    assert _score(want, answer(*got.figures[:2]), QUESTION)[3] is False
    # A period's member is its label; the figure may carry the period's first day.
    months = item({"values": [["2024-01", 2964617], ["2024-02", 3007533]]})
    by_month = answer(cut("3007533", Tháng="2024-02-01"), cut("2964617", Tháng="2024-01-01"))
    assert _score(months, by_month, QUESTION)[3] is True
    # Cut by nothing, a period said in the figure's label: "Số chuyến taxi xanh Q1/2023" beside
    # "Q1/2024", the text saying "cùng kỳ năm trước" (re5, 10/12/2026).
    years = item({"values": [["2024", 167580], ["2023", 205059]]})
    labelled = answer(
        {**figure("167580"), "label": "Số chuyến taxi xanh Q1/2024"},
        {**figure("205059"), "label": "Số chuyến taxi xanh Q1/2023"},
        text="Quý 1/2024 giảm so với cùng kỳ năm trước.",
    )
    assert _score(years, labelled, QUESTION)[3] is True
    swapped_years = answer(
        {**figure("205059"), "label": "Số chuyến taxi xanh Q1/2024"},
        {**figure("167580"), "label": "Số chuyến taxi xanh Q1/2023"},
    )
    assert _score(years, swapped_years, QUESTION)[3] is False


def test_a_breakdown_may_be_shown_in_any_order_and_a_ranking_may_not() -> None:
    # "Doanh thu Internet theo khu vực" (02/12/2026): sorted by value, failed against the gold's
    # order by name.
    regions = item({"values": [5464395.45, 6547711.51, 4339443.38]})
    by_value = answer(figure("6547711.51"), figure("5464395.45"), figure("4339443.38"))
    assert _score(regions, by_value, QUESTION)[3] is True
    assert _score(regions, answer(figure("6547711.51"), figure("5464395.45")), QUESTION)[3] is False
    twice = answer(figure("6547711.51"), figure("6547711.51"), figure("4339443.38"))
    assert _score(regions, twice, QUESTION)[3] is False
    ranked = item({"values": [2.0, 1.0], "text_contains": ["A", "B"]})
    assert _score(ranked, answer(figure("1"), figure("2"), text="A B"), QUESTION)[3] is False
    assert _score(ranked, answer(figure("2"), figure("1"), text="A B"), QUESTION)[3] is True
    ordered = item({"values": [2.0, 1.0], "ordered": True})
    assert _score(ordered, answer(figure("1"), figure("2")), QUESTION)[3] is False


def test_a_name_may_be_said_in_the_askers_language() -> None:
    # "2 quốc gia … thấp nhất": "Canada và Pháp", against the gold's "France" (02/12/2026).
    ranked = item({"values": [1.0, 2.0], "text_contains": ["Canada", ["France", "Pháp"]]})
    said = answer(figure("1"), figure("2"), text="Hai quốc gia thấp nhất là Canada và Pháp.")
    assert _score(ranked, said, QUESTION)[3] is True
    assert _score(ranked, answer(figure("1"), figure("2"), text="Canada"), QUESTION)[3] is False


def test_a_rankings_names_may_be_in_its_table() -> None:
    # "3 đại lý có doanh thu đại lý cao nhất" (02/12/2026): the names in the table under the text.
    ranked = item({"values": [2.0, 1.0], "text_contains": ["Roadway", "Field Trip"]})
    got = answer(figure("2"), figure("1"), text="Ba đại lý cao nhất là:")
    got.blocks = [
        {"type": "table", "rows": [{"Đại lý": "Roadway", "v": "2"}, {"Đại lý": "Field Trip"}]}
    ]
    assert _score(ranked, got, QUESTION)[3] is True
    got.blocks = []
    assert _score(ranked, got, QUESTION)[3] is False


def test_a_refusal_or_clarify_kind_is_scored_as_its_behaviour() -> None:
    # DS-TLC (02/12/2026): "kind: clarify" against the answer's "clarification" failed every
    # question asked back; "kind: refusal" failed a question back (Uber and Lyft).
    asked = answer(kind="clarification")
    assert _score(item({"kind": "clarify"}), asked, QUESTION)[3] is True
    assert _score(item({"kind": "refusal"}), asked, QUESTION)[3] is True
    assert _score(item({"kind": "refusal"}), answer(kind="refusal"), QUESTION)[:4] == (
        True,
        True,
        True,
        True,
    )
    assert _score(item({"kind": "refusal"}), answer(figure("10")), QUESTION)[3] is False
    assert _score(item({"kind": "clarify"}), answer(figure("10")), QUESTION)[3] is False


def test_a_member_is_matched_as_the_answer_writes_it() -> None:
    # DS-TLC (20/12/2026): right answers failed on how a member was written.
    calls = item({"values": [["Street-hail", 153549], [None, 8455], ["Dispatch", 5576]]})
    got = answer(
        cut("5576", **{"Kiểu gọi xe": "Dispatch"}),
        cut("153549", **{"Kiểu gọi xe": "Street-hail"}),
        cut("8455", **{"Kiểu gọi xe": "(trống)"}),
    )
    assert _score(calls, got, QUESTION)[3] is True
    months = item({"values": [["2024-01", 2964617], ["2024-02", 3007533]]})
    labelled = answer(
        {**figure("2964617"), "label": "Tháng 1/2024"},
        {**figure("3007533"), "label": "Tháng 2/2024"},
    )
    assert _score(months, labelled, QUESTION)[3] is True
    # Tháng 1/2024 does not stand for 2024-11.
    november = item({"values": [["2024-11", 2964617]]})
    assert _score(november, answer(labelled.figures[0]), QUESTION)[3] is False
    day = item({"values": ["2024-03-09"]})
    assert _score(day, answer(figure("140493"), text="Ngày 09/03/2024 nhiều nhất"), QUESTION)[3]
    assert not _score(day, answer(figure("140493"), text="Ngày 10/03/2024"), QUESTION)[3]


def test_one_value_may_be_shown_with_what_it_was_computed_from() -> None:
    share = item({"values": ["75.9636796623922513"]})
    got = answer(figure("75.963680"), figure("9554757"), figure("7258145"))
    assert _score(share, got, QUESTION)[3] is True
    assert _score(share, answer(figure("9554757"), figure("7258145")), QUESTION)[3] is False
