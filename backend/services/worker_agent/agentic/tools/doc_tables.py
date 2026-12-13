"""sum_document_tables: add up and compare the figures of the tables in a collection's documents
(DA-12).

"Tổng doanh thu 2013 các vùng theo báo cáo", "vùng nào cao nhất trong bảng 1", "chênh lệch kế
hoạch và thực hiện của chi nhánh Hà Nội": search_documents reads one cell (table_query), and the
question needs many. They are read from the collection's table dataset (documents/table_dataset.py):
one row per figure, named by its row label and its column's header path.

The model names the rows, the columns and the table in the document's own words and how to group;
it writes no SQL and adds nothing. A row or a column is taken when it holds every word asked (a
number exactly: "Năm 2013" is never "Năm 2012", words up to a typo, diacritics or not). A table's
total rows, found by addition when the table was loaded, are left out of a sum unless they are
named, so a total is never added to its details. Figures of different units are not added. The
statement is run by the executor like any query of the workspace, so the asker's scope and
policies hold (invariant 13). The rows are trusted as a document ("Theo tài liệu") and each table
read is cited to its document and page.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from typing import Any, Literal

from pydantic import Field, field_validator
from rapidfuzz import fuzz

from libs.dataagent_db import scoped_session
from libs.language import fold
from services.worker_agent.agentic.tools.base import (
    Tool,
    ToolArgs,
    ToolContext,
    ToolResult,
    scope_refusal,
)
from services.worker_agent.documents import table_dataset as td
from services.worker_agent.failures import is_transient
from services.worker_agent.query.executor import run_query
from services.worker_agent.understand.text import norm

ROLE = "svc_qa"
CITED = 5
MAX_GROUPS = 100
# Labels named in a refusal, so the executor can ask again in the table's own words.
SHOWN = 30
# A word (not a number) is the label's word up to a typo.
SAME_WORD = 90
_WORD = re.compile(r"\w+")

Key = Literal["row", "column", "table", "document"]
_KEYS: dict[str, tuple[str, str]] = {
    # key → (column of the table dataset, label of the result's column)
    "row": ("row_label", "Dòng"),
    "column": ("column_label", "Cột"),
    "table": ("caption", "Bảng"),
    "document": ("document_title", "Tài liệu"),
}


def _by_row() -> list[Key]:
    return ["row"]


class SumDocumentTablesArgs(ToolArgs):
    collection: str | None = Field(
        default=None, description="bộ sưu tập tài liệu (tên hoặc mã); bỏ trống khi chỉ có một"
    )
    table: str | None = Field(
        default=None,
        description="chữ trong tiêu đề bảng hoặc tên tài liệu để chọn bảng; bỏ trống là mọi bảng",
    )
    rows: list[str] = Field(
        default_factory=list,
        description="tên các dòng cần lấy như bảng ghi (ví dụ ['Hà Nội', 'Đà Nẵng']); rỗng là mọi"
        " dòng chi tiết (bỏ dòng tổng)",
    )
    columns: list[str] = Field(
        default_factory=list,
        description="tên các cột cần lấy như tiêu đề bảng ghi (ví dụ ['Năm 2013'], ['Thực hiện']);"
        " rỗng là mọi cột số. Không cộng các cột đo khác nhau (kế hoạch với thực hiện)",
    )
    group_by: list[Key] = Field(
        default_factory=_by_row,
        description="chia nhóm theo row (dòng), column (cột), table (bảng), document (tài liệu);"
        " rỗng là cộng thành một số",
    )
    include_totals: bool = Field(
        default=False,
        description="giữ cả các dòng tổng của bảng khi không nêu tên dòng (thường là không)",
    )

    @field_validator("rows", "columns", "group_by", mode="before")
    @classmethod
    def _one_is_a_list(cls, value: Any) -> Any:
        # The planner writes group_by "row" for ["row"] (a refused plan, DS-AW 13/12/2026).
        return [value] if isinstance(value, str) else value


def _tokens(text: str | None) -> list[str]:
    return _WORD.findall(fold(text or ""))


def matches(label: str | None, phrase: str) -> bool:
    """Whether `label` holds every word of `phrase`: a word with a digit exactly, any other up to
    a typo (folded: diacritics and case do not matter)."""
    want, have = _tokens(phrase), _tokens(label)
    if not want or not have:
        return False
    for w in want:
        if any(ch.isdigit() for ch in w):
            if w not in have:
                return False
        elif not any(h == w or (len(w) > 3 and fuzz.ratio(w, h) >= SAME_WORD) for h in have):
            return False
    return True


def _chosen(labels: Iterable[str | None], phrases: Sequence[str]) -> set[str]:
    return {lab for lab in labels if lab and any(matches(lab, p) for p in phrases)}


def pick(targets: list[td.Target], name: str | None) -> td.Target | None:
    if not name:
        return targets[0] if len(targets) == 1 else None
    wanted = norm(name)
    for t in targets:
        if wanted in {norm(t.collection_code), norm(t.collection_name)}:
            return t
    found = [t for t in targets if wanted in norm(t.collection_name)]
    return found[0] if len(found) == 1 else None


def _q(name: str) -> str:
    return '"' + name.replace('"', "") + '"'


def _text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _in(column: str, values: Iterable[str]) -> str:
    return f"{_q(column)} IN ({', '.join(_text(v) for v in sorted(values))})"


def in_force(day: Any) -> str:
    when = f"DATE '{day.isoformat()}'"
    return (
        f"(effective_from IS NULL OR effective_from <= {when})"
        f" AND (effective_to IS NULL OR effective_to >= {when})"
    )


def cells_of(rows: Sequence[Sequence[Any]]) -> list[dict[str, Any]]:
    """The cells' names in force, one per (table, row, column), read before the sum (LABELS_SQL)."""
    names = (
        "table_id",
        "document_id",
        "document_title",
        "caption",
        "row_label",
        "column_label",
        "is_total",
        "unit",
        "page",
        "origin",
    )
    out = [dict(zip(names, r, strict=True)) for r in rows]
    for c in out:
        c["table_id"], c["document_id"] = str(c["table_id"]), str(c["document_id"])
        c["is_total"] = bool(c["is_total"])
        # The executor gives numerics as text: a citation's page is a page number.
        c["page"] = int(float(c["page"])) if c["page"] is not None else None
    return out


