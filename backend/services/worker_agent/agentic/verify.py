"""Every number the reader sees comes from a dataset (invariants 5 and 6), as the narrator does it
(answer/narrator.py): the reporter writes a figure only as a tag {{F12}} naming a fact the server
listed; the server fills the tag with the value in the organisation's format, then checks every
number left in the text. A sentence holding a number that is neither a filled fact nor a number
the question, a dataset's labels or a citation already contains is dropped.

A sentence citing a document passage [n] is backed by it, or dropped (AC-05-04-04, invariant 6):
the reporter gives a short verbatim quote of each passage it cites, and the quote must be found in
that passage (documents/quotes.quote_match, from QUOTE_MATCH, the rule path's own threshold)."""

from __future__ import annotations

import itertools
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from libs import language
from services.worker_agent.agentic.workspace import (
    Dataset,
    Workspace,
    compared,
    number,
    plain,
)
from services.worker_agent.documents.quotes import QUOTE_MATCH, quote_match
from services.worker_agent.understand.packs.base import iso_answer

_TAG = re.compile(r"\{\{\s*(F\d+)\s*\}\}")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_PERCENT = re.compile(r"(\d+(?:[.,]\d+)*)\s*%")
_SPAN = re.compile(r"\b(\d{1,2})\s*(?:h|giờ|:00)?\s*[-\u2013\u2014]\s*(\d{1,2})\s*(?:h|giờ|:00)\b")
_CITE = re.compile(r"\[\d{1,2}\]")
_SENTENCE = re.compile(r"(?<=[.!?:])\s+|\n+")

# The facts listed for the reporter: enough to write about, bounded for the prompt.
ROWS_PER_DATASET = 40
MAX_FACTS = 400

# A column holding a ratio as a fraction ("Tỷ lệ đạt mục tiêu" = 1.09): an analyst writes it in
# percent ("đạt 109%"), and that number traced to no fact, so the sentence was dropped and the
# answer kept no text (question 9490c8fd, 02/12/2026). Such a column also gets its values x100 as
# facts. A name already saying percent holds percent; past FRACTION_BOUND it is not a fraction.
_RATIO_NAME = re.compile(r"tỷ lệ|tỉ lệ|tỷ trọng|tỉ trọng|ratio|share", re.IGNORECASE)
_PERCENT_NAME = re.compile(r"%|phần trăm|percent|pct", re.IGNORECASE)
FRACTION_BOUND = 10.0
# Ends the label of such a fact; a column named "Tăng trưởng (%)" already ends in "(%)".
PERCENT_LABEL = " (theo %)"


@dataclass(frozen=True)
class Fact:
    tag: str
    value: float
    shown: str
    label: str


def _decimals(value: float) -> int:
    if value == int(value) and abs(value) >= 1:
        return 0
    return 2 if abs(value) >= 1 else 4


def show(value: float, locale: str | None = None) -> str:
    return language.number(value, _decimals(value), locale)


def facts(ws: Workspace, locale: str | None = None) -> dict[str, Fact]:
    out: dict[str, Fact] = {}

    def add(value: float, label: str) -> None:
        if len(out) >= MAX_FACTS:
            return
        tag = f"F{len(out) + 1}"
        out[tag] = Fact(tag, value, show(value, locale), label)

    for ds in ws.datasets.values():
        numeric = [
            i
            for i, _ in enumerate(ds.columns)
            if ds.rows
            and all(number(r[i]) is not None for r in ds.rows if r[i] is not None)
            and any(r[i] is not None for r in ds.rows)
        ]
        keys = [i for i in range(len(ds.columns)) if i not in numeric]
        for row in ds.rows[:ROWS_PER_DATASET]:
            where = ", ".join(f"{ds.columns[k]}={plain(row[k])}" for k in keys)
            for i in numeric:
                value = number(row[i])
                if value is not None:
                    add(value, f"{ds.id} · {where or 'tổng'} · {ds.columns[i]}")
        if len(ds.rows) > 1:
            # Only a column that adds up has a total: three groups' margins summed to "143,10%" were a
            # fact the reporter could cite.
            for i in [i for i in numeric if ds.adds_up(ds.columns[i])]:
                values = [n for n in (number(r[i]) for r in ds.rows) if n is not None]
                add(sum(values), f"{ds.id} · tổng các dòng · {ds.columns[i]}")
        # After the dataset's own facts, so a long table's rows are not crowded out; the suffix ends
        # the label's last segment, so these form their own column group in _derived.
        for i in [i for i in numeric if _fraction_column(ds, i)]:
            for row in ds.rows[:ROWS_PER_DATASET]:
                value = number(row[i])
                if value is not None:
                    where = ", ".join(f"{ds.columns[k]}={plain(row[k])}" for k in keys)
                    add(
                        value * 100, f"{ds.id} · {where or 'tổng'} · {ds.columns[i]}{PERCENT_LABEL}"
                    )
    for now, base, said in _period_changes(ws):
        # Unsigned, its direction in the label: a tag of a fall was written "tăng -8.767.788 USD".
        went = "mức tăng" if now > base else "mức giảm"
        add(abs(now - base), f"{went} {said}")
        if base:
            add(abs(now - base) / abs(base) * 100, f"{went} {said}{PERCENT_LABEL}")
    return out


