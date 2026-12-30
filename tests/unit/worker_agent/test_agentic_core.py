"""The dynamic agent's pure parts (worker_agent/agentic/): the plan DAG is validated before it
runs, blocks take their data from datasets, every number in the text is traced, the graph ends."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from services.worker_agent.agentic import blocks as b
from services.worker_agent.agentic import plan as p
from services.worker_agent.agentic import verify
from services.worker_agent.agentic.graph import END, GraphError, StateGraph
from services.worker_agent.agentic.workspace import Workspace

from .turn_modules import turn

pytestmark = pytest.mark.unit

TOOLS = {"query_metric", "analyze", "search_catalog"}


def _plan(*steps: dict[str, Any]) -> p.Plan:
    return p.Plan(goal="g", steps=[p.PlanStep(**s) for s in steps])


def test_a_plan_with_an_unknown_tool_or_a_forward_dependency_is_refused() -> None:
    with pytest.raises(p.PlanInvalid, match="không có công cụ"):
        p.validate(_plan({"id": "s1", "tool": "drop_table", "instruction": "x"}), TOOLS)
    with pytest.raises(p.PlanInvalid, match="phụ thuộc"):
        p.validate(
            _plan(
                {"id": "s1", "tool": "analyze", "instruction": "x", "depends_on": ["s2"]},
                {"id": "s2", "tool": "query_metric", "instruction": "y"},
            ),
            TOOLS,
        )
    assert p.validate(p.Plan(goal="hi", mode="answer"), TOOLS).mode == "answer"


def test_a_step_whose_dependency_failed_is_skipped() -> None:
    plan = _plan(
        {"id": "s1", "tool": "query_metric", "instruction": "a"},
        {"id": "s2", "tool": "analyze", "instruction": "b", "depends_on": ["s1"]},
        {"id": "s3", "tool": "query_metric", "instruction": "c"},
    )
    first = p.next_ready(plan)
    assert first is not None and first.id == "s1"
    first.status = "failed"
    nxt = p.next_ready(plan)
    assert nxt is not None and nxt.id == "s3"
    assert plan.steps[1].status == "skipped"


def _ws() -> Workspace:
    ws = Workspace()
    ws.add(
        title="Doanh thu theo vùng",
        columns=["Vùng", "Doanh thu"],
        rows=[["Europe", "1500000.50"], ["Pacific", "250000"]],
        trust="certified",
        query_run_ids=["r1"],
        unit="USD",
    )
    return ws


def test_a_chart_and_a_kpi_take_their_figures_from_the_dataset() -> None:
    ws = _ws()
    ws.datasets["d1"].reading = {
        "metric": "DT",
        "metric_id": "m-1",
        "group_by": ["vung"],
        "filters": {"nam": ["2013"]},
        "cuts": {"Vùng": "vung"},
        "time_cuts": [],
    }
    chart = b.materialize(
        b.BlockDraft(type="chart", dataset="d1", chart_type="bar", x="Vùng", y=["Doanh thu"]),
        ws,
        "b1",
    )
    assert chart["spec"]["data"] == [
        {"Vùng": "Europe", "Doanh thu": 1500000.5},
        {"Vùng": "Pacific", "Doanh thu": 250000.0},
    ]
    assert chart["trust"] == "certified"
    assert chart["insight"] == "Europe cao nhất, Pacific thấp nhất."
    # What Khám phá opens again: a certified metric's reading only.
    assert chart["explore"]["metric_id"] == "m-1"
    assert chart["explore"]["cuts"] == {"Vùng": "vung"}
    ws.datasets["d1"].trust = "exploratory"
    assert "explore" not in b.materialize(b.BlockDraft(type="table", dataset="d1"), ws, "t")
    ws.datasets["d1"].trust = "certified"
    kpi = b.materialize(
        b.BlockDraft(
            type="kpi",
            kpis=[
                b.KpiDraft(
                    label="Pacific",
                    dataset="d1",
                    column="Doanh thu",
                    match_column="Vùng",
                    match_value="Pacific",
                )
            ],
        ),
        ws,
        "b2",
    )
    assert kpi["items"][0]["value"] == 250000.0
    # A row of a many-row result is named, never taken by index, and never called a total.
    for draft in (
        b.KpiDraft(label="Doanh thu", dataset="d1", column="Doanh thu", row=1),
        b.KpiDraft(
            label="Tổng doanh thu 2013",
            dataset="d1",
            column="Doanh thu",
            match_column="Vùng",
            match_value="Pacific",
        ),
    ):
        with pytest.raises(b.BlockError):
            b.materialize(b.BlockDraft(type="kpi", kpis=[draft]), ws, "b2")
    with pytest.raises(b.BlockError):
        b.materialize(b.BlockDraft(type="table", dataset="d9"), ws, "b3")
    with pytest.raises(b.BlockError):
        b.materialize(b.BlockDraft(type="chart", dataset="d1", x="Năm"), ws, "b4")


def test_a_kpi_compared_with_its_own_column_is_shown_with_no_change() -> None:
    ws = Workspace()
    ws.add(
        title="Doanh thu 2013 so với 2012",
        columns=["Doanh thu", "Doanh thu (kỳ so sánh)"],
        rows=[["16351550.34", "5842485.1952"]],
        trust="certified",
        query_run_ids=["r1"],
        unit="USD",
    )
    kpi = b.KpiDraft(label="Doanh thu 2013", dataset="d1", column="Doanh thu")
    itself = b.materialize(
        b.BlockDraft(type="kpi", kpis=[kpi.model_copy(update={"compare_column": "Doanh thu"})]),
        ws,
        "b1",
    )["items"][0]
    assert itself["value"] == 16351550.34 and "change_pct" not in itself
    item = b.materialize(
        b.BlockDraft(
            type="kpi",
            kpis=[kpi.model_copy(update={"compare_column": "Doanh thu (kỳ so sánh)"})],
        ),
        ws,
        "b1",
    )["items"][0]
    assert item["change_pct"] == 179.87


def test_a_drafted_table_or_chart_of_one_number_is_sent_back_as_a_kpi() -> None:
    ws = Workspace()
    ws.add(title="Lãi gộp 3/2011", columns=["Lãi gộp"], rows=[["85005.4"]], trust="certified")
    ws.add(
        title="Theo vùng",
        columns=["Vùng", "Lãi gộp"],
        rows=[["Europe", "5"], ["Pacific", "7"]],
        trust="certified",
    )
    for kind in ("table", "chart"):
        assert "dùng kpi" in (b.one_number(b.BlockDraft(type=kind, dataset="d1"), ws) or "")
        assert b.one_number(b.BlockDraft(type=kind, dataset="d2"), ws) is None
    kpi = b.KpiDraft(label="Lãi gộp", dataset="d1", column="Lãi gộp")
    assert b.one_number(b.BlockDraft(type="kpi", kpis=[kpi]), ws) is None


def test_a_period_of_a_metric_shown_as_kpi_left_without_its_own_is_sent_back() -> None:
    ws = Workspace()
    for metric, period, value in (
        ("DT", "2013", 16.0),
        ("DT", "2012", 5.8),
        ("TONG", "2013", 49.0),
    ):
        reading = {"metric": metric, "period": period}
        ws.add(title=metric, columns=[metric], rows=[[value]], trust="certified", reading=reading)

    def kpis(*ids: str) -> list[b.BlockDraft]:
        items = [b.KpiDraft(label=i, dataset=i, column="DT") for i in ids]
        return [b.BlockDraft(type="kpi", kpis=items)]

    # 2012 shown, 2013 of the same metric not: sent back. Another metric (a share's total) is not.
    assert '"dataset": "d1", "column": "DT"' in (b.periods_left_out(kpis("d2"), ws) or "")
    assert b.periods_left_out(kpis("d1", "d2"), ws) is None
    assert b.periods_left_out([b.BlockDraft(type="markdown", content="x")], ws) is None


def test_the_number_of_the_metric_the_question_names_is_not_left_for_a_side_one() -> None:
    import types
    import uuid

    from services.worker_agent.agentic import engine

    ws = Workspace()
    for metric, name, value in (
        ("RATE", "Sự cố trên 100 cuộc gọi", 0.3737),
        ("CALLS", "Số cuộc gọi tổng đài", 43349.0),
        ("REV", "Doanh thu", 9.0),
    ):
        reading = {"metric": metric, "metric_name": name, "period": "2014-05"}
        ws.add(title=name, columns=[name], rows=[[value]], trust="certified", reading=reading)
    ws.add(title="Tỷ lệ", columns=["Tỷ lệ"], rows=[[0.5]], trust="derived")
    question = "Tỷ lệ sự cố trên 100 cuộc gọi tháng 5/2014"

    def kpi(*ids: str) -> list[b.BlockDraft]:
        items = [b.KpiDraft(label=i, dataset=i, column=ws.datasets[i].columns[0]) for i in ids]
        return [b.BlockDraft(type="kpi", kpis=items)]

    # The calls shown, the rate the question names not: sent back with the item to add.
    assert '"dataset": "d1"' in (b.asked_left_out(kpi("d2"), ws, question) or "")
    assert b.asked_left_out(kpi("d1"), ws, question) is None
    # A computed ratio shown answers it; a metric the question does not name is not asked for.
    assert b.asked_left_out(kpi("d4"), ws, question) is None
    assert b.asked_left_out(kpi("d2"), ws, "Số cuộc gọi tổng đài tháng 5/2014") is None
    # "Doanh thu" inside the name of a longer metric read is that metric's.
    ws.add(
        title="Doanh thu Internet",
        columns=["DT"],
        rows=[[3.0]],
        trust="certified",
        reading={"metric": "REV_I", "metric_name": "Doanh thu Internet"},
    )
    assert b.asked_left_out(kpi("d5"), ws, "Doanh thu Internet tháng 5/2014") is None
    # A text-only answer shows the rate asked, not the calls read after it.
    read = Workspace()
    for metric, name, value in (
        ("RATE", "Sự cố trên 100 cuộc gọi", 0.3737),
        ("CALLS", "Số cuộc gọi tổng đài", 43349.0),
    ):
        reading = {"metric": metric, "metric_name": name, "period": "2014-05"}
        read.add(
            title=name,
            columns=[name],
            rows=[[value]],
            trust="certified",
            tool="query_metric",
            reading=reading,
        )
    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(ws=read, question=question),  # type: ignore[arg-type]
    )
    shown = turn._data_block(state, "b1")
    assert shown is not None and shown["items"][0]["dataset"] == "d1"


def test_a_wrong_value_is_refused_with_what_was_written_and_an_unknown_op_is_other() -> None:
    from services.worker_agent.agentic.tools.analyze import AnalyzeArgs
    from services.worker_agent.agentic.tools.query import QueryMetricArgs

    read = {"id": "s1", "tool": "query_metric", "instruction": "x", "args": {"grain": "decade"}}
    with pytest.raises(p.PlanInvalid, match='đã viết "decade"'):
        p.validate(_plan(read), {"query_metric": QueryMetricArgs})
    # An analyze op names only the checks run on its column: one the list lacks is "other".
    outputs = [{"name": "Doanh thu 2012", "op": "value"}]
    args = AnalyzeArgs.model_validate({"code": "result = 1", "outputs": outputs})
    assert args.outputs[0].op == "other"


def test_a_replanned_step_depending_on_a_step_left_out_is_told_to_write_it() -> None:
    with pytest.raises(p.PlanInvalid, match="kế hoạch không có bước s3: viết lại s3"):
        p.validate(
            _plan(
                {"id": "s2", "tool": "query_metric", "instruction": "y", "status": "done"},
                {"id": "s6", "tool": "analyze", "instruction": "x", "depends_on": ["s3"]},
            ),
            TOOLS,
        )


def test_series_named_by_periods_are_drawn_earlier_first_and_read_together() -> None:
    ws = Workspace()
    ws.add(
        title="Doanh thu theo vùng",
        columns=["Vùng", "Doanh thu 2013", "Doanh thu 2012"],
        rows=[["Europe", 300, 100], ["Pacific", 150, 200]],
        trust="derived",
    )
    chart = b.materialize(b.BlockDraft(type="chart", dataset="d1", chart_type="bar"), ws, "c")
    assert chart["spec"]["y_keys"] == ["Doanh thu 2012", "Doanh thu 2013"]
    assert chart["insight"] == (
        "So với 2012, Europe tăng mạnh nhất (+200,0%), Pacific giảm nhiều nhất (25,0%)."
    )
    months = ["2013-01", "2013-12"]
    assert b.series_insight(months, [[10.0, 14.0], [10.0, 5.0]], ["Internet", "Đại lý"]) == (
        "Từ 2013-01 đến 2013-12: Internet tăng 40,0%, Đại lý giảm 50,0%."
    )
    # A reading ranked by value is drawn along time, and read from its first month.
    ws.add(
        title="Doanh thu theo tháng",
        columns=["Tháng", "Doanh thu"],
        rows=[["2013-12", 18], ["2013-01", 9], ["2013-06", 16]],
        trust="certified",
    )
    line = b.materialize(b.BlockDraft(type="chart", dataset="d2", chart_type="line"), ws, "c3")
    assert [p["Tháng"] for p in line["spec"]["data"]] == ["2013-01", "2013-06", "2013-12"]
    assert line["insight"].startswith("Từ 2013-01 đến 2013-12 tăng 100,0%")
    assert b.time_order("Q2/2013") == (2013, 6, 0) and b.time_order("1234") is None
    assert b.period_key("Doanh thu tháng 3/2013") == (2013, 3)
    assert b.period_key("Doanh thu quý 3/2013") == (2013, 9)
    # Two quantities side by side have no change between them to read: no line, not a wrong one.
    ws.add(
        title="Doanh thu và biên",
        columns=["Vùng", "Doanh thu", "Biên lợi nhuận"],
        rows=[["Europe", 300, 0.4], ["Pacific", 150, 0.3]],
        trust="derived",
    )
    assert "insight" not in b.materialize(
        b.BlockDraft(type="chart", dataset="d3", chart_type="bar"), ws, "c2"
    )


def test_a_merge_of_two_readings_is_named_by_what_each_read() -> None:
    from services.worker_agent.agentic.tools.analyze import merged_names

    ws = Workspace()
    for year in ("2012", "2013"):
        ws.add(
            title="Doanh thu theo vùng",
            columns=["Vùng", "Doanh thu"],
            rows=[["Europe", 1]],
            trust="certified",
            reading={"metric": "DT", "metric_name": "Doanh thu", "period": year},
        )
    cols = ["Vùng", "Doanh thu_x", "Doanh thu_y"]
    assert merged_names(cols, "result = d2.merge(d1, on='Vùng')", ws.datasets) == {
        "Doanh thu_x": "Doanh thu 2013",
        "Doanh thu_y": "Doanh thu 2012",
    }
    # Through the code's names for the frames (the 4B model wrote df_2011 = d1, 16/11).
    aliased = "df_2012 = d1\ndf_2013 = d2.copy()\nresult = pd.merge(df_2012, df_2013, on='Vùng')"
    assert merged_names(cols, aliased, ws.datasets) == {
        "Doanh thu_x": "Doanh thu 2012",
        "Doanh thu_y": "Doanh thu 2013",
    }
    assert merged_names(["Vùng", "Doanh thu"], "result = d1", ws.datasets) == {}
    # Sides that cannot be told apart are the model's to name.
    assert merged_names(cols, "result = something(d1, d2)", ws.datasets) is None


def test_next_questions_are_kept_once_and_only_when_they_name_a_metric() -> None:
    import uuid

    from services.worker_agent.understand.resolver import DimensionEntry, MetricEntry, Vocabulary

    vocab = Vocabulary(
        metrics=[MetricEntry(uuid.uuid4(), "DOANH_THU_INTERNET", "Doanh thu Internet", True)],
        dimensions=[DimensionEntry(uuid.uuid4(), "vung", "Vùng bán hàng")],
    )
    offered = [
        "Biến động doanh thu Internet theo từng dịch vụ Internet",
        "Doanh thu Internet theo quý năm 2013",
        "Doanh thu Internet theo quý năm 2013?",
        "Liệu có cần thu thập dữ liệu bổ sung cho kỳ này không?",
        "Doanh thu Internet năm 2013 là bao nhiêu?",
        "So sánh doanh thu Internet 2013 với 2012",
        "Doanh thu Internet theo vùng bán hàng năm 2013",
        "Doanh thu Internet theo nhóm sản phẩm năm 2013",
    ]
    assert turn.runnable_follow_ups(
        offered, "Doanh thu Internet năm 2013 là bao nhiêu?", vocab
    ) == [
        "Doanh thu Internet theo quý năm 2013",
        "So sánh doanh thu Internet 2013 với 2012",
        "Doanh thu Internet theo vùng bán hàng năm 2013",
    ]


def test_the_live_timeline_says_what_each_step_found_from_its_data() -> None:
    import uuid

    from services.worker_agent.agentic import narrate
    from services.worker_agent.agentic.tools.base import ToolResult
    from services.worker_agent.understand.resolver import MetricEntry, Vocabulary

    vocab = Vocabulary(
        metrics=[MetricEntry(uuid.uuid4(), "DOANH_THU_INTERNET", "Doanh thu Internet", True)],
        dimensions=[],
    )
    # The planner's thought for a reader: names, not codes; titles, not step ids.
    assert narrate.reader("Bước s2 lỗi, đọc lại DOANH_THU_INTERNET theo tháng", vocab) == (
        "bước trước lỗi, đọc lại Doanh thu Internet theo tháng"
    )
    ws = _ws()
    found = ToolResult(True, "…", ["d1"])
    assert narrate.said("query_metric", found, ws, vocab) == (
        "Doanh thu theo vùng: 2 dòng; cao nhất Europe (1.500.000,50)."
    )
    refused = ToolResult(
        False, "không chỉ số chuẩn nào đo 'khach hang'; không tự tính", failure="logic"
    )
    assert narrate.said("query_metric", refused, ws, vocab) == (
        "Không chỉ số chuẩn nào đo 'khach hang'"
    )
    # A comparison's base period is not its value: the first measure after the cut is.
    ws.add(
        title="Doanh thu tháng 12/2013",
        columns=["Nhóm vùng", "Doanh thu", "Doanh thu (kỳ so sánh)"],
        rows=[["Europe", 500, 90], ["North America", 900, 40]],
        trust="certified",
    )
    compared = ToolResult(True, "…", ["d2"])
    assert narrate.said("query_metric", compared, ws, vocab).endswith(
        "cao nhất North America (900)."
    )
    # Two periods side by side: the latest is the one said, by its name.
    ws.add(
        title="Doanh thu theo vùng",
        columns=["Vùng", "Doanh thu 2012", "Doanh thu 2013"],
        rows=[["Southwest", 85, 97], ["Canada", 57, 62]],
        trust="certified",
    )
    two = ToolResult(True, "…", ["d3"])
    assert narrate.said("query_metric", two, ws, vocab).endswith(
        "cao nhất Southwest (Doanh thu 2013: 97)."
    )
    crashed = ToolResult(False, "code lỗi: NameError: x", failure="arguments")
    assert narrate.said("analyze", crashed, ws, vocab).startswith("Tham số chưa đúng")
    coverage = ToolResult(
        True,
        "…",
        detail={"metric": "Doanh thu", "first": "2010-12", "last": "2014-01", "partial_last": True},
    )
    assert narrate.said("data_coverage", coverage, ws, vocab) == (
        "Doanh thu có số từ 2010-12 đến 2014-01, kỳ cuối chưa đủ."
    )


def test_a_charts_one_line_reading_is_computed_from_its_rows() -> None:
    months = ["2013-01", "2013-06", "2013-12"]
    assert (
        b.chart_insight("line", "time", months, [857689.91, 1643177.78, 1874360.29])
        == "Từ 2013-01 đến 2013-12 tăng 118,5%; cao nhất 2013-12, thấp nhất 2013-01."
    )
    shares = b.chart_insight("pie", "category", ["Bikes", "Clothing"], [42302193.5, 1202657.7])
    assert shares == "Bikes lớn nhất, chiếm 97,2% tổng."
    # One point says nothing; a missing value is left out, not read as zero.
    assert b.chart_insight("line", "time", ["2013-01"], [1.0]) is None
    assert b.chart_insight("bar", "category", ["A", "B", "C"], [3.0, None, 1.0]) == (
        "A cao nhất, C thấp nhất."
    )
    # Two series side by side are read as the change from the first to the second.
    regions = ["Australia", "Northeast", "Canada"]
    assert b.comparison_insight(
        regions, [100.0, 300.0, 200.0], [270.0, 206.0, 220.0], ("Doanh thu 2012", "Doanh thu 2013")
    ) == ("So với 2012, Australia tăng mạnh nhất (+170,0%), Northeast giảm nhiều nhất (31,3%).")


def test_a_sentence_an_earlier_block_said_is_not_said_again() -> None:
    said: set[str] = set()
    first, dropped = verify.unsaid("Đây là số liệu chưa đầy đủ vì dữ liệu dừng giữa kỳ.", said)
    assert (first, dropped) == ("Đây là số liệu chưa đầy đủ vì dữ liệu dừng giữa kỳ.", 0)
    # The callout repeats it, case and punctuation aside, and adds one thing of its own.
    second, dropped = verify.unsaid(
        "đây là số liệu chưa đầy đủ vì dữ liệu dừng giữa kỳ! Không nên so với các kỳ khác.", said
    )
    assert (second, dropped) == ("Không nên so với các kỳ khác.", 1)
    assert verify.unsaid("Không nên so với các kỳ khác.", said) == ("", 1)


def test_a_sentence_with_an_untraced_number_is_dropped_and_tags_are_filled() -> None:
    ws = _ws()
    known = verify.facts(ws, "vi")
    tag = next(k for k, f in known.items() if f.value == 250000.0)
    allowed = verify.allowed_numbers("Doanh thu năm 2013 theo vùng?", ws, [])
    checked = verify.fill(
        f"Pacific đạt {{{{{tag}}}}} USD trong năm 2013. Europe tăng 37% so với năm trước.",
        known,
        allowed,
    )
    assert checked.text == "Pacific đạt 250.000 USD trong năm 2013."
    assert checked.dropped == 1
    assert checked.numbers == 1
    unknown = verify.fill("Tổng là {{F999}}.", known, allowed)
    assert unknown.text == "" and unknown.dropped == 1

    # What is left of a callout whose only sentence was dropped is not drawn as an empty box; a
    # sentence that leads into a chart is kept.
    assert turn._label_only("**Lưu ý:**") and turn._label_only("Lưu ý:")
    assert not turn._label_only("Dưới đây là xu hướng doanh thu theo tháng:")


def test_the_graph_routes_on_the_state_and_always_ends() -> None:
    trail: list[str] = []

    async def inc(state: dict[str, int]) -> None:
        state["n"] += 1

    g: StateGraph[dict[str, int]] = StateGraph()
    g.node("a", inc).route("a", lambda s: "a" if s["n"] < 3 else END)
    state = asyncio.run(g.run({"n": 0}, trail=trail))
    assert state["n"] == 3 and trail == ["a", "a", "a"]
    loop: StateGraph[dict[str, int]] = StateGraph()
    loop.node("a", inc).edge("a", "a")
    with pytest.raises(GraphError):
        asyncio.run(loop.run({"n": 0}, max_steps=5))


def test_the_sandbox_refuses_files_network_and_dunders() -> None:
    from libs.code_sandbox import local as sandbox

    for code in (
        "import os",
        "open('/etc/passwd')",
        "x = d1.__class__",
        "import pandas as pd\npd.read_csv('http://x')",
        "d1.to_csv('a.csv')",
    ):
        with pytest.raises(sandbox.CodeRejected):
            sandbox.check(code)
    sandbox.check("result = d1.groupby('Vùng')['Doanh thu'].sum().sort_values()")


def test_the_sandbox_runs_pandas_over_the_datasets() -> None:
    pytest.importorskip("pandas")
    from libs.code_sandbox import local as sandbox

    done = asyncio.run(
        sandbox.run(
            "result = d1.assign(share=d1['Doanh thu'] / d1['Doanh thu'].sum())",
            {"d1": {"columns": ["Vùng", "Doanh thu"], "rows": [["A", "3"], ["B", "1"]]}},
        )
    )
    assert done.ok, done.error
    assert done.columns == ["Vùng", "Doanh thu", "share"]
    assert done.rows == [["A", 3, 0.75], ["B", 1, 0.25]]
    with pytest.raises(sandbox.CodeRejected):
        asyncio.run(sandbox.run("result = __import__('os')", {}))
    failed = asyncio.run(
        sandbox.run("result = d1['nope']", {"d1": {"columns": ["a"], "rows": [[1]]}})
    )
    assert not failed.ok and failed.error is not None and "KeyError" in failed.error


def test_the_sandbox_refuses_the_ways_round_its_checks() -> None:
    from libs.code_sandbox import local as sandbox

    for code in (
        "from pandas import read_csv",
        "from pandas.io import pickle",
        "import pandas.io.pickle",
        "import numpy as np\nnp.loadtxt('/etc/passwd')",
        "b = __builtins__",
        "from math import __dict__",
        "from json import loads as __x",
        "import numpy as np\nnp.lib.npyio",
        "import datetime\nm = datetime.sys",
        "import collections\nc = collections._sys",
        "import numpy as np\nnp.savetxt('x', [1])",
        "g = (i for i in [1])\nf = g.gi_frame.f_back.f_globals",
    ):
        with pytest.raises(sandbox.CodeRejected):
            sandbox.check(code)


def test_the_sandbox_runs_lazy_library_code_but_no_system_call() -> None:
    pytest.importorskip("pandas")
    from libs.code_sandbox import local as sandbox

    printed = asyncio.run(
        sandbox.run(
            "print(d1.describe())\nresult = d1", {"d1": {"columns": ["a"], "rows": [[1], [2]]}}
        )
    )
    assert printed.ok, printed.error
    assert "mean" in printed.stdout


def test_the_audit_hook_refuses_files_even_past_the_static_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("pandas")
    from libs.code_sandbox import local as sandbox

    monkeypatch.setattr(sandbox, "check", lambda code: None)
    for code in (
        "result = pd.read_csv('/etc/hostname')",
        "result = pd.DataFrame({'a': [1]}).to_csv('/tmp/out.csv')",
        "import collections\nresult = collections._sys.modules['os'].listdir('/')",
    ):
        done = asyncio.run(sandbox.run(code, {}))
        assert not done.ok, code
        assert done.error is not None and "sandbox" in done.error, done.error


def test_a_sandbox_service_without_its_address_is_off_never_in_place(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from services.worker_agent.agentic.tools import analyze

    monkeypatch.setenv("AGENT_PYTHON_SANDBOX", "service")
    monkeypatch.delenv("AGENT_SANDBOX_URL", raising=False)
    assert analyze.mode() == "off"
    monkeypatch.setenv("AGENT_SANDBOX_URL", "http://python-sandbox:8140")
    assert analyze.mode() == "service"
    monkeypatch.setenv("AGENT_PYTHON_SANDBOX", "anything")
    assert analyze.mode() == "off"


def test_the_worker_reads_the_sandbox_answer_as_untrusted() -> None:
    from libs.code_sandbox import client

    good = client._shaped({"ok": True, "columns": ["a"], "rows": [[1]], "stdout": "x" * 9000})
    assert good.ok and good.rows == [[1]] and len(good.stdout) == 4000
    for bad in (
        [],
        {"ok": True, "columns": ["a"], "rows": [[1, 2]]},
        {"ok": True, "columns": [1], "rows": []},
        {"ok": True, "columns": ["a"], "rows": [[{"nested": 1}]]},
        {"ok": True, "columns": ["a"], "rows": [[1]] * 2001},
        {"ok": True, "columns": [], "rows": [], "error": {"x": 1}},
    ):
        assert not client._shaped(bad).ok
    assert client._shaped({"ok": "yes", "columns": [], "rows": []}).ok is False


def test_a_year_is_a_period_not_a_member_to_look_up() -> None:
    import datetime
    import types

    from libs import clock
    from services.worker_agent.agentic.tools.catalog import SearchValues, SearchValuesArgs

    ctx = types.SimpleNamespace(
        today=datetime.date(2026, 11, 2),
        layer=types.SimpleNamespace(
            vocabulary=types.SimpleNamespace(calendar=clock.DEFAULT, values=[], synonyms={})
        ),
    )
    found = asyncio.run(
        SearchValues().run(ctx, SearchValuesArgs(text="2013", dimension="calendar_year"))  # type: ignore[arg-type]
    )
    assert found.ok
    assert '"2013-01-01/2014-01-01"' in found.observation


def test_a_year_that_is_a_member_of_the_named_cut_is_that_member() -> None:
    # DS-AW 02/12: "năm tài chính 2013" is the member 2013 of Năm tài chính (July 2013 - June
    # 2014), not the calendar year the period reading gives.
    import datetime
    import types

    from libs import clock
    from services.worker_agent.agentic.tools.catalog import SearchValues, SearchValuesArgs
    from services.worker_agent.understand.resolver import ValueEntry

    ctx = types.SimpleNamespace(
        today=datetime.date(2026, 11, 2),
        layer=types.SimpleNamespace(
            vocabulary=types.SimpleNamespace(
                calendar=clock.DEFAULT,
                values=[
                    ValueEntry("nam_tai_chinh", "2012", "2012"),
                    ValueEntry("nam_tai_chinh", "2013", "2013"),
                ],
                synonyms={},
            )
        ),
    )
    found = asyncio.run(
        SearchValues().run(ctx, SearchValuesArgs(text="2013", dimension="nam_tai_chinh"))  # type: ignore[arg-type]
    )
    assert found.ok
    assert '"value": "2013"' in found.observation and "period" not in found.observation


def test_a_cut_whose_members_none_is_called_like_the_text_lists_them() -> None:
    # re5 (10/12/2026): "thanh toán bằng thẻ" is "Credit card"; told only "không thấy", the
    # planner filtered on every payment code and read an empty figure.
    import datetime
    import types

    from libs import clock
    from services.worker_agent.agentic.tools.catalog import SearchValues, SearchValuesArgs
    from services.worker_agent.understand.resolver import ValueEntry

    ctx = types.SimpleNamespace(
        today=datetime.date(2026, 12, 10),
        layer=types.SimpleNamespace(
            vocabulary=types.SimpleNamespace(
                calendar=clock.DEFAULT,
                values=[
                    ValueEntry("thanh_toan", "Credit card", "Credit card"),
                    ValueEntry("thanh_toan", "Cash", "Cash"),
                    ValueEntry("quan_don", "Manhattan", "Manhattan"),
                ],
                synonyms={},
            )
        ),
    )
    found = asyncio.run(
        SearchValues().run(
            ctx,  # type: ignore[arg-type]
            SearchValuesArgs(text="thanh toán bằng thẻ", dimension="thanh_toan"),
        )
    )
    assert found.ok and "Credit card, Cash" in found.observation
    assert "Manhattan" not in found.observation
    # No cut named: nothing to list.
    alone = asyncio.run(
        SearchValues().run(ctx, SearchValuesArgs(text="thanh toán bằng thẻ"))  # type: ignore[arg-type]
    )
    assert not alone.ok


def test_an_analysis_that_fetched_nothing_is_refused_after_its_replans() -> None:
    import types
    import uuid

    from services.worker_agent.agentic import engine

    ws = Workspace()
    ws.add(title="rỗng", columns=["value"], rows=[], trust="certified")
    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(ws=ws, question=""),  # type: ignore[arg-type]
        plan=_plan({"id": "s1", "tool": "query_metric", "instruction": "x", "status": "failed"}),
    )
    # AGC-11: the reason goes back to the replanner MAX_GATE_RETRIES times, then the agent refuses
    # with it (no rule path answers instead, 25/11/2026).
    for _ in range(turn.MAX_GATE_RETRIES):
        asyncio.run(turn.compose(state))
        assert state.refused is None and state.feedback and state.composition == []
        state.feedback = None
    asyncio.run(turn.compose(state))
    assert state.refused == "Chưa lấy được số liệu" and state.composition == []
    assert state.refusal_code == "INSUFFICIENT_EVIDENCE"


def test_unnamed_words_on_a_certified_reading_are_not_a_gate() -> None:
    """A certified reading can leave quantity words unnamed. Those words are still computed;
    they no longer hand the question back — `unnamed` is not a present_gate hit."""
    import datetime
    import types
    import uuid

    from libs import clock
    from services.worker_agent.agentic import engine, present_gate
    from services.worker_agent.understand.resolver import MetricEntry

    units = MetricEntry(uuid.uuid4(), "SO_LUONG_BAN_INTERNET", "Số lượng bán Internet", True)
    vocab = types.SimpleNamespace(
        metrics=[units], synonyms={}, dimensions=[], values=[], calendar=clock.DEFAULT
    )
    ws = Workspace()
    ws.add(
        title="Số lượng bán Internet",
        columns=["Số lượng bán Internet"],
        rows=[[5520]],
        trust="certified",
        tool="query_metric",
        reading={"metric": "SO_LUONG_BAN_INTERNET", "group_by": [], "filters": {}},
    )

    def state(question: str) -> engine.State:
        return engine.State(
            event=types.SimpleNamespace(),  # type: ignore[arg-type]
            question_id=uuid.uuid4(),
            model=types.SimpleNamespace(),  # type: ignore[arg-type]
            ctx=types.SimpleNamespace(  # type: ignore[arg-type]
                ws=ws,
                question=question,
                today=datetime.date(2026, 11, 3),
                layer=types.SimpleNamespace(vocabulary=vocab),
            ),
            plan=_plan({"id": "s1", "tool": "query_metric", "instruction": "x", "status": "done"}),
        )

    asked_customers = state("Có bao nhiêu khách hàng mua qua Internet năm 2013")
    unnamed = turn._unnamed_quantity(asked_customers)
    assert unnamed == ["khach", "hang", "mua"]
    assert (
        present_gate.before_write(
            mode="analyze",
            ws=ws,
            dropped_members=[],
            unnamed=unnamed,
            out_of_time=[],
        )
        is None
    )
    assert turn._unnamed_quantity(state("Vì sao số lượng bán Internet năm 2013 giảm")) == []
    # "Cơ cấu" folds to "co cau": how to read the quantity, not one the catalogue lacks.
    assert turn._unnamed_quantity(state("Cơ cấu số lượng bán Internet năm 2013")) == []


def test_query_metric_refuses_a_quantity_no_metric_names_without_inventing_sql() -> None:
    """Leftover words are not a catalogue refusal. The step continues, and a metric that does
    not compile comes back as a compile error with no unnamed detail."""
    import datetime
    import types
    import uuid

    from libs import clock
    from services.worker_agent.agentic.tools.query import QueryMetric, QueryMetricArgs
    from services.worker_agent.semantic import compiler as c
    from services.worker_agent.understand.resolver import MetricEntry

    units = MetricEntry(uuid.uuid4(), "SO_LUONG_BAN_INTERNET", "Số lượng bán Internet", True)
    version = c.MetricVersion(
        id=uuid.uuid4(),
        metric_code="SO_LUONG_BAN_INTERNET",
        display_name="Số lượng bán Internet",
        expression="so_luong",
        filters=(),
        unit="đơn vị",
        decimals=0,
        period_semantics="sum_over_period",
        allowed_dimension_ids=frozenset(),
        certified=True,
    )
    layer = types.SimpleNamespace(
        vocabulary=types.SimpleNamespace(
            metrics=[units], synonyms={}, dimensions=[], values=[], calendar=clock.DEFAULT
        ),
        versions={units.metric_id: version},
        blocked_metric_ids=set(),
        layer=c.Layer(measures={}, dimensions={}, entity_tables={}),
    )
    ctx = types.SimpleNamespace(
        layer=layer,
        question="Có bao nhiêu khách hàng mua qua Internet năm 2013",
        today=datetime.date(2026, 11, 3),
    )
    done = asyncio.run(
        QueryMetric().run(ctx, QueryMetricArgs(metric="SO_LUONG_BAN_INTERNET"))  # type: ignore[arg-type]
    )
    assert not done.ok
    assert "không tự tính" not in done.observation
    assert "unnamed" not in done.detail
    assert "không compile được" in done.observation


def test_query_metric_reads_the_planners_arguments_as_written_and_says_what_is_allowed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """25/11/2026: query_metric no longer rewrites the planner's cuts, grain, ranking or
    comparison from the question's words. An argument the layer does not allow is a failure that
    names what is allowed (BR-80/81), so the planner reads again."""
    import datetime
    import types
    import uuid

    from libs import clock
    from services.worker_agent.agentic.tools.query import QueryMetric, QueryMetricArgs
    from services.worker_agent.semantic import compiler as c
    from services.worker_agent.understand.resolver import MetricEntry

    revenue = MetricEntry(uuid.uuid4(), "DOANH_THU_INTERNET", "Doanh thu Internet", True)
    region = types.SimpleNamespace(
        dimension_id=uuid.uuid4(), code="vung", name="Vùng", is_time=False
    )
    colour = types.SimpleNamespace(
        dimension_id=uuid.uuid4(), code="mau_sac", name="Màu", is_time=False
    )
    channel = types.SimpleNamespace(
        dimension_id=uuid.uuid4(), code="kenh", name="Kênh", is_time=False
    )
    day = types.SimpleNamespace(
        dimension_id=uuid.uuid4(), code="ngay_dat", name="Ngày", is_time=True
    )
    layer = types.SimpleNamespace(
        vocabulary=types.SimpleNamespace(
            metrics=[revenue],
            synonyms={},
            dimensions=[region, colour, channel, day],
            values=[],
            calendar=clock.DEFAULT,
        ),
        versions={
            revenue.metric_id: types.SimpleNamespace(
                allowed_dimension_ids={region.dimension_id, channel.dimension_id}
            )
        },
        blocked_metric_ids=set(),
        layer=object(),
    )
    ctx = types.SimpleNamespace(
        layer=layer,
        # Words that used to rewrite the arguments: a count, a "theo" cut, a grain, a comparison.
        question="2 vùng có doanh thu Internet thấp nhất theo kênh theo quý so với năm trước",
        today=datetime.date(2026, 11, 3),
    )
    compiled: list[c.Request] = []

    def stop(request, *_a, **_k):
        compiled.append(request)
        raise c.CompileError("NO_JOIN_PATH", "stop here")

    monkeypatch.setattr(c, "compile_metric", stop)
    monkeypatch.setattr(c, "time_dimension_of", lambda *_a: day)

    def run(args: QueryMetricArgs) -> Any:
        return asyncio.run(QueryMetric().run(ctx, args))  # type: ignore[arg-type]

    run(QueryMetricArgs(metric="DOANH_THU_INTERNET", group_by=["vung"], period="2013"))
    asked = compiled[-1]
    assert asked.group_by == ["vung"] and asked.top_n is None and asked.grain is None
    assert asked.period == c.Period(datetime.date(2013, 1, 1), datetime.date(2014, 1, 1))
    # A grain cuts along the metric's own time: the planner's grain, not the question's.
    run(QueryMetricArgs(metric="DOANH_THU_INTERNET", grain="month", group_by=["vung"]))
    assert compiled[-1].group_by == ["vung", "ngay_dat"] and compiled[-1].grain == "month"
    run(QueryMetricArgs(metric="DOANH_THU_INTERNET", group_by=["vung"], top_n=3, top_desc=True))
    assert (compiled[-1].top_n, compiled[-1].top_desc) == (3, True)
    calls = len(compiled)
    # A cut the metric's owner did not allow: refused, named, with the allowed ones; not swapped.
    refused = run(QueryMetricArgs(metric="DOANH_THU_INTERNET", group_by=["mau_sac"]))
    assert not refused.ok and refused.failure == "arguments"
    assert "không cho chia/lọc theo Màu" in refused.observation
    assert "kenh (Kênh)" in refused.observation and "vung (Vùng)" in refused.observation
    # A cut the space does not have (a made-up calendar part): refused, the grain explained.
    made_up = run(
        QueryMetricArgs(metric="DOANH_THU_INTERNET", grain="month", group_by=["thang_tai_chinh"])
    )
    # It goes to the planner, which decides whether the data answers the question at all.
    assert not made_up.ok and made_up.failure == "logic"
    assert "không có chiều thang_tai_chinh" in made_up.observation
    assert "dùng grain" in made_up.observation
    # A time cut with no grain is not read by month without a word (DS-TLC 02/12/2026: "giờ nào
    # trong ngày" came back as three months): refused, pointed at grain and at explore_sql.
    by_hour = run(QueryMetricArgs(metric="DOANH_THU_INTERNET", group_by=["ngay_dat"]))
    assert not by_hour.ok and by_hour.failure == "arguments"
    assert "Ngày là chiều thời gian" in by_hour.observation and "explore_sql" in by_hour.observation
    # A filter on a cut not allowed is refused the same way.
    filtered = run(QueryMetricArgs(metric="DOANH_THU_INTERNET", filters={"mau_sac": ["Red"]}))
    assert not filtered.ok and filtered.failure == "arguments"
    # Two periods side by side need both as ISO periods.
    half = run(QueryMetricArgs(metric="DOANH_THU_INTERNET", compare_period="2012"))
    assert not half.ok and half.failure == "arguments"
    assert len(compiled) == calls
    # A grain on a metric with no time to cut along: refused, the planner told to drop it.
    monkeypatch.setattr(c, "time_dimension_of", lambda *_a: None)
    no_time = run(QueryMetricArgs(metric="DOANH_THU_INTERNET", grain="month"))
    assert not no_time.ok and no_time.failure == "arguments" and "bỏ grain" in no_time.observation


def test_query_metric_reads_a_draft_metric_as_exploratory_with_its_note(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S1 on the agent's path: a draft the catalogue offered is admitted for the turn, compiled
    on its definition and labelled exploratory, its note in the answer's caveats."""
    import datetime
    import types
    import uuid

    from libs import clock
    from libs.dataagent_db.models import context
    from services.worker_agent.agentic.tools import query as q
    from services.worker_agent.semantic import compiler as c
    from services.worker_agent.semantic.uncertified import Uncertified
    from services.worker_agent.understand.resolver import DimensionEntry, MetricEntry, Vocabulary

    region = DimensionEntry(uuid.uuid4(), "vung", "Vùng")
    colour = DimensionEntry(uuid.uuid4(), "mau_sac", "Màu")
    entry = MetricEntry(uuid.uuid4(), "SO_CHUYEN", "Số chuyến", False)
    version = c.MetricVersion(
        id=uuid.uuid4(),
        metric_code="SO_CHUYEN",
        display_name="Số chuyến",
        expression="trips",
        filters=(),
        unit="chuyến",
        decimals=0,
        period_semantics="sum_over_period",
        # What the loader kept: the draft's own cuts that the asker may read (S1).
        allowed_dimension_ids=frozenset({region.dimension_id}),
        certified=False,
    )
    draft = Uncertified(entry, version, context.MetricVersion(id=version.id), "draft")
    layer = types.SimpleNamespace(
        vocabulary=Vocabulary(
            metrics=[], dimensions=[region, colour], values=[], synonyms={}, calendar=clock.DEFAULT
        ),
        versions={},
        version_rows={},
        blocked_metric_ids=set(),
        layer=object(),
        datasets={},
    )
    ctx = types.SimpleNamespace(
        layer=layer,
        question="Số chuyến theo vùng",
        today=datetime.date(2026, 11, 3),
        uncertified={"SO_CHUYEN": draft},
        ws=Workspace(),
        org_id=uuid.uuid4(),
        space_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        question_id=uuid.uuid4(),
        as_of=None,
        step_id="s1",
    )
    # A cut outside what the asker may read is refused before anything compiles.
    refused = asyncio.run(
        q.QueryMetric().run(ctx, q.QueryMetricArgs(metric="SO_CHUYEN", group_by=["mau_sac"]))  # type: ignore[arg-type]
    )
    assert not refused.ok and refused.failure == "arguments"
    compiled = types.SimpleNamespace(
        sql="select 1",
        dataset_ids=[uuid.uuid4()],
        columns=["vung", "value"],
        certified=False,
        metric_version_id=version.id,
        business_condition_version_ids=(),
        unit="chuyến",
    )
    monkeypatch.setattr(c, "compile_metric", lambda *_a, **_k: compiled)
    source = types.SimpleNamespace(name="tlc", mode="federated", status="active", kind="postgresql")

    async def source_for(*_a: Any) -> Any:
        return source

    async def run_query(**_k: Any) -> Any:
        return types.SimpleNamespace(
            ok=True, query_run_id=uuid.uuid4(), rows=[["Bronx", 10]], truncated=False
        )

    monkeypatch.setattr(q, "_source_for", source_for)
    monkeypatch.setattr(q, "run_query", run_query)
    monkeypatch.setattr(q, "_secrets", lambda: None)
    monkeypatch.setattr(q.analysis, "additivity_of", lambda *_a: {})
    monkeypatch.setattr(q.unmatched, "note", lambda *_a: None)
    monkeypatch.setattr(q.unmatched, "label_empty", lambda _layer, _cols, rows: rows)
    from services.worker_agent.agentic.tools import coverage as coverage_tool
    from services.worker_agent.semantic import coverage

    async def probe(_ctx: Any, got: Any, grain: str, _filters: Any = None) -> Any:
        assert got is version and grain == "month"
        return coverage.from_rows([("2024-01", 5.0), ("2024-03", 7.0)], "month")

    monkeypatch.setattr(coverage_tool, "_coverage", probe)
    done = asyncio.run(
        q.QueryMetric().run(ctx, q.QueryMetricArgs(metric="SO_CHUYEN", group_by=["vung"]))  # type: ignore[arg-type]
    )
    assert done.ok and done.detail["uncertified"] == "draft"
    ds = ctx.ws.datasets[done.datasets[0]]
    assert ds.trust == "exploratory"
    assert ds.coverage and "chưa được chứng nhận" in ds.coverage
    # No period asked: the figure is over all the data, and says how far it goes (AC-01-01-08).
    assert "dữ liệu mới nhất thuộc tháng 2024-03" in ds.coverage
    assert "chưa được chứng nhận" in done.observation


