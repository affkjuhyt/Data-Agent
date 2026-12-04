"""The language packs (GEN-31): a question asked in English is read as its Vietnamese twin is,
once the Data Space's vocabulary has the English words for its own metrics and values (synonyms,
as a steward adds them). What the packs own is everything else: the period, the grain, the
comparison, the analysis, the ranking, the cut, the knowledge mode."""

from __future__ import annotations

import datetime
import uuid

import pytest

from libs.language import norm
from services.worker_agent.understand.analysis import find_analysis
from services.worker_agent.understand.comparison import find_comparison
from services.worker_agent.understand.grain import find_grain
from services.worker_agent.understand.resolver import (
    DimensionEntry,
    MetricEntry,
    ValueEntry,
    Vocabulary,
    quantity_words,
    understand,
)
from services.worker_agent.understand.text import find_knowledge_hint, find_period

pytestmark = [pytest.mark.unit]

TODAY = datetime.date(2026, 10, 12)
REVENUE = MetricEntry(uuid.uuid4(), "DOANH_THU", "Doanh thu", certified=True)
REGION = DimensionEntry(uuid.uuid4(), "khu_vuc", "Khu vực")
PRODUCT = DimensionEntry(uuid.uuid4(), "san_pham", "Sản phẩm")
VOCAB = Vocabulary(
    metrics=[REVENUE],
    dimensions=[REGION, PRODUCT],
    values=[ValueEntry("khu_vuc", "EU", "Châu Âu")],
    synonyms={
        "revenue": ("metric", str(REVENUE.metric_id)),
        "region": ("dimension", str(REGION.dimension_id)),
        "product": ("dimension", str(PRODUCT.dimension_id)),
        "products": ("dimension", str(PRODUCT.dimension_id)),
        "europe": ("value", "khu_vuc", "EU"),
    },
)


def reading(question: str) -> tuple[object, ...]:
    """What the rule pass and the readers before it take from a question."""
    # In the order questions.py reads them, each taking its words out.
    asked = question
    readers = []
    for read in (find_comparison, find_grain, find_analysis):
        found = read(asked)
        readers.append(found)
        if found is not None:
            asked = found.rest
    u = understand(asked, VOCAB, today=TODAY)
    period = (u.period.start, u.period.end) if u.period else None
    return (
        u.decision,
        u.metric.code if u.metric else None,
        tuple(u.group_by),
        tuple(sorted((k, tuple(v)) for k, v in u.filters.items())),
        period,
        u.top_n,
        u.top_desc,
        tuple(
            getattr(f, "compare_to", None) or getattr(f, "grain", None) or getattr(f, "kind", None)
            for f in readers
        ),
    )


@pytest.mark.parametrize(
    ("vi", "en"),
    [
        ("Doanh thu tháng 9/2026", "Revenue in September 2026"),
        ("Doanh thu quý 3 năm 2026 theo khu vực", "Revenue in Q3 2026 by region"),
        ("Doanh thu năm 2025 ở Châu Âu", "Revenue in 2025 in Europe"),
        ("Doanh thu tháng trước", "Revenue last month"),
        ("Doanh thu quý trước", "Revenue last quarter"),
        ("Doanh thu năm ngoái theo sản phẩm", "Revenue last year by product"),
        ("Doanh thu tuần này", "Revenue this week"),
        ("Doanh thu hôm nay", "Revenue today"),
        ("Doanh thu năm 2026 theo tháng", "Monthly revenue in 2026"),
        ("Doanh thu năm 2026 theo quý", "Revenue by quarter in 2026"),
        ("Doanh thu tháng 9/2026 so với tháng trước", "Revenue in September 2026 vs last month"),
        ("Doanh thu quý 3 năm 2026 so với cùng kỳ năm trước", "Revenue in Q3 2026 year over year"),
        ("Doanh thu luỹ kế từ đầu năm đến nay", "Revenue year to date"),
        ("Doanh thu luỹ kế theo tháng năm 2026", "Cumulative revenue by month in 2026"),
        ("Tỷ trọng doanh thu theo khu vực năm 2025", "Revenue share of total by region in 2025"),
        ("Top 5 sản phẩm doanh thu cao nhất năm 2025", "Top 5 products by revenue in 2025"),
        ("Khu vực doanh thu thấp nhất năm 2025", "Region with the lowest revenue in 2025"),
        ("Doanh thu năm tài chính 2026", "Revenue in fiscal year 2026"),
    ],
)
def test_an_english_question_reads_as_its_vietnamese_twin(vi: str, en: str) -> None:
    assert reading(en) == reading(vi)
    assert reading(vi)[0] == "proceed"


