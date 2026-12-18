"""AGC-09..11: the planner sees where a metric has data and what its description says, an empty
period is planned around, and a check compose cannot pass goes back to the replanner once."""

from __future__ import annotations

import asyncio
import datetime
import types
import uuid

import pytest

from libs import clock
from libs.contracts.v1.errors import ErrorCode
from services.worker_agent.agentic import engine
from services.worker_agent.agentic import plan as p
from services.worker_agent.agentic.workspace import Workspace
from services.worker_agent.semantic import compiler as c
from services.worker_agent.semantic import coverage

from .turn_modules import turn

pytestmark = pytest.mark.unit

D = datetime.date

# AdventureWorks' actual finance by month at the end of its data: December 2013 holds 27 adjusting
# entries against some 1,150 rows in a whole month.
FINANCE = [
    ("2012-07", 40_000_000.0),
    ("2012-08", 41_000_000.0),
    ("2012-09", 42_000_000.0),
    ("2013-07", 48_000_000.0),
    ("2013-08", 49_800_000.0),
    ("2013-09", 39_713_837.0),
    ("2013-10", 50_198_548.0),
    ("2013-11", 50_992_903.0),
    ("2013-12", -3_102.0),
]


def test_a_last_period_that_is_a_sliver_of_the_ones_before_is_cut_off() -> None:
    cov = coverage.from_rows(FINANCE, "month")
    assert cov.first == D(2012, 7, 1) and cov.last == D(2013, 12, 1)
    assert cov.partial_last and cov.last_complete == D(2013, 11, 1)
    # A month that falls but stays of the same order is a month, not a cut-off one.
    assert not coverage.from_rows([*FINANCE[:-1], ("2013-12", 30_000_000.0)], "month").partial_last
    # Too little history to tell.
    assert not coverage.from_rows(FINANCE[-2:], "month").partial_last
    # A null figure is no period with data; a quarter label is read as its first month.
    cov = coverage.from_rows([("2013-Q3", 5), ("2013-Q4", None)], "quarter")
    assert cov.periods == ((D(2013, 7, 1), 5.0),)


def test_the_planner_is_told_an_asked_quarter_the_data_never_reaches() -> None:
    cov = coverage.from_rows(FINANCE, "month")
    text = coverage.describe(cov, "Số tài chính thực tế", c.Period(D(2026, 10, 1), D(2027, 1, 1)))
    assert "từ 2012-07 đến 2013-12" in text
    assert "kỳ đầy đủ cuối là 2013-11" in text
    assert "nằm sau dữ liệu của Số tài chính thực tế" in text and "ở kỳ đó" in text
    # No other period is read in its place (02/12/2026): it is proposed, and asked back.
    assert "không đọc kỳ khác thay thế" in text and "hỏi lại" in text
    # Q4 2013 holds the cut-off December: the latest whole quarter is Q3 2013, and Q3 2012 is
    # whole to compare with.
    assert '"2013-Q3"' in text and '"2012-Q3"' in text and "period=" not in text
    asked_month = coverage.suggest(cov, c.Period(D(2026, 10, 1), D(2026, 11, 1)))
    assert asked_month is not None and coverage.iso(asked_month[0]) == "2013-11"
    assert asked_month[1] is None  # no November 2012 in the data
    inside = coverage.describe(cov, "X", c.Period(D(2013, 10, 1), D(2014, 1, 1)))
    assert "nằm sau" not in inside and "không có dữ liệu" not in inside
    # The cut-off month itself, when asked, is read and said to be partial (DS-AW aw: January
    # 2014 was answered with December 2013's figure, 02/12/2026).
    assert "Hỏi đúng kỳ đó thì vẫn đọc nó" in inside