def test_explore_sql_refuses_a_quantity_no_metric_in_the_catalogue_names() -> None:
    """An explore_sql row is an answer even when the catalogue does not name the quantity."""
    from services.worker_agent.agentic import present_gate

    ws = Workspace()
    ws.add(
        title="Tỷ lệ",
        columns=["ty_le"],
        rows=[[0.12]],
        trust="exploratory",
        tool="explore_sql",
        sql="SELECT 0.12",
    )
    hit = present_gate.before_write(
        mode="analyze",
        ws=ws,
        dropped_members=[],
        unnamed=["ty", "le"],
        out_of_time=[],
    )
    assert hit is None


def test_explore_sql_answer_for_an_uncatalogued_quantity_is_not_an_unnamed_gate() -> None:
    """explore_sql is the reading: the catalogue gap is not handed back, and nothing is asked."""
    import datetime
    import types
    import uuid

    from libs import clock
    from services.worker_agent.agentic import engine
    from services.worker_agent.understand.resolver import MetricEntry

    units = MetricEntry(uuid.uuid4(), "SO_LUONG_BAN_INTERNET", "Số lượng bán Internet", True)
    vocab = types.SimpleNamespace(
        metrics=[units], synonyms={}, dimensions=[], values=[], calendar=clock.DEFAULT
    )
    ws = Workspace()
    ws.add(
        title="Churn",
        columns=["ty_le_roi_bo"],
        rows=[[0.12]],
        trust="exploratory",
        tool="explore_sql",
        sql="SELECT 0.12",
    )
    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(  # type: ignore[arg-type]
            ws=ws,
            question="Tỷ lệ rời bỏ khách hàng năm 2013",
            today=datetime.date(2026, 11, 3),
            layer=types.SimpleNamespace(vocabulary=vocab),
        ),
        plan=_plan({"id": "s1", "tool": "explore_sql", "instruction": "x", "status": "done"}),
    )
    assert turn._unnamed_quantity(state) == []