def _period_changes(ws: Workspace) -> list[tuple[float, float, str]]:
    """Each change between two periods the turn read, as (after, before, what it is). Not among the
    facts, the reporter typed "180%" and lost the sentence, or a step divided by the wrong period
    (13,24% for a fall of 11,69%, DS-AW eval, 04/12/2026)."""
    out: list[tuple[float, float, str]] = []
    single: dict[str, dict[str, tuple[float, Dataset]]] = {}
    for ds in ws.datasets.values():
        reading = ds.reading or {}
        pair = compared(ds)
        if pair is not None:
            now_at, base_at, names = pair
            against = reading.get("base_period") or ds.columns[base_at]
            for row in ds.rows[:ROWS_PER_DATASET]:
                now, base = number(row[now_at]), number(row[base_at])
                if now is not None and base is not None and now != base:
                    who = ", ".join(str(plain(row[k])) for k in names)
                    out.append((now, base, f"{who} {ds.columns[now_at]} so với {against}".strip()))
        elif reading.get("metric") and reading.get("period") and len(ds.rows) == 1:
            values = [n for v in ds.rows[0] if (n := number(v)) is not None]
            if len(values) == 1:
                cut = f"{reading['metric']} {sorted((reading.get('filters') or {}).items())}"
                single.setdefault(cut, {})[str(reading["period"])] = (values[0], ds)
    for read in single.values():
        dated = sorted(
            (at.start, (at.end - at.start).days, label)
            for label in read
            if (at := iso_answer(label)) is not None
        )
        for (_, days, earlier), (_, days_later, later) in itertools.pairwise(dated):
            # A year beside one of its months is no change over time; months differ by 3 days.
            if abs(days - days_later) > 3:
                continue
            (base, _), (now, ds) = read[earlier], read[later]
            if now != base:
                out.append((now, base, f"{ds.title} từ {earlier} đến {later}"))
    return out


def _fraction_column(ds: Dataset, i: int) -> bool:
    name = ds.columns[i]
    if not _RATIO_NAME.search(name) or _PERCENT_NAME.search(name) or ds.unit_of(name) == "%":
        return False
    values = [n for n in (number(r[i]) for r in ds.rows) if n is not None]
    return bool(values) and all(abs(v) <= FRACTION_BOUND for v in values)


def allowed_numbers(question: str, ws: Workspace, extra: list[str]) -> set[str]:
    """Numbers a sentence may hold without a tag: in the question, in a dataset's labels and
    non-numeric cells (years, codes), in titles and column names."""
    texts = [question, *extra]
    for ds in ws.datasets.values():
        texts += [ds.title, *ds.columns]
        for row in ds.rows[:ROWS_PER_DATASET]:
            texts += [str(plain(v)) for v in row if number(v) is None and v is not None]
    found = {n for t in texts for n in _NUMBER.findall(t)}
    # How many rows a dataset holds, said of it: "tăng đều qua 4 kỳ" (re7, 11/12/2026).
    found |= {str(len(ds.rows)) for ds in ws.datasets.values() if ds.rows}
    # A label's "2024-03" is "tháng 3" in a sentence: "từ tháng 1 đến tháng 3/2024" was dropped
    # for its "3" (re5, 10/12/2026). A zero-padded part is also allowed without its zeros.
    return found | {n.lstrip("0") for n in found if n.isdigit() and n.strip("0")}


@dataclass
class Checked:
    text: str
    numbers: int
    dropped: int
    # The sentences dropped, each with why, as the reporter wrote them: what a second draft is
    # told when nothing it wrote was kept (engine.compose).
    lost: list[str] = field(default_factory=list)