def _state(ws: Workspace) -> engine.State:
    return engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(  # type: ignore[arg-type]
            ws=ws,
            question="Số tài chính thực tế theo tháng quý 4/2026",
            today=D(2026, 11, 4),
            layer=types.SimpleNamespace(
                vocabulary=types.SimpleNamespace(
                    metrics=[], synonyms={}, dimensions=[], values=[], calendar=clock.DEFAULT
                )
            ),
        ),
        plan=p.Plan(
            goal="g",
            steps=[p.PlanStep(id="s1", tool="query_metric", instruction="x", status="done")],
        ),
    )


def test_an_empty_answer_goes_back_to_the_replanner_with_its_reason() -> None:
    ws = Workspace()
    ws.add(title="t", columns=["Kỳ", "Số"], rows=[["2026-Q4", 0]], trust="certified")
    state = _state(ws)
    route = engine.GRAPH.edges["compose"]
    for retry in range(1, turn.MAX_GATE_RETRIES + 1):
        asyncio.run(turn.compose(state))
        assert state.refused is None and state.gate_retries == retry
        assert state.feedback is not None and "data_coverage" in state.feedback
        assert route(state) == "replan"
        state.feedback = None
    asyncio.run(turn.compose(state))
    # Then the turn refuses with the gate's reason and code; no other path answers (25/11/2026).
    assert state.refused and state.refusal_code == ErrorCode.NO_DATA_FOR_PERIOD
    assert route(state) == "persist"


def test_the_catalogue_carries_unit_how_it_adds_up_cuts_and_description() -> None:
    account = types.SimpleNamespace(
        dimension_id=uuid.uuid4(), code="loai_tai_khoan", name="Loại tài khoản", is_time=False
    )
    day = types.SimpleNamespace(dimension_id=uuid.uuid4(), code="ngay", name="Ngày", is_time=True)
    metric_id = uuid.uuid4()
    version = types.SimpleNamespace(
        unit="USD",
        period_semantics="sum_over_period",
        allowed_dimension_ids=frozenset({account.dimension_id, day.dimension_id}),
    )
    entry = types.SimpleNamespace(metric_id=metric_id, name="Số tài chính thực tế", certified=True)
    layer = types.SimpleNamespace(
        vocabulary=types.SimpleNamespace(dimensions=[account, day], metrics=[]),
        versions={metric_id: version},
        version_rows={
            metric_id: types.SimpleNamespace(
                description="Số tiền kịch bản Actual. Chỉ có nghĩa khi tách theo tài khoản."
            )
        },
    )
    state = _state(Workspace())
    state.ctx = types.SimpleNamespace(layer=layer)  # type: ignore[assignment]
    import services.worker_agent.understand.analyst as analyst

    original = analyst._visible
    analyst._visible = lambda _layer: {"TAI_CHINH_THUC_TE": entry}  # type: ignore[assignment]
    try:
        line = turn._catalog(state).splitlines()[1]
    finally:
        analyst._visible = original  # type: ignore[assignment]
    assert line.startswith("TAI_CHINH_THUC_TE: Số tài chính thực tế")
    assert "đơn vị USD" in line and "cộng dồn trong kỳ" in line
    assert "chia theo loai_tai_khoan" in line and "ngay" not in line.split("chia theo")[1]
    assert "Chỉ có nghĩa khi tách theo tài khoản" in line


