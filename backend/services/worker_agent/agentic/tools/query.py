"""Tools that read data: a metric through the compiler (a certified one governed; a draft or a bare
measure on the layer's own definition, exploratory), or SQL the model writes over the linked tables
(exploratory, sqlgen's N-version vote). Both run through the executor, so row and column policies
apply and every run is recorded (invariant 15).

query_metric reads what the planner asked for, as asked (25/11/2026): it no longer rewrites the
cuts, filters, grain, ranking or comparison from the question's words. An argument the layer does
not allow (an unknown cut, a cut the metric's owner did not allow, BR-80/81, a grain with no time
cut) is a failure that says precisely what is allowed, so the planner reads again.
"""

from __future__ import annotations

import dataclasses
import datetime
import json
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from libs.contracts.v1.provider import ProviderRequest
from libs.dataagent_db import scoped_session, space_schema
from libs.dataagent_db.models import catalog
from libs.sql_guard import SqlRejected, dialect_of
from services.worker_agent.agentic import prompts
from services.worker_agent.agentic.tools import filed as filed_figures
from services.worker_agent.agentic.tools.base import (
    EVERY_MODE,
    Clarify,
    Tool,
    ToolArgs,
    ToolContext,
    ToolResult,
    scope_refusal,
)
from services.worker_agent.agentic.tools.trees import trees
from services.worker_agent.agentic.workspace import number
from services.worker_agent.failures import is_transient
from services.worker_agent.llm import ModelUnavailable
from services.worker_agent.query.executor import QueryOutcome, run_query
from services.worker_agent.semantic import (
    analysis,
    compare,
    coverage,
    uncertified,
    unmatched,
    visible_members,
)
from services.worker_agent.semantic import compiler as c
from services.worker_agent.sqlgen import audit_rules
from services.worker_agent.sqlgen.check import fingerprint
from services.worker_agent.sqlgen.generate import schema_text
from services.worker_agent.sqlgen.run import explore
from services.worker_agent.sqlgen.schema import absent_tables, keep_one_source, link_named
from services.worker_agent.sqlgen.space import load_space, with_origins
from services.worker_agent.understand import analyst
from services.worker_agent.understand.grain import GRAIN_LABELS
from services.worker_agent.understand.packs.base import iso_answer

ROLE = "svc_qa"
QUERYABLE = ("active", "testing")


def side_by_side(
    codes: list[str],
    labels: list[str],
    rows_a: list[list[Any]],
    rows_b: list[list[Any]],
    names: tuple[str, str],
    *,
    ranked: bool = False,
) -> tuple[list[str], list[list[Any]]]:
    """Two readings of one metric, one per period, as one table: the cuts, then each period's
    value ("Doanh thu 2011", "Doanh thu 2013"). A member one period lacks is empty there. `ranked`:
    the first is a top N, and only its members are kept."""
    value = codes.index("value")
    keys = [i for i in range(len(codes)) if i != value]
    merged: dict[tuple[Any, ...], list[Any]] = {}
    for row in rows_a:
        merged[tuple(row[i] for i in keys)] = [row[value], None]
    for row in rows_b:
        key = tuple(row[i] for i in keys)
        if ranked and key not in merged:
            continue
        merged.setdefault(key, [None, None])[1] = row[value]
    columns = [labels[i] for i in keys] + list(names)
    return columns, [[*key, *values] for key, values in merged.items()]


# A time dimension named only by its grain says nothing about which date it reads.
_BARE_TIME_NAMES = frozenset({"ngày", "tuần", "tháng", "quý", "năm", "date", "day", "month"})


_COLUMN_LABEL = {
    "base_value": "{metric} (kỳ so sánh)",
    "share": "Tỷ trọng",
    "cumulative": "Luỹ kế",
}
# The part of the total an analysis adds beside the metric's own column: the answer's figure is
# the metric, not it (turn/figures._figures).
SHARE_COLUMN = _COLUMN_LABEL["share"]


class QueryMetricArgs(ToolArgs):
    metric: str = Field(description="mã chỉ số (từ search_catalog)")
    group_by: list[str] = Field(
        default_factory=list, description="mã các chiều để chia, có thể rỗng"
    )
    filters: dict[str, list[str]] = Field(
        default_factory=dict, description="{mã chiều: [mã giá trị]} (từ search_values)"
    )
    period: str | None = Field(
        default=None,
        description="kỳ ISO: '2013', '2013-Q3', '2013-09', '2013-01-01/2013-07-01' (cuối loại trừ) hoặc null",
    )
    grain: Literal["day", "week", "month", "quarter", "year"] | None = Field(
        default=None, description="độ chi tiết khi chia theo chiều thời gian, hoặc null"
    )
    top_n: int | None = Field(default=None, description="chỉ lấy N dòng đầu, hoặc null")
    top_desc: bool = Field(
        default=True,
        description="true: N dòng cao nhất; false: N dòng thấp nhất (câu hỏi nói thấp nhất, ít nhất)",
    )
    compare_to: Literal["previous_period", "same_period_last_year"] | None = Field(
        default=None, description="so với kỳ trước / cùng kỳ năm trước, hoặc null"
    )
    compare_period: str | None = Field(
        default=None,
        description="kỳ ISO thứ hai để đặt cạnh period trong một bảng (ví dụ period '2013-08',"
        " compare_period '2013-03'), hoặc null",
    )
    analysis: Literal["share_of_total", "running_total"] | None = Field(
        default=None, description="tỷ trọng trên tổng / luỹ kế, hoặc null"
    )
    title: str | None = Field(default=None, description="tên ngắn của bảng kết quả")

    @model_validator(mode="before")
    @classmethod
    def _null_words(cls, data: Any) -> Any:
        """The planner writes "none" or "null" as text for an optional argument it means to leave
        out; on 16/11/2026 `analysis: "none"` failed the schema, the step failed, and a stock
        question the catalogue answers was never read."""
        if not isinstance(data, dict):
            return data
        return {
            k: None if k in _OPTIONAL and isinstance(v, str) and v.strip().lower() in _NULLS else v
            for k, v in data.items()
        }


