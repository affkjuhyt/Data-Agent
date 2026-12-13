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
from sqlalchemy import select

from libs import language
from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import context
from services.worker_agent.agentic import prompts
from services.worker_agent.agentic.tools.base import (
    EVERY_MODE,
    Tool,
    ToolArgs,
    ToolContext,
    ToolResult,
)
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
    knowledge_modes = EVERY_MODE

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


# filter_by_meaning's one group: the values to keep.
KEEP = "Giữ"


class FilterByMeaningArgs(ToolArgs):
    dataset: str = Field(description="mã dataset đã có (d1, d2…) có cột chữ cần lọc")
    column: str = Field(description="cột chữ cần lọc theo nghĩa (tên sản phẩm, lý do, tiêu đề…)")
    keep: str = Field(
        description="giữ các giá trị nào, MÔ TẢ bằng lời theo câu hỏi (ví dụ: món người ăn chay ăn"
        " được), không phải danh sách từ khoá"
    )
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
        " Đọc dataset chia theo cột ấy VÀ theo cách chia câu hỏi cần (quý, vùng) trước: công cụ ra"
        " tổng của các giá trị giữ lại theo cách chia đó (máy cộng cột cộng được), dòng đã lọc và"
        " danh sách giá trị. Model chỉ chọn giá trị (Khám phá)"
    )
    Args = FilterByMeaningArgs
    knowledge_modes = EVERY_MODE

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
        # The label is fixed and what to keep is said as its meaning: a `keep` written as a list
        # of words ("Jersey, Shorts, Gloves") was answered word by word, no answer matched the
        # whole string, and nothing was kept (DS-AW, 12/12/2026).
        meaning = f"{KEEP} = {keep}" + (f". {args.meaning}" if args.meaning.strip() else "")
        mapping = await _label(ctx, values, [KEEP], meaning, task=self.name)
        if mapping is None:
            return ToolResult(False, "mô hình không phản hồi", failure="transient")
        kept = [v for v in values if mapping[v] == KEEP]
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
        totals = _kept_totals(ctx, ds, at, filtered, keep, chosen.id, self.name)
        said = (
            f"Mô hình chọn {len(kept)}/{len(values)} giá trị của {args.column} mang nghĩa “{keep}”"
            " (Khám phá)."
            + (
                f" Tổng của các giá trị giữ lại theo {', '.join((totals.reading or {})['group_by']) or 'toàn bộ'}"
                f" là {totals.id} (máy cộng các cột cộng được): dùng {totals.id} để trả lời."
                if totals is not None
                else " Không cột nào cộng được: dòng được giữ nguyên."
            )
            + f" Giá trị giữ lại: {json.dumps(kept[:60], ensure_ascii=False)}"
            + (f" và {len(kept) - 60} giá trị nữa" if len(kept) > 60 else "")
            + "."
        )
        if ds.truncated:
            said += f" {ds.id} bị cắt bớt dòng: chỉ xét các dòng đã đọc."
        shown = totals.preview() if totals is not None else filtered.preview()
        return ToolResult(
            True,
            f"{said}\n{shown}",
            [chosen.id, filtered.id] + ([totals.id] if totals is not None else []),
            detail={
                "input": ds.id,
                "column": args.column,
                "keep": keep,
                "values": len(values),
                "kept": len(kept),
                "dataset": totals.id if totals is not None else filtered.id,
                "mapping": chosen.id,
            },
        )


def _sums(ds: Dataset, at: int) -> list[int]:
    """The columns of `ds` (other than `at`) that are numbers on every row and add up."""
    return [
        i
        for i, c in enumerate(ds.columns)
        if i != at
        and ds.rows
        and all(number(r[i]) is not None for r in ds.rows if r[i] is not None)
        and any(r[i] is not None for r in ds.rows)
        and ds.adds_up(c)
    ]