def test_iso_periods_read_in_any_language() -> None:
    for text, start, end in (
        ("doanh thu 2026-09-30", datetime.date(2026, 9, 30), datetime.date(2026, 10, 1)),
        ("revenue 2026-09", datetime.date(2026, 9, 1), datetime.date(2026, 10, 1)),
        ("revenue 2026-Q3", datetime.date(2026, 7, 1), datetime.date(2026, 10, 1)),
    ):
        found = find_period(text, TODAY)
        assert found is not None and (found.start, found.end) == (start, end), text


def test_a_quarter_is_read_with_its_year_after_a_slash_or_a_dash() -> None:
    # "Lãi gộp Internet của khu vực Europe Q2/2012" was read as the second quarter of 2026.
    for written in ("Q2/2012", "Q2-2012", "Q2 2012"):
        found = find_period(f"Doanh thu {written}", TODAY)
        assert found is not None and (found.start, found.end) == (
            datetime.date(2012, 4, 1),
            datetime.date(2012, 7, 1),
        ), written


def test_may_alone_is_not_a_month() -> None:
    # "may" is a verb: only with its year, or as a day, is it the month.
    assert find_period("what may revenue be", TODAY) is None
    found = find_period("revenue in May 2026", TODAY)
    assert found is not None and found.start == datetime.date(2026, 5, 1)


def test_knowledge_modes_in_english() -> None:
    filed = find_knowledge_hint("Revenue for Q3 2026 as filed")
    assert filed is not None and filed.mode == "period_close"
    current = find_knowledge_hint("Revenue for Q3 2026 on current data")
    assert current is not None and current.mode == "latest"


def test_a_share_in_a_metric_name_is_not_an_analysis() -> None:
    assert find_analysis("market share by region") is None


def test_one_normal_form() -> None:
    # The api's phrase_norm and the worker's question text meet (punctuation to spaces).
    assert norm("Doanh-thu (thuần)") == norm("doanh thu thuan") == "doanh thu thuan"
    assert norm("Tỷ lệ % 9/2026") == "ty le % 9/2026"


def test_a_figure_reads_in_the_organisations_locale() -> None:
    import decimal

    from libs.language import number

    value = decimal.Decimal("1234567.891")
    assert number(value, 2) == "1.234.567,89"  # vi-VN, the default
    assert number(value, 2, "en-US") == "1,234,567.89"
    # CLDR's marks (Babel): French groups with a narrow no-break space, Swiss German with an
    # apostrophe and a decimal point, Romanian with a dot and a comma.
    assert number(value, 0, "fr-FR") == "1\u202f234\u202f568"
    assert number(value, 2, "de-CH") == "1\u2019234\u2019567.89"
    assert number(value, 2, "ro-RO") == "1.234.567,89"
    assert number(decimal.Decimal("-2.5"), 0, "en-US") == "-3"


def test_a_locale_babel_does_not_know_writes_the_plain_marks() -> None:
    from libs.language import marks

    assert marks("xx-YY") == (",", ".")
    assert marks("vi-VN") == (".", ",")


def test_labels_refusals_and_numbers_follow_the_locale_of_the_work() -> None:
    import decimal

    from libs.contracts.v1 import ErrorCode, Refusal
    from libs.language import number, use_locale

    today = datetime.date(2026, 10, 12)
    with use_locale("en-US"):
        found = find_period("doanh thu tháng 9/2026", today)
        assert found is not None and found.label == "September 2026"
        quarter = find_period("revenue in Q3 2026", today)
        assert quarter is not None and quarter.label == "Q3 2026"
        assert Refusal.of(ErrorCode.ACCESS_DENIED).message.startswith("You do not have access")
        assert number(decimal.Decimal("1234.5"), 1) == "1,234.5"
    # Outside it, the organisation default: Vietnamese.
    found = find_period("revenue in September 2026", today)
    assert found is not None and found.label == "tháng 9/2026"
    assert Refusal.of(ErrorCode.ACCESS_DENIED).message.startswith("Bạn không có quyền")
    assert number(decimal.Decimal("1234.5"), 1) == "1.234,5"


STOCK = MetricEntry(uuid.uuid4(), "TON_KHO", "Tồn kho", certified=True)
OIL = MetricEntry(uuid.uuid4(), "GIA_DAU", "Giá dầu", certified=True)
STOCK_VOCAB = Vocabulary(metrics=[STOCK, OIL], dimensions=[])


