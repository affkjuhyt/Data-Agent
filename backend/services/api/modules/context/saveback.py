"""An answer saved as knowledge (UC-07-12): its text as claims whose numbers are placeholders.

A page never holds a number (BR-162). Each figure of the answer (qa.answer.figures, every one
traced to a query run, BR-171) becomes a placeholder bound to the same metric, dimensions and
period, `{{metric:<code>|period=<period>|<dimension>=<member>}}`. Where the text writes that number,
the placeholder replaces it. The figure's period mention ("tháng 9/2026", "quý 3 năm 2026") is
left out, because the placeholder carries the period. Each sentence becomes a claim citing the
answer.

What cannot be written that way is refused with its reason, never saved half (BR-167):
* a number in the text no figure accounts for;
* a figure with no metric, or no period it can be pinned to;
* personal data in the text (libs/pii).

The rest of BR-167 (an untraceable number, a dropped sentence, a forecast) is checked on the
answer row before this runs (routes_knowledge.py).
"""

from __future__ import annotations

import decimal
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from libs import language, pii

_PERIOD = re.compile(r"^\d{4}(?:-(?:Q[1-4]|W\d{2}|\d{2}(?:-\d{2})?))?$")
_KEY = re.compile(r"^[a-z_]+$")
_BAD_VALUE = re.compile(r"[|{}]")
_DIGIT = re.compile(r"\d")
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
_LIST_MARK = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
_TOKEN = re.compile(r"\{\{(?:metric|agg):[a-z0-9_]+(?:\|[a-z_]+=[^|{}]+)*\}\}")
MAX_STATEMENT = 1000


@dataclass
class Placeholder:
    token: str
    metric_code: str
    params: dict[str, str]


@dataclass
class Saved:
    claims: list[str] = field(default_factory=list)
    placeholders: list[Placeholder] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)


def slug_of(title: str, suffix: str) -> str:
    """A slug for a new page (^[a-z0-9][a-z0-9-]{1,79}$) from its title."""
    plain = unicodedata.normalize("NFKD", title.replace("đ", "d").replace("Đ", "D"))
    plain = "".join(c for c in plain if not unicodedata.combining(c)).lower()
    words = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:60].strip("-")
    return f"{words}-{suffix}" if words else f"trang-{suffix}"


def period_of(dimensions: Mapping[str, Any]) -> tuple[str | None, dict[str, str]]:
    """The figure's period (a dimension member that reads as one) and its other dimensions."""
    period = None
    rest: dict[str, str] = {}
    for key, value in dimensions.items():
        text = str(value).strip()
        if period is None and _PERIOD.match(text[:10]):
            period = text[:10]
        else:
            rest[str(key)] = text
    return period, rest


def _period_mentions(period: str) -> list[re.Pattern[str]]:
    """How a text writes this period, to leave it out once the placeholder carries it."""
    year = period[:4]
    found: list[str] = []
    if m := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", period):
        y, mo, d = m[1], int(m[2]), int(m[3])
        found += [rf"(?:ngày\s+)?0?{d}\s*/\s*0?{mo}\s*/\s*{y}", re.escape(period)]
    elif m := re.fullmatch(r"(\d{4})-(\d{2})", period):
        y, mo = m[1], int(m[2])
        found += [
            rf"tháng\s+0?{mo}\s*(?:/|năm)\s*{y}",
            rf"(?<![\d/])0?{mo}\s*/\s*{y}",
            re.escape(period),
        ]
    elif m := re.fullmatch(r"(\d{4})-Q([1-4])", period):
        y, q = m[1], m[2]
        found += [rf"quý\s+{q}\s*(?:/|năm)\s*{y}", rf"Q{q}\s*[/ ]\s*{y}", re.escape(period)]
    elif m := re.fullmatch(r"(\d{4})-W(\d{2})", period):
        y, w = m[1], int(m[2])
        found += [rf"tuần\s+0?{w}(?:\s*(?:/|năm)\s*{y})?", re.escape(period)]
    found.append(rf"năm\s+{year}")
    return [re.compile(p, re.IGNORECASE) for p in found]


def _shown(value: decimal.Decimal, decimals: int) -> list[str]:
    """The ways the answer may have written the value: its decimals, then fewer."""
    out = []
    for places in range(max(decimals, 0), -1, -1):
        written = language.number(value, places, "vi-VN")
        if written not in out:
            out.append(written)
    return out


