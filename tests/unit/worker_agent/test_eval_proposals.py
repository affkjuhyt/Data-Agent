"""DA-05: eval cases proposed from certified metrics: intents from the metric's own data, answers
from the compiler, the model only words the question and a wording that loses what is asked is
replaced; every case a draft for a person."""

from __future__ import annotations

import datetime
from typing import Any

import pytest

from services.worker_agent import eval_proposals as ep
from services.worker_agent.llm import ModelUnavailable, Reply

pytestmark = [pytest.mark.unit, pytest.mark.req("DA-05")]

TOTAL = ep.Intent("total", "DOANH_THU", "Doanh thu", 2013)
MEMBER = ep.Intent("member", "DOANH_THU", "Doanh thu", 2013, 2, "khu_vuc", "Khu vực", "Europe")
TOP = ep.Intent("top", "DOANH_THU", "Doanh thu", 2013, None, "san_pham", "Sản phẩm")


def test_only_years_with_every_month_are_complete() -> None:
    months = [f"2012-{m:02d}" for m in range(1, 13)] + ["2013-01", "2013-02", "2011-12"]
    assert ep.complete_years(months) == [2012]


def test_a_quarter_is_its_three_months_and_a_year_its_twelve() -> None:
    assert MEMBER.period == ep.c.Period(datetime.date(2013, 4, 1), datetime.date(2013, 7, 1))
    q4 = ep.Intent("member", "X", "X", 2013, 4)
    assert q4.period.end == datetime.date(2014, 1, 1)
    assert TOTAL.period == ep.c.Period(datetime.date(2013, 1, 1), datetime.date(2014, 1, 1))


@pytest.mark.parametrize(
    ("intent", "question", "kept"),
    [
        (TOTAL, "Tổng doanh thu cả năm 2013 là bao nhiêu?", True),
        (TOTAL, "Doanh thu năm ngoái là bao nhiêu?", False),  # the year is gone
        (TOTAL, "DOANH_THU năm 2013", False),  # the code, not words
        (MEMBER, "Doanh thu ở Europe trong quý 2/2013?", True),
        (MEMBER, "Doanh thu châu Âu quý 2/2013?", False),  # the member translated
        (MEMBER, "Doanh thu ở Europe năm 2013?", False),  # the quarter is gone
        (MEMBER, "Doanh thu Khu vực = Europe quý 2/2013?", False),  # the request read back
        (TOP, "3 sản phẩm bán chạy nhất năm 2013 theo doanh thu", True),
        (TOP, "Sản phẩm bán chạy nhất năm 2013", False),  # one, not three
    ],
)
def test_a_wording_must_keep_what_the_case_asks(
    intent: ep.Intent, question: str, kept: bool
) -> None:
    assert ep.worded_right(intent, question) is kept


def test_a_case_is_in_the_eval_files_shape_and_a_draft() -> None:
    # The Query engine returns amounts as decimal strings: the gold is a number.
    case = ep.case_of(MEMBER, "Doanh thu Europe quý 2/2013", [["1234.5000"]], "ab" * 32)
    assert case["expected"] == {"kind": "data", "metric": "DOANH_THU", "values": [1234.5]}
    assert case["verification_status"] == "draft"
    assert case["as_of"] == "2013-06-30"
    assert case["id"] == MEMBER.id and case["id"].startswith("gen-doanh_thu-member-2013-q2-")
    by = ep.Intent("by", "DOANH_THU", "Doanh thu", 2013, None, "khu_vuc", "Khu vực")
    cut = ep.case_of(by, "q", [["Europe", "10.00"], ["Pacific", 20], ["Khác", None]], "ab" * 32)
    # A cut's answer is pairs, read in any order by the scorer; a member with no figure is left out.
    assert cut["expected"]["values"] == [["Europe", 10], ["Pacific", 20]]
    assert set(case) >= {
        "id",
        "question",
        "category",
        "expected",
        "as_of",
        "expected_action",
        "failure_category",
        "rubric",
        "verification_status",
    }


class Model:
    def __init__(self, question: str | None) -> None:
        self.question = question

    async def json_chat(self, role: str, system: str, user: str, output: Any, **_: Any) -> Any:
        if self.question is None:
            raise ModelUnavailable("down")
        assert "DOANH_THU" not in user  # the model is never given the code to copy
        return Reply(output(question=self.question), "planner", 5, 5)


async def test_the_model_words_the_question_and_a_wrong_wording_is_replaced() -> None:
    assert await ep.word(Model("Doanh thu ở Europe quý 2/2013 bao nhiêu?"), MEMBER) == (
        "Doanh thu ở Europe quý 2/2013 bao nhiêu?",
        True,
    )
    plain = ("Doanh thu của Khu vực Europe quý 2/2013", False)
    assert await ep.word(Model("Doanh thu châu Âu quý 2/2013?"), MEMBER) == plain
    assert await ep.word(Model(None), MEMBER) == plain
    assert await ep.word(None, MEMBER) == plain