def _kept_totals(
    ctx: ToolContext,
    ds: Dataset,
    at: int,
    filtered: Dataset,
    keep: str,
    mapping_id: str,
    tool: str,
) -> Dataset | None:
    """The kept members' columns that add up, summed by the dataset's other cuts (a quarter, a
    region), so "revenue by quarter of the vegetarian dishes" is read from one dataset cut by dish
    and quarter: the planner never copies the kept members into another query's filters, which
    it wrote as invented names ("Áo", "Quần") on DS-AW (12/12/2026). None when nothing adds up."""
    summed = _sums(ds, at)
    if not summed or not filtered.rows:
        return None
    numeric = {
        i
        for i in range(len(ds.columns))
        if i != at and all(number(r[i]) is not None for r in ds.rows if r[i] is not None)
    }
    cuts = [i for i in range(len(ds.columns)) if i != at and i not in numeric]
    sums: dict[tuple[Any, ...], list[float]] = {}
    for r in filtered.rows:
        key = tuple(plain(r[i]) for i in cuts)
        acc = sums.setdefault(key, [0.0] * len(summed))
        for n, i in enumerate(summed):
            acc[n] += number(r[i]) or 0.0
    return ctx.ws.add(
        title=f"{ds.title}, tổng của {ds.columns[at]} thuộc “{keep}”",
        columns=[*(ds.columns[i] for i in cuts), *(ds.columns[i] for i in summed)],
        rows=[[*k, *(round(v, 6) for v in sums[k])] for k in sorted(sums, key=str)],
        trust="exploratory",
        query_run_ids=list(ds.query_run_ids),
        metric_version_ids=list(ds.metric_version_ids),
        step_id=ctx.step_id,
        tool=tool,
        unit=ds.unit,
        units={ds.columns[i]: ds.unit_of(ds.columns[i]) for i in summed},
        truncated=ds.truncated,
        reading={
            **(ds.reading or {}),
            "filtered_from": ds.id,
            "mapping": mapping_id,
            "group_by": [ds.columns[i] for i in cuts],
        },
    )


# match_by_meaning: rows a join may give at most; past it the join is refused, not cut.
MAX_JOINED = 10_000
# Value synonyms one call proposes at most.
MAX_PROPOSED = 5


class MatchByMeaningArgs(ToolArgs):
    left: str = Field(description="mã dataset thứ nhất (d1…)")
    left_column: str = Field(description="cột chữ của dataset thứ nhất dùng để ghép")
    right: str = Field(description="mã dataset thứ hai (d2…)")
    right_column: str = Field(description="cột chữ của dataset thứ hai, cùng đối tượng, viết khác")
    meaning: str = Field(default="", description="hai cột là gì, một câu, nếu cần nói rõ")


class Pairs(BaseModel):
    class Pair(BaseModel):
        left: str
        right: str = ""

    pairs: list[Pair] = Field(default_factory=list)


def _folded(value: str) -> str:
    return " ".join(value.casefold().split())