_NULLS = frozenset({"", "none", "null", "nil"})
_OPTIONAL = frozenset(
    {"period", "grain", "top_n", "compare_to", "compare_period", "analysis", "title"}
)


async def _source_for(ctx: ToolContext, dataset_id: uuid.UUID) -> catalog.Source | None:
    from services.worker_agent import questions  # the internal workspace source lives there

    dataset = ctx.layer.datasets[dataset_id]
    if space_schema.platform_dataset(dataset):
        return questions._internal_workspace_source(ctx.space_id, ctx.org_id)
    async with scoped_session(ROLE, ctx.org_id, ctx.user_id) as session:
        source = await session.get(catalog.Source, dataset.source_id)
        if source is not None:
            session.expunge(source)
    return source


def _secrets() -> Any:
    from services.worker_agent import questions

    return questions.secrets()


class QueryMetric(Tool):
    name = "query_metric"
    title = "Truy vấn chỉ số"
    description = (
        "lấy số liệu của một chỉ số trong danh mục, có thể chia theo chiều, lọc, theo kỳ, so sánh"
        " kỳ, đặt hai kỳ cạnh nhau (compare_period), tỷ trọng hoặc luỹ kế. Chỉ số đã chứng nhận"
        " cho dataset 'certified'; chỉ số chưa chứng nhận hay measure (đánh dấu trong danh mục)"
        " tính theo định nghĩa của lớp ngữ nghĩa, dataset 'exploratory'. Tham số được dùng đúng"
        " như viết: chiều không được phép thì công cụ báo lỗi kèm các chiều được phép"
    )
    Args = QueryMetricArgs
    knowledge_modes = EVERY_MODE

    async def run(self, ctx: ToolContext, args: QueryMetricArgs) -> ToolResult:  # type: ignore[override]
        found = getattr(ctx, "uncertified", {}).get(args.metric)
        if found is not None:
            # A draft metric or a measure the catalogue offered (S1 security rules held when it
            # was loaded: only readable measures, no masked column, cuts the asker may read), put
            # in the layer for this turn as the governed path admitted it.
            uncertified.admit(ctx.layer, found)
        entry = analyst._visible(ctx.layer).get(args.metric)
        broken = getattr(ctx.layer, "broken_metrics", {}).get(args.metric)
        if entry is None and broken is not None:
            # AC-04-03-05: a metric a schema change broke is said to be broken and why; the
            # answer reports it rather than computing something else under its name.
            name, why = broken
            return ToolResult(
                False,
                f"chỉ số {name} ({args.metric}) đang không chạy được: {why}. Hãy nói với người hỏi"
                " lý do này và rằng người phụ trách chỉ số cần sửa định nghĩa; đừng tính thay bằng"
                " cách khác",
                failure="logic",
            )
        if entry is None:
            # A metric the asker is denied reads exactly like one that does not exist, since the
            # observation reaches the timeline: naming it would tell the asker which denied
            # metrics there are. Only the failure kind differs, so it is not replanned.
            denied = any(
                m.code == args.metric and m.metric_id in ctx.layer.blocked_metric_ids
                for m in ctx.layer.vocabulary.metrics
            )
            return ToolResult(
                False,
                f"không có chỉ số {args.metric} (hoặc bạn không được xem); dùng search_catalog",
                failure="forbidden" if denied else "logic",
            )
        vocab = ctx.layer.vocabulary
        version = ctx.layer.versions[entry.metric_id]
        by_code = {d.code: d for d in vocab.dimensions}
        times = {d.code for d in vocab.dimensions if d.is_time}
        cuts = sorted(
            (
                d
                for d in vocab.dimensions
                if d.dimension_id in version.allowed_dimension_ids and not d.is_time
            ),
            key=lambda d: d.name,
        )
        allowed = {d.code for d in cuts} | times
        cuts_said = ", ".join(f"{d.code} ({d.name})" for d in cuts) or "không có chiều nào"
        asked_cuts = list(dict.fromkeys([*args.group_by, *args.filters]))
        unknown = [g for g in asked_cuts if g not in by_code]
        if unknown:
            # Whether the data has the cut asked is the plan's to decide (rule 9b: decline), not an
            # argument to rewrite: retried in place, the executor swapped "ly_do_mua_hang" for
            # tieu_nhom and answered revenue by subcategory as revenue by purchase reason (DS-AW,
            # 03/12/2026). The replanner sees the question and its rules; a calendar part put in
            # group_by is still fixed there, by grain.
            return ToolResult(
                False,
                f"Data Space không có chiều {', '.join(unknown)}; chỉ số {entry.name} chia/lọc"
                f" được theo: {cuts_said}; chia theo thời gian thì dùng grain (day, week, month,"
                " quarter, year), không đưa vào group_by. Câu hỏi chia theo điều không chiều nào"
                " ở trên đo thì không thay bằng chiều khác: dữ liệu không có chiều đó (mục 9b)",
                failure="logic",
            )
        # BR-80/81: a cut the metric's owner did not allow is not made, and not swapped for the
        # nearest one either; the planner is told which are allowed and chooses.
        refused = [g for g in asked_cuts if g not in allowed]
        if refused:
            return ToolResult(
                False,
                f"chỉ số {entry.name} không cho chia/lọc theo"
                f" {', '.join(by_code[g].name for g in refused)}; các chiều được phép: {cuts_said}",
                failure="arguments",
            )
        period = None
        if args.period:
            read = iso_answer(args.period)
            if read is None:
                return ToolResult(
                    False, f"kỳ {args.period} không đúng dạng ISO", failure="arguments"
                )
            # The period written is the period read. A period outside the data used to be swapped
            # here for the latest whole one (AGC-10); the user's decision of 02/12/2026 is to say
            # there is no data, propose, and ask back, which is the planner's to do.
            period = c.Period(read.start, read.end)
        second: tuple[c.Period, str] | None = None
        if args.compare_period:
            other = iso_answer(args.compare_period)
            if other is None or period is None:
                return ToolResult(
                    False,
                    "compare_period cần hai kỳ ISO: period và compare_period",
                    failure="arguments",
                )
            if args.compare_to is not None or args.analysis is not None:
                return ToolResult(
                    False,
                    "compare_period không đi cùng compare_to hay analysis: chọn một",
                    failure="arguments",
                )
            second = (c.Period(other.start, other.end), other.label)
        group_by = list(args.group_by)
        if times & set(group_by) and not args.grain:
            # A time cut with no grain was read by month without a word: "Giờ nào trong ngày đón
            # nhiều khách nhất" came back as three months (DS-TLC, 02/12/2026).
            return ToolResult(
                False,
                f"{', '.join(by_code[g].name for g in group_by if g in times)} là chiều thời gian:"
                " chia theo thời gian bằng grain (day, week, month, quarter, year), không đưa vào"
                " group_by; giờ trong ngày, thứ trong tuần hay ngày trong tháng không phải grain"
                " của chỉ số: dùng explore_sql trên bảng chi tiết",
                failure="arguments",
            )
        if args.grain and not times & set(group_by):
            # A grain cuts along the metric's own time, as the governed path makes it (BR-80):
            # the catalogue the planner reads names grains, not the date columns behind them.
            try:
                time_cut = c.time_dimension_of(version, ctx.layer.layer)
            except c.CompileError:
                time_cut = None
            if time_cut is None:
                return ToolResult(
                    False,
                    f"chỉ số {entry.name} không có chiều thời gian để chia theo {args.grain};"
                    " bỏ grain",
                    failure="arguments",
                )
            group_by.append(time_cut.code)
        as_filed = getattr(ctx, "knowledge_mode", "latest") == "period_close"
        if as_filed:
            # A filed figure is the period's, as it was computed at the close: nothing about it
            # can be re-cut, filtered or compared without reading current data instead (C4).
            extra = [
                name
                for name, given in (
                    ("filters", args.filters),
                    ("grain", args.grain),
                    ("top_n", args.top_n),
                    ("compare_to", args.compare_to),
                    ("compare_period", args.compare_period),
                    ("analysis", args.analysis),
                )
                if given
            ]
            if extra:
                return ToolResult(
                    False,
                    f"câu hỏi hỏi theo số đã nộp: số đã nộp là số cố định của kỳ chốt, không dùng"
                    f" {', '.join(extra)}; chỉ chỉ số, period và các chiều đã nộp",
                    failure="arguments",
                )
            if period is None:
                return ToolResult(
                    False,
                    "câu hỏi hỏi theo số đã nộp: cần period là kỳ đã chốt",
                    failure="arguments",
                )
        request = c.Request(
            version,
            group_by=group_by,
            filters={k: list(v) for k, v in args.filters.items()},
            period=period,
            grain=args.grain,
            top_n=args.top_n if args.top_n and 0 < args.top_n <= 1000 else None,
            top_desc=args.top_desc,
            knowledge_at=getattr(ctx, "knowledge_at", None),
        )
        base: c.Period | None = None
        try:
            first = c.compile_metric(request, ctx.layer.layer, dialect="postgres")
            if as_filed:
                assert period is not None
                return await _as_filed(ctx, self.name, entry, first, group_by, period, args.title)
            source = await _source_for(ctx, first.dataset_ids[0])
            if source is None or source.mode != "federated" or source.status not in QUERYABLE:
                return ToolResult(
                    False,
                    "bảng của chỉ số nằm trên nguồn chưa được phép truy vấn tại chỗ",
                    failure="unavailable",
                )
            dialect = dialect_of(source.kind)
            if args.analysis == analysis.SHARE_OF_TOTAL:
                compiled = analysis.compile_share(request, ctx.layer.layer, dialect=dialect)
            elif args.analysis == analysis.RUNNING_TOTAL:
                compiled = analysis.compile_running(request, ctx.layer.layer, dialect=dialect)
            elif args.compare_to is not None:
                compiled, base = compare.compile_comparison(
                    request, ctx.layer.layer, args.compare_to, dialect=dialect
                )
            else:
                compiled = c.compile_metric(request, ctx.layer.layer, dialect=dialect)
        except (c.CompileError, SqlRejected) as exc:
            # No data for the period or no join path is the data, not the arguments: rewriting
            # them would only compile to the same refusal.
            data = getattr(exc, "code", "") in ("NO_DATA_FOR_PERIOD", "NO_JOIN_PATH")
            return ToolResult(
                False,
                f"không compile được: {exc}",
                failure="logic" if data else "arguments",
            )
        outside = await scope_refusal(ctx, compiled.dataset_ids)
        if outside is not None:
            return outside
        ctx.ws.business_condition_version_ids.update(compiled.business_condition_version_ids)
        outcome = await run_query(
            org_id=ctx.org_id,
            data_space_id=ctx.space_id,
            principal_id=ctx.user_id,
            caller_kind="question",
            caller_id=ctx.question_id,
            source=source,
            sql=compiled.sql,
            secrets=_secrets(),
            metric_version_ids=[compiled.metric_version_id],
            as_of=ctx.as_of,
        )
        detail: dict[str, Any] = {
            "metric": entry.name,
            "source": source.name,
            "query_run_id": str(outcome.query_run_id),
            "row_count": len(outcome.rows or []),
            "truncated": bool(outcome.truncated),
        }
        if found is not None:
            detail["uncertified"] = found.kind
        if not outcome.ok:
            return ToolResult(
                False,
                "nguồn không trả kết quả kịp"
                if outcome.status == "timeout"
                else "truy vấn lỗi ở nguồn",
                detail=detail,
                failure="transient" if is_transient(outcome.status, outcome.error) else "logic",
            )
        names = {d.code: d.name for d in vocab.dimensions}
        if args.grain in GRAIN_LABELS:
            # A time cut read at a grain is that grain ("Tháng"), not the date column it is read
            # from ("Ngày đặt hàng (Internet)"): it names the chart's axis and its title.
            for code in times & set(group_by):
                names[code] = GRAIN_LABELS[args.grain].capitalize()
        columns = [
            names.get(col)
            or (
                entry.name
                if col == "value"
                else _COLUMN_LABEL.get(col, col).format(metric=entry.name)
            )
            for col in compiled.columns
        ]
        cut_names = ", ".join(
            names.get(g, g).lower() if g in times else names.get(g, g) for g in group_by
        )
        title = args.title or (entry.name + (f" theo {cut_names}" if cut_names else ""))
        # Which date the time cut reads, in the title the reporter writes from: "Doanh thu theo
        # ngày giao hàng" was answered with the order date's days and written as the delivery
        # date's (DS-AW, 02/12/2026), the column saying only "Ngày".
        based = [
            d.name
            for d in vocab.dimensions
            if d.code in times & set(group_by) and d.name.casefold() not in _BARE_TIME_NAMES
        ]
        if based:
            title = f"{title} (theo {', '.join(n[:1].lower() + n[1:] for n in based)})"
        rows = [list(r) for r in outcome.rows]
        query_runs = [str(outcome.query_run_id)]
        # AN-07: value under an empty member (a key empty or matching nothing in the dimension's
        # table) is said, of every member only: a top N or a cut result has no total to share.
        empty = (
            unmatched.note(ctx.layer.layer, version, list(compiled.columns), rows)
            if request.top_n is None and not outcome.truncated
            else None
        )
        unmatched.label_empty(ctx.layer.layer, list(compiled.columns), rows)
        pair: list[str] = []
        if second is not None and period is not None:
            # Two periods the planner asked side by side: read once per period, set as one table.
            # The ranking is the first period's: the second is read for every member.
            other_request = dataclasses.replace(request, period=second[0], top_n=None)
            try:
                compiled_b = c.compile_metric(other_request, ctx.layer.layer, dialect=dialect)
            except (c.CompileError, SqlRejected) as exc:
                return ToolResult(
                    False, f"không compile được kỳ {second[1]}: {exc}", failure="logic"
                )
            outcome_b = await run_query(
                org_id=ctx.org_id,
                data_space_id=ctx.space_id,
                principal_id=ctx.user_id,
                caller_kind="question",
                caller_id=ctx.question_id,
                source=source,
                sql=compiled_b.sql,
                secrets=_secrets(),
                metric_version_ids=[compiled_b.metric_version_id],
                as_of=ctx.as_of,
            )
            if not outcome_b.ok:
                return ToolResult(
                    False,
                    f"truy vấn kỳ {second[1]} lỗi ở nguồn",
                    detail=detail,
                    failure="transient"
                    if is_transient(outcome_b.status, outcome_b.error)
                    else "logic",
                )
            first_label = coverage.iso(period)
            columns, rows = side_by_side(
                list(compiled.columns),
                columns,
                rows,
                unmatched.label_empty(
                    ctx.layer.layer, list(compiled.columns), [list(r) for r in outcome_b.rows]
                ),
                (f"{entry.name} {first_label}", f"{entry.name} {second[1]}"),
                ranked=request.top_n is not None,
            )
            # The period asked, then the one it is set beside (workspace.compared).
            pair = columns[-2:]
            query_runs.append(str(outcome_b.query_run_id))
            title = args.title or (
                entry.name
                + (f" theo {cut_names[:1].lower()}{cut_names[1:]}" if cut_names else "")
                + f", {first_label} so với {second[1]}"
            )
        if base is not None:
            # Which period "kỳ so sánh" is: unsaid, June's was written as March's.
            title = f"{title} (kỳ so sánh: {coverage.iso(base)})"
        if request.top_n is not None:
            # In the title the reporter reads: said in the observation only, "2 quốc gia thấp nhất"
            # was still written as "the data holds only 2 countries" (DS-AW, 02/12/2026).
            title = f"{title} ({request.top_n} {'cao' if args.top_desc else 'thấp'} nhất)"
        undated = None
        if period is None and not args.grain and not times & set(group_by):
            # AC-01-01-08: a figure over all the data, the question naming no period, says how far
            # the data goes; the reader would otherwise take it for this month's. Imported here:
            # the coverage tool imports this module.
            from services.worker_agent.agentic.tools.coverage import undated_note

            undated = await undated_note(ctx, version)
            if undated is None and _timeless(version, ctx):
                undated = current_data_note(getattr(ctx, "period", None))
        if found is not None:
            standing = uncertified.note_of(found)
        elif not compiled.certified:
            # AC-01-01-07: an active metric with no certified version is read on its current
            # one (semantic/loader.py); the answer says it has no standard definition yet.
            standing = (
                f"Chỉ số “{entry.name}” chưa có định nghĩa chuẩn: số tính theo phiên bản chưa"
                " được chứng nhận."
            )
        else:
            standing = None
        note = (
            " ".join(
                n
                for n in (
                    standing,
                    empty,
                    undated,
                )
                if n
            )
            or None
        )
        ds = ctx.ws.add(
            title=title,
            columns=columns,
            rows=rows,
            trust="certified" if compiled.certified else "exploratory",
            query_run_ids=query_runs,
            metric_version_ids=[str(compiled.metric_version_id)],
            step_id=ctx.step_id,
            tool=self.name,
            unit=compiled.unit,
            truncated=bool(outcome.truncated),
            sources=[str(i) for i in compiled.dataset_ids],
            # A share is in percent whatever its metric is counted in.
            units={_COLUMN_LABEL["share"]: "%"} if "share" in compiled.columns else {},
            # The answer's caveats always say a draft or a measure is not certified (S1).
            coverage=note,
            reading={
                "metric": args.metric,
                "metric_id": str(entry.metric_id),
                # What sets this reading apart from another of the same metric: a merge of the two
                # in run_python names its columns by them, not by pandas' "_x"/"_y".
                "metric_name": entry.name,
                "period": f"{coverage.iso(period)} và {second[1]}"
                if second is not None and period is not None
                else coverage.iso(period)
                if period is not None
                else None,
                "group_by": group_by,
                "grain": args.grain,
                "filters": {k: list(v) for k, v in args.filters.items()},
                # Which column is which cut: a point picked on the chart names its column's label,
                # Khám phá needs the dimension (ComposedBlocks' point menu, "Mở trong Khám phá").
                "cuts": {
                    label: code
                    for label, code in zip(columns, compiled.columns, strict=False)
                    if code in group_by
                },
                "time_cuts": sorted(times & set(group_by)),
                "period_semantics": version.period_semantics,
                **({"compared": pair} if pair else {}),
                **({"base_period": coverage.iso(base)} if base is not None else {}),
                # AL-03: how the values add up, for the chart validator (answer/chart_check).
                **analysis.additivity_of(version, ctx.layer.layer),
            },
        )
        detail["dataset"] = ds.id
        said = ""
        if note:
            said += f"{note}\n"
        beside = None
        if (
            getattr(ctx, "knowledge_mode", "latest") == "latest"
            and period is not None
            and second is None
            and base is None
            and args.analysis is None
            and request.top_n is None
            and not args.filters
            and not args.grain
        ):
            beside = await _filed_beside(ctx, self.name, entry, compiled, group_by, period, title)
        if beside is not None:
            said += f"{beside[1]}\n"
        if request.top_n is not None:
            # "2 quốc gia thấp nhất" was answered "only two countries are recorded, so they are the
            # lowest" (DS-AW, 02/12/2026): the rows a top_n keeps are not every member.
            said += (
                f"Đây là {request.top_n} dòng {'cao' if args.top_desc else 'thấp'} nhất theo"
                " top_n, không phải toàn bộ các giá trị của chiều.\n"
            )
        # DA-11: a filter on a dimension whose table is a tree finds nothing when the member is a
        # node above the leaves (an account like "Net Income"): figures sit on the leaves. Said,
        # the planner decides; filtered on the node three times, Net Income was refused (DS-AW).
        nothing = not rows or all(
            all(number(v) in (None, 0) for v in r[len(group_by) :]) for r in rows
        )
        tree = [
            trees_of[g][0].name for g in args.filters if g in (trees_of := trees(ctx.layer.layer))
        ]
        if nothing and tree:
            # A failure the planner reads, not an empty answer the recheck reads as "no data".
            return ToolResult(
                False,
                f"lọc theo {', '.join(tree)} không ra số: đó là chiều có cây cha-con và số chỉ ghi"
                " ở nút lá, nên giá trị lọc nhiều khả năng là một nút tổng hợp. Dùng"
                f" rollup_hierarchy với chỉ số {args.metric}, chiều"
                f" {', '.join(g for g in args.filters if g in trees_of)} và node là giá trị đó"
                " (giữ kỳ và các bộ lọc khác)",
                [ds.id],
                detail,
                failure="logic",
            )
        shown = [ds.id, *([beside[0]] if beside is not None else [])]
        if not rows:
            # AC-10-01-04: a period the data does not reach is said with the months it does.
            from services.worker_agent.agentic.tools.coverage import months_held

            held = await months_held(ctx, version) if period is not None else None
            return ToolResult(
                True,
                f"{said}{ds.id}: 0 dòng (không có dữ liệu cho kỳ/bộ lọc này){reach_note(held)}",
                shown,
                detail,
            )
        return ToolResult(True, said + ds.preview(), shown, detail)