def test_no_figure_still_blocks_an_all_zero_period() -> None:
    from services.worker_agent.agentic import present_gate

    ws = Workspace()
    ws.add(title="t", columns=["Năm", "Doanh thu"], rows=[[2009, 0]], trust="certified")
    hit = present_gate.before_write(
        mode="analyze",
        ws=ws,
        dropped_members=[],
        unnamed=[],
        out_of_time=[],
    )
    assert hit is not None
    assert hit.target.startswith("Không có số liệu")


def test_certified_metric_still_binds_the_audit() -> None:
    from services.worker_agent.sqlgen import audit_rules
    from tests.unit.worker_agent.test_audit_rules import SPACE, TODAY

    ctx = audit_rules.context_for("Doanh thu năm 2013", SPACE, today=TODAY)
    assert ctx.metric == "Doanh thu"


def test_explore_sql_for_a_catalogued_quantity_is_not_an_unnamed_gate() -> None:
    import datetime
    import types
    import uuid

    from libs import clock
    from services.worker_agent.agentic import engine
    from services.worker_agent.understand.resolver import MetricEntry

    revenue = MetricEntry(uuid.uuid4(), "DOANH_THU_INTERNET", "Doanh thu Internet", True)
    vocab = types.SimpleNamespace(
        metrics=[revenue], synonyms={}, dimensions=[], values=[], calendar=clock.DEFAULT
    )
    ws = Workspace()
    ws.add(
        title="Doanh thu",
        columns=["doanh_thu"],
        rows=[[15359502.36]],
        trust="exploratory",
        tool="explore_sql",
        sql="SELECT SUM(x) FROM f",
    )
    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(  # type: ignore[arg-type]
            ws=ws,
            question="Doanh thu Internet năm 2013",
            today=datetime.date(2026, 11, 3),
            layer=types.SimpleNamespace(vocabulary=vocab),
        ),
        plan=_plan({"id": "s1", "tool": "explore_sql", "instruction": "x", "status": "done"}),
    )
    assert turn._unnamed_quantity(state) == []


def test_a_reading_without_a_metric_is_not_read_as_one() -> None:
    # 25/11: a reading that names no metric raised KeyError in _unnamed_quantity and lost the turn.
    import datetime
    import types
    import uuid

    from libs import clock
    from services.worker_agent.agentic import engine
    from services.worker_agent.understand.resolver import MetricEntry

    revenue = MetricEntry(uuid.uuid4(), "DOANH_THU", "Doanh thu", True)
    vocab = types.SimpleNamespace(
        metrics=[revenue], synonyms={}, dimensions=[], values=[], calendar=clock.DEFAULT
    )
    ws = Workspace()
    ws.add(
        title="Số hợp đồng",
        columns=["so_tai_lieu"],
        rows=[[2]],
        trust="document",
        tool="count_documents",
        reading={"collection": "hop-dong", "measure": "count"},
    )
    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(  # type: ignore[arg-type]
            ws=ws,
            question="Có bao nhiêu hợp đồng phạt trên 5%",
            today=datetime.date(2026, 11, 25),
            layer=types.SimpleNamespace(vocabulary=vocab),
        ),
        plan=_plan({"id": "s1", "tool": "count_documents", "instruction": "x", "status": "done"}),
    )
    assert turn._unnamed_quantity(state) == []


def test_caveats_carry_the_sql_vote_and_leave_out_a_failed_computation() -> None:
    import types
    import uuid

    from services.worker_agent.agentic import engine

    ws = Workspace()
    ws.add(
        title="Số khách hàng 2013",
        columns=["so_khach_hang"],
        rows=[[17429]],
        trust="exploratory",
        tool="explore_sql",
        consensus=(6, 6),
    )
    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(ws=ws, question=""),  # type: ignore[arg-type]
        plan=_plan(
            {"id": "s1", "tool": "explore_sql", "instruction": "a", "status": "done"},
            {"id": "s2", "tool": "analyze", "instruction": "b", "status": "failed"},
        ),
    )
    state.composition = [{"type": "kpi", "id": "b1", "items": [{"dataset": "d1"}]}]
    # Draft sentences the number check dropped are the timeline's, not the reader's caveat.
    state.dropped_sentences = 2
    turn._append_caveats(state)
    caveats = state.composition[-1]["items"]
    assert caveats == [
        "Số khách hàng 2013: SQL thăm dò, chưa qua chỉ số chuẩn; 6/6 cách viết cho cùng kết quả."
    ]
    assert turn._consensus(state) == (6, 6)


def test_steps_that_need_nothing_of_each_other_run_together() -> None:
    plan = _plan(
        {"id": "s1", "tool": "query_metric", "instruction": "a"},
        {"id": "s2", "tool": "query_metric", "instruction": "b"},
        {"id": "s3", "tool": "analyze", "instruction": "c", "depends_on": ["s1", "s2"]},
    )
    assert [s.id for s in p.ready(plan, 3)] == ["s1", "s2"]
    assert all(s.status == "pending" for s in plan.steps)
    plan.steps[0].status = plan.steps[1].status = "done"
    assert [s.id for s in p.ready(plan, 3)] == ["s3"]


def test_a_chart_type_the_rows_do_not_fit_is_changed_and_one_row_is_a_table() -> None:
    ws = Workspace()
    ws.add(
        title="Doanh thu theo tháng",
        columns=["Tháng", "Doanh thu"],
        rows=[["2013-01", "10"], ["2013-02", "-3"], ["2013-03", "12"]],
        trust="certified",
    )
    ws.add(title="Tổng", columns=["Vùng", "Doanh thu"], rows=[["Europe", "5"]], trust="certified")
    # A pie of a month series with a negative month: a line along time instead.
    chart = b.materialize(
        b.BlockDraft(type="chart", dataset="d1", chart_type="pie", x="Tháng", y=["Doanh thu"]),
        ws,
        "b1",
    )
    assert chart["spec"]["chart_type"] == "line"
    assert chart["alternatives"][0] == "line" and "pie" not in chart["alternatives"]
    single = b.materialize(
        b.BlockDraft(type="chart", dataset="d2", chart_type="bar", x="Vùng", y=["Doanh thu"]),
        ws,
        "b2",
    )
    assert single["type"] == "table"


def _gate_state(question: str, ws: Workspace, values: list[Any]) -> Any:
    import datetime
    import types
    import uuid

    from libs import clock
    from services.worker_agent.agentic import engine

    vocab = types.SimpleNamespace(
        metrics=[], synonyms={}, dimensions=[], values=values, calendar=clock.DEFAULT
    )
    return engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(  # type: ignore[arg-type]
            ws=ws,
            question=question,
            today=datetime.date(2026, 11, 3),
            layer=types.SimpleNamespace(vocabulary=vocab),
        ),
        plan=_plan({"id": "s1", "tool": "explore_sql", "instruction": "x", "status": "done"}),
    )


def test_a_word_of_the_metric_asked_is_no_member() -> None:
    """DS-AW eval, 02/12/2026: "units" of "Top 3 products by units sold" is also the account Units;
    the turn replanned to filter on it and was refused as "Chưa lọc theo Units"."""
    import uuid

    from services.worker_agent.understand.resolver import MetricEntry, ValueEntry

    units = MetricEntry(uuid.uuid4(), "SO_LUONG_BAN_INTERNET", "Số lượng bán Internet", True)
    s = _gate_state(
        "Top 3 products by units sold in 2011",
        Workspace(),
        [ValueEntry("tai_khoan", "Units", "Units")],
    )
    s.ctx.layer.vocabulary.metrics = [units]
    s.ctx.layer.vocabulary.synonyms = {"units sold": ("metric", str(units.metric_id))}
    assert turn._named_members(s) == []
    s.ctx.layer.vocabulary.synonyms = {}
    assert turn._named_members(s) == [("tai_khoan", "Units", "Units")]


def test_a_name_filtered_along_one_of_its_cuts_is_taken_into_account() -> None:
    """DS-AW eval, 02/12/2026: "France" is a sales territory, a country sold in and a customer's
    country; filtered on the territory, the turn was sent back four times for the other two."""
    from services.worker_agent.understand.resolver import ValueEntry

    france = [
        ValueEntry("vung", "France", "France"),
        ValueEntry("quoc_gia_ban", "France", "France"),
        ValueEntry("quoc_gia_khach", "France", "France"),
    ]
    question = "Doanh số năm 2012 của vùng bán hàng France"
    ws = Workspace()
    ws.add(
        title="t",
        columns=["Doanh thu"],
        rows=[[2034055.03]],
        trust="certified",
        tool="query_metric",
        query_run_ids=["r1"],
        reading={"metric": "DOANH_THU", "period": "2012", "filters": {"vung": ["France"]}},
    )
    assert turn._dropped_members(_gate_state(question, ws, france)) == []
    # 03/12: value retrieval may return the name along the other cuts only.
    assert turn._dropped_members(_gate_state(question, ws, france[1:])) == []
    assert turn._dropped_members(_gate_state(question, Workspace(), france)) == ["France"]


def test_a_member_the_question_names_but_no_dataset_used_is_refused() -> None:
    from services.worker_agent.understand.resolver import ValueEntry
    from services.worker_agent.understand.value_retrieval import profile_supplements

    bikes = ValueEntry("nhom_hang", "Bikes", "Bikes")
    total = Workspace()
    total.add(
        title="t",
        columns=["doanh_thu"],
        rows=[[16351550.34]],
        trust="exploratory",
        tool="explore_sql",
        sql="SELECT SUM(x) FROM f",
    )
    state = _gate_state("Doanh thu Internet nhóm hàng Bikes năm 2013", total, [bikes])
    assert turn._dropped_members(state) == ["Bikes"]
    state.gate_retries = turn.MAX_GATE_RETRIES
    asyncio.run(turn.compose(state))
    assert state.refused == "Chưa lọc theo Bikes" and state.refusal_code == "UNRESOLVED_ENTITY"

    filtered = Workspace()
    filtered.add(
        title="t",
        columns=["doanh_thu"],
        rows=[[15359502.36]],
        trust="exploratory",
        tool="explore_sql",
        sql="SELECT SUM(x) FROM f WHERE category = 'Bikes'",
    )
    assert (
        turn._dropped_members(
            _gate_state("Doanh thu Internet nhóm hàng Bikes năm 2013", filtered, [bikes])
        )
        == []
    )

    # Empty value_index: loader would merge column-profile top_values (RES-03).
    from_profile = [
        ValueEntry(dim, code, label)
        for dim, code, label in profile_supplements(
            [],
            [
                (
                    "nhom_hang",
                    [{"value": "Bikes", "count": 40}, {"value": "Components", "count": 20}],
                )
            ],
        )
    ]
    assert turn._dropped_members(
        _gate_state("Doanh thu Internet nhóm hàng Bikes năm 2013", total, from_profile)
    ) == ["Bikes"]
    assert (
        turn._dropped_members(_gate_state("Doanh thu Internet nhóm hàng Bikes năm 2013", total, []))
        == []
    )