class MatchByMeaning(Tool):
    """DA-08: join two workspace datasets on members two systems write differently ("Miền Bắc"
    in a target sheet, "North" in the warehouse). A member written the same (case and spaces
    aside) is matched by code; the model matches only the rest, each to a member the right side
    has or to none; code joins (left join: an unmatched left row stays, with empty right columns)
    and says what did not match. Exploratory: the pairs are shown as a dataset of their own."""

    name = "match_by_meaning"
    title = "Ghép theo nghĩa"
    description = (
        "nối hai dataset theo một cột chữ khi hai bên viết cùng đối tượng khác nhau (toán tử nối theo"
        " nghĩa: “Miền Bắc” và “North”, tên công ty viết tắt và đầy đủ). Giá trị trùng chữ máy ghép,"
        f" phần còn lại model ghép với giá trị có thật bên kia; mỗi bên tối đa {MAX_VALUES} giá trị."
        " Ra dataset đã nối (giữ mọi dòng bên thứ nhất) và bảng các cặp đã ghép (Khám phá)"
    )
    Args = MatchByMeaningArgs
    knowledge_modes = EVERY_MODE

    async def run(self, ctx: ToolContext, args: MatchByMeaningArgs) -> ToolResult:  # type: ignore[override]
        left, right = ctx.ws.get(args.left), ctx.ws.get(args.right)
        if left is None or right is None:
            missing = args.left if left is None else args.right
            return ToolResult(False, f"không có dataset {missing}", failure="arguments")
        li = _text_column(left, args.left_column)
        ri = _text_column(right, args.right_column)
        for found in (li, ri):
            if isinstance(found, str):
                return ToolResult(False, found, failure="arguments")
        assert isinstance(li, int) and isinstance(ri, int)
        lefts = list(dict.fromkeys(str(plain(r[li])) for r in left.rows if r[li] is not None))
        rights = list(dict.fromkeys(str(plain(r[ri])) for r in right.rows if r[ri] is not None))
        if len(lefts) > MAX_VALUES or len(rights) > MAX_VALUES:
            return ToolResult(
                False,
                f"quá {MAX_VALUES} giá trị phân biệt ở một bên ({len(lefts)}, {len(rights)}): lọc"
                " trước",
                failure="logic",
            )
        by_fold = {_folded(v): v for v in rights}
        pairs: dict[str, tuple[str | None, str]] = {}
        for v in lefts:
            same = by_fold.get(_folded(v))
            if same is not None:
                pairs[v] = (same, "trùng chữ")
        # DA-08: when the second side is a dimension of the semantic layer, the pairs a steward
        # approved before (active value synonyms) are used as they are, before any model.
        dimension = _dimension_of(ctx, right, args.right_column)
        if dimension is not None:
            approved = await _approved(ctx, dimension)
            for v in lefts:
                target = approved.get(language.norm(v))
                if v not in pairs and target in by_fold.values():
                    pairs[v] = (target, "đã duyệt")
        rest = [v for v in lefts if v not in pairs]
        if rest:
            matched = await self._ask(ctx, rest, rights, args.meaning)
            if matched is None:
                return ToolResult(False, "mô hình không phản hồi", failure="transient")
            for v in rest:
                pairs[v] = (matched[v], "mô hình") if matched.get(v) else (None, "không khớp")
        proposed = (
            await _propose(
                ctx, dimension, [(v, t) for v, (t, how) in pairs.items() if how == "mô hình" and t]
            )
            if dimension is not None
            else 0
        )
        rows_by_key: dict[str, list[list[Any]]] = defaultdict(list)
        for r in right.rows:
            if r[ri] is not None:
                rows_by_key[str(plain(r[ri]))].append(r)
        width = len(right.columns) - 1
        taken = set(left.columns)
        right_columns = []
        for j, col in enumerate(right.columns):
            if j == ri:
                continue
            name = col if col not in taken else f"{col} ({right.title[:40]})"
            taken.add(name)
            right_columns.append((j, name))
        joined: list[list[Any]] = []
        for r in left.rows:
            key = str(plain(r[li])) if r[li] is not None else None
            target = pairs.get(key or "", (None, ""))[0] if key is not None else None
            others = rows_by_key.get(target or "", []) if target else []
            if not others:
                joined.append([*r, *([None] * width)])
            for o in others:
                joined.append([*r, *(o[j] for j, _ in right_columns)])
            if len(joined) > MAX_JOINED:
                return ToolResult(
                    False,
                    f"phép nối ra hơn {MAX_JOINED} dòng: một giá trị khớp nhiều dòng bên kia; gộp"
                    " bên thứ hai theo cột ghép trước",
                    failure="logic",
                )
        mapped = ctx.ws.add(
            title=f"Ghép {args.left_column} với {args.right_column}",
            columns=[args.left_column, args.right_column, "Cách ghép"],
            rows=[[v, pairs[v][0], pairs[v][1]] for v in lefts],
            trust="exploratory",
            step_id=ctx.step_id,
            tool=self.name,
            reading={
                "matched": [left.id, right.id],
                "left_column": args.left_column,
                "right_column": args.right_column,
            },
        )
        units = {c: left.unit_of(c) for c in left.columns} | {
            name: right.unit_of(right.columns[j]) for j, name in right_columns
        }
        out = ctx.ws.add(
            title=f"{left.title} ghép với {right.title}",
            columns=[*left.columns, *(name for _, name in right_columns)],
            rows=joined,
            trust="exploratory",
            query_run_ids=[*left.query_run_ids, *right.query_run_ids],
            metric_version_ids=[*left.metric_version_ids, *right.metric_version_ids],
            step_id=ctx.step_id,
            tool=self.name,
            unit=left.unit,
            units=units,
            truncated=left.truncated or right.truncated,
            # A join may repeat a row of either side: its columns are not summed down the rows.
            summable=False,
            reading={"matched": [left.id, right.id], "mapping": mapped.id},
        )
        counts: dict[str, int] = defaultdict(int)
        for _, how in pairs.values():
            counts[how] += 1
        unmatched = [v for v in lefts if pairs[v][0] is None]
        said = (
            f"Ghép {len(lefts)} giá trị {args.left_column}: {counts['trùng chữ']} trùng chữ,"
            + (f" {counts['đã duyệt']} theo cặp đã duyệt," if counts["đã duyệt"] else "")
            + f" {counts['mô hình']} do mô hình ghép theo nghĩa (Khám phá), {len(unmatched)} không"
            " khớp"
            + (f" ({json.dumps(unmatched[:20], ensure_ascii=False)})" if unmatched else "")
            + ". Dòng không khớp vẫn giữ, cột bên kia để trống."
            + (
                f" {proposed} cặp do mô hình ghép đã được đề xuất làm từ đồng nghĩa, chờ người"
                " phụ trách duyệt."
                if proposed
                else ""
            )
        )
        return ToolResult(
            True,
            f"{said}\n{out.preview()}\n{mapped.preview()}",
            [mapped.id, out.id],
            detail={
                "left": left.id,
                "right": right.id,
                "values": len(lefts),
                "exact": counts["trùng chữ"],
                "approved": counts["đã duyệt"],
                "by_model": counts["mô hình"],
                "proposed": proposed,
                "unmatched": len(unmatched),
                "dataset": out.id,
                "mapping": mapped.id,
            },
        )

    async def _ask(
        self, ctx: ToolContext, values: list[str], rights: list[str], meaning: str
    ) -> dict[str, str] | None:
        """left value → a right value or "" for each value; a right value not in the list, or two
        different answers for one value, is no match."""
        allowed = set(rights)
        found: dict[str, set[str]] = defaultdict(set)
        for start in range(0, len(values), BATCH):
            part = values[start : start + BATCH]
            user = (
                f"<question>\n{ctx.question}\n</question>\n"
                + (f"<meaning>\n{meaning}\n</meaning>\n" if meaning else "")
                + f"<left>\n{json.dumps(part, ensure_ascii=False)}\n</left>\n"
                f"<right>\n{json.dumps(rights, ensure_ascii=False)}\n</right>"
            )
            try:
                reply = await ctx.model.json_chat(
                    "planner",
                    prompts.MATCH_BY_MEANING,
                    user,
                    Pairs,
                    max_tokens=60 * len(part) + 200,
                )
            except ModelUnavailable:
                return None
            ctx.models.append(
                {"task": self.name, "model_name": reply.model, "tokens": reply.tokens}
            )
            asked = set(part)
            for pair in reply.content.pairs:
                if pair.left in asked:
                    found[pair.left].add(pair.right if pair.right in allowed else "")
        return {v: next(iter(found[v])) if len(found.get(v, ())) == 1 else "" for v in values}