def _token(code: str, period: str, dims: Mapping[str, str]) -> str:
    parts = [f"metric:{code.lower()}", f"period={period}"] + [f"{k}={v}" for k, v in dims.items()]
    return "{{" + "|".join(parts) + "}}"


def compose(
    text: str,
    figures: Sequence[Mapping[str, Any]],
    metric_codes: Mapping[str, str],
    packs: Sequence[str] = pii.DEFAULT_PACKS,
) -> Saved:
    """The claims and placeholders of an answer, or the reasons it cannot be saved.

    `metric_codes` maps a metric_version_id to its metric's code."""
    out = Saved()
    # Personal data may sit in the text, a figure's label or a dimension member that would become
    # a placeholder's parameter (a customer's ID as the member): all are read before anything.
    read = [text] + [
        str(part)
        for f in figures
        for part in (f.get("label"), *dict(f.get("dimensions") or {}).values())
        if part is not None
    ]
    if any(pii.scan(part, None, packs).get("total") for part in read):
        out.reasons.append("câu trả lời có dữ liệu cá nhân (BR-167)")
        return out
    # Placeholders, claim and page references are written here, never taken from the text: one
    # already in the answer would pass for a traced number or a link (BR-162, BR-167).
    if "{{" in text or "}}" in text or "[[" in text or "]]" in text:
        out.reasons.append("câu trả lời có chỗ giữ số hoặc liên kết tự viết (BR-162)")
        return out
    body = text
    mentions: list[re.Pattern[str]] = []
    for figure in figures:
        value = figure.get("value")
        if value is None or figure.get("display_state", "shown") != "shown":
            continue
        code = metric_codes.get(str(figure.get("metric_version_id")))
        label = figure.get("label") or figure.get("key")
        if code is None or not figure.get("query_run_id"):
            out.reasons.append(f"số «{label}» không đọc từ một chỉ số qua query run (BR-167)")
            continue
        period, dims = period_of(figure.get("dimensions") or {})
        if period is None:
            out.reasons.append(f"số «{label}» không gắn được kỳ (BR-162)")
            continue
        if any(not _KEY.match(k) or _BAD_VALUE.search(v) for k, v in dims.items()):
            out.reasons.append(f"số «{label}» có chiều không viết được thành chỗ giữ số (BR-162)")
            continue
        token = _token(code, period, dims)
        for written in _shown(decimal.Decimal(str(value)), int(figure.get("decimals") or 0)):
            hit = re.search(rf"(?<![\d.,]){re.escape(written)}(?![\d]|[.,]\d)", body)
            if hit:
                body = body[: hit.start()] + token + body[hit.end() :]
                break
        if not any(p.token == token for p in out.placeholders):
            out.placeholders.append(Placeholder(token, code, {"period": period, **dims}))
        mentions += _period_mentions(period)
    if out.reasons:
        return out
    made = {p.token for p in out.placeholders}
    for sentence in _SENTENCE.split(body):
        line = _LIST_MARK.sub("", sentence).strip()
        if not line:
            continue
        held = _TOKEN.findall(line)
        # Only what this function put in the body (the guard above keeps the text's own out).
        if any(token not in made for token in held):
            out.reasons.append(f"câu «{line[:80]}» có chỗ giữ số không do câu trả lời sinh ra")
            continue
        rest = _TOKEN.sub("\x00", line)
        for pattern in mentions:
            rest = pattern.sub("", rest)
        rest = re.sub(r"[ \t]{2,}", " ", rest).replace(" ,", ",").replace(" .", ".")
        # A period mention that opened the sentence leaves its comma behind.
        rest = re.sub(r"^[\s,;:]+", "", rest).strip()
        if _DIGIT.search(rest):
            out.reasons.append(
                f"câu «{line[:80]}» có số không truy được tới một số của câu trả lời (BR-162)"
            )
            continue
        for token in held:
            rest = rest.replace("\x00", token, 1)
        if len(rest) > MAX_STATEMENT:
            out.reasons.append(f"câu «{line[:80]}» dài quá {MAX_STATEMENT} ký tự (BR-161)")
            continue
        out.claims.append(rest)
    if not out.claims and not out.reasons:
        out.reasons.append("câu trả lời không có câu nào lưu được (BR-161)")
    # What is saved, read once more: the claims and every parameter of every placeholder.
    kept = out.claims + [v for p in out.placeholders for v in p.params.values()]
    if any(pii.scan(part, None, packs).get("total") for part in kept):
        out.reasons.append("câu trả lời có dữ liệu cá nhân (BR-167)")
    return out