# Citation markers a model writes off the format ([ID:2], 【2】, [^2], (ref 2)): repaired to [2].
_LOOSE_CITE = re.compile(r"\[(?:ID|id|ref|\^)\s*:?\s*(\d{1,2})\]|【(\d{1,2})】")


def repair_citations(text: str, known_indexes: set[int]) -> str:
    """Off-format markers rewritten as [n]; a marker for a passage the turn never found removed."""
    text = _LOOSE_CITE.sub(lambda m: f"[{m.group(1) or m.group(2)}]", text)
    return _CITE.sub(lambda m: m.group(0) if int(m.group(0)[1:-1]) in known_indexes else "", text)


def passages(ws: Workspace) -> dict[int, str]:
    """The document passages the turn may cite, by their [n]: the text the reporter was shown.
    A table's cell or an extracted record is a figure of a dataset, traced as one, not here."""
    return {
        int(c["index"]): str(c.get("snippet") or "")
        for c in ws.citations
        if c.get("type") == "document" and not c.get("kind")
    }


def quoted_numbers(
    quotes: Sequence[tuple[int, str]], shown: Mapping[int, str]
) -> dict[int, set[str]]:
    """By passage [n], the numbers of the quotes found in it (a document's own figure, as the
    document wrote it); a quote of no passage, or not found in it, gives none."""
    out: dict[int, set[str]] = {}
    for cite, quote in quotes:
        if cite in shown and quote.strip() and quote_match(quote, shown[cite]) >= QUOTE_MATCH:
            out.setdefault(cite, set()).update(_NUMBER.findall(quote))
    return out


def backed(
    text: str,
    quotes: Mapping[int, Sequence[str]],
    shown: Mapping[int, str],
    used: dict[int, int] | None = None,
) -> tuple[str, int]:
    """`text` without the sentences citing a passage [n] their quote is not found in, and how many
    were dropped. Each claim has its own quote: the k-th sentence citing [n] is held to the k-th
    quote given for [n], so one good quote does not back every sentence that cites the passage. A
    sentence citing no passage is left to the other checks."""
    kept: list[str] = []
    dropped = 0
    # How many quotes of each passage the block's earlier texts took (its insights one by one).
    used = {} if used is None else used
    for sentence in [s for s in _SENTENCE.split(text) if s and s.strip()]:
        cited = sorted({int(m[1:-1]) for m in _CITE.findall(sentence)} & shown.keys())
        ok = True
        for n in cited:
            k = used.get(n, 0)
            used[n] = k + 1
            given = quotes.get(n, ())
            quote = given[k] if k < len(given) else ""
            ok = ok and bool(quote.strip()) and quote_match(quote, shown[n]) >= QUOTE_MATCH
        if ok:
            kept.append(sentence)
        else:
            dropped += 1
    return _rejoin(text, kept), dropped


def fill(
    text: str,
    known: dict[str, Fact],
    allowed: set[str],
    quoted: Mapping[int, set[str]] | None = None,
) -> Checked:
    """`quoted`: by passage [n], the numbers its verified quotes hold (quoted_numbers); a sentence
    may hold one only when it cites that passage, so a figure of a document backs no other
    sentence (security review of DA-15)."""
    numbers = 0
    kept: list[str] = []
    lost: list[str] = []
    for sentence in [s for s in _SENTENCE.split(text) if s and s.strip()]:
        tags = _TAG.findall(sentence)
        unknown = [t for t in tags if t not in known]
        if unknown:
            lost.append(f"{sentence.strip()} (thẻ không có trong facts: {', '.join(unknown)})")
            continue
        numbers += len(tags)
        filled = _TAG.sub(lambda m: known[m.group(1)].shown, sentence)
        bare = _CITE.sub("", _TAG.sub("", sentence))
        percents = set(_PERCENT.findall(bare))
        # An hour or a day said as its span: "Giờ 18 (18h-19h)" was dropped for its 19 (re7).
        spans = {b for a, b in _SPAN.findall(bare) if b.isdigit() and int(b) == int(a) + 1}
        cites = {int(m[1:-1]) for m in _CITE.findall(sentence)}
        here = allowed.union(*(quoted.get(c, set()) for c in cites)) if quoted else allowed
        untraced = [
            n
            for n in _NUMBER.findall(bare)
            if n not in here
            and not _rounds(n, known)
            and not _derived(n, known)
            and not (n in percents and _percent_fact(n, known))
            and n not in spans
        ]
        if untraced:
            lost.append(f"{sentence.strip()} (số không truy được: {', '.join(untraced)})")
            continue
        kept.append(filled)
    # Lines are kept as lines (markdown lists and headings), sentences of a paragraph joined.
    return Checked(_rejoin(text, kept), numbers, len(lost), lost)