def test_an_answer_that_read_numbers_shows_them() -> None:
    """F0 (17/11/2026): "Doanh thu năm 2013" kept only a callout, and a headline showed "{{F1}}".
    The words are the reporter's (wave 2): the server shows the data and checks the numbers."""
    import types
    import uuid

    from services.worker_agent.agentic import engine

    ws = Workspace()
    total = ws.add(
        title="t",
        columns=["Doanh thu"],
        rows=[[49926384.4972]],
        trust="certified",
        tool="query_metric",
        unit="USD",
    )
    top = ws.add(
        title="t",
        columns=["Đại lý", "Doanh thu đại lý"],
        rows=[["Roadway Bicycle Supply", "436921.6551"], ["Field Trip Store", "427305.5875"]],
        trust="certified",
        tool="query_metric",
        unit="USD",
    )
    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(ws=ws, question=""),  # type: ignore[arg-type]
        plan=_plan({"id": "s1", "tool": "query_metric", "instruction": "x", "status": "done"}),
    )
    # The last dataset read, as a table when it has rows to name; one number is a KPI.
    shown = turn._data_block(state, "b2")
    assert shown is not None and shown["type"] == "table" and shown["dataset"] == top.id
    del ws.datasets[top.id]
    kpi = turn._data_block(state, "b2")
    assert kpi is not None and kpi["type"] == "kpi" and kpi["items"][0]["value"] == 49926384.4972
    assert turn._shown_dataset(kpi) == total.id

    # The headline is filled and checked like any sentence.
    known = {"F1": verify.Fact("F1", 768.0751, "768,08", "Giá trị đơn")}
    assert verify.fill("Giá trị đơn bình quân là {{F1}} USD", known, set()).text == (
        "Giá trị đơn bình quân là 768,08 USD"
    )
    assert verify.fill("Doanh thu đạt 49.926.384,50 USD", known, set()).text == ""
    # A fact typed without its tag, rounded as written, is that fact (02/12/2026: the reporter
    # types figures and every such sentence was dropped, leaving answers with no text).
    typed = {
        "F1": verify.Fact("F1", 1874360.29, "1.874.360,29", "Doanh thu"),
        "F2": verify.Fact("F2", 33.4182, "33,42", "Tỷ trọng"),
    }
    for sentence in (
        "Doanh thu là 1.874.360,29 USD.",
        "Doanh thu là 1,874,360.29 USD.",
        "Doanh thu khoảng 1.874.360 USD.",
        "Europe chiếm 33,4%.",
    ):
        assert verify.fill(sentence, typed, set()).text == sentence, sentence
    assert verify.fill("Doanh thu là 1.874.361 USD.", typed, set()).text == ""
    assert verify.fill("Europe chiếm 33,5%.", typed, set()).text == ""
    # A small whole number is not matched to a count by chance.
    small = {"F1": verify.Fact("F1", 37.0, "37", "Số đại lý")}
    assert verify.fill("Doanh thu tăng 37%.", small, set()).text == ""
    # The change between two facts of one column, as the analyst writes it, is traced too
    # (03/12/2026: the YoY sentence was dropped for its difference).
    margins = {
        "F1": verify.Fact("F1", 41.5612, "41,56", "d1 · tổng · Biên lợi nhuận gộp"),
        "F2": verify.Fact("F2", 41.3747, "41,37", "d2 · tổng · Biên lợi nhuận gộp"),
    }
    for sentence in (
        "Biên gộp 2013 là {{F2}}%, thấp hơn 0,19 điểm % so với 2012.",
        "Biên gộp giảm 0,45% so với 2012.",
    ):
        assert verify.fill(sentence, margins, {"2012", "2013"}).text, sentence
    assert verify.fill("Biên gộp giảm 0,31 điểm %.", margins, set()).text == ""
    # Two facts of different columns are not compared, nor the facts of a long column.
    mixed = {
        "F1": verify.Fact("F1", 41.56, "41,56", "d1 · tổng · Biên lợi nhuận gộp"),
        "F2": verify.Fact("F2", 41.37, "41,37", "d2 · tổng · Số đơn"),
    }
    assert verify.fill("Chênh 0,19.", mixed, set()).text == ""
    long = {
        f"F{i}": verify.Fact(f"F{i}", 10.0 + i * 1.37, "", "d1 · tháng · Doanh thu")
        for i in range(1, verify.DERIVED_GROUP + 2)
    }
    assert verify.fill("Chênh 1,37.", long, set()).text == ""


def test_explain_change_tries_real_cuts_shows_two_and_tells_the_reporter_the_direction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F3 (q7, "Vì sao doanh thu tháng 8/2013 giảm?"): the month rose, the answer explained a fall
    by "Năm tài chính", a calendar cut two compared periods always differ by. The direction the
    totals went is given to the reporter as structured input (<changes>), which says the premise
    is false in its own words (wave 2: the server no longer writes that sentence)."""
    import datetime
    import types
    import uuid

    from services.worker_agent.agentic import engine
    from services.worker_agent.agentic.tools import explain
    from services.worker_agent.agentic.tools.base import ToolResult
    from services.worker_agent.understand.resolver import DimensionEntry

    dims = {
        "nam_tai_chinh": ("Năm tài chính", [["FY2014", 110, 100]]),
        "vung": ("Vùng", [["Europe", 60, 40], ["Pacific", 50, 60]]),
        "nhom_hang": ("Nhóm hàng", [["Bikes", 100, 90], ["Clothing", 10, 10]]),
        "kenh": ("Kênh", [["Online", 110, 100]]),
    }
    monkeypatch.setattr(
        explain.analyst,
        "describe_metric",
        lambda _layer, _code: {
            "name": "Doanh thu",
            "dimensions": [{"dimension": c, "name": n} for c, (n, _) in dims.items()],
        },
    )
    ws = Workspace()
    asked: list[list[str]] = []

    async def run(_self: Any, _ctx: Any, args: Any) -> ToolResult:
        asked.append(list(args.group_by))
        if not args.group_by:
            ds = ws.add(
                title="t", columns=["value", "base_value"], rows=[[110, 100]], trust="certified"
            )
        else:
            cut = args.group_by[0]
            ds = ws.add(
                title="t",
                columns=[cut, "value", "base_value"],
                rows=dims[cut][1],
                trust="certified",
            )
        return ToolResult(True, "ok", [ds.id])

    monkeypatch.setattr(explain.QueryMetric, "run", run)
    ctx = types.SimpleNamespace(
        ws=ws,
        layer=types.SimpleNamespace(
            vocabulary=types.SimpleNamespace(
                dimensions=[DimensionEntry(uuid.uuid4(), c, n) for c, (n, _) in dims.items()]
            ),
            versions={},
            blocked_metric_ids=frozenset(),
        ),
        changes=[],
        step_id="s1",
    )
    done = asyncio.run(
        explain.ExplainChange().run(
            ctx,  # type: ignore[arg-type]
            explain.ExplainChangeArgs(metric="DOANH_THU", period="2013-08"),
        )
    )
    assert done.ok
    # The calendar cut is never tried; the total is read first.
    assert asked == [[], ["vung"], ["nhom_hang"], ["kenh"]]
    # One member holds all of a change: it explains nothing. The two real cuts are shown.
    shown = [ws.datasets[d].title for d in done.datasets]
    # Ranked by concentration: all of Nhóm hàng's change is Bikes', Vùng's is split.
    assert shown == ["Đóng góp vào thay đổi theo Nhóm hàng", "Đóng góp vào thay đổi theo Vùng"]
    assert ctx.changes == [
        {
            "metric": "DOANH_THU",
            "name": "Doanh thu",
            "period": "2013-08",
            "compare_to": "previous_period",
            "now": 110,
            "then": 100,
            "unit": None,
        }
    ]

    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(  # type: ignore[arg-type]
            question="Vì sao doanh thu tháng 8/2013 giảm?",
            changes=ctx.changes,
            today=datetime.date(2026, 11, 17),
        ),
    )
    said = turn._changes_text(state)
    assert said == "Doanh thu kỳ 2013-08 so với kỳ trước: tăng"
    # No number reaches the reporter outside a figure tag.
    assert "110" not in said and "100" not in said


def test_explain_change_splits_the_change_over_the_metrics_it_is_made_of(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AN-07 (Elton's input/output metrics): Internet revenue is orders * order value by its
    definitions, so "vì sao doanh thu Internet tăng" also says how much more orders and a lower
    order value each moved it; the split adds up to the change and is derived, not certified."""
    import types
    import uuid

    from services.worker_agent.agentic import narrate
    from services.worker_agent.agentic.tools import explain
    from services.worker_agent.agentic.tools.base import ToolResult
    from services.worker_agent.semantic import compiler as c

    def version(code: str, name: str, expression: str, unit: str) -> c.MetricVersion:
        return c.MetricVersion(
            id=uuid.uuid4(),
            metric_code=code,
            display_name=name,
            expression=expression,
            filters=(),
            unit=unit,
            decimals=0,
            period_semantics="sum_over_period",
            allowed_dimension_ids=frozenset(),
            certified=True,
        )

    versions = {
        uuid.uuid4(): version("DTI", "Doanh thu Internet", "doanh_thu_internet", "USD"),
        uuid.uuid4(): version("SO_DON", "Số đơn", "so_don", "đơn"),
        uuid.uuid4(): version("AOV", "Giá trị đơn", "doanh_thu_internet / so_don", "USD"),
    }
    monkeypatch.setattr(
        explain.analyst,
        "describe_metric",
        lambda _layer, _code: {"name": "Doanh thu Internet", "dimensions": []},
    )
    ws = Workspace()
    totals = {"DTI": [660_000, 600_000], "SO_DON": [1200, 1000], "AOV": [550, 600]}
    asked: list[str] = []

    async def run(_self: Any, _ctx: Any, args: Any) -> ToolResult:
        asked.append(args.metric)
        unit = {"DTI": "USD", "SO_DON": "đơn", "AOV": "USD"}[args.metric]
        ds = ws.add(
            title=args.metric,
            columns=["value", "base_value"],
            rows=[totals[args.metric]],
            trust="certified",
            unit=unit,
            query_run_ids=[f"q-{args.metric}"],
        )
        return ToolResult(True, "ok", [ds.id])

    monkeypatch.setattr(explain.QueryMetric, "run", run)
    ctx = types.SimpleNamespace(
        ws=ws,
        layer=types.SimpleNamespace(
            vocabulary=types.SimpleNamespace(dimensions=[]),
            versions=versions,
            blocked_metric_ids=frozenset(),
        ),
        changes=[],
        step_id="s1",
    )
    done = asyncio.run(
        explain.ExplainChange().run(
            ctx,  # type: ignore[arg-type]
            explain.ExplainChangeArgs(metric="DTI", period="2013-Q4"),
        )
    )
    assert done.ok, done.observation
    assert asked == ["DTI", "SO_DON", "AOV"]
    split = ws.datasets[done.datasets[0]]
    assert split.title == "Đóng góp vào thay đổi theo chỉ số thành phần"
    assert split.trust == "derived"
    assert split.query_run_ids == ["q-SO_DON", "q-AOV"]
    assert split.columns[3] == "Đóng góp vào thay đổi của Doanh thu Internet (USD)"
    assert [r[0] for r in split.rows] == [
        "Số đơn (đơn)",
        "Giá trị đơn (USD)",
        "Tổng thay đổi của Doanh thu Internet (USD)",
    ]
    # The parts, then the change they add up to: a row of its own, so the change is never read
    # off a part's contribution.
    assert [r[3] for r in split.rows] == [115_000, -55_000, 60_000]
    assert split.rows[-1][1:3] == [660_000, 600_000]
    assert done.detail["components"] == "Doanh thu Internet = Số đơn \u00d7 Giá trị đơn"
    assert "theo chỉ số thành phần, không phải nguyên nhân" in done.observation
    line = narrate.said("explain_change", done, ws, None)
    assert "Số đơn (đơn) +115.000" in line
    assert "Giá trị đơn (USD) -55.000" in line
    assert line.endswith("Tổng thay đổi của Doanh thu Internet (USD) +60.000.")

    # A split that does not reconcile with the metric's own change is not shown.
    totals["AOV"] = [500, 600]
    ws.datasets.clear()
    ctx.changes.clear()
    failed = asyncio.run(
        explain.ExplainChange().run(
            ctx,  # type: ignore[arg-type]
            explain.ExplainChangeArgs(metric="DTI", period="2013-Q4"),
        )
    )
    assert not failed.ok


def test_figures_that_are_all_zero_are_no_answer() -> None:
    zero = Workspace()
    zero.add(title="t", columns=["Năm", "Doanh thu"], rows=[[2009, 0]], trust="certified")
    assert turn._no_figure(zero)
    some = Workspace()
    some.add(title="t", columns=["Năm", "Doanh thu"], rows=[[2013, 5]], trust="certified")
    assert not turn._no_figure(some)


def test_a_sql_that_ran_is_audited_against_the_question() -> None:
    import types

    from services.worker_agent.agentic.tools import query
    from services.worker_agent.llm import Reply

    seen: list[str] = []

    class Model:
        async def json_chat(self, role, system, user, output, **_):  # type: ignore[no-untyped-def]
            seen.append(user)
            return Reply(
                output(passed=False, reason="reads the sales quota, not revenue"), "m", 9, 1
            )

    ctx = types.SimpleNamespace(question="Doanh thu năm 2013", model=Model())
    audit = asyncio.run(
        query._audit(
            ctx,  # type: ignore[arg-type]
            "tổng doanh thu 2013",
            "dw.fact_sales_quota(amount, year)",
            "SELECT SUM(amount) FROM dw.fact_sales_quota WHERE year = 2013",
            ["sum"],
            [[29507000]],
        )
    )
    assert audit is not None and not audit.passed and "quota" in audit.reason
    assert "<sql>" in seen[0] and "29507000" in seen[0] and "Doanh thu năm 2013" in seen[0]


def test_explore_skips_sql_the_audit_already_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """RES-02: a statement audited as the wrong quantity must not run again."""
    import uuid
    from collections.abc import Sequence

    from services.worker_agent.query.executor import QueryOutcome
    from services.worker_agent.sqlgen import run as sql_run
    from services.worker_agent.sqlgen.check import fingerprint
    from services.worker_agent.sqlgen.generate import Candidate
    from services.worker_agent.sqlgen.schema import Col, Linked, Tbl

    bad = "SELECT SUM(amount) FROM dw.fact_sales_quota WHERE year = 2013"
    good = "SELECT SUM(sales_amount) FROM dw.fact_internet_sales WHERE year = 2013"
    tables = [
        Tbl(
            dataset_id=uuid.uuid4(),
            schema="dw",
            name="fact_sales_quota",
            label="quota",
            columns=(Col("amount", "amount", "decimal"), Col("year", "year", "integer")),
        ),
        Tbl(
            dataset_id=uuid.uuid4(),
            schema="dw",
            name="fact_internet_sales",
            label="sales",
            columns=(
                Col("sales_amount", "sales", "decimal"),
                Col("year", "year", "integer"),
            ),
        ),
    ]
    linked = Linked(tables=tables, fks=[], values=[])
    ran: list[str] = []

    async def fake_candidates(*_a, refuse: Sequence[str] = (), **_k):  # type: ignore[no-untyped-def]
        assert fingerprint(bad, "postgres") in {fingerprint(s, "postgres") for s in refuse}
        return [
            Candidate("skeleton", bad),
            Candidate("examples", good),
            Candidate("divide", bad),
            Candidate("skeleton", good),
            Candidate("examples", bad),
            Candidate("divide", good),
        ]

    async def run_sql(sql: str) -> QueryOutcome:
        ran.append(sql)
        return QueryOutcome(
            query_run_id=uuid.uuid4(),
            status="succeeded",
            columns=[{"name": "sum"}],
            rows=[[1]],
            truncated=False,
            sql=sql,
            error=None,
        )

    monkeypatch.setattr(sql_run, "candidates", fake_candidates)
    monkeypatch.setattr(sql_run, "problems", lambda *_a, **_k: [])
    found = asyncio.run(
        sql_run.explore(
            gateway=None,  # type: ignore[arg-type]
            question="Doanh thu năm 2013",
            linked=linked,
            dialect="postgres",
            examples=[],
            run_sql=run_sql,
            refuse=(fingerprint(bad, "postgres"),),
        )
    )
    assert found.decision != "failed" and found.sql is not None
    assert fingerprint(found.sql, "postgres") == fingerprint(good, "postgres")
    assert all(fingerprint(s, "postgres") != fingerprint(bad, "postgres") for s in ran)
    assert any(t.get("status") == "rejected" for t in found.tried)


def _explore_sql_ctx(
    monkeypatch: pytest.MonkeyPatch, fake_explore: Any, model: Any, refused: list[str]
) -> Any:
    """A ToolContext for ExploreSql over one federated source, with `fake_explore` as the vote."""
    import datetime
    import types
    import uuid

    from libs import clock
    from services.worker_agent.agentic.tools.base import ToolContext
    from services.worker_agent.agentic.workspace import Workspace
    from services.worker_agent.understand.resolver import MetricEntry

    query = "services.worker_agent.agentic.tools.query"
    monkeypatch.setattr(f"{query}.explore", fake_explore)
    # The catalogue rules (AE-07) read a whole SpaceLayer this test does not build; the explore
    # they would feed is faked, so they have nothing to check here.
    monkeypatch.setattr(
        "services.worker_agent.sqlgen.audit_rules.context_for", lambda *_a, **_k: None
    )

    async def fake_load_space(*_a, **_k):
        return types.SimpleNamespace(schema=types.SimpleNamespace(examples=[]), source_of={})

    monkeypatch.setattr(f"{query}.load_space", fake_load_space)
    monkeypatch.setattr(
        f"{query}.link_named",
        lambda *_a, **_k: types.SimpleNamespace(tables=[types.SimpleNamespace(qualified="dw.t")]),
    )
    monkeypatch.setattr(f"{query}.keep_one_source", lambda linked, _src: (linked, uuid.uuid4()))

    class _Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def get(self, *_a, **_k):
            return types.SimpleNamespace(
                id=uuid.uuid4(), name="aw", kind="postgresql", mode="federated", status="active"
            )

        def expunge(self, _):
            return None

    monkeypatch.setattr(f"{query}.scoped_session", lambda *_a, **_k: _Session())
    monkeypatch.setattr(f"{query}.schema_text", lambda _l: "schema")

    revenue = MetricEntry(uuid.uuid4(), "DOANH_THU", "Doanh thu", True)
    return ToolContext(
        org_id=uuid.uuid4(),
        space_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        question_id=uuid.uuid4(),
        question="Doanh thu năm 2013",
        today=datetime.date(2026, 11, 5),
        as_of=None,
        purpose=None,
        layer=types.SimpleNamespace(  # type: ignore[arg-type]
            vocabulary=types.SimpleNamespace(
                metrics=[revenue], synonyms={}, dimensions=[], values=[], calendar=clock.DEFAULT
            ),
            members_bounded=False,
        ),
        model=model,
        ws=Workspace(),
        refused_sql=refused,
    )