def _timeless(version: c.MetricVersion, ctx: ToolContext) -> bool:
    try:
        return c.time_dimension_of(version, ctx.layer.layer) is None
    except c.CompileError:
        return False


def current_data_note(asked: Any) -> str | None:
    """AC-10-01-06 (BR-40): a question naming a date over a metric with no time to read it by is
    answered from today's data, and says so rather than give the figure as that date's."""
    if asked is None:
        return None
    return (
        f"Chỉ số không có chiều thời gian: số tính trên dữ liệu hiện tại, không phải số của"
        f" {asked.label}."
    )


def reach_note(held: tuple[str, str] | None) -> str:
    """The months a metric has data in, after an empty read: the answer names them, and no figure
    (AC-10-01-04). Nothing when the coverage could not be read."""
    if held is None:
        return ""
    first, last = held
    return (
        f". Dữ liệu của chỉ số có từ tháng {first} đến tháng {last}: không trả số nào cho kỳ"
        " ngoài khoảng đó"
    )


def _filed_columns(ctx: ToolContext, entry: Any, group_by: list[str]) -> list[str]:
    names = {d.code: d.name for d in ctx.layer.vocabulary.dimensions}
    return [*(names.get(g, g) for g in group_by), entry.name]


def _filed_dataset(
    ctx: ToolContext,
    tool: str,
    entry: Any,
    filed: filed_figures.Filed,
    group_by: list[str],
    title: str,
    run_id: uuid.UUID,
    period: c.Period,
) -> Any:
    columns = _filed_columns(ctx, entry, group_by)
    return ctx.ws.add(
        title=title,
        columns=columns,
        rows=[list(r) for r in filed.rows],
        trust="certified",
        query_run_ids=[str(run_id)],
        metric_version_ids=[str(v) for v in filed.metric_version_ids],
        step_id=ctx.step_id,
        tool=tool,
        unit=ctx.layer.versions[entry.metric_id].unit,
        coverage=filed_figures.said(filed),
        reading={
            "metric": entry.code,
            "metric_id": str(entry.metric_id),
            "metric_name": entry.name,
            "period": coverage.iso(period),
            "group_by": group_by,
            "grain": None,
            "filters": {},
            "cuts": dict(zip(columns, group_by, strict=False)),
            "time_cuts": [],
            "period_semantics": ctx.layer.versions[entry.metric_id].period_semantics,
            "filed": {
                "period_close_id": str(filed.close_id),
                "label": filed.label,
                "business_date": filed.business_date.isoformat(),
            },
        },
    )