def _said_key(sentence: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", sentence.casefold()).split())


def unsaid(text: str, said: set[str]) -> tuple[str, int]:
    """`text` without the sentences an earlier block of the answer already said word for word, and
    how many were dropped; `said` takes the sentences kept. The 14B reporter said one sentence in
    its markdown and again in its callout or insights (02/12/2026), and the prompt's "đừng lặp"
    did not hold it."""
    kept: list[str] = []
    dropped = 0
    for sentence in [s for s in _SENTENCE.split(text) if s and s.strip()]:
        key = _said_key(_CITE.sub("", sentence))
        if key and key in said:
            dropped += 1
            continue
        if key:
            said.add(key)
        kept.append(sentence)
    return _rejoin(text, kept), dropped


def _readings(token: str) -> list[tuple[float, int]]:
    """The values a typed number may be and its decimals: "1.874.360,29" is 1874360.29 written the
    Vietnamese way, "1,874,360.29" the English way; a bare "16351550" either."""
    out = []
    for thousands, decimal in ((".", ","), (",", ".")):
        whole, _, frac = token.replace(thousands, "").partition(decimal)
        if not whole.isdigit() or (frac and not frac.isdigit()) or decimal in frac:
            continue
        out.append((float(f"{whole}.{frac}" if frac else whole), len(frac)))
    return out


def _rounds(token: str, known: Mapping[str, Fact]) -> bool:
    """Whether a number typed without its tag is a fact the turn fetched, rounded as written
    ("1.874.360,29", "33,4" for 33.4182): it is traced, as the tag would be. The 14B reporter types
    figures more often than it tags them, and every such sentence was dropped, leaving answers
    with no text above their tables (02/12/2026). Any other number still drops its sentence."""
    for value, decimals in _readings(token):
        if decimals == 0 and value < 1000:
            # A small whole number ("tăng 37%") would match an unrelated count by chance.
            continue
        bound = 0.5 * 10 ** (-decimals)
        if any(abs(abs(f.value) - value) < bound for f in known.values()):
            return True
    return False


def _percent_fact(token: str, known: Mapping[str, Fact]) -> bool:
    """Whether "109%" typed untagged is a fraction column's fact in percent, rounded as written.
    Unlike _rounds a whole number counts: it is held only to the percent facts, not to every count."""
    percent = [f.value for f in known.values() if f.label.endswith(PERCENT_LABEL)]
    for value, decimals in _readings(token):
        bound = 0.5 * 10 ** (-decimals)
        if any(abs(abs(v) - value) < bound for v in percent):
            return True
    return False


# Facts of one column compared pairwise only up to this many: "2012 vs 2013", four quarters. Past
# it the pairs' differences cover so many values that a made-up number would pass by chance.
DERIVED_GROUP = 8


def _derived(token: str, known: Mapping[str, Fact]) -> bool:
    """Whether a typed number is the change between two facts of one column, as an analyst writes
    it: the difference ("thấp hơn 0,19 điểm %") or the change in percent ("giảm 0,46%"), rounded as
    written. The reporter compared two fetched figures and the sentence holding both was dropped
    for its difference, leaving "Sự thay đổi này cho thấy…" as the whole answer (03/12/2026)."""
    groups: dict[str, list[float]] = {}
    for f in known.values():
        groups.setdefault(f.label.rsplit(" · ", 1)[-1], []).append(f.value)
    pairs = [
        (a, b)
        for values in groups.values()
        if len(values) <= DERIVED_GROUP
        for i, a in enumerate(values)
        for j, b in enumerate(values)
        if i != j
    ]
    for value, decimals in _readings(token):
        if decimals == 0 and value < 1000:
            continue
        bound = 0.5 * 10 ** (-decimals)
        for a, b in pairs:
            if abs(abs(a - b) - value) < bound:
                return True
            if b and abs(abs(a / b - 1) * 100 - value) < bound:
                return True
    return False


def _rejoin(original: str, kept: list[str]) -> str:
    if "\n" not in original:
        return " ".join(kept)
    return "\n".join(kept)