def test_stray_rows_are_not_a_period_with_data() -> None:
    # NYC TLC yellow trips of Q1 2024 (02/12/2026): a few rows dated 2002, 12/2023 and 04/2024.
    rows = [
        ("2002-12", 4.0),
        ("2008-12", 1.0),
        ("2009-01", 4.0),
        ("2023-12", 10.0),
        ("2024-01", 2_964_617.0),
        ("2024-02", 3_007_533.0),
        ("2024-03", 3_582_607.0),
        ("2024-04", 2.0),
    ]
    cov = coverage.from_rows(rows, "month")
    assert cov.first == D(2024, 1, 1) and cov.last == D(2024, 3, 1) and not cov.partial_last
    # The real load: five stray months of eight, so a median would be 7 and miss them all.
    assert [at for at, _ in cov.stray] == [
        D(2002, 12, 1),
        D(2008, 12, 1),
        D(2009, 1, 1),
        D(2023, 12, 1),
        D(2024, 4, 1),
    ]
    asked_2023 = c.Period(D(2023, 1, 1), D(2024, 1, 1))
    assert not cov.covers(asked_2023.start, asked_2023.end)
    text = coverage.describe(cov, "Số chuyến taxi vàng", asked_2023)
    assert "dòng lẻ" in text and "không có dữ liệu" in text
    # The whole of 2024 holds Q1 only: said as a part, never the year's figure.
    year = coverage.describe(cov, "Số chuyến taxi vàng", c.Period(D(2024, 1, 1), D(2025, 1, 1)))
    assert (
        "chỉ có dữ liệu Số chuyến taxi vàng một phần" in year and "từ 2024-01 đến 2024-03" in year
    )
    # Most of the year covered (the resellers' 2013 ends in November): answered, said to stop.
    to_nov = coverage.from_rows([(f"2013-{m:02d}", 100.0) for m in range(1, 12)], "month")
    most = coverage.describe(to_nov, "Lãi gộp đại lý", c.Period(D(2013, 1, 1), D(2014, 1, 1)))
    assert "một con số" in most and "hỏi lại" not in most
    assert "hỏi lại" in year
    # AdventureWorks' December 2013 (27 real adjusting entries, 7e-5 of a month) is still a
    # period, cut off, not stray.
    aw = coverage.from_rows(FINANCE, "month")
    assert not aw.stray and aw.partial_last
    # Between two months with data, a sliver is a month too.
    inside = coverage.from_rows([*FINANCE, ("2014-01", 1_200_000.0)], "month")
    assert not inside.stray
    # The green trips (re5, 10/12/2026): slivers at the edge of a run are stray, the one the data
    # ends on is its cut-off last month.
    green = coverage.from_rows(
        [
            ("2008-12", 3.0),
            ("2009-01", 1.0),
            ("2022-12", 2.0),
            ("2023-01", 68_231.0),
            ("2023-02", 64_792.0),
            ("2023-03", 72_036.0),
            ("2023-04", 1.0),
            ("2023-12", 2.0),
            ("2024-01", 56_555.0),
            ("2024-02", 53_578.0),
            ("2024-03", 57_447.0),
            ("2024-04", 1.0),
        ],
        "month",
    )
    assert [at.isoformat()[:7] for at, _ in green.stray] == [
        "2008-12",
        "2009-01",
        "2022-12",
        "2023-04",
        "2023-12",
    ]
    asked_2022 = c.Period(D(2022, 1, 1), D(2023, 1, 1))
    assert "KHÔNG có dữ liệu" in coverage.describe(green, "Số chuyến taxi xanh", asked_2022)
    # Its last month, one row of 04/2024, is cut off; a question about Q1 is not told so.
    assert green.partial_last
    q1 = coverage.describe(green, "Số chuyến taxi xanh", c.Period(D(2024, 1, 1), D(2024, 4, 1)))
    assert "CÓ dữ liệu" in q1 and "dừng giữa kỳ" not in q1
    april = coverage.describe(green, "Số chuyến taxi xanh", c.Period(D(2024, 4, 1), D(2024, 5, 1)))
    assert "dừng giữa kỳ" in april
    assert "dừng giữa kỳ" in coverage.describe(green, "Số chuyến taxi xanh")


def test_a_fiscal_year_covered_for_seven_months_is_answered_with_them() -> None:
    # AdventureWorks' fiscal 2013 (July 2013 - June 2014), Internet sales to January 2014.
    months = [f"2013-{m:02d}" for m in range(1, 13)] + ["2014-01"]
    cov = coverage.from_rows([(m, 1_000_000.0) for m in months], "month")
    text = coverage.describe(cov, "Doanh thu Internet", c.Period(D(2013, 7, 1), D(2014, 7, 1)))
    assert "một con số" in text