async def _as_filed(
    ctx: ToolContext,
    tool: str,
    entry: Any,
    compiled: c.Compiled,
    group_by: list[str],
    period: c.Period,
    title: str | None,
) -> ToolResult:
    """knowledge_mode period_close: the period's filed figures, or why there are none. Never a
    current figure in their place (C4, AC-10-01-01)."""
    outside = await scope_refusal(ctx, compiled.dataset_ids)
    if outside is not None:
        return outside
    found = await filed_figures.find(ctx, entry.metric_id, period, group_by)
    if found is None:
        return ToolResult(
            False,
            f"không có kỳ đã chốt kết thúc ngày {period.end - datetime.timedelta(days=1):%d/%m/%Y}"
            " cho Data Space này; không trả số theo dữ liệu hiện tại thay cho số đã nộp",
            failure="logic",
        )
    if isinstance(found, str):
        return ToolResult(False, found, failure="logic")
    # Checked on the tables the filed versions read, which may not be the current version's.
    tables = await filed_figures.read_by(ctx, found, compiled)
    if tables is not None:
        outside = await scope_refusal(ctx, tables)
        if outside is not None:
            return outside
    if await filed_figures.restricted(ctx, tables):
        return ToolResult(
            False,
            "số đã nộp là số toàn kỳ, không lọc được theo phạm vi dữ liệu của người hỏi: không"
            " trả số đã nộp; người hỏi có thể hỏi theo dữ liệu hiện tại",
            failure="forbidden",
        )
    columns = _filed_columns(ctx, entry, group_by)
    run_id = await filed_figures.record(ctx, found, columns)
    await filed_figures.date_question(ctx, found)
    ds = _filed_dataset(
        ctx,
        tool,
        entry,
        found,
        group_by,
        title or f"{entry.name} đã nộp kỳ {found.label}",
        run_id,
        period,
    )
    detail = {
        "metric": entry.name,
        "query_run_id": str(run_id),
        "period_close_id": str(found.close_id),
        "row_count": len(found.rows),
        "dataset": ds.id,
    }
    return ToolResult(True, f"{filed_figures.said(found)}\n{ds.preview()}", [ds.id], detail)


