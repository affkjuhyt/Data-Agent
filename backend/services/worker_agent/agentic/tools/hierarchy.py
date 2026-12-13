"""A metric rolled up a dimension's parent-child tree (DA-11, the survey's graph data, §2.2).

A chart of accounts, an organisation, a manager and their reports: a graph kept in a relational
table, each row naming its parent. Figures are recorded on the leaves, so a question about a node
above them ("Operating Expenses năm 2013", "Net Income") filtered the dimension on a member with no
row and read nothing. The survey's execution-then-reasoning: the tree is read by a query and the
reasoning runs over its result; here the reasoning is arithmetic, no model:

- the tree is the dimension's table and its active self-relationship in the semantic layer (a
  column naming the parent row's key), read in place as the asker;
- the metric is read by the dimension with query_metric itself (the asker's rights, the period,
  the filters, the certified definition), and only a metric whose values add up is rolled up;
- a node's total is its own figure plus its children's totals, each with its sign when the table
  carries one: a text column whose every value is "+", "-" or "~" (the unary operators of an
  account tree: "-" subtracts the child, "~" leaves it out). Found from the values, not a name;
- each node shown says how it was added up ("Net Income = Operating Profit + Other Income and
  Expense - Taxes"), so its total can be recomputed from the rows below it.
"""

from __future__ import annotations

import dataclasses
import uuid
from collections import defaultdict
from typing import Any

from pydantic import Field
from sqlalchemy import select
from sqlglot import exp, parse_one

from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import catalog
from libs.sql_guard import SqlRejected, dialect_of
from services.worker_agent.agentic.tools.base import (
    Tool,
    ToolArgs,
    ToolContext,
    ToolResult,
    scope_refusal,
)
from services.worker_agent.agentic.tools.query import (
    ROLE,
    QueryMetric,
    QueryMetricArgs,
    _secrets,
    _source_for,
)
from services.worker_agent.agentic.tools.trees import trees
from services.worker_agent.agentic.workspace import number, plain
from services.worker_agent.query.executor import run_query
from services.worker_agent.semantic import compiler as c
from services.worker_agent.understand import analyst
from services.worker_agent.understand.packs.base import iso_answer

# A tree read whole: past this many rows it is not a hierarchy to add up in memory.
MAX_NODES = 5_000
# Text columns read beside the key, the parent and the label, to find a sign column among them.
MAX_EXTRA_COLUMNS = 12
SIGNS = frozenset({"+", "-", "~"})
# The cut of the tree's key column the roll-up reads the metric by (never offered to the planner).
NODE_KEY = "__node_key"


class RollupArgs(ToolArgs):
    metric: str = Field(description="mã chỉ số (cộng được) trong danh mục")
    dimension: str = Field(description="mã chiều có cây cha-con (tài khoản, đơn vị, nhân viên…)")
    period: str | None = Field(default=None, description="kỳ ISO như query_metric, hoặc null")
    node: str | None = Field(
        default=None, description="nút gốc cần xem (ví dụ một tài khoản tổng hợp); null: các gốc"
    )
    depth: int = Field(default=2, ge=0, le=6, description="số cấp dưới nút gốc được liệt kê")
    filters: dict[str, list[str]] = Field(
        default_factory=dict, description="lọc theo chiều khác như query_metric"
    )


def _tree(ctx: ToolContext, code: str) -> tuple[c.Dimension, c.Table, str, str] | str:
    """(dimension, its table, the parent column, the key column), or why there is no tree."""
    found = trees(ctx.layer.layer)
    hit = found.get(code) or next(
        (t for t in found.values() if t[0].name.casefold() == code.casefold()), None
    )
    if hit is None:
        known = ", ".join(f"{d.code} ({d.name})" for d, *_ in found.values()) or "không có"
        return f"chiều {code} không có cây cha-con; các chiều có cây: {known}"
    return hit


def _label_expression(dim: c.Dimension) -> exp.Expr:
    try:
        return parse_one(dim.expression)
    except Exception:  # noqa: BLE001 — a dimension the compiler reads as a bare column
        return exp.column(dim.expression.strip('"'), quoted=True)