LABELS_SQL = (
    "SELECT DISTINCT table_id, document_id, document_title, caption, row_label, column_label,"
    " is_total, unit, page, origin FROM {table} WHERE {when}"
)


def plan(args: SumDocumentTablesArgs, cells: list[dict[str, Any]]) -> dict[str, Any] | str:
    """The cells a sum is over, by the arguments; a string says why none fit, with the labels the
    tables hold, so the executor asks again in the table's own words."""
    if args.table:
        cells = [
            c
            for c in cells
            if matches(c["caption"], args.table) or matches(c["document_title"], args.table)
        ]
        if not cells:
            return "không có bảng nào có tiêu đề hay tài liệu khớp " + repr(args.table)
    rows: set[str] | None = None
    left: set[tuple[str, Any]] = set()
    if args.rows:
        rows = _chosen((c["row_label"] for c in cells), args.rows)
        if not rows:
            shown = sorted({c["row_label"] for c in cells if c["row_label"]})[:SHOWN]
            return f"không có dòng nào khớp {args.rows}; các dòng: {shown}"
        cells = [c for c in cells if c["row_label"] in rows]
    elif not args.include_totals:
        left = {(c["table_id"], c["row_label"]) for c in cells if c["is_total"]}
        cells = [c for c in cells if not c["is_total"]]
    columns: set[str] | None = None
    if args.columns:
        columns = _chosen((c["column_label"] for c in cells), args.columns)
        if not columns:
            shown = sorted({c["column_label"] for c in cells if c["column_label"]})[:SHOWN]
            return f"không có cột nào khớp {args.columns}; các cột: {shown}"
        cells = [c for c in cells if c["column_label"] in columns]
    if not cells:
        return "không có ô số nào khớp"
    kept = sorted({c["column_label"] for c in cells if c["column_label"]})
    if not args.columns and "column" not in args.group_by and len(kept) > 1:
        # Columns are added together only when named: "theo năm 2012" read with no column added
        # 2012 and 2013 into one figure per region (DS-AW, 13/12/2026).
        return (
            f"bảng có nhiều cột số {kept[:SHOWN]}: nêu columns cần cộng (nêu đủ các cột nếu muốn"
            " cộng nhiều cột) hoặc chia theo column"
        )
    units = sorted({str(c["unit"]) for c in cells if c["unit"]})
    if len(units) > 1:
        return f"các ô chọn có đơn vị khác nhau ({', '.join(units)}): chọn bảng hay cột cùng đơn vị"
    return {
        "tables": sorted({c["table_id"] for c in cells}),
        "rows": rows,
        "columns": columns,
        "unit": units[0] if units else None,
        "cells": cells,
        "left_totals": len(left),
    }