async def _filed_beside(
    ctx: ToolContext,
    tool: str,
    entry: Any,
    compiled: c.Compiled,
    group_by: list[str],
    period: c.Period,
    title: str,
) -> tuple[str, str] | None:
    """BR-39 (AC-10-01-02/05): a question about current data naming a period whose figures were
    filed for the same reading is answered with both. The filed dataset and a sentence for the
    observation; None when there is nothing filed to set beside it, or the asker may not see it."""
    found = await filed_figures.find(ctx, entry.metric_id, period, group_by)
    if not isinstance(found, filed_figures.Filed):
        return None
    tables = await filed_figures.read_by(ctx, found, compiled)
    if await filed_figures.restricted(ctx, tables) or (
        tables is not None and await scope_refusal(ctx, tables) is not None
    ):
        return None
    run_id = await filed_figures.record(ctx, found, _filed_columns(ctx, entry, group_by))
    ds = _filed_dataset(
        ctx, tool, entry, found, group_by, f"{title}: số đã nộp kỳ {found.label}", run_id, period
    )
    return ds.id, (
        f"Kỳ {found.label} đã chốt và nộp: {ds.id} là số đã nộp, bảng trên là số tính trên dữ liệu"
        " hiện tại. Câu trả lời nêu cả hai, ghi rõ số nào lấy từ mốc nào; hai số khác nhau là do"
        " dữ liệu thay đổi sau ngày chốt (BR-39)."
    )