async def _read_tree(
    ctx: ToolContext, dim: c.Dimension, table: c.Table, parent: str, key: str
) -> tuple[list[list[Any]], list[str]] | str:
    source = await _source_for(ctx, table.dataset_id)
    if source is None:
        return "bảng của cây không có nguồn truy vấn được"
    from services.worker_agent.questions import dialect_for_source

    dialect = dialect_for_source(source.kind)
    # The table's text columns the asker may read, where a sign column would be.
    masked = getattr(ctx.layer, "restricted_columns", {}).get(table.dataset_id, frozenset())
    async with scoped_session(ROLE, ctx.org_id, ctx.user_id) as session:
        names = (
            await session.scalars(
                select(catalog.ColumnMeta.name)
                .where(
                    catalog.ColumnMeta.dataset_id == table.dataset_id,
                    catalog.ColumnMeta.removed_in_version.is_(None),
                    catalog.ColumnMeta.normalized_type == "string",
                )
                .order_by(catalog.ColumnMeta.ordinal)
            )
        ).all()
    extra = list(
        dict.fromkeys(n for n in names if n not in (parent, key) and n.lower() not in masked)
    )[:MAX_EXTRA_COLUMNS]
    query = (
        exp.select(
            exp.column(key, quoted=True).as_("node_key"),
            exp.column(parent, quoted=True).as_("node_parent"),
            _label_expression(dim).as_("node_label"),
            *(exp.column(n, quoted=True) for n in extra),
        )
        .from_(exp.table_(table.name, db=table.schema, quoted=True))
        .limit(MAX_NODES + 1)
    )
    outcome = await run_query(
        org_id=ctx.org_id,
        data_space_id=ctx.space_id,
        principal_id=ctx.user_id,
        caller_kind="question",
        caller_id=ctx.question_id,
        source=source,
        sql=query.sql(dialect=dialect),
        secrets=_secrets(),
        as_of=ctx.as_of,
    )
    if not outcome.ok:
        return "không đọc được cây của chiều"
    rows = [list(r) for r in outcome.rows or []]
    if len(rows) > MAX_NODES:
        return f"cây có hơn {MAX_NODES} nút, quá lớn để cộng dồn"
    return rows, extra


def _signs(rows: list[list[Any]], extra: list[str]) -> dict[Any, str] | None:
    """node key → its sign, from the first extra column whose values are all +, - or ~ and that
    holds a - or a ~ (a column of + alone changes nothing)."""
    for i in range(len(extra)):
        values = {str(plain(r[3 + i])).strip() for r in rows if r[3 + i] is not None}
        if values and values <= SIGNS and values & {"-", "~"}:
            return {r[0]: str(plain(r[3 + i])).strip() for r in rows if r[3 + i] is not None}
    return None


async def _by_key(
    ctx: ToolContext, args: RollupArgs, dim: c.Dimension, key: str
) -> tuple[dict[Any, float], list[str]] | str:
    """The metric by the tree's key column, not its label: two nodes of one name ("Other Assets"
    under the assets and under depreciation in AdventureWorks) were one row by label, and the
    figure of one of them was lost from its branch. Compiled by the real compiler with the key as
    a cut of the dimension's own table, read in place as the asker; query_metric has already
    checked the metric, the cut, the period and the filters."""
    entry = analyst._visible(ctx.layer).get(args.metric)
    if entry is None:
        return f"không có chỉ số {args.metric}"
    version = ctx.layer.versions[entry.metric_id]
    node = c.Dimension(uuid.uuid4(), NODE_KEY, dim.name, key, dim.entity_id)
    layer = dataclasses.replace(
        ctx.layer.layer, dimensions={**ctx.layer.layer.dimensions, NODE_KEY: node}
    )
    version = dataclasses.replace(
        version, allowed_dimension_ids=frozenset({*version.allowed_dimension_ids, node.id})
    )
    period = None
    if args.period:
        read = iso_answer(args.period)
        if read is None:
            return f"kỳ {args.period} không đúng dạng ISO"
        period = c.Period(read.start, read.end)
    request = c.Request(
        version,
        group_by=[NODE_KEY],
        filters={k: list(v) for k, v in args.filters.items()},
        period=period,
        knowledge_at=getattr(ctx, "knowledge_at", None),
    )
    try:
        probe = c.compile_metric(request, layer, dialect="postgres")
        source = await _source_for(ctx, probe.dataset_ids[0])
        if source is None:
            return "bảng của chỉ số không có nguồn truy vấn được"
        compiled = c.compile_metric(request, layer, dialect=dialect_of(source.kind))
    except (c.CompileError, SqlRejected) as exc:
        return f"không compile được theo khoá của cây: {exc}"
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
    if not outcome.ok:
        return "không đọc được chỉ số theo khoá của cây"
    own: dict[Any, float] = {}
    for r in outcome.rows or []:
        value = number(r[-1])
        if r[0] is not None and value is not None:
            own[_key(r[0])] = own.get(_key(r[0]), 0.0) + value
    return own, [str(outcome.query_run_id)]