def _dimension_of(ctx: ToolContext, ds: Dataset, column: str) -> Any:
    """The semantic layer's dimension a dataset's column was cut by (query_metric's reading
    names it), or None for a column no dimension is behind."""
    code = ((ds.reading or {}).get("cuts") or {}).get(column)
    layer = getattr(getattr(ctx, "layer", None), "layer", None)
    dimensions = getattr(layer, "dimensions", None) or {}
    return dimensions.get(code) if code else None


async def _approved(ctx: ToolContext, dimension: Any) -> dict[str, str]:
    """phrase_norm → member of the dimension's active value synonyms in this Data Space."""
    async with scoped_session("svc_qa", ctx.org_id, ctx.user_id) as session:
        rows = (
            await session.execute(
                select(context.Synonym.phrase_norm, context.Synonym.target_value).where(
                    context.Synonym.data_space_id == ctx.space_id,
                    context.Synonym.target_kind == "value",
                    context.Synonym.target_id == dimension.id,
                    context.Synonym.status == "active",
                )
            )
        ).all()
    return {norm: value for norm, value in rows if value}


async def _propose(ctx: ToolContext, dimension: Any, pairs: list[tuple[str, str]]) -> int:
    """The model's pairs as value synonyms waiting for review (origin agent_suggested), the asker
    their maker: semantic_review opens the proposal a second person decides, and once active the
    pair is used here without a model and read in questions (semantic/loader). A phrase already
    proposed, active or rejected for the dimension is not proposed again."""
    if not pairs:
        return 0
    made = 0
    # Each synonym proposed runs the Data Space's standard eval set once (semantic_review): a
    # long list of pairs is proposed a few at a time, over the questions that meet them.
    pairs = pairs[:MAX_PROPOSED]
    async with scoped_session("svc_context", ctx.org_id) as session:
        known = set(
            (
                await session.scalars(
                    select(context.Synonym.phrase_norm).where(
                        context.Synonym.data_space_id == ctx.space_id,
                        context.Synonym.target_kind == "value",
                        context.Synonym.target_id == dimension.id,
                    )
                )
            ).all()
        )
        for phrase, member in pairs:
            norm = language.norm(phrase)
            if not norm or norm in known or norm == language.norm(member):
                continue
            known.add(norm)
            synonym_id = uuid7()
            session.add(
                context.Synonym(
                    id=synonym_id,
                    org_id=ctx.org_id,
                    data_space_id=ctx.space_id,
                    phrase=phrase,
                    phrase_norm=norm,
                    target_kind="value",
                    target_id=dimension.id,
                    target_value=member,
                    origin="agent_suggested",
                    status="pending_review",
                    created_by=ctx.user_id,
                    updated_by=ctx.user_id,
                )
            )
            await session.flush()
            session.add(
                context.Outbox(
                    id=uuid7(),
                    org_id=ctx.org_id,
                    aggregate_type="synonym",
                    aggregate_id=synonym_id,
                    event_type="synonym.created",
                    payload={
                        "synonym_id": str(synonym_id),
                        "data_space_id": str(ctx.space_id),
                        "status": "pending_review",
                        "origin": "agent_suggested",
                    },
                )
            )
            made += 1
    return made