def sum_sql(table: str, args: SumDocumentTablesArgs, chosen: dict[str, Any], day: Any) -> str:
    where = [in_force(day), _in("table_id", chosen["tables"])]
    if chosen["rows"] is not None:
        where.append(_in("row_label", chosen["rows"]))
    elif not args.include_totals:
        where.append("NOT is_total")
    if chosen["columns"] is not None:
        where.append(_in("column_label", chosen["columns"]))
    keys = [_KEYS[k][0] for k in dict.fromkeys(args.group_by)]
    select = [*(_q(k) for k in keys), "SUM(value) AS tong", "COUNT(*) AS so_o"]
    sql = f"SELECT {', '.join(select)} FROM workspace.{_q(table)} WHERE {' AND '.join(where)}"
    if keys:
        sql += f" GROUP BY {', '.join(_q(k) for k in keys)} ORDER BY tong DESC LIMIT {MAX_GROUPS}"
    return sql


class SumDocumentTables(Tool):
    name = "sum_document_tables"
    title = "Cộng trên bảng trong tài liệu"
    description = (
        "cộng, so sánh, xếp hạng các số trong BẢNG của tài liệu (báo cáo, biểu, phụ lục) của một"
        " bộ sưu tập: chọn dòng, cột, bảng bằng chữ của bảng, chia theo dòng/cột/bảng/tài liệu;"
        " dòng tổng của bảng tự bỏ khi cộng chi tiết; kết quả kèm trích dẫn bảng và trang"
    )
    Args = SumDocumentTablesArgs

    async def run(self, ctx: ToolContext, args: SumDocumentTablesArgs) -> ToolResult:  # type: ignore[override]
        from services.worker_agent import questions

        day = ctx.as_of or ctx.today
        async with scoped_session(ROLE, ctx.org_id, ctx.user_id) as session:
            targets = await td.readable(session, ctx.space_id, ctx.purpose)
        target = pick(targets, args.collection)
        if target is None:
            if not targets:
                return ToolResult(
                    False,
                    "không có bộ sưu tập nào có bảng trong tài liệu mà bạn được đọc",
                    failure="unavailable",
                )
            names = "; ".join(f"{t.collection_name} ({t.collection_code})" for t in targets)
            return ToolResult(False, f"chọn một bộ sưu tập: {names}", failure="arguments")
        refused = await scope_refusal(ctx, [target.dataset_id])
        if refused is not None:
            return refused
        source = questions._internal_workspace_source(ctx.space_id, ctx.org_id)

        async def run(sql: str) -> Any:
            return await run_query(
                org_id=ctx.org_id,
                data_space_id=ctx.space_id,
                principal_id=ctx.user_id,
                caller_kind="question",
                caller_id=ctx.question_id,
                source=source,
                sql=sql,
                secrets=questions.secrets(),
            )

        labels = await run(
            LABELS_SQL.format(table=f"workspace.{_q(target.table)}", when=in_force(day))
        )
        if not labels.ok:
            return ToolResult(
                False,
                "đọc bảng trong tài liệu lỗi",
                failure="transient" if is_transient(labels.status, labels.error) else "logic",
            )
        chosen = plan(args, cells_of(labels.rows))
        if isinstance(chosen, str):
            return ToolResult(False, chosen, failure="arguments")
        outcome = await run(sum_sql(target.table, args, chosen, day))
        detail: dict[str, Any] = {
            "collection": target.collection_name,
            "query_run_id": str(outcome.query_run_id),
            "tables": len(chosen["tables"]),
            "rows": sorted(chosen["rows"]) if chosen["rows"] is not None else None,
            "columns": sorted(chosen["columns"]) if chosen["columns"] is not None else None,
            "left_totals": chosen["left_totals"],
        }
        if not outcome.ok:
            return ToolResult(
                False,
                "cộng trên bảng trong tài liệu lỗi",
                detail=detail,
                failure="transient" if is_transient(outcome.status, outcome.error) else "logic",
            )
        citations = self._cite(ctx, chosen["cells"])
        keys = list(dict.fromkeys(args.group_by))
        summed_columns = sorted({c["column_label"] for c in chosen["cells"] if c["column_label"]})
        note = (
            f"Cộng trên {len(chosen['cells'])} ô số của {len(chosen['tables'])} bảng trong tài"
            f" liệu của “{target.collection_name}”"
        )
        if chosen["left_totals"]:
            note += f"; bỏ {chosen['left_totals']} dòng tổng của bảng (kiểm bằng phép cộng)"
        if "column" not in keys and len(summed_columns) > 1:
            note += f"; đã cộng gộp các cột: {', '.join(summed_columns)}"
        note += _from_charts(chosen["cells"])
        ds = ctx.ws.add(
            title=f"Bảng trong tài liệu: {target.collection_name}"
            + (f", {', '.join(summed_columns)}" if len(summed_columns) == 1 else ""),
            columns=[*(_KEYS[k][1] for k in keys), "Tổng", "Số ô"],
            rows=[list(r) for r in outcome.rows],
            trust="document",
            unit=chosen["unit"],
            query_run_ids=[str(outcome.query_run_id)],
            step_id=ctx.step_id,
            tool=self.name,
            truncated=bool(outcome.truncated),
            coverage=note + ".",
        )
        detail["dataset"] = ds.id
        detail["cited"] = len(citations)
        observation = ds.preview() + "\n" + note + "."
        if citations:
            observation += "\nBảng được đọc (trích dẫn): " + "; ".join(citations)
        return ToolResult(True, observation, [ds.id], detail)

    @staticmethod
    def _cite(ctx: ToolContext, cells: list[dict[str, Any]]) -> list[str]:
        """One citation per table read, its document and first page, up to CITED."""
        first: dict[str, dict[str, Any]] = {}
        for c in sorted(cells, key=lambda c: (c["document_title"] or "", c["page"] or 0)):
            first.setdefault(c["table_id"], c)
        out = []
        for c in list(first.values())[:CITED]:
            index = len(ctx.ws.citations) + 1
            ctx.ws.citations.append(
                {
                    "index": index,
                    "source": c["document_title"] or c["document_id"],
                    "type": "document",
                    "kind": "doc_table",
                    "snippet": (c["caption"] or c["document_title"] or "")[:600],
                    "doc_id": c["document_id"],
                    "table_id": c["table_id"],
                    "page": c["page"],
                    "origin": c["origin"],
                }
            )
            out.append(
                f"[{index}] {c['document_title']}" + (f", {c['caption']}" if c["caption"] else "")
            )
        return out


def _from_charts(cells: list[dict[str, Any]]) -> str:
    """What the coverage says when some figures were read from a chart (DA-16): the reader is
    told, and told when they are estimates against an axis rather than printed figures."""
    charts = {c["table_id"]: c["origin"] for c in cells if c["origin"] not in (None, "layout")}
    if not charts:
        return ""
    if "chart_axis" in charts.values():
        return (
            f"; {len(charts)} bảng là số đọc từ biểu đồ bằng model thị giác, có số ước lượng theo"
            " trục (gần đúng)"
        )
    return f"; {len(charts)} bảng là số đọc từ biểu đồ bằng model thị giác (số in trên hình)"