def _key(value: Any) -> Any:
    """A key as both reads write it: the tree's 47 and the metric's "47" are one node."""
    figure = number(value)
    return int(figure) if figure is not None and figure.is_integer() else str(plain(value))


class RollupHierarchy(Tool):
    name = "rollup_hierarchy"
    title = "Cộng dồn theo cây"
    description = (
        "cộng một chỉ số cộng được theo cây cha-con của một chiều (hệ thống tài khoản, đơn vị cấp"
        " trên-cấp dưới, quản lý-nhân viên): số chỉ ghi ở nút lá, nên hỏi một nút tổng hợp (một"
        " tài khoản cha, một khối, một người quản lý gồm cả cấp dưới) phải dùng công cụ này thay"
        " vì lọc query_metric theo nút đó. Áp dấu của cây nếu có (+, -, ~ bỏ qua). Ra mỗi nút: cấp,"
        " giá trị riêng, tổng cộng dồn và cách cộng"
    )
    Args = RollupArgs
    knowledge_modes = frozenset({"latest", "at"})

    async def run(self, ctx: ToolContext, args: RollupArgs) -> ToolResult:  # type: ignore[override]
        found = _tree(ctx, args.dimension)
        if isinstance(found, str):
            return ToolResult(False, found, failure="arguments")
        dim, table, parent, key = found
        outside = await scope_refusal(ctx, [table.dataset_id])
        if outside is not None:
            return outside
        read = await QueryMetric().run(
            ctx,
            QueryMetricArgs(
                metric=args.metric,
                group_by=[dim.code],
                period=args.period,
                filters=args.filters,
                title=f"{args.metric} theo {dim.name}",
            ),
        )
        if not read.ok or not read.datasets:
            return read
        ds = ctx.ws.get(read.datasets[-1])
        assert ds is not None
        label_at = 0
        value_at = next(
            (
                i
                for i in range(len(ds.columns) - 1, -1, -1)
                if all(number(r[i]) is not None for r in ds.rows if r[i] is not None)
            ),
            None,
        )
        if value_at is None or value_at == label_at:
            return ToolResult(False, f"{ds.id} không có cột số để cộng dồn", failure="logic")
        if not ds.adds_up(ds.columns[value_at]):
            return ToolResult(
                False,
                f"{ds.columns[value_at]} không cộng được (tỷ lệ, bình quân, đếm phân biệt, số dư):"
                " không cộng dồn theo cây",
                failure="logic",
            )
        tree = await _read_tree(ctx, dim, table, parent, key)
        if isinstance(tree, str):
            return ToolResult(False, tree, failure="logic")
        rows, extra = tree
        rows = [[_key(r[0]), None if r[1] is None else _key(r[1]), *r[2:]] for r in rows]
        signs = _signs(rows, extra) or {}
        label_of = {r[0]: str(plain(r[2])) if r[2] is not None else str(r[0]) for r in rows}
        parent_of = {r[0]: r[1] for r in rows}
        children: dict[Any, list[Any]] = defaultdict(list)
        for node, up in parent_of.items():
            if up is not None and up in parent_of and up != node:
                children[up].append(node)
        keys_by_label: dict[str, list[Any]] = defaultdict(list)
        for node, label in label_of.items():
            keys_by_label[label.casefold()].append(node)
        by_key = await _by_key(ctx, args, dim, key)
        if isinstance(by_key, str):
            return ToolResult(False, by_key, failure="logic")
        own, runs = by_key
        unplaced = [str(k) for k in own if k not in parent_of]

        totals: dict[Any, float] = {}
        formula: dict[Any, str] = {}

        def total(node: Any, seen: frozenset[Any]) -> float:
            if node in totals:
                return totals[node]
            value = own.get(node, 0.0)
            parts = []
            for child in sorted(children.get(node, []), key=str):
                sign = signs.get(child, "+")
                if child in seen or sign == "~":
                    continue
                part = total(child, seen | {child})
                value += -part if sign == "-" else part
                parts.append(f"{'-' if sign == '-' else '+'} {label_of[child]}")
            totals[node] = value
            if parts:
                head = parts[0][2:] if parts[0].startswith("+") else parts[0]
                formula[node] = (
                    f"{label_of[node]} = "
                    + " ".join([head, *parts[1:]])
                    + (" + số ghi riêng" if node in own else "")
                )
            return value

        for node in parent_of:
            total(node, frozenset({node}))

        if args.node:
            roots = keys_by_label.get(args.node.strip().casefold(), [])
            if len(roots) != 1:
                near = sorted(
                    label_of[n]
                    for n in parent_of
                    if args.node.strip().casefold() in label_of[n].casefold()
                )[:15]
                return ToolResult(
                    False,
                    f"không có nút “{args.node}” duy nhất trong cây {dim.name}"
                    + (f"; gần giống: {near}" if near else ""),
                    failure="arguments",
                )
        else:
            roots = [n for n, up in parent_of.items() if up is None or up not in parent_of]
        shown: list[list[Any]] = []

        def walk(node: Any, level: int) -> None:
            shown.append(
                [
                    level,
                    label_of[node],
                    signs.get(node, "+") if node not in roots else "",
                    round(own[node], 6) if node in own else None,
                    round(totals[node], 6),
                    formula.get(node, "số ghi trực tiếp" if node in own else "không có số"),
                ]
            )
            if level < args.depth:
                for child in sorted(children.get(node, []), key=lambda n: label_of[n]):
                    walk(child, level + 1)

        for root in sorted(roots, key=lambda n: label_of[n]):
            walk(root, 0)
        out = ctx.ws.add(
            title=f"{ds.title}, cộng dồn theo cây {dim.name}"
            + (f" từ “{label_of[roots[0]]}”" if args.node else ""),
            columns=["Cấp", dim.name, "Dấu", "Giá trị riêng", "Tổng cộng dồn", "Cách cộng"],
            rows=shown,
            trust="derived" if ds.trust in ("certified", "verified") else ds.trust,
            query_run_ids=[*ds.query_run_ids, *runs],
            metric_version_ids=list(ds.metric_version_ids),
            step_id=ctx.step_id,
            tool=self.name,
            unit=ds.unit,
            units={"Cấp": None},
            # Totals of nodes at several levels: summing the column adds a parent to its children.
            summable=False,
            reading={
                **(ds.reading or {}),
                "rolled_up_from": ds.id,
                "dimension": dim.code,
                "signed": bool(signs),
            },
        )
        # The read by label was the gate (rights, cut, period): its rows are not the answer, and
        # left in the workspace the composer drew them as the table (DS-AW, 13/12/2026). Its
        # query runs stay on the roll-up's dataset.
        ctx.ws.datasets.pop(ds.id, None)
        said = (
            f"Cộng dồn {ds.columns[value_at]} theo cây {dim.name} ({len(parent_of)} nút"
            + (", có dấu +/-/~ của cây" if signs else "")
            + ") bằng phép cộng, mỗi nút kèm cách cộng. Cột “Tổng cộng dồn” không cộng dọc được."
        )
        if unplaced:
            said += f" Số của khoá không có trong cây (không cộng vào nút nào): {unplaced[:10]}."
        return ToolResult(
            True,
            f"{said}\n{out.preview()}",
            [out.id],
            detail={
                "dataset": out.id,
                "dimension": dim.code,
                "nodes": len(parent_of),
                "signed": bool(signs),
                "unplaced": len(unplaced),
            },
        )