def test_explore_sql_bans_audited_sql_on_the_shared_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After an audit miss, the fingerprint stays on ToolContext for the next explore / replan."""
    import uuid

    from services.worker_agent.agentic.tools.query import ExploreSql, ExploreSqlArgs
    from services.worker_agent.llm import Reply
    from services.worker_agent.sqlgen.check import fingerprint
    from services.worker_agent.sqlgen.run import Exploration

    bad_sql = "SELECT SUM(amount) FROM dw.fact_sales_quota WHERE year = 2013"
    calls = {"n": 0}

    class Model:
        async def json_chat(self, role, system, user, output, **_):  # type: ignore[no-untyped-def]
            return Reply(
                output(passed=False, reason="reads the sales quota, not revenue"), "m", 3, 1
            )

    async def fake_explore(*_a, refuse=(), **_k):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        assert (
            fingerprint(bad_sql, "postgres") in {fingerprint(s, "postgres") for s in refuse}
            or calls["n"] == 1
        )
        return Exploration(
            decision="answer",
            confidence=1.0,
            agreeing=6,
            sql=bad_sql,
            columns=["sum"],
            rows=[[29507000]],
            query_run_id=uuid.uuid4(),
            tried=[{"method": "skeleton", "sql": bad_sql, "status": "ran"}],
            tokens=1,
            models=["m"],
        )

    shared: list[str] = []
    ctx = _explore_sql_ctx(monkeypatch, fake_explore, Model(), shared)
    result = asyncio.run(ExploreSql().run(ctx, ExploreSqlArgs(question="doanh thu 2013")))
    assert not result.ok
    assert "quota" in result.observation
    assert shared and fingerprint(bad_sql, "postgres") in shared
    assert calls["n"] == 2


def test_explore_sql_reads_no_other_table_for_one_that_is_not_here(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import types
    import uuid

    from services.worker_agent.agentic.tools.query import ExploreSql, ExploreSqlArgs
    from services.worker_agent.sqlgen.schema import Schema, Tbl

    async def never(*_a, **_k):  # type: ignore[no-untyped-def]
        raise AssertionError("no SQL is written")

    async def space(*_a, **_k):  # type: ignore[no-untyped-def]
        table = Tbl(uuid.uuid4(), "ws_1", "ingest_customers_1", "customers", ())
        return types.SimpleNamespace(schema=Schema([table]), source_of={})

    ctx = _explore_sql_ctx(monkeypatch, never, None, [])
    monkeypatch.setattr("services.worker_agent.agentic.tools.query.load_space", space)
    ctx.question = "Bảng shop.t có bao nhiêu dòng?"
    result = asyncio.run(
        ExploreSql().run(ctx, ExploreSqlArgs(question="Đếm số dòng", tables=["shop.t"]))
    )
    assert not result.ok and result.clarify is not None
    assert "shop.t" in result.clarify.question and "customers" in result.clarify.question


def test_explore_sql_asks_back_when_too_few_ways_agree(monkeypatch: pytest.MonkeyPatch) -> None:
    """D74: at ≤ 2/6 no dataset is kept, no number reaches the answer, the asker is asked."""
    import uuid

    from services.worker_agent.agentic.tools.query import ExploreSql, ExploreSqlArgs
    from services.worker_agent.sqlgen.run import Exploration

    class Model:
        async def json_chat(self, *_a, **_k):  # type: ignore[no-untyped-def]
            raise AssertionError("the SQL audit is not asked about a number never shown")

    async def fake_explore(*_a, **_k):  # type: ignore[no-untyped-def]
        sql = "SELECT SUM(amount) FROM dw.t"
        return Exploration(
            decision="ask",
            confidence=2 / 6,
            agreeing=2,
            sql=sql,
            columns=["sum"],
            rows=[[123]],
            query_run_id=uuid.uuid4(),
            tried=[{"method": "skeleton", "sql": sql, "status": "ran"}] * 6,
            tokens=1,
            models=["m"],
        )

    ctx = _explore_sql_ctx(monkeypatch, fake_explore, Model(), [])
    result = asyncio.run(ExploreSql().run(ctx, ExploreSqlArgs(question="doanh thu 2013")))
    assert not result.ok and result.datasets == [] and not ctx.ws.datasets
    assert result.clarify is not None and "2/6" in result.clarify.question
    assert result.detail["consensus"] == [2, 6]
    assert "123" not in result.observation


def test_a_lookup_and_one_governed_query_is_a_simple_question() -> None:
    import types
    import uuid

    from services.worker_agent.agentic import engine

    one = Workspace()
    one.add(title="t", columns=["v"], rows=[[1]], trust="certified")

    def state(*steps: dict[str, Any], ws: Workspace = one) -> engine.State:
        return engine.State(
            event=types.SimpleNamespace(),  # type: ignore[arg-type]
            question_id=uuid.uuid4(),
            model=types.SimpleNamespace(),  # type: ignore[arg-type]
            ctx=types.SimpleNamespace(ws=ws, question=""),  # type: ignore[arg-type]
            plan=_plan(*steps),
        )

    assert turn.simple(
        state(
            {"id": "s1", "tool": "search_catalog", "instruction": "a"},
            {"id": "s2", "tool": "query_metric", "instruction": "b"},
        )
    )
    assert not turn.simple(state({"id": "s1", "tool": "explore_sql", "instruction": "a"}))
    assert not turn.simple(
        state(
            {"id": "s1", "tool": "query_metric", "instruction": "a"},
            {"id": "s2", "tool": "query_metric", "instruction": "b"},
        )
    )


def test_citation_markers_off_format_are_repaired_and_unknown_ones_dropped() -> None:
    text = "Theo quy định [ID:1] và báo cáo 【2】, xem thêm [^3] và [7]."
    assert (
        verify.repair_citations(text, {1, 2, 3})
        == "Theo quy định [1] và báo cáo [2], xem thêm [3] và ."
    )


def test_signals_turn_quality_freshness_and_moved_structure_into_caveats(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import contextlib
    import datetime
    import types
    import uuid

    from services.worker_agent.agentic import signals

    table, metric = uuid.uuid4(), uuid.uuid4()
    ws = Workspace()
    ws.add(
        title="Doanh thu",
        columns=["v"],
        rows=[[1]],
        trust="certified",
        sources=[str(table)],
        reading={"metric": "DT", "metric_id": str(metric), "group_by": [], "filters": {}},
    )
    certified = datetime.datetime(2026, 10, 1, tzinfo=datetime.UTC)
    layer = types.SimpleNamespace(
        datasets={
            table: types.SimpleNamespace(
                display_name="Bán hàng", table_name="f", quality_state="blocked"
            )
        },
        version_rows={metric: types.SimpleNamespace(certified_at=certified)},
    )
    results = iter(
        [
            [types.SimpleNamespace(member_ref=table, freshness_state="fresh")],
            [
                types.SimpleNamespace(
                    dataset_id=table, version=2, valid_from=certified + datetime.timedelta(days=3)
                )
            ],
        ]
    )

    class Session:
        async def scalars(self, _query: object) -> Any:
            return types.SimpleNamespace(all=lambda: next(results))

    @contextlib.asynccontextmanager
    async def scoped(*_a: object) -> Any:
        yield Session()

    monkeypatch.setattr(signals, "scoped_session", scoped)

    async def not_late(*_args: object) -> list[str]:
        # Late sources are read from ingest jobs (integration test_housekeeping).
        return []

    monkeypatch.setattr(signals, "late_data", not_late)
    # A table whose pipeline last failed is read from pipeline runs (integration test_pipelines).
    monkeypatch.setattr(signals, "stale_pipeline_tables", not_late)
    from services.worker_agent import quality_gate

    # DF-08: the one gate decides; a held-back table hands the turn to the governed path, which
    # refuses with QUALITY_BLOCKED, and a failing lower rule is a caveat.
    gates = iter(
        [
            quality_gate.Gate(
                blocked=[quality_gate.Held(table, "Bán hàng", "có kiểm tra chất lượng mức cao")]
            ),
            quality_gate.Gate(
                warnings=[quality_gate.Held(table, "Bán hàng", "có kiểm tra chất lượng chưa đạt")]
            ),
        ]
    )

    async def check(*_a: object, **_k: object) -> quality_gate.Gate:
        return next(gates)

    monkeypatch.setattr(signals.quality_gate, "check", check)
    ctx = types.SimpleNamespace(ws=ws, layer=layer, org_id=uuid.uuid4(), user_id=uuid.uuid4())
    found = asyncio.run(signals.read(ctx))  # type: ignore[arg-type]
    assert found.out_of_time == ["Bán hàng"]
    assert any("đổi cấu trúc" in c for c in found.caveats)
    results = iter(
        [
            [types.SimpleNamespace(member_ref=table, freshness_state="fresh")],
            [],
        ]
    )
    found = asyncio.run(signals.read(ctx))  # type: ignore[arg-type]
    assert not found.out_of_time
    assert found.caveats == ["Bảng Bán hàng có kiểm tra chất lượng chưa đạt."]


def _cancel_state() -> Any:
    import types
    import uuid

    from services.worker_agent.agentic import engine

    return engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        plan=_plan(
            {"id": "s1", "tool": "query_metric", "instruction": "a", "status": "running"},
            {"id": "s2", "tool": "query_metric", "instruction": "b", "status": "done"},
        ),
    )


def test_a_cancel_stops_the_running_node_and_skips_its_steps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from services.worker_agent.agentic import engine

    asked: list[bool] = []

    async def requested(_qid: str) -> bool:
        asked.append(True)
        return len(asked) > 1  # not before the node starts; on its first poll

    turn.patch(monkeypatch, "is_cancel_requested", requested)
    turn.patch(monkeypatch, "CANCEL_POLL_SECONDS", 0.01)
    finished: list[bool] = []

    async def slow(_s: Any) -> None:
        await asyncio.sleep(5)
        finished.append(True)

    state = _cancel_state()
    asyncio.run(engine._cancellable(slow)(state))
    assert state.cancelled and finished == []
    assert [st.status for st in state.plan.steps] == ["skipped", "done"]
    assert engine._or_stop(lambda _s: "act")(state) == "persist"


def test_a_cancel_asked_before_a_node_starts_runs_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from services.worker_agent.agentic import engine

    async def requested(_qid: str) -> bool:
        return True

    turn.patch(monkeypatch, "is_cancel_requested", requested)
    ran: list[bool] = []

    async def node(_s: Any) -> None:
        ran.append(True)

    state = _cancel_state()
    asyncio.run(engine._cancellable(node)(state))
    assert state.cancelled and ran == []


# ---- AGC-02: what a failed step does next depends on why it failed


class _Args(__import__("pydantic").BaseModel):
    n: int = 0


def _step_world(
    monkeypatch: pytest.MonkeyPatch, results: list[Any], *, timeout: float = 5.0
) -> Any:
    """A state whose only tool answers `results` in turn, and an executor that records the error it
    was asked to fix and writes n + 1."""
    import datetime
    import types
    import uuid

    from services.worker_agent.agentic import engine
    from services.worker_agent.agentic.tools import Tool, ToolContext, ToolResult

    runs: list[int] = []
    fixes: list[str] = []

    class Fake(Tool):
        name = "fake"
        title = "Fake"
        description = "fake"
        Args = _Args
        timeout_seconds = timeout

        async def run(self, ctx: ToolContext, args: Any) -> ToolResult:
            runs.append(args.n)
            r = results[min(len(runs), len(results)) - 1]
            if r == "hang":
                await asyncio.sleep(10)
            return r if isinstance(r, ToolResult) else ToolResult(True, "ok")

    async def json_chat(_role: str, _system: str, user: str, *_a: Any, **_k: Any) -> Any:
        fixes.append(user.rsplit("Lần trước lỗi: ", 1)[-1] if "Lần trước lỗi" in user else "")
        return types.SimpleNamespace(content=turn.ExecutorReply(args={"n": len(fixes)}))

    monkeypatch.setitem(turn.TOOLS, "fake", Fake())
    turn.patch(monkeypatch, "TRANSIENT_PAUSE_SECONDS", 0)
    turn.patch(monkeypatch, "_situation", lambda _s: "")
    turn.patch(monkeypatch, "_progress", lambda _s: "")
    ctx = ToolContext(
        org_id=uuid.uuid4(),
        space_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        question_id=uuid.uuid4(),
        question="q",
        today=datetime.date(2026, 11, 4),
        as_of=None,
        purpose=None,
        layer=types.SimpleNamespace(),  # type: ignore[arg-type]
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ws=Workspace(),
    )
    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=ctx.question_id,
        model=types.SimpleNamespace(json_chat=json_chat),  # type: ignore[arg-type]
        ctx=ctx,
        plan=_plan(
            {"id": "s1", "tool": "fake", "instruction": "a", "args": {"n": 0}},
            {"id": "s2", "tool": "fake", "instruction": "b", "depends_on": ["s1"]},
        ),
    )
    return types.SimpleNamespace(turn=turn, state=state, runs=runs, fixes=fixes)


def _failed(failure: str) -> Any:
    from services.worker_agent.agentic.tools import ToolResult

    return ToolResult(False, f"lỗi {failure}", failure=failure)  # type: ignore[arg-type]


def test_the_executor_is_not_handed_the_plans_invalid_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import types

    w = _step_world(monkeypatch, ["ok"])
    asked: list[str] = []

    async def json_chat(_role: str, _system: str, user: str, *_a: Any, **_k: Any) -> Any:
        asked.append(user)
        return types.SimpleNamespace(content=w.turn.ExecutorReply(args={"n": 7}))

    w.state.model = types.SimpleNamespace(json_chat=json_chat)
    step = w.state.plan.steps[0]
    # As the planner wrote "analysis": "luy_ke": a value outside the schema.
    step.args = {"n": "luy_ke"}
    result = asyncio.run(w.turn._run_step(w.state, step))
    assert result.ok and w.runs == [7]
    assert "luy_ke" not in asked[0]
    assert "Đã bỏ các tham số kế hoạch sai schema: n" in asked[0]


def test_wrong_arguments_are_written_again_with_the_error(monkeypatch: pytest.MonkeyPatch) -> None:
    w = _step_world(monkeypatch, [_failed("arguments"), "ok"])
    result = asyncio.run(w.turn._run_step(w.state, w.state.plan.steps[0]))
    assert result.ok and w.runs == [0, 1] and w.fixes == ["lỗi arguments"]


def test_a_transient_failure_runs_the_same_arguments_once_more(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = _step_world(monkeypatch, [_failed("transient")])
    result = asyncio.run(w.turn._run_step(w.state, w.state.plan.steps[0]))
    assert not result.ok and w.runs == [0, 0] and w.fixes == []


def test_a_logic_or_unavailable_failure_is_not_tried_again(monkeypatch: pytest.MonkeyPatch) -> None:
    for kind in ("logic", "unavailable", "forbidden"):
        w = _step_world(monkeypatch, [_failed(kind)])
        result = asyncio.run(w.turn._run_step(w.state, w.state.plan.steps[0]))
        assert result.failure == kind and w.runs == [0], kind


def test_wrong_arguments_stop_at_the_step_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    w = _step_world(monkeypatch, [_failed("arguments")])
    asyncio.run(w.turn._run_step(w.state, w.state.plan.steps[0]))
    assert len(w.runs) == w.turn.STEP_ATTEMPTS


def test_a_tool_past_its_timeout_is_a_transient_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    w = _step_world(monkeypatch, ["hang"], timeout=0.01)
    result = asyncio.run(w.turn._run_step(w.state, w.state.plan.steps[0]))
    assert result.failure == "transient" and w.runs == [0, 0]


def test_a_forbidden_step_is_not_replanned_and_its_dependents_are_skipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = _step_world(monkeypatch, [_failed("forbidden")])
    asyncio.run(w.turn.act(w.state))
    assert w.state.failed is None and w.state.plan.steps[0].status == "failed"
    assert w.turn.after_act(w.state) == "act"
    assert p.ready(w.state.plan, 3) == [] and w.state.plan.steps[1].status == "skipped"

    w = _step_world(monkeypatch, [_failed("logic")])
    asyncio.run(w.turn.act(w.state))
    assert w.state.failed is w.state.plan.steps[0] and w.turn.after_act(w.state) == "replan"


def test_a_metric_the_asker_is_denied_is_a_forbidden_failure() -> None:
    import types

    from services.worker_agent.agentic.tools.query import QueryMetric, QueryMetricArgs

    metric = types.SimpleNamespace(code="revenue", metric_id=1)
    layer = types.SimpleNamespace(
        vocabulary=types.SimpleNamespace(metrics=[metric]),
        versions={1: object()},
        blocked_metric_ids={1},
    )
    ctx = types.SimpleNamespace(layer=layer)
    denied = asyncio.run(QueryMetric().run(ctx, QueryMetricArgs(metric="revenue")))  # type: ignore[arg-type]
    unknown = asyncio.run(QueryMetric().run(ctx, QueryMetricArgs(metric="profit")))  # type: ignore[arg-type]
    assert (denied.ok, denied.failure) == (False, "forbidden")
    assert (unknown.ok, unknown.failure) == (False, "logic")
    # The asker cannot tell a denied metric from one that does not exist.
    assert denied.observation == unknown.observation.replace("profit", "revenue")


def test_a_series_longer_than_a_chart_holds_is_a_table_not_a_cut_chart() -> None:
    ws = Workspace()
    days = [[f"2013-{1 + i // 28:02d}-{1 + i % 28:02d}", str(i)] for i in range(200)]
    ws.add(title="Doanh thu theo ngày", columns=["Ngày", "Doanh thu"], rows=days, trust="certified")
    block = b.materialize(
        b.BlockDraft(type="chart", dataset="d1", chart_type="line", x="Ngày", y=["Doanh thu"]),
        ws,
        "b1",
    )
    # A line of the first 120 days would end in May with nothing saying the rest is missing.
    assert block["type"] == "table"
    assert block["row_count"] == 200


def test_the_reporter_lays_out_by_question_and_names_no_internals() -> None:
    from services.worker_agent.agentic import prompts

    # The one recipe every baseline answer followed (conclusion, evidence, insights, caveat) is gone.
    assert "mở bằng kết luận, rồi" not in prompts.REPORTER
    for rule in ("- Một con số: kpi", "- Xu hướng", "- Vì sao", "mã dataset (d1, d2)"):
        assert rule in prompts.REPORTER
    assert "thuật ngữ nội bộ" in prompts.REVIEW_ANSWER
    # "theo tháng" is a grain; a running total or a comparison is not added unasked.
    assert "không tự thêm" in prompts.EXECUTOR


def test_a_null_written_as_text_leaves_an_optional_query_argument_out() -> None:
    # 16/11/2026: the planner wrote analysis "none" and the stock question was never read.
    from services.worker_agent.agentic.tools.query import QueryMetricArgs

    args = QueryMetricArgs.model_validate(
        {
            "metric": "GIA_TRI_TON_KHO",
            "period": "2014-06",
            "analysis": "none",
            "compare_to": "Null",
            "grain": "",
            "top_n": "none",
        }
    )
    assert (args.analysis, args.compare_to, args.grain, args.top_n) == (None, None, None, None)
    assert args.period == "2014-06"
    # A real value is still held to the schema.
    with pytest.raises(ValueError):
        QueryMetricArgs.model_validate({"metric": "X", "analysis": "average"})
    # The metric is not optional: "none" stays a (wrong) code, not a missing one.
    assert QueryMetricArgs.model_validate({"metric": "none"}).metric == "none"


def test_an_answer_over_readings_that_all_came_back_empty_is_a_refusal() -> None:
    import types
    import uuid

    from services.worker_agent.agentic import engine

    ws = Workspace()
    ws.add(title="t", columns=["value"], rows=[], trust="certified", tool="query_metric")
    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(ws=ws, question=""),  # type: ignore[arg-type]
        composition=[{"type": "markdown", "id": "b1", "content": "Không có dữ liệu năm 2013."}],
    )
    assert turn._read_nothing(state)
    ws.add(title="t", columns=["value"], rows=[[5]], trust="certified", tool="query_metric")
    assert not turn._read_nothing(state)


def test_a_reading_that_holds_no_figure_is_not_shown_beside_one_that_does() -> None:
    """ "Số cuộc gọi tổng đài tháng 5/2014": 12/2013 read first (one NULL row), May 2014 next."""
    import types
    import uuid

    from services.worker_agent.agentic import engine

    ws = Workspace()
    empty = ws.add(
        title="t", columns=["Số cuộc gọi"], rows=[[None]], trust="certified", tool="query_metric"
    )
    held = ws.add(
        title="t", columns=["Số cuộc gọi"], rows=[[43349]], trust="certified", tool="query_metric"
    )
    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(ws=ws, question=""),  # type: ignore[arg-type]
        composition=[
            {
                "type": "kpi",
                "id": "b1",
                "items": [{"dataset": empty.id, "value": None, "label": "Số cuộc gọi"}],
            },
            {"type": "markdown", "id": "b2", "content": "x"},
        ],
    )
    assert not turn._holds_figures(empty) and turn._holds_figures(held)
    turn._drop_empty_shown(state)
    assert [b["id"] for b in state.composition] == ["b2"]
    assert not turn._read_nothing(state)
    del ws.datasets[held.id]
    state.composition = [
        {
            "type": "kpi",
            "id": "b1",
            "items": [{"dataset": empty.id, "value": None, "label": "Số cuộc gọi"}],
        }
    ]
    assert turn._read_nothing(state)


@pytest.mark.parametrize(
    ("audience", "rounds", "options"),
    [
        ("executive", 0, ["A", "B", "C"]),
        ("analyst", 0, ["A", "B", "C", "D", "E"]),
        ("executive", 1, None),
        ("analyst", 3, None),
    ],
)
def test_ae_10_the_ask_user_tool_asks_within_the_clarify_budget(
    monkeypatch: pytest.MonkeyPatch, audience: str, rounds: int, options: list[str] | None
) -> None:
    # A-3: the tool's Clarify went straight to the turn; now it is held to the audience's options
    # and rounds like the planner's mode=ask (clarify_policy.gate).
    from services.worker_agent.agentic.tools import ToolResult
    from services.worker_agent.agentic.tools.base import Clarify

    asked = ToolResult(True, "đã hỏi lại", clarify=Clarify("Chỉ số nào?", list("ABCDEF")))
    w = _step_world(monkeypatch, [asked])
    w.state.audience, w.state.prior_clarify_rounds = audience, rounds
    asyncio.run(w.turn.act(w.state))
    assert (w.state.clarify.options if w.state.clarify else None) == options


def test_the_planner_is_shown_the_members_the_question_names_as_a_hint() -> None:
    # DS-AW wave 1 (02/12/2026): "Trade Sales", "Europe" and "khách hàng nữ" were left out of the
    # filters and the turn refused as "Chưa lọc theo …". They reach the planner as data; nothing
    # binds its arguments.
    import types
    import uuid

    from services.worker_agent.agentic import engine
    from services.worker_agent.understand.resolver import ValueEntry

    vocab = types.SimpleNamespace(
        values=[
            ValueEntry("tai_khoan_ke_toan", "Trade Sales", "Trade Sales"),
            ValueEntry("khu_vuc", "Europe", "Europe"),
            ValueEntry("gioi_tinh", "F", "F"),
        ],
        synonyms={"nu": ("value", "gioi_tinh", "F")},
        dimensions=[
            types.SimpleNamespace(code="tai_khoan_ke_toan", name="Tài khoản kế toán"),
            types.SimpleNamespace(code="gioi_tinh", name="Giới tính"),
        ],
    )
    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(  # type: ignore[arg-type]
            question="Doanh số Trade Sales của khách hàng nữ năm 2011",
            layer=types.SimpleNamespace(vocabulary=vocab),
        ),
    )
    hint = turn._members_hint(state)
    assert '"Trade Sales" → chiều tai_khoan_ke_toan (Tài khoản kế toán)' in hint
    assert 'filters {"gioi_tinh": ["F"]}' in hint
    assert "Europe" not in hint
    state.ctx.question = "Doanh thu năm 2013"  # type: ignore[union-attr]
    assert turn._members_hint(state) == ""
    # A context with no layer (a stubbed turn) has no hint rather than an error.
    state.ctx = types.SimpleNamespace(question="x")  # type: ignore[assignment]
    assert turn._members_hint(state) == ""


def test_an_empty_kpi_is_dropped_and_a_retry_says_its_sentences_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Clothing 2013 (02/12/2026): the reporter wrote a kpi with no figure; kept, it failed the
    column contract and the turn was refused over a right reading. And a second compose of the
    turn found the first one's sentences "already said" and dropped them all."""
    import datetime
    import types
    import uuid

    from libs import clock
    from services.worker_agent.agentic import engine
    from services.worker_agent.llm import Reply

    async def published(*_a: object, **_k: object) -> None:
        return None

    turn.patch(monkeypatch, "publish", published)

    class Model:
        async def json_chat(self, role, system, user, output, **_):  # type: ignore[no-untyped-def]
            if output is b.Composition:
                return Reply(
                    b.Composition(
                        headline="Doanh thu Clothing năm 2013",
                        blocks=[
                            b.BlockDraft(type="kpi"),
                            b.BlockDraft(type="markdown", content="Đây là doanh thu cả năm 2013."),
                        ],
                    ),
                    "m",
                    9,
                    1,
                )
            return Reply(output(), "m", 9, 1)

    ws = Workspace()
    ws.add(
        title="Doanh thu",
        columns=["Doanh thu"],
        rows=[[1202657.69]],
        trust="certified",
        tool="query_metric",
    )
    vocab = types.SimpleNamespace(
        metrics=[], synonyms={}, dimensions=[], values=[], calendar=clock.DEFAULT
    )
    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=Model(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(  # type: ignore[arg-type]
            ws=ws,
            question="Doanh thu nhóm hàng Clothing năm 2013",
            today=datetime.date(2026, 12, 2),
            layer=types.SimpleNamespace(vocabulary=vocab),
            period=None,
            as_of=None,
            purpose=None,
        ),
        plan=_plan({"id": "s1", "tool": "query_metric", "instruction": "x", "status": "done"}),
    )
    for _ in range(2):
        state.composition = []
        asyncio.run(turn.compose(state))
        assert state.refused is None and state.feedback is None
        kinds = [blk["type"] for blk in state.composition]
        assert "kpi" in kinds and "markdown" in kinds