class SqlAudit(BaseModel):
    passed: bool = True
    reason: str = ""


async def _audit(
    ctx: ToolContext,
    step_question: str,
    schema: str,
    sql: str,
    columns: list[str],
    rows: list[list[Any]],
) -> SqlAudit | None:
    """The model's read of whether a statement that ran answers what was asked (RES-02, DataAgent's
    semantic consistency check); None when the model is not there, and the result stands."""
    sample = [dict(zip(columns, r, strict=False)) for r in rows[:5]]
    user = (
        f"<question>\n{ctx.question}\n</question>\n<step>\n{step_question}\n</step>\n"
        f"<schema>\n{schema}\n</schema>\n<sql>\n{sql}\n</sql>\n"
        f"<result columns={json.dumps(columns, ensure_ascii=False)}>\n"
        f"{json.dumps(sample, ensure_ascii=False, default=str)}\n</result>"
    )
    try:
        reply = await ctx.model.json_chat(
            "planner", prompts.AUDIT_SQL, user, SqlAudit, max_tokens=200
        )
    except ModelUnavailable:
        return None
    return reply.content


class ExploreSqlArgs(ToolArgs):
    question: str = Field(
        description="câu hỏi dữ liệu cụ thể mà SQL cần trả lời, bằng lời (không viết SQL ở đây)"
    )
    tables: list[str] = Field(
        default_factory=list,
        description="các bảng (schema.table trong <corpus>) cần đọc, nếu đã biết; rỗng thì tự tìm",
    )
    title: str | None = Field(default=None, description="tên ngắn của bảng kết quả")


