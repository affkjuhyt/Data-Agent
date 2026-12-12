"""Group or filter the members of a text column by meaning (DA-02, DA-07: the survey's semantic
operators).

"Revenue of mountain bikes against road bikes" over product names, "promotions that are seasonal
against volume discounts" over promotion names: the groups are not in any column, and a LIKE
on a keyword finds "Mountain" but not "HL Frame". The survey (arXiv 2509.23988, LOTUS, AOP)
calls the LLM on each row. This does it differently, to keep invariants 3 and 6:

- the model labels the DISTINCT values of one column of a workspace dataset (at most
  MAX_VALUES, the rows the asker already read), never rows, and only into the groups the planner
  named, or OTHER; a value it does not return, or returns twice, is OTHER, and a value it
  invents is dropped;
- the sums are code's, and only of columns that add up (Dataset.adds_up): a ratio or a distinct
  count is not summed across members, it is left out and said;
- the mapping value → group is a dataset of its own, so the answer can show what was put where;
  both are exploratory: a model's reading of names, not a governed figure.
"""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

from pydantic import BaseModel, Field

from services.worker_agent.agentic import prompts
from services.worker_agent.agentic.tools.base import Tool, ToolArgs, ToolContext, ToolResult
from services.worker_agent.agentic.workspace import Dataset, number, plain
from services.worker_agent.llm import ModelUnavailable

MAX_VALUES = 300
MAX_GROUPS = 12
# Values per model call: a reply of 80 labels stays well inside the planner's output budget.
BATCH = 80
OTHER = "Khác"


class GroupByMeaningArgs(ToolArgs):
    dataset: str = Field(description="mã dataset đã có (d1, d2…) có cột chữ cần xếp nhóm")
    column: str = Field(
        description="cột chữ cần xếp nhóm theo nghĩa (tên sản phẩm, tên khuyến mãi…)"
    )
    groups: list[str] = Field(
        description=f"2 đến {MAX_GROUPS} tên nhóm theo câu hỏi; giá trị không thuộc nhóm nào vào “{OTHER}”"
    )
    meaning: str = Field(
        default="",
        description="mỗi nhóm nghĩa là gì, một câu (ví dụ: xe đạp địa hình = Mountain, khung MTB)",
    )


class Labels(BaseModel):
    class Label(BaseModel):
        value: str
        group: str

    labels: list[Label] = Field(default_factory=list)


def _text_column(ds: Dataset, column: str) -> int | str:
    if column not in ds.columns:
        return f"{ds.id} không có cột {column}; các cột: {ds.columns}"
    i = ds.columns.index(column)
    if ds.rows and all(number(r[i]) is not None for r in ds.rows if r[i] is not None):
        return f"cột {column} là số, không xếp nhóm theo nghĩa được"
    return i


async def _label(
    ctx: ToolContext,
    values: list[str],
    groups: list[str],
    meaning: str,
    task: str = "group_by_meaning",
) -> dict[str, str] | None:
    """value → group for every value, OTHER where the model gave none or two; None when the model
    is not there."""
    system = prompts.GROUP_BY_MEANING.format(other=OTHER)
    allowed = {g.casefold(): g for g in [*groups, OTHER]}
    found: dict[str, list[str]] = defaultdict(list)
    for start in range(0, len(values), BATCH):
        part = values[start : start + BATCH]
        user = (
            f"<question>\n{ctx.question}\n</question>\n"
            f"<groups>\n{json.dumps(groups, ensure_ascii=False)}\n</groups>\n"
            + (f"<meaning>\n{meaning}\n</meaning>\n" if meaning else "")
            + f"<values>\n{json.dumps(part, ensure_ascii=False)}\n</values>"
        )
        try:
            reply = await ctx.model.json_chat(
                "planner", system, user, Labels, max_tokens=40 * len(part) + 200
            )
        except ModelUnavailable:
            return None
        ctx.models.append({"task": task, "model_name": reply.model, "tokens": reply.tokens})
        asked = set(part)
        for label in reply.content.labels:
            group = allowed.get(label.group.strip().casefold())
            if label.value in asked and group is not None:
                found[label.value].append(group)
    # Two different groups for one value is no answer; the same group twice is one.
    return {v: found[v][0] if len(set(found.get(v, ()))) == 1 else OTHER for v in values}