def test_the_end_of_a_period_is_part_of_the_period() -> None:
    # 16/11/2026: "cuối" was left over, read as a quantity no metric names (RES-04), and both
    # DS-AW stock questions were refused on the agentic path.
    found = find_period("Tồn kho cuối tháng 12/2013", TODAY)
    assert found is not None and found.span == "cuoi thang 12/2013"
    assert (found.start, found.end) == (datetime.date(2013, 12, 1), datetime.date(2014, 1, 1))
    words = quantity_words("Giá trị tồn kho cuối tháng 6/2014", STOCK_VOCAB, today=TODAY)
    assert "cuoi" not in words
    assert quantity_words("Tồn kho cuối năm 2013", STOCK_VOCAB, today=TODAY) == ["ton", "kho"]


def test_the_start_of_a_period_does_not_swallow_oil() -> None:
    # Folded, "đầu" (start) is "dầu" (oil): it is never taken into the period.
    found = find_period("Giá dầu tháng 12/2013", TODAY)
    assert found is not None and found.span == "thang 12/2013"
    assert quantity_words("Giá dầu tháng 12/2013", STOCK_VOCAB, today=TODAY) == ["gia", "dau"]


def test_a_member_filtered_on_and_a_compared_period_name_no_quantity() -> None:
    # F0 (17/11/2026): DS-AW has no value index, so "Bikes" was left as a quantity and twelve
    # right readings were refused, with "cùng kỳ" and "từ đầu năm đến hết" alike.
    group = DimensionEntry(uuid.uuid4(), "nhom_hang", "Nhóm hàng")
    vocab = Vocabulary(metrics=[STOCK, OIL], dimensions=[group])
    asked = "Tồn kho nhóm hàng Bikes cuối tháng 12/2013"
    assert quantity_words(asked, vocab, today=TODAY) == ["ton", "kho", "nhom", "hang", "bikes"]
    filtered = quantity_words(asked, vocab, today=TODAY, filters={"nhom_hang": ["Bikes"]})
    assert filtered == ["ton", "kho"]
    # A made-up cut is no cut: its member stays a word to be named.
    made_up = quantity_words(asked, vocab, today=TODAY, filters={"loai_xe": ["Bikes"]})
    assert "bikes" in made_up
    assert quantity_words("Tồn kho tháng 6/2013 so với cùng kỳ năm trước", vocab, today=TODAY) == [
        "ton",
        "kho",
    ]
    assert quantity_words("Tồn kho luỹ kế từ đầu năm đến hết tháng 6/2013", vocab, today=TODAY) == [
        "ton",
        "kho",
    ]
    # "đầu" folds to "dầu" (oil): only the whole phrase goes.
    assert quantity_words("Giá dầu năm trước", vocab, today=TODAY) == ["gia", "dau"]


def test_a_model_written_range_ending_on_a_month_end_includes_that_day() -> None:
    # 17/11/2026: "2013-01-01/2013-12-31" read end-exclusive lost 31 December's sales.
    from services.worker_agent.understand.packs.base import iso_answer

    for written, end in (
        ("2013-01-01/2013-12-31", datetime.date(2014, 1, 1)),
        ("2013-02-01/2013-02-28", datetime.date(2013, 3, 1)),
        ("2013-01-01/2014-01-01", datetime.date(2014, 1, 1)),
        ("2013-08-05/2013-08-20", datetime.date(2013, 8, 20)),
    ):
        found = iso_answer(written)
        assert found is not None and found.end == end, written


@pytest.mark.parametrize(
    ("question", "start", "end"),
    [
        ("Doanh thu luỹ kế từ đầu năm đến hết tháng 6/2013", (2013, 1, 1), (2013, 7, 1)),
        ("Doanh thu luỹ kế đến hết quý 3/2013", (2013, 1, 1), (2013, 10, 1)),
        ("Doanh thu từ đầu quý đến hết tháng 8/2013", (2013, 7, 1), (2013, 9, 1)),
        ("Doanh thu đại lý 6 tháng đầu năm 2013", (2013, 1, 1), (2013, 7, 1)),
        ("Doanh thu 3 tháng cuối năm 2012", (2012, 10, 1), (2013, 1, 1)),
        ("Doanh thu nửa cuối năm 2012", (2012, 7, 1), (2013, 1, 1)),
    ],
)
def test_a_span_to_a_period_is_read_as_one_period(
    question: str, start: tuple[int, int, int], end: tuple[int, int, int]
) -> None:
    found = find_period(question, TODAY)
    assert found is not None
    assert (found.start, found.end) == (datetime.date(*start), datetime.date(*end))
