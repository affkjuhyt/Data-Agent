"""The agent's reasoning as the live timeline shows it while a turn runs (E1, approach A): why a
plan was made or changed (the planner's thought, cleaned for a reader) and what each step found
(said here from the tool's result and the datasets, never by a model, so a figure in it is one the
data holds). No SQL, no table or metric codes, no raw errors."""

from __future__ import annotations

import logging
import re
from typing import Any

from services.worker_agent.agentic.blocks import period_key
from services.worker_agent.agentic.tools.base import ToolResult
from services.worker_agent.agentic.verify import show
from services.worker_agent.agentic.workspace import Dataset, Workspace, number, plain
from services.worker_agent.understand.resolver import Vocabulary

logger = logging.getLogger(__name__)

# A plan step's id ("bước s2", "s3"): the reader sees titles, not ids.
_STEP_ID = re.compile(r"\b(?:bước\s+)?s\d+\b", re.IGNORECASE)
_CODE = re.compile(r"\b[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+\b")

_FAILED = {
    "arguments": "Tham số chưa đúng; agent viết lại hoặc đổi cách.",
    "unavailable": "Công cụ này đang không dùng được; agent đi đường khác.",
    "transient": "Nguồn dữ liệu chưa trả kịp.",
    "forbidden": "Bạn không có quyền xem phần dữ liệu này.",
}


# The prompt's tags as a reader would say them; a tag not listed is left out.
_TAG_WORDS = {
    "coverage": "phạm vi dữ liệu",
    "datasets": "dữ liệu đã đọc",
    "dataset": "dữ liệu đã đọc",
    "facts": "số liệu đã đọc",
    "glossary": "bảng thuật ngữ",
    "business_notes": "ghi chú nghiệp vụ",
    "notes": "ghi chú nghiệp vụ",
    "catalog": "danh mục chỉ số",
    "citations": "tài liệu trích dẫn",
    "conversation": "cuộc hội thoại",
    "members": "danh sách giá trị",
}
_TAG = re.compile(r"</?\s*([a-z_]+)\s*/?>")
# The trust labels the reporter is shown in English.
_TRUST_WORDS = (
    (
        re.compile(r"[\"'\u2018\u201c]?\bcertified\b[\"'\u2019\u201d]?", re.IGNORECASE),
        "chỉ số chuẩn",
    ),
    (
        re.compile(r"[\"'\u2018\u201c]?\bexploratory\b[\"'\u2019\u201d]?", re.IGNORECASE),
        "SQL thăm dò",
    ),
    (re.compile(r"[\"'\u2018\u201c]?\bderived\b[\"'\u2019\u201d]?", re.IGNORECASE), "tính thêm"),
)
_DATASET_WORD = re.compile(r"\bdatasets?\b", re.IGNORECASE)
_SPACES = re.compile(r"(?<=\S)[ \t]{2,}")
_EMPTY_PARENS = re.compile(r"\(\s*(?:theo\s*)?\)")


def plain_words(text: str, vocab: Vocabulary | None) -> str:
    """The answer's text with the words of the agent's own plumbing said as a reader's: a prompt
    tag ("theo <coverage>"), a metric or dimension code (TON_KHO, tai_khoan_ke_toan), "dataset",
    a trust label in English ("độ tin cậy certified"). A 10-day sample of DS-AW and DS-TLC answers
    held them in 80 of 1 897 (11/12/2026); the reviewer's rule against them is not a check."""
    if not text:
        return text
    names: dict[str, str] = {}
    if vocab is not None:
        names = {m.code: m.name for m in getattr(vocab, "metrics", [])} | {
            d.code: d.name for d in getattr(vocab, "dimensions", [])
        }
    out = _TAG.sub(lambda m: _TAG_WORDS.get(m.group(1).lower(), ""), text)
    out = _CODE.sub(lambda m: names.get(m.group(0), names.get(m.group(0).upper(), m.group(0))), out)
    for pattern, word in _TRUST_WORDS:
        out = pattern.sub(word, out)
    out = _DATASET_WORD.sub("bảng dữ liệu", out)
    out = _EMPTY_PARENS.sub("", out)
    return _SPACES.sub(" ", out)


def reader(text: str | None, vocab: Vocabulary | None) -> str:
    """Planner text for a reader: metric and dimension codes by their names, step ids as "bước
    trước", nothing longer than a few lines."""
    if not text:
        return ""
    names: dict[str, str] = {}
    if vocab is not None:
        names = {m.code: m.name for m in vocab.metrics} | {d.code: d.name for d in vocab.dimensions}
    out = _CODE.sub(
        lambda m: names.get(m.group(0), names.get(m.group(0).upper(), m.group(0))), text
    )
    out = _STEP_ID.sub("bước trước", out)
    return out.strip()[:400]