def test_a_steps_arguments_are_checked_by_the_model_before_it_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # DS-AW 02/12/2026: one-number questions planned with grain "month" and the filtered cut in
    # group_by. The model looks at the arguments alone with a checklist; what validates is kept.
    import types
    import uuid

    from services.worker_agent import turn_trace
    from services.worker_agent.agentic import engine

    recorded: list[dict[str, Any]] = []

    async def record(name: str, **kw: Any) -> None:
        recorded.append({"name": name, **kw})

    monkeypatch.setattr(turn_trace, "record_step", record)
    asked = {
        "metric": "DOANH_THU",
        "period": "2013",
        "grain": "month",
        "group_by": ["khu_vuc"],
        "filters": {"khu_vuc": ["Europe"]},
    }
    replies = iter(
        [
            {"metric": "DOANH_THU", "period": "2013", "filters": {"khu_vuc": ["Europe"]}},
            {"metric": "DOANH_THU", "top_n": "many"},
        ]
    )

    users: list[str] = []

    class Model:
        async def json_chat(self, role: str, system: str, user: str, schema: Any, **_k: Any) -> Any:
            assert "Kiểm từng mục" in system and "Tham số:" in user
            users.append(user)
            return types.SimpleNamespace(content=turn.ArgsCheck(args=next(replies)))

    turn.patch(monkeypatch, "_situation", lambda s: "<question>x</question>")
    turn.patch(monkeypatch, "_cuts_of", lambda s, code: f"{code}: Doanh thu")
    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=Model(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(),  # type: ignore[arg-type]
        plan=_plan(
            {"id": "s1", "tool": "query_metric", "instruction": "x", "args": dict(asked)},
            {"id": "s2", "tool": "query_metric", "instruction": "y", "args": {"metric": "A"}},
        ),
    )
    asyncio.run(turn._check_args(state))
    first, second = state.plan.steps  # type: ignore[union-attr]
    assert first.args["grain"] is None and first.args["group_by"] == []
    assert first.args["filters"] == {"khu_vuc": ["Europe"]}
    assert second.args == {"metric": "A"}  # an answer that does not validate changes nothing
    assert [r["name"] for r in recorded] == ["check_args"]
    # Each step sees the plan's other reads: a period compared may be read by another step.
    assert "<other_reads>\ns2: y" in users[0] and "<other_reads>\ns1: x" in users[1]


def test_a_ratio_kept_as_a_fraction_is_also_a_fact_in_percent() -> None:
    """Question 9490c8fd (02/12/2026): "Tỷ lệ đạt mục tiêu" was 1,09 and the reporter wrote "đạt
    109%"; no fact held 109, the sentence was dropped and the answer kept no text."""
    ws = Workspace()
    ws.add(
        title="So với mục tiêu",
        columns=["Năm", "Doanh thu", "Tỷ lệ đạt mục tiêu", "Tăng trưởng (%)"],
        rows=[["2013", 16351550.34, 1.0901, 2.5]],
        trust="derived",
    )
    known = verify.facts(ws, "vi")
    percent = [f for f in known.values() if f.label.endswith(verify.PERCENT_LABEL)]
    # Only the fraction column: a column named in percent already holds percent.
    assert [(round(f.value, 2), f.label) for f in percent] == [
        (109.01, "d1 · tổng · Tỷ lệ đạt mục tiêu (theo %)")
    ]
    tag = percent[0].tag
    assert verify.fill(f"Doanh thu đạt {{{{{tag}}}}}% mục tiêu.", known, set()).text == (
        "Doanh thu đạt 109,01% mục tiêu."
    )
    # Typed untagged, rounded as written, a whole percent too: held to the percent facts only.
    for sentence in ("Doanh thu đạt 109% mục tiêu.", "Doanh thu đạt 109,0% mục tiêu."):
        assert verify.fill(sentence, known, set()).text == sentence, sentence
    lost = verify.fill("Doanh thu đạt 112% mục tiêu.", known, set())
    assert lost.text == "" and lost.lost == [
        "Doanh thu đạt 112% mục tiêu. (số không truy được: 112)"
    ]
    # A ratio past a fraction's range is not one.
    big = Workspace()
    big.add(title="t", columns=["Tỷ lệ"], rows=[[45.3]], trust="derived")
    assert not [f for f in verify.facts(big).values() if f.label.endswith(verify.PERCENT_LABEL)]