class GroupByMeaning(Tool):
    name = "group_by_meaning"
    title = "Xếp nhóm theo nghĩa"
    description = (
        "xếp các giá trị của một cột chữ trong dataset vào nhóm theo NGHĨA (toán tử ngữ nghĩa),"
        " khi nhóm câu hỏi cần không có sẵn trong cột nào và từ khoá không đủ: món chay/món có"
        " thịt từ tên món, khiếu nại về giao hàng/về giá từ tiêu đề phiếu. Tối đa"
        f" {MAX_VALUES} giá trị phân biệt; model chỉ gán nhãn, máy cộng các cột cộng"
        " được theo nhóm; ra hai dataset: tổng theo nhóm và bảng ánh xạ giá trị → nhóm (Khám phá)."
        " Chọn nhóm của chiều đã có (search_values, list_members) thì không cần công cụ này"
    )
    Args = GroupByMeaningArgs

    async def run(self, ctx: ToolContext, args: GroupByMeaningArgs) -> ToolResult:  # type: ignore[override]
        ds = ctx.ws.get(args.dataset)
        if ds is None:
            return ToolResult(False, f"không có dataset {args.dataset}", failure="arguments")
        at = _text_column(ds, args.column)
        if isinstance(at, str):
            return ToolResult(False, at, failure="arguments")
        groups = list(dict.fromkeys(g.strip() for g in args.groups if g.strip()))
        groups = [g for g in groups if g.casefold() != OTHER.casefold()]
        if not 2 <= len(groups) <= MAX_GROUPS:
            return ToolResult(
                False, f"cần 2 đến {MAX_GROUPS} nhóm, nhận {len(groups)}", failure="arguments"
            )
        values = list(dict.fromkeys(str(plain(r[at])) for r in ds.rows if r[at] is not None))
        if not values:
            return ToolResult(False, f"cột {args.column} không có giá trị", failure="logic")
        if len(values) > MAX_VALUES:
            return ToolResult(
                False,
                f"cột {args.column} có {len(values)} giá trị phân biệt, quá {MAX_VALUES}: lọc hoặc"
                " chọn cột ít giá trị hơn trước",
                failure="logic",
            )
        mapping = await _label(ctx, values, groups, args.meaning)
        if mapping is None:
            return ToolResult(False, "mô hình không phản hồi", failure="transient")

        trust = "exploratory"
        mapped = ctx.ws.add(
            title=f"Xếp nhóm theo nghĩa: {args.column}",
            columns=[args.column, "Nhóm"],
            rows=[[v, mapping[v]] for v in values],
            trust=trust,
            query_run_ids=list(ds.query_run_ids),
            metric_version_ids=list(ds.metric_version_ids),
            step_id=ctx.step_id,
            tool=self.name,
            reading={"grouped_from": ds.id, "column": args.column, "groups": groups},
        )
        totals, dropped = self._totals(ctx, ds, at, args.column, mapping, groups, mapped.id)
        counts: dict[str, int] = defaultdict(int)
        for g in mapping.values():
            counts[g] += 1
        said = (
            "Nhóm do mô hình gán theo nghĩa của tên (Khám phá), số do máy cộng. Số giá trị mỗi"
            " nhóm: " + ", ".join(f"{g} {counts[g]}" for g in [*groups, OTHER] if counts[g]) + "."
        )
        if dropped:
            said += f" Không cộng theo nhóm (không cộng được): {', '.join(dropped)}."
        if ds.truncated:
            said += f" {ds.id} bị cắt bớt dòng: tổng theo nhóm chỉ trên các dòng đã đọc."
        ids = [mapped.id] + ([totals.id] if totals else [])
        observation = said + "\n" + (totals.preview() + "\n" if totals else "") + mapped.preview()
        return ToolResult(
            True,
            observation,
            ids,
            detail={
                "input": ds.id,
                "column": args.column,
                "values": len(values),
                "groups": {g: counts[g] for g in [*groups, OTHER]},
                **({"dataset": totals.id} if totals else {}),
                "mapping": mapped.id,
            },
        )

    def _totals(
        self,
        ctx: ToolContext,
        ds: Dataset,
        at: int,
        column: str,
        mapping: dict[str, str],
        groups: list[str],
        mapping_id: str,
    ) -> tuple[Dataset | None, list[str]]:
        """The columns that add up, summed by group (and by the dataset's other cuts, kept as they
        are); the numeric ones that do not, named."""
        numeric = [
            i
            for i, c in enumerate(ds.columns)
            if i != at
            and ds.rows
            and all(number(r[i]) is not None for r in ds.rows if r[i] is not None)
            and any(r[i] is not None for r in ds.rows)
        ]
        summed = [i for i in numeric if ds.adds_up(ds.columns[i])]
        dropped = [ds.columns[i] for i in numeric if i not in summed]
        if not summed:
            return None, dropped
        cuts = [i for i in range(len(ds.columns)) if i != at and i not in numeric]
        order = {g: n for n, g in enumerate([*groups, OTHER])}
        sums: dict[tuple[Any, ...], list[float]] = {}
        for r in ds.rows:
            if r[at] is None:
                continue
            key = (*(plain(r[i]) for i in cuts), mapping[str(plain(r[at]))])
            acc = sums.setdefault(key, [0.0] * len(summed))
            for n, i in enumerate(summed):
                acc[n] += number(r[i]) or 0.0
        keys = sorted(sums, key=lambda k: (*(str(v) for v in k[:-1]), order[k[-1]]))
        out = ctx.ws.add(
            title=f"{ds.title} theo nhóm của {column}",
            columns=[*(ds.columns[i] for i in cuts), "Nhóm", *(ds.columns[i] for i in summed)],
            rows=[[*k, *(round(v, 6) for v in sums[k])] for k in keys],
            trust="exploratory",
            query_run_ids=list(ds.query_run_ids),
            metric_version_ids=list(ds.metric_version_ids),
            step_id=ctx.step_id,
            tool=self.name,
            unit=ds.unit,
            units={ds.columns[i]: ds.unit_of(ds.columns[i]) for i in summed},
            truncated=ds.truncated,
            reading={
                "grouped_from": ds.id,
                "mapping": mapping_id,
                "column": column,
                "additivity": (ds.reading or {}).get("additivity"),
            },
        )
        return out, dropped