def test_the_verdict_on_the_asked_period_comes_first() -> None:
    cov = coverage.from_rows([(f"2014-{m:02d}", 8_000_000.0) for m in range(1, 7)], "month")
    june = coverage.describe(cov, "Giá trị tồn kho", c.Period(D(2014, 6, 1), D(2014, 7, 1)))
    assert june.startswith("[Giá trị tồn kho, kỳ được hỏi 2014-06: CÓ dữ liệu]")
    july = coverage.describe(cov, "Giá trị tồn kho", c.Period(D(2014, 7, 1), D(2014, 8, 1)))
    assert july.startswith("[Giá trị tồn kho, kỳ được hỏi 2014-07: KHÔNG có dữ liệu]")
    year = coverage.describe(cov, "Giá trị tồn kho", c.Period(D(2014, 1, 1), D(2015, 1, 1)))
    assert year.startswith("[Giá trị tồn kho, kỳ được hỏi 2014: chỉ có dữ liệu một phần]")


def test_a_drafts_coverage_reaches_the_planner(monkeypatch: pytest.MonkeyPatch) -> None:
    # DS-TLC's metrics are all drafts (02/12/2026): its planner had no coverage and answered April
    # 2024 with its two stray trips.
    from services.worker_agent.agentic.tools import coverage as tool
    from services.worker_agent.understand.resolver import MetricEntry

    entry = MetricEntry(uuid.uuid4(), "SO_CHUYEN_VANG", "Số chuyến taxi vàng", False)
    version = types.SimpleNamespace()
    ctx = types.SimpleNamespace(
        period=types.SimpleNamespace(start=D(2024, 4, 1), end=D(2024, 5, 1)),
        layer=types.SimpleNamespace(
            vocabulary=types.SimpleNamespace(metrics=[]), versions={}, blocked_metric_ids=set()
        ),
        uncertified={"SO_CHUYEN_VANG": types.SimpleNamespace(entry=entry, version=version)},
    )
    rows = [("2023-12", 10.0), ("2024-01", 2_964_617.0), ("2024-02", 3_007_533.0)]
    rows += [("2024-03", 3_582_607.0), ("2024-04", 2.0)]

    async def probe(_ctx, got, _grain, _filters=None):
        assert got is version
        return coverage.from_rows(rows, "month")

    monkeypatch.setattr(tool, "_coverage", probe)
    text = asyncio.run(tool.for_planning(ctx, ["SO_CHUYEN_VANG"]))  # type: ignore[arg-type]
    assert text.startswith("SO_CHUYEN_VANG: [Số chuyến taxi vàng, kỳ được hỏi 2024-04: KHÔNG")


@pytest.mark.req("AC-01-01-08")
def test_a_figure_over_all_the_data_says_its_latest_month(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.worker_agent.agentic.tools import coverage as tool

    async def probe(_ctx, _version, grain, _filters=None):
        assert grain == "month"
        return coverage.from_rows(FINANCE, "month")

    monkeypatch.setattr(tool, "_coverage", probe)
    note = asyncio.run(tool.undated_note(types.SimpleNamespace(), types.SimpleNamespace()))  # type: ignore[arg-type]
    assert note is not None
    assert "không nêu kỳ" in note and "từ 2012-07 đến 2013-12" in note
    # December 2013 holds 27 adjusting entries: the latest month is said to be cut off.
    assert "dữ liệu mới nhất thuộc tháng 2013-12 (tháng này chưa đủ dữ liệu)" in note

    async def nothing(*_a, **_k):
        return None

    # No time to cut along, or a source that cannot be probed: nothing is said.
    monkeypatch.setattr(tool, "_coverage", nothing)
    assert asyncio.run(tool.undated_note(types.SimpleNamespace(), types.SimpleNamespace())) is None  # type: ignore[arg-type]