def test_a_draft_whose_every_sentence_is_dropped_is_written_once_more(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Question 9490c8fd (02/12/2026): every sentence held a number that traced to nothing and
    the answer was a table alone. The reporter is told which sentences went and why, once."""
    import datetime
    import types
    import uuid

    from libs import clock
    from services.worker_agent import turn_trace
    from services.worker_agent.agentic import engine
    from services.worker_agent.llm import Reply

    async def nothing(*_a: object, **_k: object) -> None:
        return None

    turn.patch(monkeypatch, "publish", nothing)
    monkeypatch.setattr(turn_trace, "record_step", nothing)
    asked: list[str] = []

    class Model:
        def __init__(self, second: str) -> None:
            self.second = second

        async def json_chat(self, role, system, user, output, **_):  # type: ignore[no-untyped-def]
            if output is b.Composition:
                asked.append(user)
                text = self.second if "đều bị bỏ" in user else "Doanh thu vượt mục tiêu 777 USD."
                return Reply(
                    b.Composition(
                        headline="Doanh thu Internet 2013",
                        blocks=[b.BlockDraft(type="markdown", content=text)],
                    ),
                    "m",
                    9,
                    1,
                )
            return Reply(output(), "m", 9, 1)

    def run(second: str) -> list[dict[str, Any]]:
        asked.clear()
        ws = Workspace()
        ws.add(
            title="Doanh thu Internet",
            columns=["Doanh thu"],
            rows=[[16351550.34]],
            trust="certified",
            tool="query_metric",
        )
        vocab = types.SimpleNamespace(
            metrics=[], synonyms={}, dimensions=[], values=[], calendar=clock.DEFAULT
        )
        state = engine.State(
            event=types.SimpleNamespace(),  # type: ignore[arg-type]
            question_id=uuid.uuid4(),
            model=Model(second),  # type: ignore[arg-type]
            ctx=types.SimpleNamespace(  # type: ignore[arg-type]
                ws=ws,
                question="Doanh thu Internet năm 2013",
                today=datetime.date(2026, 12, 3),
                layer=types.SimpleNamespace(vocabulary=vocab),
                period=None,
                as_of=None,
                purpose=None,
            ),
            plan=_plan({"id": "s1", "tool": "query_metric", "instruction": "x", "status": "done"}),
        )
        asyncio.run(turn.compose(state))
        return [blk for blk in state.composition if blk["type"] == "markdown"]

    kept = run("Doanh thu Internet năm 2013 là {{F1}} USD.")
    assert len(asked) == 2
    assert "Doanh thu vượt mục tiêu 777 USD. (số không truy được: 777)" in asked[1]
    assert [blk["content"] for blk in kept] == ["Doanh thu Internet năm 2013 là 16.351.550,34 USD."]
    # A second draft that holds no more is not used, and there is no third.
    assert run("Doanh thu vượt 888 USD.") == [] and len(asked) == 2


def test_a_question_that_leaves_the_scope_open_is_asked_back_before_any_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # DS-AW 03/12/2026: "Lãi gộp quý 2/2013" with a gross profit per channel and none for both was
    # read as Internet only, or as every channel. The model is asked once, before any query.
    import types
    import uuid

    from services.worker_agent import turn_trace
    from services.worker_agent.agentic import engine
    from services.worker_agent.understand import analyst

    async def record(name: str, **kw: Any) -> None:
        return None

    monkeypatch.setattr(turn_trace, "record_step", record)
    turn.patch(monkeypatch, "_situation", lambda s: "<question>Lãi gộp quý 2/2013</question>")
    named: set[str] = set()
    turn.patch(
        monkeypatch, "names_metric", lambda q, entry, vocab, member_named=False: entry.name in named
    )
    internet = types.SimpleNamespace(name="Lãi gộp Internet", metric_id="m1")
    reseller = types.SimpleNamespace(name="Lãi gộp đại lý", metric_id="m2")
    monkeypatch.setattr(
        analyst,
        "_visible",
        lambda layer: {"LAI_GOP_INTERNET": internet, "LAI_GOP_DAI_LY": reseller},
    )
    seen: list[str] = []

    def state(reply: turn.ScopeCheck, prior_rounds: int = 0) -> Any:
        class Model:
            async def json_chat(
                self, role: str, system: str, user: str, *_a: Any, **_k: Any
            ) -> Any:
                seen.append(user)
                return types.SimpleNamespace(content=reply)

        return engine.State(
            event=types.SimpleNamespace(),  # type: ignore[arg-type]
            question_id=uuid.uuid4(),
            model=Model(),  # type: ignore[arg-type]
            ctx=types.SimpleNamespace(  # type: ignore[arg-type]
                question="Lãi gộp quý 2/2013",
                layer=types.SimpleNamespace(
                    vocabulary=types.SimpleNamespace(synonyms={"lãi gộp online": ("metric", "m1")})
                ),
            ),
            prior_clarify_rounds=prior_rounds,
            plan=_plan(
                {
                    "id": "s1",
                    "tool": "query_metric",
                    "instruction": "x",
                    "args": {"metric": "LAI_GOP_INTERNET", "period": "2013-Q2"},
                }
            ),
        )

    ask = turn.ScopeCheck(
        measures=["LAI_GOP_INTERNET", "LAI_GOP_DAI_LY"],
        scope_said=False,
        clarification="Lãi gộp kênh nào?",
        options=["Internet", "Đại lý", "Tất cả"],
    )
    asked = state(ask)
    asyncio.run(turn._check_scope(asked))
    assert asked.plan.mode == "ask" and asked.clarify is not None
    assert asked.clarify.options == ["Internet", "Đại lý", "Tất cả"]
    assert "LAI_GOP_DAI_LY: Lãi gộp đại lý" in seen[0] and "lãi gộp online" in seen[0]
    assert "<plan_reads>\nLAI_GOP_INTERNET: Lãi gộp Internet" in seen[0]
    # With no options written, the metrics are the options, by their names.
    bare = state(ask.model_copy(update={"options": []}))
    asyncio.run(turn._check_scope(bare))
    assert bare.clarify is not None
    assert bare.clarify.options == ["Lãi gộp Internet", "Lãi gộp đại lý"]
    # No ask: a scope said, fewer than two of the catalogue's metrics, or one of them called by
    # its name ("tổng hay Internet?" of "Doanh thu tháng 6/2013").
    for update in (
        {"scope_said": True},
        {"measures": ["LAI_GOP_INTERNET"]},
        {"measures": ["LAI_GOP_INTERNET", "KHONG_CO"]},
    ):
        loose = state(ask.model_copy(update=update))
        asyncio.run(turn._check_scope(loose))
        assert loose.plan.mode == "analyze" and loose.clarify is None
    named.add("Lãi gộp đại lý")
    one_named = state(ask)
    asyncio.run(turn._check_scope(one_named))
    assert one_named.plan.mode == "analyze" and one_named.clarify is None
    named.clear()
    # A metric the question does not ask is not read, while another read stays.
    extra = state(turn.ScopeCheck(measures=["LAI_GOP_INTERNET"], extra=["LAI_GOP_DAI_LY"]))
    extra.plan.steps.append(
        p.PlanStep(
            id="s2",
            tool="query_metric",
            instruction="y",
            args={"metric": "LAI_GOP_DAI_LY", "period": "2013-Q2"},
        )
    )
    asyncio.run(turn._check_scope(extra))
    assert [st.id for st in extra.plan.steps] == ["s1"]
    alone = state(turn.ScopeCheck(extra=["LAI_GOP_INTERNET"]))
    asyncio.run(turn._check_scope(alone))
    assert [st.id for st in alone.plan.steps] == ["s1"]
    # A question that calls the metric read by its name is not asked about: the model is not.
    named.add("Lãi gộp Internet")
    calls = len(seen)
    by_name = state(ask)
    asyncio.run(turn._check_scope(by_name))
    assert by_name.plan.mode == "analyze" and len(seen) == calls
    named.clear()
    # Past the clarify budget the planner's reading runs instead of asking again.
    spent = state(ask, prior_rounds=99)
    asyncio.run(turn._check_scope(spent))
    assert spent.plan.mode == "analyze" and spent.clarify is None
    assert [st.id for st in spent.plan.steps] == ["s1"]


def test_a_replanned_step_under_the_failed_steps_id_gets_a_new_one() -> None:
    fresh = [
        p.PlanStep(id="s1", tool="query_metric", instruction="x", args={"metric": "M"}),
        p.PlanStep(id="s3", tool="analyze", instruction="y", depends_on=["s1"]),
    ]
    turn._renumber_retry(fresh, "s1", 3)
    assert [(st.id, st.depends_on) for st in fresh] == [("s4", []), ("s3", ["s4"])]


def _replanned(reply: p.Plan, *steps: dict[str, Any], monkeypatch: Any, failed: int | None) -> Any:
    import types
    import uuid

    from services.worker_agent.agentic import engine

    async def no_check(_s: Any) -> None:
        return None

    turn.patch(monkeypatch, "_planner_system", lambda _s: "")
    turn.patch(monkeypatch, "_situation", lambda _s: "")
    turn.patch(monkeypatch, "_check_args", no_check)
    asked: list[str] = []

    class Model:
        async def json_chat(self, _role: str, _system: str, user: str, *_a: Any, **_k: Any) -> Any:
            asked.append(user)
            return types.SimpleNamespace(content=reply)

    ws = Workspace()
    ws.add(title="Doanh thu", columns=["Doanh thu"], rows=[[100]], trust="certified")
    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=Model(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(ws=ws, question=""),  # type: ignore[arg-type]
        plan=_plan(*steps),
    )
    if failed is None:
        state.feedback = "Chưa lọc theo Europe"
    else:
        state.failed = state.plan.steps[failed]
    asyncio.run(turn.replan(state))
    return state, asked[0]


def test_a_replan_that_declines_is_the_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    done = {"id": "s1", "tool": "query_metric", "instruction": "a", "status": "done"}
    failed = {"id": "s2", "tool": "query_metric", "instruction": "b", "status": "failed"}
    declined = p.Plan(goal="g", mode="answer", decline="Không có chiều lý do mua hàng.")
    state, _ = _replanned(declined, done, failed, monkeypatch=monkeypatch, failed=1)
    assert state.refused == "Không có chiều lý do mua hàng."
    # "Answer from what was read" keeps the gates on.
    state, _ = _replanned(
        p.Plan(goal="g", mode="answer"), done, failed, monkeypatch=monkeypatch, failed=1
    )
    assert state.refused is None and state.plan.mode == "analyze"


def test_a_new_steps_id_is_never_a_done_steps(monkeypatch: pytest.MonkeyPatch) -> None:
    reply = _plan({"id": "s4", "tool": "query_metric", "instruction": "c"})
    state, asked = _replanned(
        reply,
        {"id": "s2", "tool": "query_metric", "instruction": "a", "status": "failed"},
        {"id": "s3", "tool": "query_metric", "instruction": "b", "status": "done"},
        monkeypatch=monkeypatch,
        failed=None,
    )
    assert "(s4, …)" in asked
    assert [(st.id, st.status) for st in state.plan.steps] == [("s3", "done"), ("s4", "pending")]


def test_two_months_side_by_side_are_read_by_the_one_asked() -> None:
    import types
    import uuid

    from services.worker_agent.agentic import engine, present_gate

    ws = Workspace()
    columns = ["Lãi gộp 2011-07", "Lãi gộp 2011-03"]
    ds = ws.add(
        title="t",
        columns=columns,
        rows=[[22687.3, None]],
        trust="certified",
        tool="query_metric",
        reading={"metric": "M", "compared": columns},
    )

    def gate() -> Any:
        return present_gate.before_write(
            mode="analyze", ws=ws, dropped_members=[], unnamed=[], out_of_time=[]
        )

    # Nothing in the period compared is not "no figure"; the planner is asked once whether that
    # was the period.
    assert gate() is None
    assert present_gate.empty_base(ws) is not None
    ds.rows = [[None, 85005.4]]
    assert gate() is not None
    ds.rows = [[22687.3, 85005.4]]
    assert present_gate.empty_base(ws) is None
    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(ws=ws, question=""),  # type: ignore[arg-type]
    )
    block = turn._data_block(state, "b1")
    assert block is not None and block["type"] == "table"
    state.composition = [block]
    assert [f["label"] for f in turn._figures(state)] == columns


def test_a_top_n_beside_another_period_keeps_its_members() -> None:
    from services.worker_agent.agentic.tools.query import side_by_side

    _, rows = side_by_side(
        ["v", "value"],
        ["Vùng", "DT"],
        [["A", 9], ["B", 8]],
        [["C", 7], ["A", 6], ["B", 5]],
        ("DT 2013", "DT 2012"),
        ranked=True,
    )
    assert rows == [["A", 9, 6], ["B", 8, 5]]


def test_a_rate_is_not_in_its_inputs_unit_and_a_ratio_has_no_total() -> None:
    ws = Workspace()
    rate = ws.add(
        title="t",
        columns=["Doanh thu 2013", "Tăng trưởng (%)", "Tăng trưởng tuyệt đối", "Tỷ lệ"],
        rows=[[2, 178.6, 1, 0.3]],
        trust="derived",
        unit="USD",
    )
    assert [rate.unit_of(c) for c in rate.columns] == ["USD", "%", "USD", None]
    ws.add(
        title="Biên",
        columns=["Nhóm", "Biên gộp"],
        rows=[["A", 62.6], ["B", 40.5]],
        trust="certified",
        reading={"additivity": "none"},
    )
    assert not any("tổng các dòng" in f.label for f in verify.facts(ws).values())


def test_a_growth_between_two_periods_shown_is_not_a_third_figure() -> None:
    ws = Workspace()
    for period, value in (("2013", 300.0), ("2012", 120.0)):
        ws.add(
            title="Doanh thu",
            columns=["Doanh thu"],
            rows=[[value]],
            trust="certified",
            reading={"metric": "DT", "period": period},
        )
    ws.add(title="t", columns=["Tăng trưởng"], rows=[[150.0]], trust="derived")

    def kpis(*ids: str) -> list[b.BlockDraft]:
        items = [b.KpiDraft(label=i, dataset=i, column=ws.datasets[i].columns[0]) for i in ids]
        return [b.BlockDraft(type="kpi", kpis=items)]

    assert b.without_change_figures(kpis("d1", "d2", "d3"), ws) == kpis("d1", "d2")
    # One cell is one figure.
    assert b.without_repeats(kpis("d1", "d2", "d1")) == kpis("d1", "d2")
    # Asked alone, the change is the answer.
    assert b.without_change_figures(kpis("d3"), ws) == kpis("d3")


def test_the_figures_shown_for_a_text_only_answer() -> None:
    ws = Workspace()

    def read(metric: str, period: str, value: float) -> Any:
        return ws.add(
            title=metric,
            columns=[metric],
            rows=[[value]],
            trust="certified",
            tool="query_metric",
            reading={"metric": metric, "period": period},
        )

    read("DT", "2012", 340.0)
    last = read("DT", "2011", 250.0)
    ws.add(title="Tăng", columns=["t"], rows=[[36.0]], trust="derived", tool="analyze")
    # A comparison: both periods, not the change between them.
    assert [k.dataset for k in turn._numbers_read(ws, last)] == ["d1", "d2"]
    # A ratio of two metrics is what was asked.
    ws = Workspace()
    read("DT_INTERNET", "2013", 16.0)
    last = read("DT", "2013", 50.0)
    ws.add(title="Tỷ lệ", columns=["t"], rows=[[32.0]], trust="derived", tool="analyze")
    assert [k.dataset for k in turn._numbers_read(ws, last)] == ["d3"]


def test_the_change_between_two_periods_is_a_fact_with_its_direction() -> None:
    ws = Workspace()
    for period, value in (("2013-Q3", 7644679.64), ("2013-Q2", 8656657.46)):
        ws.add(
            title="Doanh thu",
            columns=["Doanh thu"],
            rows=[[value]],
            trust="certified",
            reading={"metric": "DT", "period": period},
        )
    known = verify.facts(ws)
    shown = {f.label: f.shown for f in known.values()}
    assert shown["mức giảm Doanh thu từ 2013-Q2 đến 2013-Q3 (theo %)"] == "11,69"
    # Typed and rounded, it is traced.
    assert verify.fill("Giảm 12% so với quý trước.", known, set()).text


def test_the_figure_of_a_shared_reading_is_the_metric_not_its_share() -> None:
    """re5 (10/12/2026): "Lãi gộp đại lý theo loại đại lý năm 2013" was scored on its shares
    ("Tỷ trọng"), the metric's own values read as the figures' dimensions."""
    import types
    import uuid

    from services.worker_agent.agentic import engine

    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(ws=Workspace()),  # type: ignore[arg-type]
    )
    state.composition = [
        {
            "type": "table",
            "id": "b1",
            "columns": ["Loại đại lý", "Lãi gộp đại lý", "Tỷ trọng"],
            "rows": [
                {"Loại đại lý": "Warehouse", "Lãi gộp đại lý": -338675.31, "Tỷ trọng": 68.85},
                {"Loại đại lý": "Specialty", "Lãi gộp đại lý": -57480.06, "Tỷ trọng": 11.69},
            ],
        }
    ]
    figures = turn._figures(state)
    assert [(f["label"], float(f["value"])) for f in figures] == [
        ("Lãi gộp đại lý", -338675.31),
        ("Lãi gộp đại lý", -57480.06),
    ]
    assert figures[0]["dimensions"] == {"Loại đại lý": "Warehouse", "Tỷ trọng": 68.85}
    # A question that asks for the shares is answered by them.
    state.ctx = types.SimpleNamespace(ws=Workspace(), question="Tỷ trọng lãi gộp theo loại đại lý")
    assert [f["label"] for f in turn._figures(state)] == ["Tỷ trọng", "Tỷ trọng"]


def test_a_tool_that_is_down_is_not_called_again_in_the_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """re5 (10/12/2026): the sandbox refused the eval pod's connection; read as wrong arguments,
    the same code ran six times and the turn spent 150k tokens."""
    from services.worker_agent.agentic.tools import ToolResult

    down = ToolResult(False, "không dùng được", failure="unavailable", detail={"down": True})
    w = _step_world(monkeypatch, [down, "ok"])
    first = asyncio.run(w.turn._run_step(w.state, w.state.plan.steps[0]))
    second = asyncio.run(w.turn._run_step(w.state, w.state.plan.steps[1]))
    assert not first.ok and second is first and w.runs == [0]
    # A tool that cannot read one thing ("unavailable" without "down") is called again.
    w = _step_world(monkeypatch, [_failed("unavailable"), "ok"])
    asyncio.run(w.turn._run_step(w.state, w.state.plan.steps[0]))
    assert asyncio.run(w.turn._run_step(w.state, w.state.plan.steps[1])).ok


def test_an_unreachable_sandbox_is_the_tool_down_not_the_code_wrong(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from libs.code_sandbox import client
    from libs.code_sandbox.local import Execution
    from services.worker_agent.agentic.tools.analyze import Analyze, AnalyzeArgs

    from .test_sandbox_semantic import _ctx

    monkeypatch.setenv("AGENT_PYTHON_SANDBOX", "service")
    monkeypatch.setenv("AGENT_SANDBOX_URL", "http://sandbox:8140")

    async def unreachable(*_a: Any, **_k: Any) -> Execution:
        return client._unreached("sandbox không trả lời (ConnectError)")

    monkeypatch.setattr(client, "run", unreachable)
    result = asyncio.run(
        Analyze().run(
            _ctx(),
            AnalyzeArgs(
                code="result = d2.groupby('Vùng', as_index=False)['Doanh thu'].sum()",
                inputs=["d2"],
            ),
        )
    )
    assert not result.ok and result.failure == "unavailable" and result.detail["down"]
    assert "không lập lại bước analyze" in result.observation

    async def crashed(*_a: Any, **_k: Any) -> Execution:
        return client._failed("NameError: x")

    monkeypatch.setattr(client, "run", crashed)
    result = asyncio.run(
        Analyze().run(
            _ctx(),
            AnalyzeArgs(
                code="result = d2.groupby('Vùng', as_index=False)['Doanh thu'].sum()",
                inputs=["d2"],
            ),
        )
    )
    assert result.failure == "arguments"


def test_a_plan_that_misses_what_the_question_names_is_made_again_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """re5 (10/12/2026): "Sự cố trên 100 cuộc gọi" computed what a certified metric of that name
    measures; "Số tài chính năm 2013" read the actuals of actuals and budget; "Doanh thu theo
    ngày giao hàng" was cut by the order date. The planner is told once; it plans again."""
    import types
    import uuid

    from services.worker_agent import turn_trace
    from services.worker_agent.agentic import engine
    from services.worker_agent.understand import analyst, resolver

    async def record(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(turn_trace, "record_step", record)
    turn.patch(monkeypatch, "_situation", lambda s: "<question/>")
    turn.patch(monkeypatch, "_planner_system", lambda s: "system")
    named: set[str] = set()
    turn.patch(
        monkeypatch, "names_metric", lambda q, entry, vocab, member_named=False: entry.name in named
    )
    metrics = {
        code: types.SimpleNamespace(name=name, metric_id=code)
        for code, name in (
            ("SU_CO_TREN_CUOC_GOI", "Sự cố trên 100 cuộc gọi"),
            ("SO_CUOC_GOI", "Số cuộc gọi tổng đài"),
            ("TAI_CHINH_THUC_TE", "Số tài chính thực tế"),
            ("TAI_CHINH_NGAN_SACH", "Số tài chính ngân sách"),
        )
    }
    monkeypatch.setattr(analyst, "_visible", lambda layer: metrics)
    cut: list[str | None] = [None]
    monkeypatch.setattr(
        resolver, "understand", lambda *a, **k: types.SimpleNamespace(unplaced_cut=cut[0])
    )
    notes: list[str] = []
    replies: list[p.Plan] = []

    async def ask_plan(s: Any, system: str, user: str) -> p.Plan:
        notes.append(user)
        return replies.pop(0)

    turn.patch(monkeypatch, "_ask_plan", ask_plan)

    def reads(*codes: str) -> p.Plan:
        return _plan(
            *(
                {"id": f"s{i}", "tool": "query_metric", "instruction": "x", "args": {"metric": c}}
                for i, c in enumerate(codes, 1)
            )
        )

    def state(question: str, plan: p.Plan) -> Any:
        return engine.State(
            event=types.SimpleNamespace(),  # type: ignore[arg-type]
            question_id=uuid.uuid4(),
            model=types.SimpleNamespace(),  # type: ignore[arg-type]
            ctx=types.SimpleNamespace(  # type: ignore[arg-type]
                question=question,
                today=None,
                layer=types.SimpleNamespace(vocabulary=types.SimpleNamespace()),
            ),
            plan=plan,
        )

    ask = p.Plan(goal="g", mode="ask", clarification="Chỉ số nào?", options=["a", "b"])
    # A metric the question names, not read: planned again, and the plan that reads it is kept.
    named.add("Sự cố trên 100 cuộc gọi")
    s = state("Sự cố trên 100 cuộc gọi tháng 5/2014", reads("SO_CUOC_GOI"))
    replies.append(reads("SU_CO_TREN_CUOC_GOI"))
    asyncio.run(turn._check_named(s))
    assert [st.args["metric"] for st in s.plan.steps] == ["SU_CO_TREN_CUOC_GOI"]
    assert "Sự cố trên 100 cuộc gọi (SU_CO_TREN_CUOC_GOI)" in notes[-1]
    # A second plan no better is not used.
    s = state("Sự cố trên 100 cuộc gọi tháng 5/2014", reads("SO_CUOC_GOI"))
    replies.append(reads("SO_CUOC_GOI", "TAI_CHINH_THUC_TE"))
    asyncio.run(turn._check_named(s))
    assert [st.args["metric"] for st in s.plan.steps] == ["SO_CUOC_GOI"]
    # Read as named: nothing asked.
    calls = len(notes)
    asyncio.run(turn._check_named(state("x", reads("SU_CO_TREN_CUOC_GOI"))))
    named.clear()
    # One metric of a family the question names only in part: planned again, the ask kept.
    s = state("Số tài chính năm 2013", reads("TAI_CHINH_THUC_TE"))
    assert turn._open_family(s) == ["TAI_CHINH_THUC_TE", "TAI_CHINH_NGAN_SACH"]
    replies.append(ask)
    asyncio.run(turn._check_family(s))
    assert s.plan.mode == "ask" and "Số tài chính thực tế, Số tài chính ngân sách" in notes[-1]
    # Every member read, an earlier turn, or one member named whole: no family left open.
    assert (
        turn._open_family(
            state("Số tài chính năm 2013", reads("TAI_CHINH_THUC_TE", "TAI_CHINH_NGAN_SACH"))
        )
        == []
    )
    earlier = state("Số tài chính năm 2013", reads("TAI_CHINH_THUC_TE"))
    earlier.history = "Người dùng chọn: Số tài chính thực tế"
    assert turn._open_family(earlier) == []
    named.add("Số tài chính thực tế")
    assert turn._open_family(state("Số tài chính thực tế 2013", reads("TAI_CHINH_THUC_TE"))) == []
    named.clear()
    # A cut the space has no dimension of, read by another cut of the metric: planned again; a
    # plan that still cuts the metric is not used, one that asks or reads by exploratory SQL is.
    cut[0] = "theo ngày giao hàng"

    def by_day() -> p.Plan:
        return _plan(
            {
                "id": "s1",
                "tool": "query_metric",
                "instruction": "x",
                "args": {"metric": "SO_CUOC_GOI", "grain": "day"},
            }
        )

    s = state("Doanh thu theo ngày giao hàng tháng 12/2013", by_day())
    replies.append(by_day())
    asyncio.run(turn._check_cut(s))
    assert s.plan.mode == "analyze" and '"theo ngày giao hàng"' in notes[-1]
    replies.append(ask)
    asyncio.run(turn._check_cut(s))
    assert s.plan.mode == "ask"
    s = state("Doanh thu theo ngày giao hàng tháng 12/2013", by_day())
    replies.append(_plan({"id": "s1", "tool": "explore_sql", "instruction": "theo ngày giao"}))
    asyncio.run(turn._check_cut(s))
    assert [st.tool for st in s.plan.steps] == ["explore_sql"]
    # Nothing cut by the metric (a total): nothing to say.
    asyncio.run(turn._check_cut(state("Doanh thu theo ngày giao hàng", reads("SO_CUOC_GOI"))))
    assert len(notes) == calls + 4


def test_kpis_that_pick_rows_out_of_the_breakdown_shown_are_not_its_figures() -> None:
    """re5 (10/12/2026): "Số chuyến taxi vàng theo tháng trong quý 1/2024" showed the three months
    and two KPIs (the first and the last), and its figures were the two."""
    import types
    import uuid

    from services.worker_agent.agentic import engine

    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(ws=Workspace()),  # type: ignore[arg-type]
    )
    months = [("2024-01", 2964617), ("2024-02", 3007533), ("2024-03", 3582607)]
    table = {
        "type": "table",
        "id": "b1",
        "columns": ["Tháng", "Số chuyến"],
        "rows": [{"Tháng": m, "Số chuyến": v} for m, v in months],
    }

    def kpi(*values: float) -> dict[str, Any]:
        return {
            "type": "kpi",
            "id": "b2",
            "items": [{"label": f"k{i}", "value": v} for i, v in enumerate(values)],
        }

    state.composition = [table, kpi(2964617, 3582607)]
    assert [float(f["value"]) for f in turn._figures(state)] == [2964617, 3007533, 3582607]
    # A KPI the breakdown does not hold (a total, a change) is the answer's figure.
    state.composition = [table, kpi(9554757)]
    assert [float(f["value"]) for f in turn._figures(state)] == [9554757]
    # One figure and its one row: the KPI.
    state.composition = [{**table, "rows": table["rows"][:1]}, kpi(2964617)]
    assert [f["label"] for f in turn._figures(state)] == ["k0"]


def test_a_month_written_without_its_zero_is_the_labels_month() -> None:
    ws = Workspace()
    ws.add(
        title="Số chuyến theo tháng",
        columns=["Tháng", "Số chuyến"],
        rows=[["2024-01", 2964617], ["2024-03", 3582607]],
        trust="certified",
    )
    allowed = verify.allowed_numbers("Số chuyến theo tháng quý 1/2024", ws, [])
    assert {"3", "03", "2024"} <= allowed and "0" not in allowed
    # How many rows the dataset holds: "tăng đều qua 2 kỳ".
    assert "2" in allowed
    known = verify.facts(ws, "vi")
    text = verify.fill("Tháng 3/2024 cao hơn tháng 1/2024.", known, allowed).text
    assert text == "Tháng 3/2024 cao hơn tháng 1/2024."


def test_a_term_of_several_meanings_nobody_chose_is_asked_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """re5 (10/12/2026): "Doanh thu ròng" holds two meanings in DS-TLC's glossary and no default,
    and was read as the total amount."""
    import types
    import uuid

    from services.worker_agent import turn_trace
    from services.worker_agent.agentic import engine
    from services.worker_agent.agentic import glossary as space_glossary

    async def record(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(turn_trace, "record_step", record)
    turn.patch(monkeypatch, "_situation", lambda s: "<question/>")
    turn.patch(monkeypatch, "_planner_system", lambda s: "system")
    notes: list[str] = []
    replies: list[p.Plan] = []

    async def ask_plan(s: Any, system: str, user: str) -> p.Plan:
        notes.append(user)
        return replies.pop(0)

    turn.patch(monkeypatch, "_ask_plan", ask_plan)

    def term(**kw: Any) -> space_glossary.Term:
        return space_glossary.Term(
            term="doanh thu ròng",
            term_norm="doanh thu rong",
            definition="",
            meanings=("Tổng tiền thu (total_amount)", "Tiền cước (fare_amount)"),
            **kw,
        )

    def state(t: space_glossary.Term) -> Any:
        s = engine.State(
            event=types.SimpleNamespace(),  # type: ignore[arg-type]
            question_id=uuid.uuid4(),
            model=types.SimpleNamespace(),  # type: ignore[arg-type]
            ctx=types.SimpleNamespace(question="Doanh thu ròng của taxi vàng tháng 1/2024"),  # type: ignore[arg-type]
            plan=_plan(
                {
                    "id": "s1",
                    "tool": "query_metric",
                    "instruction": "x",
                    "args": {"metric": "DOANH_THU_VANG"},
                }
            ),
        )
        s.glossary = [t]
        return s

    s = state(term())
    replies.append(p.Plan(goal="g", mode="ask", clarification="Nghĩa nào?", options=["1", "2"]))
    asyncio.run(turn._check_glossary(s))
    assert s.plan.mode == "ask" and "2) Tiền cước (fare_amount)" in notes[-1]
    # A meaning chosen by the asker, or a default: the plan stands, the model is not asked.
    for kw in ({"chosen": 1}, {"default": 0}):
        kept = state(term(**kw))
        asyncio.run(turn._check_glossary(kept))
        assert kept.plan.mode == "analyze"
    assert len(notes) == 1


def test_a_draft_of_tables_and_no_word_is_written_again() -> None:
    """re5 (10/12/2026): "Vì sao doanh thu taxi vàng tháng 3/2024 khác tháng 2/2024?" was answered
    with three tables of contributions and no sentence."""

    tables = [b.BlockDraft(type="table", dataset="d1")]
    assert turn._all_text_lost(tables, {}, set()) == [turn.NO_TEXT]
    worded = [*tables, b.BlockDraft(type="markdown", content="Doanh thu tăng.")]
    assert turn._all_text_lost(worded, {}, set()) == []
    # Next questions alone are no answer to write again.
    assert turn._all_text_lost([b.BlockDraft(type="follow_ups", items=["x"])], {}, set()) == []
    # explain_change's shares are not the figure either.
    assert turn._analysis_column("Tỷ trọng đóng góp (%)")
    assert not turn._analysis_column("Thay đổi")
    # A running sum is what "luỹ kế theo quý" asks (re6, 10/12/2026).
    assert not turn._analysis_column("Luỹ kế")


def test_a_metric_read_beside_the_one_the_question_names_is_planned_away(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """re6 (10/12/2026): "Tồn kho cuối tháng 12/2013" read the stock's value beside it; "Sự cố
    trên 100 cuộc gọi" read the calls and recomputed the ratio."""
    import types
    import uuid

    from services.worker_agent import turn_trace
    from services.worker_agent.agentic import engine
    from services.worker_agent.understand import analyst

    async def record(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(turn_trace, "record_step", record)
    turn.patch(monkeypatch, "_situation", lambda s: "<question/>")
    turn.patch(monkeypatch, "_planner_system", lambda s: "system")
    turn.patch(
        monkeypatch,
        "names_metric",
        lambda q, entry, vocab, member_named=False: entry.name == "Tồn kho",
    )
    metrics = {
        "TON_KHO": types.SimpleNamespace(name="Tồn kho", metric_id="m1"),
        "GIA_TRI_TON_KHO": types.SimpleNamespace(name="Giá trị tồn kho", metric_id="m2"),
    }
    monkeypatch.setattr(analyst, "_visible", lambda layer: metrics)
    notes: list[str] = []
    replies: list[p.Plan] = []

    async def ask_plan(s: Any, system: str, user: str) -> p.Plan:
        notes.append(user)
        return replies.pop(0)

    turn.patch(monkeypatch, "_ask_plan", ask_plan)

    def reads(*codes: str) -> p.Plan:
        return _plan(
            *(
                {"id": f"s{i}", "tool": "query_metric", "instruction": "x", "args": {"metric": c}}
                for i, c in enumerate(codes, 1)
            )
        )

    def state(plan: p.Plan) -> Any:
        return engine.State(
            event=types.SimpleNamespace(),  # type: ignore[arg-type]
            question_id=uuid.uuid4(),
            model=types.SimpleNamespace(),  # type: ignore[arg-type]
            ctx=types.SimpleNamespace(  # type: ignore[arg-type]
                question="Tồn kho cuối tháng 12/2013",
                layer=types.SimpleNamespace(vocabulary=types.SimpleNamespace()),
            ),
            plan=plan,
        )

    s = state(reads("TON_KHO", "GIA_TRI_TON_KHO"))
    replies.append(reads("TON_KHO"))
    asyncio.run(turn._check_named(s))
    assert [st.args["metric"] for st in s.plan.steps] == ["TON_KHO"]
    assert "Giá trị tồn kho (GIA_TRI_TON_KHO)" in notes[-1]
    # A second plan no better is not used; a plan of the named metric alone asks nothing.
    s = state(reads("TON_KHO", "GIA_TRI_TON_KHO"))
    replies.append(reads("TON_KHO", "GIA_TRI_TON_KHO"))
    asyncio.run(turn._check_named(s))
    assert len(s.plan.steps) == 2
    asyncio.run(turn._check_named(state(reads("TON_KHO"))))
    assert len(notes) == 2
    # The named metric left out for the other: planned again to read it.
    s = state(reads("GIA_TRI_TON_KHO"))
    replies.append(reads("TON_KHO"))
    asyncio.run(turn._check_named(s))
    assert [st.args["metric"] for st in s.plan.steps] == ["TON_KHO"]
    assert "chỉ số chuẩn Tồn kho (TON_KHO)" in notes[-1]


def test_the_agents_plumbing_is_said_in_a_readers_words() -> None:
    """80 of 1 897 answers of 10 days held "dataset", a metric code, "<coverage>" or "certified"
    (11/12/2026)."""
    import types
    import uuid

    from services.worker_agent.agentic import narrate
    from services.worker_agent.understand.resolver import DimensionEntry, MetricEntry

    vocab = types.SimpleNamespace(
        metrics=[MetricEntry(uuid.uuid4(), "TON_KHO", "Tồn kho", True)],
        dimensions=[DimensionEntry(uuid.uuid4(), "tai_khoan_ke_toan", "Tài khoản kế toán")],
    )
    said = narrate.plain_words(
        "Số liệu được trích từ chỉ số TON_KHO với độ tin cậy certified, lọc tai_khoan_ke_toan. "
        "Dữ liệu chỉ có đến tháng 11/2013 (theo <coverage>). Đây là dataset 'exploratory'.",
        vocab,  # type: ignore[arg-type]
    )
    assert said == (
        "Số liệu được trích từ chỉ số Tồn kho với độ tin cậy chỉ số chuẩn, lọc Tài khoản kế toán. "
        "Dữ liệu chỉ có đến tháng 11/2013 (theo phạm vi dữ liệu). Đây là bảng dữ liệu SQL thăm dò."
    )
    # A column of the source the reader is told of stays; a list keeps its indent.
    kept = "Tổng tiền thu (total_amount):\n  - tháng 1"
    assert narrate.plain_words(kept, vocab) == kept  # type: ignore[arg-type]
    assert narrate.plain_words("Xem <foo> này", None) == "Xem này"


def test_a_grain_is_not_a_cut_the_space_lacks() -> None:
    """re7 (11/12/2026): "theo quý năm 2013" left "quý" unplaced; told the metric has no such cut,
    the planner asked "quý tài chính hay dương lịch?" or read the source by fiscal quarter."""
    import datetime
    import types
    import uuid

    from services.worker_agent.agentic import engine
    from services.worker_agent.understand.resolver import DimensionEntry, MetricEntry, Vocabulary

    vocab = Vocabulary(
        metrics=[MetricEntry(uuid.uuid4(), "DOANH_THU_INTERNET", "Doanh thu Internet", True)],
        dimensions=[
            DimensionEntry(uuid.uuid4(), "ngay_dat_internet", "Ngày đặt hàng", is_time=True),
            DimensionEntry(uuid.uuid4(), "cach_goi_xe", "Kiểu gọi xe (taxi xanh)"),
        ],
    )

    def unplaced(question: str, group_by: list[str] | None = None) -> str | None:
        state = engine.State(
            event=types.SimpleNamespace(),  # type: ignore[arg-type]
            question_id=uuid.uuid4(),
            model=types.SimpleNamespace(),  # type: ignore[arg-type]
            ctx=types.SimpleNamespace(  # type: ignore[arg-type]
                question=question,
                today=datetime.date(2026, 12, 11),
                layer=types.SimpleNamespace(vocabulary=vocab),
            ),
            plan=_plan(
                {
                    "id": "s1",
                    "tool": "query_metric",
                    "instruction": "x",
                    "args": {"metric": "DOANH_THU_INTERNET", "group_by": group_by or []},
                }
            ),
        )
        return turn._unplaced_cut(state)

    for grain in (
        "theo quý năm 2013",
        "luỹ kế theo quý năm 2012",
        "theo tháng trong quý 1/2024",
        "có xu hướng thay đổi theo từng quý không?",
        "theo từng quý từ 2010 đến 2013?",
        "theo từng quý của năm 2012?",
    ):
        assert unplaced(f"Doanh thu Internet {grain}") is None, grain
    assert unplaced("Doanh thu Internet theo ngày giao hàng tháng 12/2013")
    # Read by the dimension whose code holds the cut's words: placed, though its name differs.
    asked = "Số chuyến taxi xanh theo cách gọi xe, quý 1/2024"
    assert unplaced(asked, ["cach_goi_xe"]) is None
    assert unplaced(asked) is not None


def test_a_filter_the_checker_adds_is_kept_only_on_a_member_of_the_cut() -> None:
    """re7 (11/12/2026): reading "taxi xanh", the checker filtered Kiểu gọi xe on "taxi_xanh";
    no row held it and "Doanh thu taxi xanh tháng 2/2024" was answered "Không có số liệu"."""
    import types
    import uuid

    from services.worker_agent.agentic import engine
    from services.worker_agent.understand.resolver import ValueEntry

    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(  # type: ignore[arg-type]
            layer=types.SimpleNamespace(
                vocabulary=types.SimpleNamespace(
                    values=[
                        ValueEntry("cach_goi_xe", "Street-hail", "Street-hail"),
                        ValueEntry("quan_don", "Manhattan", "Manhattan"),
                    ]
                )
            )
        ),
    )
    kept = turn._known_filters(
        state,
        {"thanh_toan": ["Credit card"]},
        {
            "thanh_toan": ["Credit card"],
            "cach_goi_xe": ["taxi_xanh"],
            "quan_don": ["manhattan", "Queens"],
        },
    )
    # The plan's own filter stays; an invented value goes; a member is kept as written.
    assert kept == {"thanh_toan": ["Credit card"], "quan_don": ["manhattan"]}
    # A cut with no indexed member (DS-AW's fiscal year, computed from the date) cannot be
    # checked, so the checker's value stays (re9, 12/12/2026: dropped, the read summed it all).
    assert turn._known_filters(state, {}, {"nam_tai_chinh": ["2013"]}) == {
        "nam_tai_chinh": ["2013"]
    }


def test_an_hour_said_as_its_span_is_that_hour() -> None:
    # re7 (11/12/2026): "Giờ 18 (18h-19h) …" was dropped for its 19.
    allowed = {"18"}
    for sentence in (
        "Giờ 18 (18h-19h) đông nhất.",
        "Khung 18-19h đông nhất.",
        "Từ 18 \u2013 19 giờ.",
    ):
        assert verify.fill(sentence, {}, allowed).text == sentence, sentence
    assert verify.fill("Khung 18h-21h đông nhất.", {}, allowed).text == ""


def test_a_follow_up_on_the_metric_the_conversation_named_is_not_asked_its_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """re7 (11/12/2026): "Chỉ tính chuyến thanh toán bằng thẻ" after "Doanh thu taxi vàng tháng
    2/2024" was asked "Bạn muốn xem chỉ số nào?" over eight metrics."""
    import types
    import uuid

    from services.worker_agent.agentic import engine
    from services.worker_agent.understand import analyst

    turn.patch(
        monkeypatch, "names_metric", lambda q, entry, vocab, member_named=False: entry.name in q
    )
    revenue = types.SimpleNamespace(name="doanh thu taxi vàng", metric_id="m1")
    monkeypatch.setattr(analyst, "_visible", lambda layer: {"DOANH_THU_VANG": revenue})
    asked: list[str] = []

    class Model:
        async def json_chat(self, *_a: Any, **_k: Any) -> Any:
            asked.append("scope")
            raise AssertionError("the scope is not asked")

    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=Model(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(  # type: ignore[arg-type]
            question="Chỉ tính chuyến thanh toán bằng thẻ",
            layer=types.SimpleNamespace(vocabulary=types.SimpleNamespace(synonyms={})),
        ),
        plan=_plan(
            {
                "id": "s1",
                "tool": "query_metric",
                "instruction": "x",
                "args": {"metric": "DOANH_THU_VANG", "period": "2024-02"},
            }
        ),
    )
    state.history = "Người hỏi: doanh thu taxi vàng tháng 2/2024"
    asyncio.run(turn._check_scope(state))
    assert asked == [] and state.plan.mode == "analyze"


def test_an_exploratory_question_carries_its_steps_instruction() -> None:
    # re7 (11/12/2026): the step said to join on do_location_id, the question the executor wrote
    # did not, and the SQL joined the pickup zone twice.
    from services.worker_agent.agentic.tools.query import ExploreSqlArgs, QueryMetricArgs

    step = p.PlanStep(
        id="s1",
        tool="explore_sql",
        instruction="Doanh thu theo khu trả khách: join taxi_zone qua do_location_id",
    )
    args = turn._with_instruction(step, ExploreSqlArgs(question="Doanh thu theo khu trả khách"))
    assert args.question.endswith("Yêu cầu của bước: " + step.instruction)
    # Said already, or another tool: as it was.
    whole = ExploreSqlArgs(question=f"Hỏi: {step.instruction}")
    assert turn._with_instruction(step, whole) is whole
    metric = QueryMetricArgs(metric="DOANH_THU_VANG")
    assert (
        turn._with_instruction(step.model_copy(update={"tool": "query_metric"}), metric) is metric
    )


def test_a_plan_that_adds_what_a_certified_metric_sums_is_made_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """re7 (11/12/2026): "Tổng số chuyến taxi (vàng và xanh)" read yellow and green and added
    them in Python, where SO_CHUYEN is so_chuyen_vang + so_chuyen_xanh."""
    import types
    import uuid

    from services.worker_agent import turn_trace
    from services.worker_agent.agentic import engine
    from services.worker_agent.understand import analyst

    async def nothing(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(turn_trace, "record_step", nothing)
    turn.patch(monkeypatch, "_situation", lambda s: "<question/>")
    turn.patch(monkeypatch, "_planner_system", lambda s: "system")
    exprs = {
        "SO_CHUYEN": "so_chuyen_vang + so_chuyen_xanh",
        "SO_CHUYEN_VANG": "so_chuyen_vang",
        "SO_CHUYEN_XANH": "so_chuyen_xanh",
        "TY_LE": "tip / cuoc",
    }
    visible = {c: types.SimpleNamespace(name=c.lower(), metric_id=c) for c in exprs}
    monkeypatch.setattr(analyst, "_visible", lambda layer: visible)
    layer = types.SimpleNamespace(
        versions={c: types.SimpleNamespace(expression=e) for c, e in exprs.items()}
    )
    replies: list[p.Plan] = []
    notes: list[str] = []

    async def ask_plan(s: Any, system: str, user: str) -> p.Plan:
        notes.append(user)
        return replies.pop(0)

    turn.patch(monkeypatch, "_ask_plan", ask_plan)

    def plan(*codes: str, analyze: bool = True) -> p.Plan:
        steps = [
            {"id": f"s{i}", "tool": "query_metric", "instruction": "x", "args": {"metric": c}}
            for i, c in enumerate(codes, 1)
        ]
        if analyze:
            steps.append({"id": "s9", "tool": "analyze", "instruction": "cộng"})
        return _plan(*steps)

    def state(pl: p.Plan) -> Any:
        return engine.State(
            event=types.SimpleNamespace(),  # type: ignore[arg-type]
            question_id=uuid.uuid4(),
            model=types.SimpleNamespace(),  # type: ignore[arg-type]
            ctx=types.SimpleNamespace(question="q", layer=layer),  # type: ignore[arg-type]
            plan=pl,
        )

    s = state(plan("SO_CHUYEN_VANG", "SO_CHUYEN_XANH"))
    assert turn._combined_unread(s) == "SO_CHUYEN"
    replies.append(plan("SO_CHUYEN", analyze=False))
    asyncio.run(turn._check_combined(s))
    assert [st.args.get("metric") for st in s.plan.steps] == ["SO_CHUYEN"]
    assert "so_chuyen (SO_CHUYEN)" in notes[-1]
    # Read without adding them, or reading what no metric sums: nothing to say.
    assert (
        turn._combined_unread(state(plan("SO_CHUYEN_VANG", "SO_CHUYEN_XANH", analyze=False)))
        is None
    )
    assert turn._combined_unread(state(plan("SO_CHUYEN_VANG", "TY_LE"))) is None