class FilterByMeaningArgs(ToolArgs):
    dataset: str = Field(description="mã dataset đã có (d1, d2…) có cột chữ cần lọc")
    column: str = Field(description="cột chữ cần lọc theo nghĩa (tên sản phẩm, lý do, tiêu đề…)")
    keep: str = Field(description="giữ các giá trị nào, vài chữ theo câu hỏi (ví dụ: món chay)")
    meaning: str = Field(default="", description="giữ nghĩa là gì, một câu, nếu cần nói rõ")


class FilterByMeaning(Tool):
    """DA-07: the rows of a dataset whose member is of a meaning the question names, and the
    members themselves, for the planner to read the metric again filtered on them (by month, by
    region…). Rows are kept or dropped, nothing is summed: it holds for any measure."""

    name = "filter_by_meaning"
    title = "Lọc theo nghĩa"
    description = (
        "giữ các dòng của dataset có giá trị một cột chữ mang NGHĨA câu hỏi nêu (toán tử ngữ nghĩa),"
        " khi không cột nào có sẵn điều kiện đó và từ khoá không đủ: các món chay trong tên món,"
        f" các khiếu nại về giao hàng trong tiêu đề phiếu. Tối đa {MAX_VALUES} giá trị phân biệt."
        " Ra dataset đã lọc (không cộng gì) và danh sách giá trị giữ lại: đưa danh sách ấy vào"
        " filters của query_metric để đọc chỉ số ở cách chia khác. Model chỉ chọn giá trị (Khám phá)"
    )
    Args = FilterByMeaningArgs

    async def run(self, ctx: ToolContext, args: FilterByMeaningArgs) -> ToolResult:  # type: ignore[override]
        ds = ctx.ws.get(args.dataset)
        if ds is None:
            return ToolResult(False, f"không có dataset {args.dataset}", failure="arguments")
        at = _text_column(ds, args.column)
        if isinstance(at, str):
            return ToolResult(False, at, failure="arguments")
        keep = " ".join(args.keep.split())
        if not keep or keep.casefold() == OTHER.casefold():
            return ToolResult(False, "cần nói giữ các giá trị nào", failure="arguments")
        values = list(dict.fromkeys(str(plain(r[at])) for r in ds.rows if r[at] is not None))
        if not values:
            return ToolResult(False, f"cột {args.column} không có giá trị", failure="logic")
        if len(values) > MAX_VALUES:
            return ToolResult(
                False,
                f"cột {args.column} có {len(values)} giá trị phân biệt, quá {MAX_VALUES}: lọc hoặc"
                " chọn cột ít giá trị hơn trước",
                failure="logic",
            )
        mapping = await _label(ctx, values, [keep], args.meaning, task=self.name)
        if mapping is None:
            return ToolResult(False, "mô hình không phản hồi", failure="transient")
        kept = [v for v in values if mapping[v] == keep]
        chosen = ctx.ws.add(
            title=f"{args.column} thuộc “{keep}”: {len(kept)}/{len(values)} giá trị",
            columns=[args.column, "Giữ"],
            rows=[[v, "có" if v in kept else "không"] for v in values],
            trust="exploratory",
            query_run_ids=list(ds.query_run_ids),
            metric_version_ids=list(ds.metric_version_ids),
            step_id=ctx.step_id,
            tool=self.name,
            reading={"filtered_from": ds.id, "column": args.column, "keep": keep},
        )
        if not kept:
            return ToolResult(
                True,
                f"Không giá trị nào của {args.column} mang nghĩa “{keep}” (mô hình xét"
                f" {len(values)} giá trị).\n{chosen.preview()}",
                [chosen.id],
                detail={"input": ds.id, "column": args.column, "values": len(values), "kept": 0},
            )
        wanted = set(kept)
        filtered = ctx.ws.add(
            title=f"{ds.title}, chỉ {args.column} thuộc “{keep}”",
            columns=list(ds.columns),
            rows=[r for r in ds.rows if r[at] is not None and str(plain(r[at])) in wanted],
            trust="exploratory",
            query_run_ids=list(ds.query_run_ids),
            metric_version_ids=list(ds.metric_version_ids),
            step_id=ctx.step_id,
            tool=self.name,
            unit=ds.unit,
            units=dict(ds.units),
            truncated=ds.truncated,
            summable=ds.summable,
            reading={**(ds.reading or {}), "filtered_from": ds.id, "mapping": chosen.id},
        )
        said = (
            f"Mô hình chọn {len(kept)}/{len(values)} giá trị của {args.column} mang nghĩa “{keep}”"
            " (Khám phá); dòng được giữ nguyên, không cộng. Giá trị giữ lại (dùng làm filters của"
            f" query_metric): {json.dumps(kept[:60], ensure_ascii=False)}"
            + (f" và {len(kept) - 60} giá trị nữa" if len(kept) > 60 else "")
            + "."
        )
        if ds.truncated:
            said += f" {ds.id} bị cắt bớt dòng: chỉ xét các dòng đã đọc."
        return ToolResult(
            True,
            f"{said}\n{filtered.preview()}",
            [chosen.id, filtered.id],
            detail={
                "input": ds.id,
                "column": args.column,
                "keep": keep,
                "values": len(values),
                "kept": len(kept),
                "dataset": filtered.id,
                "mapping": chosen.id,
            },
        )