def _highlight(ds: Dataset) -> str:
    """The largest value of a dataset of members or periods and one measure: "cao nhất 2013-12
    (1.874.360,29)"."""
    if len(ds.columns) < 2 or not ds.rows:
        return ""
    # The first measure after the cut: the reading's own value. The last column was the base
    # period of a comparison and said "cao nhất North America (37.119,84)" of December (16/11).
    measures = [i for i in range(1, len(ds.columns)) if number(ds.rows[0][i]) is not None]
    # Measures named by periods ("Doanh thu 2012", "Doanh thu 2013"): the latest is the one read.
    keyed = [(k, i) for i in measures if (k := period_key(ds.columns[i])) is not None]
    named = len(keyed) > 1 and len(keyed) == len(measures)
    if named:
        measures = [max(keyed)[1]]
    measure = measures[0] if measures else None
    if measure is None or number(ds.rows[0][0]) is not None:
        return ""
    best: tuple[Any, float] | None = None
    for row in ds.rows:
        value = number(row[measure])
        if value is not None and (best is None or value > best[1]):
            best = (plain(row[0]), value)
    if best is None or len(ds.rows) < 2:
        return ""
    said = f"{ds.columns[measure]}: {show(best[1])}" if named else show(best[1])
    return f"; cao nhất {best[0]} ({said})"


def _signed(value: float) -> str:
    return ("+" if value > 0 else "") + show(value)


def _dataset_line(ds: Dataset) -> str:
    if len(ds.rows) == 1 and len(ds.columns) >= 1:
        cols = ds.columns
        unit = f" {ds.unit}" if ds.unit else ""
        base = next((i for i, c in enumerate(cols) if c.endswith(" (kỳ so sánh)")), None)
        if base is not None and cols[base][: -len(" (kỳ so sánh)")] in cols:
            # A comparison of one row: this period, then the period compared (the last column
            # alone said last year's figure as this year's, 18/11).
            now = number(ds.rows[0][cols.index(cols[base][: -len(" (kỳ so sánh)")])])
            then = number(ds.rows[0][base])
            if now is not None and then is not None:
                return f"{ds.title}: {show(now)}{unit} (kỳ so sánh {show(then)}{unit})"
        value = number(ds.rows[0][-1])
        if value is not None:
            return f"{ds.title}: {show(value)}{unit}"
    return f"{ds.title}: {len(ds.rows)} dòng{_highlight(ds)}"


def said(tool: str, result: ToolResult, ws: Workspace, vocab: Vocabulary | None) -> str:
    """One line on what a step found, or why it did not; "" rather than an error, since it only
    describes a step and must never fail one."""
    try:
        return _said(tool, result, ws, vocab)
    except Exception:  # a line of the timeline is not worth a step
        logger.exception("could not say what step %s found", tool)
        return ""


def _said(tool: str, result: ToolResult, ws: Workspace, vocab: Vocabulary | None) -> str:
    d = result.detail or {}
    if not result.ok:
        if result.failure in _FAILED:
            return _FAILED[result.failure]
        if result.observation.startswith("code lỗi"):
            return "Phép tính bằng Python bị lỗi; agent sẽ sửa hoặc đổi cách."
        first = result.observation.split(";")[0].split("\n")[0]
        text = reader(first, vocab)
        return text[:1].upper() + text[1:] if text else "Bước này không thành công."
    if tool == "search_catalog":
        metrics = [str(m) for m in d.get("metrics", [])][:4]
        dims = [str(x) for x in d.get("dimensions", [])][:4]
        parts = [
            f"chỉ số {', '.join(metrics)}" if metrics else "",
            f"chiều {', '.join(dims)}" if dims else "",
        ]
        found = " và ".join(p for p in parts if p)
        return f"Tìm thấy {found}." if found else "Không thấy chỉ số nào khớp."
    if tool == "data_coverage":
        if not d.get("first"):
            return "Không thấy dữ liệu khớp với cách đọc này."
        line = f"{d.get('metric') or 'Dữ liệu'} có số từ {d['first']} đến {d.get('last')}"
        return line + (", kỳ cuối chưa đủ." if d.get("partial_last") else ".")
    if tool == "search_documents":
        hits = d.get("hits") or []
        return f"Tìm thấy {len(hits)} đoạn tài liệu liên quan." if hits else ""
    if tool == "explain_change":
        tried = [h for h in d.get("hypotheses", []) if "concentration" in h]
        # AN-07: the split over the metrics it is made of, named by its definition.
        split = f" Tách theo định nghĩa: {d['components']}" if d.get("components") else ""
        if split and d.get("split"):
            *parts, total = d["split"]
            split += (
                " — "
                + ", ".join(
                    f"{p['part']} {_signed(p['contribution'])}"
                    + (f" ({show(p['share'])}%)" if p.get("share") is not None else "")
                    for p in parts
                )
                + f"; {total['part']} {_signed(total['contribution'])}"
            )
        split += "." if split else ""
        if tried:
            best = tried[0]
            return (
                f"Thay đổi tập trung nhất khi tách theo {best['dimension']}"
                + (f", lớn nhất ở {best['largest']}." if best.get("largest") else ".")
                + split
            )
        if split:
            return split.strip()
    datasets = [ws.datasets[i] for i in result.datasets if i in ws.datasets]
    if datasets:
        return "; ".join(_dataset_line(ds) for ds in datasets[:2]) + "."
    return ""
