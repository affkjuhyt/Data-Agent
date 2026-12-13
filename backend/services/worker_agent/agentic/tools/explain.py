"""Why a metric moved, as RD-Agent runs research: hypothesis → experiment → feedback, recorded.

Each cut the metric allows is a hypothesis ("the change is concentrated in one member of this
dimension"); the experiment is the governed comparison of the two periods by that cut (the same
query_metric call the planner could make); the feedback is how concentrated the change is there
(the largest member's share of all the members' movement, the measure the decomposition skill
ranks cuts by). The cuts are ranked on it, and the best one's members become a dataset: this
period, the period compared, the change and its share of the total movement. A contribution is
not a cause, and the observation says so.

AN-07 (after Elton's input/output metrics): when the metric's definition breaks it down into other
metrics (libs.metric_tree: revenue = orders * order value, a total = its channels), that is one
more hypothesis: each part is read for the two periods by the same query_metric call, and the
change is split over them exactly (the parts' contributions add up to it). Shown only when the
split reconciles with the metric's own change; a part's contribution is arithmetic, not a cause.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import Field

from libs import metric_tree
from services.worker_agent.agentic.tools.base import Tool, ToolArgs, ToolContext, ToolResult, cut
from services.worker_agent.agentic.tools.query import QueryMetric, QueryMetricArgs
from services.worker_agent.agentic.workspace import Dataset, number
from services.worker_agent.understand import analyst

MAX_HYPOTHESES = 5
MAX_MEMBERS = 8
# The explanations shown: the best cut and the next (F3: "vì sao" answered from at least two).
SHOWN_CUTS = 2
# A part of the calendar ("Năm tài chính", "Quý tài chính", "Ngày"): two periods compared differ by
# it by construction, so all of the change sat in one member and it ranked first (q7, F0 17/11).
_CALENDAR_CUT = re.compile(r"^(ngay|tuan|thang|quy|nam|day|week|month|quarter|year)(_|$)")
# How far the parts' split may sit from the metric's own change (rounding of the parts' values)
# before the split is not shown: a definition read another way, not this change.
RECONCILE = 0.005
# The label of the component split's last row, the metric's own change the parts add up to.
TOTAL = "Tổng thay đổi của"


class ExplainChangeArgs(ToolArgs):
    metric: str = Field(description="mã chỉ số")
    period: str = Field(description="kỳ ISO đang xét, ví dụ '2013-Q4'")
    compare_to: Literal["previous_period", "same_period_last_year"] = "previous_period"
    dimensions: list[str] = Field(
        default_factory=list, description="các chiều cần thử; rỗng = mọi chiều được phép (≤5)"
    )


class ExplainChange(Tool):
    name = "explain_change"
    title = "Tìm nguyên nhân biến động"
    description = (
        "câu hỏi 'vì sao tăng/giảm': thử từng chiều được phép như một giả thuyết, so hai kỳ theo "
        "chiều đó, xếp hạng chiều theo mức tập trung của thay đổi; trả dataset đóng góp của chiều "
        "giải thích tốt nhất; khi định nghĩa chỉ số tách được thành chỉ số khác (vd doanh thu = "
        "số đơn * giá trị đơn bình quân) còn trả dataset đóng góp của từng chỉ số thành phần"
    )
    Args = ExplainChangeArgs
    knowledge_modes = frozenset({"latest", "at"})

    async def run(self, ctx: ToolContext, args: ExplainChangeArgs) -> ToolResult:  # type: ignore[override]
        described = analyst.describe_metric(ctx.layer, args.metric)
        if isinstance(described, str):
            return ToolResult(False, described)
        times = {d.code for d in ctx.layer.vocabulary.dimensions if d.is_time}
        allowed = [
            d["dimension"]
            for d in described["dimensions"]
            if d["dimension"] not in times and not _CALENDAR_CUT.match(d["dimension"])
        ]
        hypotheses = [d for d in args.dimensions if d in allowed] or allowed
        hypotheses = hypotheses[:MAX_HYPOTHESES]
        tree = _tree_of(ctx, args.metric)
        if not hypotheses and not tree:
            return ToolResult(False, f"chỉ số {args.metric} không cho chia theo chiều nào")
        names = {d["dimension"]: d["name"] for d in described["dimensions"]}
        # The two periods' totals, read as such (a ratio does not add up over members): what the
        # question's "giảm"/"tăng" is checked against.
        total = await QueryMetric().run(
            ctx,
            QueryMetricArgs(
                metric=args.metric,
                period=args.period,
                compare_to=args.compare_to,
                title=f"{described['name']}: so kỳ",
            ),
        )
        if total.ok and total.datasets:
            row = (ctx.ws.datasets[total.datasets[0]].rows or [[None, None]])[0]
            now, then = number(row[-2]), number(row[-1])
            if now is not None and then is not None:
                ctx.changes.append(
                    {
                        "metric": args.metric,
                        "name": described["name"],
                        "period": args.period,
                        "compare_to": args.compare_to,
                        "now": now,
                        "then": then,
                        "unit": ctx.ws.datasets[total.datasets[0]].unit,
                    }
                )
        trials = []
        for dim in hypotheses:
            done = await QueryMetric().run(
                ctx,
                QueryMetricArgs(
                    metric=args.metric,
                    group_by=[dim],
                    period=args.period,
                    compare_to=args.compare_to,
                    title=f"{described['name']} theo {names[dim]}: so kỳ",
                ),
            )
            if not done.ok or not done.datasets:
                trials.append(
                    {
                        "dimension": names[dim],
                        "result": "không chạy được",
                        "why": done.observation[:200],
                    }
                )
                continue
            ds = ctx.ws.datasets[done.datasets[0]]
            # Columns: the cut, the value, the base value (compare.compile_comparison).
            members = []
            for row in ds.rows:
                now, then = number(row[1]), number(row[2])
                if now is None and then is None:
                    continue
                members.append((str(row[0]), now or 0.0, then or 0.0))
            moved = sum(abs(n - t) for _, n, t in members)
            if len(members) < 2 or moved == 0:
                # One member holds all of any change: it explains nothing.
                trials.append({"dimension": names[dim], "result": "không đổi"})
                continue
            top = max(members, key=lambda m: abs(m[1] - m[2]))
            trials.append(
                {
                    "dimension": names[dim],
                    "code": dim,
                    "concentration": round(abs(top[1] - top[2]) / moved, 4),
                    "largest": top[0],
                    "members": members,
                    "dataset": ds.id,
                }
            )
        ranked = sorted(
            (t for t in trials if "concentration" in t), key=lambda t: -float(t["concentration"])
        )
        split = await self._split(ctx, args, tree) if tree else None
        if not ranked and split is None:
            return ToolResult(
                False, "không chiều nào cho được so sánh hai kỳ", detail={"trials": trials}
            )
        made = [split[0]] if split else []
        for trial in ranked[:SHOWN_CUTS]:
            rows = sorted(trial["members"], key=lambda m: -abs(m[1] - m[2]))
            moved = sum(abs(n - t) for _, n, t in rows)
            source = ctx.ws.datasets[str(trial["dataset"])]
            made.append(
                ctx.ws.add(
                    title=f"Đóng góp vào thay đổi theo {trial['dimension']}",
                    columns=[
                        str(trial["dimension"]),
                        "Kỳ này",
                        "Kỳ so sánh",
                        "Thay đổi",
                        "Tỷ trọng thay đổi (%)",
                    ],
                    rows=[
                        [
                            name,
                            now,
                            then,
                            round(now - then, 4),
                            round((now - then) / moved * 100, 2),
                        ]
                        for name, now, then in rows[:MAX_MEMBERS]
                    ],
                    trust=source.trust,
                    query_run_ids=source.query_run_ids,
                    metric_version_ids=source.metric_version_ids,
                    step_id=ctx.step_id,
                    tool=self.name,
                    unit=source.unit,
                    reading=source.reading,
                )
            )
        best = ranked[0] if ranked else None
        change = next((x for x in reversed(ctx.changes) if x["metric"] == args.metric), None)
        total_change = (
            change["now"] - change["then"]
            if change
            else sum(n - t for _, n, t in best["members"])
            if best
            # The component split's last row is the change its parts add up to.
            else float(made[0].rows[-1][3])
        )
        feedback = [
            {
                "dimension": t["dimension"],
                "concentration": t["concentration"],
                "largest": t["largest"],
            }
            for t in ranked
        ] + [{"dimension": t["dimension"], "result": t["result"]} for t in trials if "result" in t]
        observation = (
            (
                f"Giả thuyết đã thử (xếp theo mức tập trung của thay đổi): {cut(feedback, 1200)}\n"
                if feedback
                else ""
            )
            + (f"Tổng kỳ này {change['now']}, kỳ so sánh {change['then']}; " if change else "")
            + f"tổng thay đổi {round(total_change, 4)}"
            f" ({'tăng' if total_change > 0 else 'giảm' if total_change < 0 else 'không đổi'})"
            + (f"; chiều giải thích tốt nhất: {best['dimension']}" if best else "")
            + ".\n"
            + (f"{split[1]}\n" if split else "")
            + "\n".join(d.preview() for d in made)
            + "\nĐây là đóng góp theo thành viên"
            + (" và theo chỉ số thành phần" if split else "")
            + ", không phải nguyên nhân."
        )
        detail: dict[str, object] = {"hypotheses": feedback, "dataset": made[0].id}
        if split:
            detail["components"] = split[1]
            # Each part's contribution and the change they add up to (the last row), so the
            # step's line names the figures and not only the formula.
            detail["split"] = [
                {"part": r[0], "contribution": r[3], "share": r[4]} for r in split[0].rows
            ]
        return ToolResult(True, observation, [d.id for d in made], detail=detail)

    async def _split(
        self, ctx: ToolContext, args: ExplainChangeArgs, tree: list[metric_tree.Identity]
    ) -> tuple[Dataset, str] | None:
        """The change split over the parts of the first identity whose parts can all be read for
        both periods and whose split reconciles with the metric's own change."""
        names = _names(ctx)
        change = next((x for x in reversed(ctx.changes) if x["metric"] == args.metric), None)
        if change is None:
            return None
        moved = float(change["now"]) - float(change["then"])
        for identity in tree[:2]:
            now: dict[str, float] = {}
            then: dict[str, float] = {}
            sources: list[Dataset] = []
            for part in identity.parts:
                done = await QueryMetric().run(
                    ctx,
                    QueryMetricArgs(
                        metric=part,
                        period=args.period,
                        compare_to=args.compare_to,
                        title=f"{names.get(part, part)}: so kỳ",
                    ),
                )
                if not done.ok or not done.datasets:
                    break
                ds = ctx.ws.datasets[done.datasets[0]]
                row = (ds.rows or [[None, None]])[0]
                n, t = number(row[-2]), number(row[-1])
                if n is None or t is None:
                    break
                now[part], then[part] = n, t
                sources.append(ds)
            else:
                parts = metric_tree.contributions(identity, now, then)
                if parts is None:
                    continue
                split = sum(p.contribution for p in parts)
                if abs(split - moved) > RECONCILE * max(abs(moved), abs(float(change["then"]))):
                    continue
                weakest = ctx.ws.weakest([d.id for d in sources])
                # A sum's parts are in the metric's unit; a product's or a ratio's are not, so
                # each column says its own.
                same_unit = identity.kind == "sum"
                unit = change.get("unit")
                made = ctx.ws.add(
                    title="Đóng góp vào thay đổi theo chỉ số thành phần",
                    columns=[
                        "Chỉ số thành phần",
                        "Kỳ này",
                        "Kỳ so sánh",
                        f"Đóng góp vào thay đổi của {change['name']}"
                        + (f" ({unit})" if unit and not same_unit else ""),
                        "Tỷ trọng đóng góp (%)",
                    ],
                    rows=[
                        [
                            names.get(p.part, p.part)
                            + (f" ({d.unit})" if d.unit and not same_unit else ""),
                            p.now,
                            p.then,
                            round(p.contribution, 4),
                            round(p.contribution / split * 100, 2) if split else None,
                        ]
                        for p, d in zip(parts, sources, strict=True)
                    ]
                    # The change itself, last: with only the parts' rows the responder took the
                    # first part's contribution for the metric's change and labelled it so
                    # (e2e 03/12, "Tăng trưởng tuyệt đối" = the orders' share).
                    + [
                        [
                            f"{TOTAL} {change['name']}"
                            + (f" ({unit})" if unit and not same_unit else ""),
                            float(change["now"]),
                            float(change["then"]),
                            round(split, 4),
                            100.0 if split else None,
                        ]
                    ],
                    # Arithmetic over the parts' figures, as trusted as the weakest of them.
                    trust="exploratory" if weakest == "exploratory" else "derived",
                    query_run_ids=[r for d in sources for r in d.query_run_ids],
                    metric_version_ids=[v for d in sources for v in d.metric_version_ids],
                    step_id=ctx.step_id,
                    tool=self.name,
                    unit=unit if same_unit else None,
                )
                return made, identity.text(names)
        return None


def _names(ctx: ToolContext) -> dict[str, str]:
    return {v.metric_code: v.display_name for v in ctx.layer.versions.values()}


def _tree_of(ctx: ToolContext, metric: str) -> list[metric_tree.Identity]:
    """The identities that break `metric` down, among the metrics this asker may read."""
    blocked = ctx.layer.blocked_metric_ids
    definitions = [
        metric_tree.Definition(
            v.metric_code, v.display_name, v.expression, list(v.filters), v.period_semantics
        )
        for mid, v in ctx.layer.versions.items()
        if mid not in blocked
    ]
    return metric_tree.of_metric(metric_tree.identities(definitions), metric)