class ExploreSql(Tool):
    name = "explore_sql"
    title = "Viết SQL thăm dò"
    # Several candidate queries, each under the source's timeout, and a model audit.
    timeout_seconds = 300.0
    description = (
        "khi không có chỉ số đã chứng nhận khớp: viết SQL trên các bảng trong corpus "
        "(nhiều cách viết, bỏ phiếu kết quả); kết quả 'exploratory'"
    )
    Args = ExploreSqlArgs

    async def run(self, ctx: ToolContext, args: ExploreSqlArgs) -> ToolResult:  # type: ignore[override]
        async with scoped_session(ROLE, ctx.org_id, ctx.user_id) as session:
            space = await load_space(
                session,
                ctx.space_id,
                ctx.user_id,
                purpose=ctx.purpose,
                members=visible_members.samples(ctx.layer),
            )
            scope = getattr(ctx, "scope", None)
            if scope is not None:
                # An agent version's eval run: only the tables its scope admits are linked, and
                # sqlgen/check.py refuses a statement that reads any other.
                space = await scope.narrow_space(session, space)
            if args.tables or "." in ctx.question:
                space.schema = await with_origins(space.schema, ctx.org_id, ctx.user_id)
            absent = absent_tables(ctx.question, args.question, args.tables, space.schema)
            if absent:
                # Another table's figure must never be given under the name asked for.
                missing = ", ".join(absent)
                labels = ", ".join(sorted({t.label for t in space.schema.tables})[:10])
                return ToolResult(
                    False,
                    f"không có bảng {missing} trong Data Space này",
                    failure="arguments",
                    clarify=Clarify(
                        f"Bảng {missing} không có trong Data Space này. "
                        + (f"Các bảng đang có: {labels}. " if labels else "")
                        + "Bạn muốn hỏi bảng nào?"
                    ),
                )
            linked = link_named(args.question, space.schema, args.tables)
            if not linked.tables:
                listed = ", ".join(t.qualified for t in space.schema.tables[:40])
                return ToolResult(
                    False,
                    "không tìm thấy bảng nào liên quan tới câu hỏi; nêu bảng cần đọc trong tables"
                    f" (các bảng: {listed})",
                    failure="arguments",
                )
            linked, src = keep_one_source(linked, space.source_of)
            source = None if src is None else await session.get(catalog.Source, src)
            if source is not None:
                session.expunge(source)
        if source is None:
            from services.worker_agent import questions

            source = questions._internal_workspace_source(ctx.space_id, ctx.org_id)
        if source.mode != "federated" or source.status not in QUERYABLE:
            return ToolResult(False, "nguồn chưa được phép truy vấn tại chỗ", failure="unavailable")
        from services.worker_agent import questions

        providers = questions.provider_registry()

        async def run_sql(sql: str) -> QueryOutcome:
            request = ProviderRequest(
                provider="relational",
                org_id=ctx.org_id,
                data_space_id=ctx.space_id,
                principal_id=ctx.user_id,
                source_id=source.id,
                sql=sql,
                caller_kind="question",
                caller_id=ctx.question_id,
            )
            envelope = await providers.get(request.provider).execute(request)
            return QueryOutcome(
                query_run_id=envelope.provenance.query_run_id
                if envelope.provenance is not None
                else uuid.uuid4(),
                status="succeeded" if envelope.error is None else "failed",
                columns=[column.model_dump() for column in envelope.columns],
                rows=[list(row.values()) for row in envelope.rows],
                truncated=envelope.truncated,
                sql=sql,
                error=envelope.error,
            )

        dialect = dialect_of(source.kind)
        # The catalogue's hold on the statement (AE-07): checked before it runs, unlike _audit.
        rules = (
            audit_rules.context_for(args.question or ctx.question, ctx.layer, today=ctx.today)
            if audit_rules.enabled()
            else None
        )
        # One semantic-audit miss → ban that SQL and try explore once more this step (RES-02);
        # a second miss goes back to the planner with the ban kept on the turn.
        last_reason = ""
        for attempt in range(2):
            e = await explore(
                ctx.model,
                args.question,
                linked,
                dialect,
                space.schema.examples,
                run_sql,
                refuse=tuple(ctx.refused_sql),
                audit=rules,
            )
            for name in e.models:
                ctx.models.append({"task": "text_to_sql", "model_name": name, "tokens": e.tokens})
            detail = {
                "source": source.name,
                "candidates": len(e.tried),
                "agreeing": e.agreeing,
                "query_run_id": str(e.query_run_id) if e.query_run_id else None,
                "refused": len(ctx.refused_sql),
            }
            rejected = [p for t in e.tried if t.get("status") == "rejected" for p in t["problems"]]
            if rejected:
                detail["audit_rules"] = sorted(set(rejected))[:5]
            if e.decision == "failed" or e.query_run_id is None:
                if last_reason:
                    return ToolResult(
                        False,
                        f"SQL chưa đúng ý câu hỏi: {last_reason}",
                        detail={**detail, "audit": last_reason[:200]},
                    )
                return ToolResult(False, "không cách viết SQL nào chạy được", detail=detail)
            if e.decision == "ask":
                # D74: too few ways agree for any number to be shown; the asker narrows it.
                agreed = f"{e.agreeing}/{len(e.tried)}"
                return ToolResult(
                    False,
                    f"chỉ {agreed} cách viết SQL cho cùng kết quả: không đưa số, hỏi lại",
                    detail={**detail, "consensus": [e.agreeing, len(e.tried)]},
                    clarify=Clarify(
                        f"Các cách đọc dữ liệu cho câu này ra số khác nhau (chỉ {agreed} khớp). "
                        "Bạn nói rõ thêm chỉ số, kỳ hoặc phạm vi muốn xem được không?"
                    ),
                )
            audit = await _audit(
                ctx, args.question, schema_text(linked), e.sql or "", e.columns, e.rows
            )
            if audit is not None and not audit.passed:
                # Quota read as revenue, one channel as all of them, …
                last_reason = audit.reason
                if e.sql:
                    mark = fingerprint(e.sql, dialect)
                    if mark and mark not in ctx.refused_sql:
                        ctx.refused_sql.append(mark)
                detail["audit"] = audit.reason[:200]
                if attempt == 0:
                    continue
                return ToolResult(False, f"SQL chưa đúng ý câu hỏi: {audit.reason}", detail=detail)
            ds = ctx.ws.add(
                title=args.title or args.question[:80],
                columns=list(e.columns),
                rows=[list(r) for r in e.rows],
                trust="exploratory",
                consensus=(e.agreeing, len(e.tried)),
                sql=e.sql,
                agreement_clear=e.decision == "answer",
                query_run_ids=[str(e.query_run_id)],
                step_id=ctx.step_id,
                tool=self.name,
                truncated=bool(e.truncated),
            )
            detail["dataset"] = ds.id
            return ToolResult(True, ds.preview(), [ds.id], detail)
        return ToolResult(False, "không cách viết SQL nào chạy được")
