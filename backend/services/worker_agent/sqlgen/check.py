"""Deterministic checks of an SQL candidate before it runs (01 §3.4 "unit test tất định").

The checker gives instructions and the model only fixes: each problem is a sentence the repair
prompt hands back. Fail fast, in order: it parses as one query; it only reads (query/guard); it
reads only the linked tables; it names its columns (no SELECT *); every column it names exists.
"""

from __future__ import annotations

import datetime
import re

import sqlglot
from sqlglot import exp
from sqlglot.errors import OptimizeError, ParseError
from sqlglot.optimizer.qualify import qualify

from libs.sql_guard import SqlRejected, check_read_only
from services.worker_agent.sqlgen import audit_rules
from services.worker_agent.sqlgen.schema import Linked

_TYPES = {
    "string": "TEXT",
    "integer": "BIGINT",
    "decimal": "DECIMAL",
    "boolean": "BOOLEAN",
    "date": "DATE",
    "timestamp": "TIMESTAMP",
}


def fingerprint(sql: str, dialect: str = "postgres") -> str:
    """A stable form of a statement so a later explore cannot rewrite the same refused SQL (RES-02)."""
    text = (sql or "").strip().rstrip(";")
    if not text:
        return ""
    try:
        return sqlglot.parse_one(text, read=dialect).sql(dialect=dialect)
    except ParseError:
        return " ".join(text.lower().split())


def problems(
    sql: str, linked: Linked, dialect: str, audit: audit_rules.AuditContext | None = None
) -> list[str]:
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except ParseError as exc:
        return [f"SQL không phân tích được: {str(exc).splitlines()[0]}"]
    # What sqlglot cannot read as SQL it keeps as a bare command ("SELEC …").
    if isinstance(tree, exp.Command):
        return ["SQL không phân tích được thành một câu truy vấn SELECT."]
    try:
        check_read_only(sql, dialect)
    except SqlRejected as exc:
        return [f"Chỉ được viết một câu SELECT chỉ đọc ({exc})."]
    if not isinstance(tree, exp.Query):
        return ["Chỉ được viết một câu SELECT chỉ đọc."]
    # A source is one database: a name in another catalog or database (other.dw.loan,
    # otherdb.dbo.salary on SQL Server) is refused, never shortened to its schema and table.
    elsewhere = sorted({t.sql(dialect=dialect) for t in tree.find_all(exp.Table) if t.catalog})
    if elsewhere:
        return [
            f"Không đọc bảng ở cơ sở dữ liệu khác ({', '.join(elsewhere)}); chỉ dùng schema.bảng."
        ]
    allowed = {t.qualified: t for t in linked.tables}
    used = {f"{t.db}.{t.name}" if t.db else t.name for t in tree.find_all(exp.Table)}
    outside = sorted(u for u in used if u not in allowed)
    if outside:
        return [
            f"Bảng {', '.join(outside)} không có trong phạm vi; chỉ dùng: {', '.join(sorted(allowed))}."
        ]
    # A star reads every column, including those the model was never shown (personal data):
    # SELECT *, t.*, COUNT(DISTINCT t.*). Only COUNT(*) counts rows without reading them.
    for star in tree.find_all(exp.Star):
        if not isinstance(star.parent, exp.Count):
            return ["Không dùng SELECT * hay bảng.*; hãy nêu rõ các cột cần lấy."]
    mapping: dict[str, dict[str, dict[str, str]]] = {}
    for t in linked.tables:
        mapping.setdefault(t.schema, {})[t.name] = {
            c.name: _TYPES.get(c.kind, "TEXT") for c in t.columns
        }
    schema: dict[str, object] = {**mapping}
    try:
        qualified = qualify(
            tree.copy(), schema=schema, dialect=dialect, validate_qualify_columns=True
        )
    except OptimizeError as exc:
        return [f"Cột không có trong bảng: {exc}. Chỉ dùng các cột đã liệt kê."]
    # A table or its alias used as a value is the whole row as a record in PostgreSQL
    # (`SELECT l FROM t AS l`, `ROW_TO_JSON(l)`, `COUNT(L)`): every column again, shown or not.
    # sqlglot 25 rejected it as an unknown column by accident; sqlglot 30 resolves it, per scope
    # and with the dialect's case folding, to a TableColumn, which is what is refused here.
    if qualified.find(exp.TableColumn):
        return ["Không dùng SELECT * hay bảng.*; hãy nêu rõ các cột cần lấy."]
    moments = {
        (t.name.lower(), c.name.lower())
        for t in linked.tables
        for c in t.columns
        if c.kind == "timestamp"
    }
    if cut := _last_day_cut(qualified, moments):
        return [cut]
    # Last, on the qualified tree: does it measure what the question names (AE-07)?
    return audit_rules.check(qualified, audit) if audit is not None else []


_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _last_day_cut(qualified: exp.Expr, moments: set[tuple[str, str]]) -> str | None:
    """A timestamp column bounded above by a bare day, inclusive, keeps that day's midnight only:
    "tpep_pickup_datetime BETWEEN '2024-01-01' AND '2024-03-31'" lost the 31st of March, and all
    six ways of writing agreed on 250 trips over 100 miles where there are 252 (DS-TLC,
    02/12/2026). Said with the end to write instead."""
    tables = {t.alias_or_name.lower(): t.name.lower() for t in qualified.find_all(exp.Table)}

    def moment(node: exp.Expr | None) -> exp.Column | None:
        if isinstance(node, exp.Cast):
            node = node.this
        if not isinstance(node, exp.Column):
            return None
        table = tables.get(node.table.lower(), node.table.lower())
        return node if (table, node.name.lower()) in moments else None

    def day(node: exp.Expr | None) -> str | None:
        if isinstance(node, exp.Cast):
            node = node.this
        if isinstance(node, exp.Literal) and node.is_string and _DAY.match(node.this):
            return str(node.this)
        return None

    for node in qualified.find_all(exp.Between, exp.LTE):
        column = moment(node.this)
        end = day(node.args.get("high")) if isinstance(node, exp.Between) else day(node.expression)
        if column is None or end is None:
            continue
        following = (datetime.date.fromisoformat(end) + datetime.timedelta(days=1)).isoformat()
        return (
            f"{column.name} là thời điểm: điều kiện tới '{end}' (BETWEEN hay <=) chỉ giữ 00:00 của"
            f" ngày {end} và bỏ mất phần còn lại của ngày đó; viết {column.name} >= <ngày đầu>"
            f" AND {column.name} < '{following}'."
        )
    return None
