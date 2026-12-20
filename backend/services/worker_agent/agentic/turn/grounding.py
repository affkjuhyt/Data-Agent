"""Whether the answer stands on what the turn read: the figures the datasets hold, the
members and quantities the question names that no reading took."""

from __future__ import annotations

import json
import re
from typing import Any

from services.worker_agent.agentic import blocks as b
from services.worker_agent.agentic import read_contract
from services.worker_agent.agentic.grounded import unnamed
from services.worker_agent.agentic.turn.figures import FETCHING, _figures
from services.worker_agent.agentic.turn.planner import (
    _named_members,
)
from services.worker_agent.agentic.turn.state import State
from services.worker_agent.agentic.workspace import (
    Dataset,
    Workspace,
    compared,
    number,
)
from services.worker_agent.understand.grain import find_grain
from services.worker_agent.understand.resolver import metric_words, names_metric, quantity_words
from services.worker_agent.understand.text import norm


def _unnamed_quantity(s: State) -> list[str]:
    """The question's quantity words no certified reading covers.

    When the turn read certified metrics, those readings must name the quantity. A turn whose
    only readings are explore_sql is the space's tables: the catalogue not naming the quantity
    is not a gap to hand back.
    """
    assert s.ctx is not None and s.plan is not None
    if s.plan.mode != "analyze":
        return []
    datasets = list(s.ctx.ws.datasets.values())
    if datasets and all(d.tool == "explore_sql" for d in datasets):
        return []
    vocab = s.ctx.layer.vocabulary
    readings = [d.reading for d in datasets if d.reading]
    words = quantity_words(
        s.ctx.question,
        vocab,
        today=s.ctx.today,
        group_by=[g for r in readings for g in r.get("group_by", [])],
        filters={k: v for r in readings for k, v in (r.get("filters") or {}).items()},
    )
    if not readings:
        return []
    by_code = {m.code: m for m in vocab.metrics}
    # Only a metric's reading names a metric: a count over a collection's extracted rows (DI-17)
    # or a document's cell carries none, and read as one it raised KeyError and lost the turn.
    readings = [r for r in readings if r.get("metric")]
    if not readings:
        return []
    # Every reading's metric called by its name: the words left are how the question is said.
    if all(
        r["metric"] in by_code
        and names_metric(
            s.ctx.question, by_code[r["metric"]], vocab, member_named=bool(r.get("filters"))
        )
        for r in readings
    ):
        return []
    named: set[str] = set()
    for r in readings:
        if r["metric"] in by_code:
            named |= metric_words(by_code[r["metric"]], vocab)
    return unnamed(words, named)


def _dropped_members(s: State) -> list[str]:
    """Members the question names that no dataset took into account: not in a certified reading's
    filters, not a row of any dataset, not in the SQL the model wrote."""
    assert s.ctx is not None and s.plan is not None
    if s.plan.mode != "analyze":
        return []
    datasets = list(s.ctx.ws.datasets.values())
    named = _named_members(s)
    # One name may be a member of several cuts ("France": the sales territory, the country sold in,
    # the customer's country); taken into account along one of them, it is taken into account.
    # Read per cut, "Doanh số năm 2012 của vùng bán hàng France" filtered on the territory was sent
    # back four times for not filtering on the other two, and ended on another metric (DS-AW eval,
    # 02/12/2026). The cut it was filtered along need not be one value retrieval returned: it gave
    # "France" as the two countries only, and the territory filter was still sent back (03/12).
    filtered = {
        norm(str(v))
        for d in datasets
        for values in ((d.reading or {}).get("filters") or {}).values()
        for v in values
    }
    used = {
        label
        for _, code, label in named
        if {norm(code), norm(label)} & filtered
        or any(
            any(
                norm(str(v)) in {norm(code), norm(label)}
                for row in d.rows
                for v in row
                if v is not None
            )
            or (d.sql is not None and any(w in norm(d.sql) for w in {norm(code), norm(label)}))
            for d in datasets
        )
    }
    return list(dict.fromkeys(label for _, _, label in named if label not in used))


def _departures(s: State) -> list[read_contract.Departure]:
    """Where the turn's metric readings depart from what the question names (read_contract)."""
    assert s.ctx is not None and s.plan is not None
    if s.plan.mode != "analyze":
        return []
    vocab = s.ctx.layer.vocabulary
    readings = [d.reading for d in s.ctx.ws.datasets.values() if d.reading]
    before = s.previous
    by_code = {m.code: m for m in vocab.metrics}
    # A turn that reads the metric the turn before read, without naming it, follows that turn.
    follows = bool(
        before is not None
        and before.metric in by_code
        and any(r.get("metric") == before.metric for r in readings)
        and not names_metric(s.ctx.question, by_code[before.metric], vocab)
    )
    grain = find_grain(s.ctx.question)
    contract = read_contract.derive(
        s.ctx.period,
        grain.grain if grain else None,
        declared=s.declared or {},
        previous=before,
        follows=follows,
    )
    return read_contract.check(contract, readings)


_DATA_BLOCKS = frozenset({"kpi", "table", "chart"})


# Tools whose result is the space itself (what it holds, a cut's members): an answer of them
# stands on that read, with no figure or passage.
_SPACE_TOOLS = frozenset({"describe_space", "list_members"})


def _grounded(s: State) -> bool:
    """Whether what the turn would answer stands on something it read: a figure, a document
    passage its text cites, or a read of the space itself. A turn that ran no step (a greeting, a
    question about the agent) answers from nothing and is not held to this; one that ran steps is,
    whatever its plan became (a replan that could not validate falls back to mode "answer")."""
    assert s.ctx is not None
    if s.plan is None or (s.step_runs == 0 and s.plan.mode == "answer"):
        return True
    if any(f.get("value") is not None for f in _figures(s)):
        return True
    if any(st.status == "done" and st.tool in _SPACE_TOOLS for st in s.plan.steps):
        return True
    said = s.headline + json.dumps(s.composition, ensure_ascii=False, default=str)
    cited = {int(n) for n in re.findall(r"\[(\d{1,2})\]", said)}
    return any(c.get("type") == "document" and int(c["index"]) in cited for c in s.ctx.ws.citations)


def _changes_text(s: State) -> str:
    """F3: the direction each change explain_change compared went, as structured input for the
    reporter (prompts.REPORTER rule 8), so it can say a question's premise is false. No number and
    no sentence: the reporter writes the answer, its numbers through the totals' figure tags."""
    assert s.ctx is not None
    lines = []
    for change in getattr(s.ctx, "changes", None) or []:
        now, then = float(change["now"]), float(change["then"])
        went = "tăng" if now > then else "giảm" if now < then else "không đổi"
        base = (
            "cùng kỳ năm trước" if change["compare_to"] == "same_period_last_year" else "kỳ trước"
        )
        lines.append(f"{change['name']} kỳ {change['period']} so với {base}: {went}")
    return "\n".join(lines)


def _holds_figures(ds: Dataset) -> bool:
    """Whether a dataset holds a figure at all: a sum over no rows is one row of NULL ("Số cuộc
    gọi tổng đài" read for 12/2013, where the call centre has May 2014 only)."""
    found = _measure(ds) if ds.rows else None
    return found is not None and any(number(r[found[0]]) is not None for r in ds.rows)


def _read_nothing(s: State) -> bool:
    """The turn read the data, no reading holds a figure, and the answer shows none."""
    assert s.ctx is not None
    fetched = [d for d in s.ctx.ws.datasets.values() if d.tool in FETCHING]
    return (
        bool(fetched)
        and not any(_holds_figures(d) for d in fetched)
        and all(f.get("value") is None for f in _figures(s))
    )


def _drop_empty_shown(s: State) -> None:
    """A table, chart or KPI of a reading that holds no figure, beside readings that do, is not
    the answer: "Số cuộc gọi tổng đài tháng 5/2014" read 12/2013 first (NULL) then May 2014
    (43.349), and the answer showed the first, "—" (18/11)."""
    assert s.ctx is not None
    datasets = s.ctx.ws.datasets
    if not any(_holds_figures(d) for d in datasets.values() if d.tool in FETCHING):
        return
    s.composition = [
        blk
        for blk in s.composition
        if blk["type"] not in _DATA_BLOCKS
        or (ds := datasets.get(_shown_dataset(blk))) is None
        or _holds_figures(ds)
    ]


def _shown_dataset(block: dict[str, Any]) -> str:
    """The dataset a table or chart shows; a KPI names it on each of its items."""
    return block.get("dataset") or next(
        (it.get("dataset") or "" for it in block.get("items") or [] if isinstance(it, dict)), ""
    )


def _measure(ds: Dataset) -> tuple[int, list[int]] | None:
    """The column a dataset measures (the aggregate is written last, as _figures reads it) and
    the columns naming its rows."""
    numeric = [
        i
        for i in range(len(ds.columns))
        if ds.rows and all(number(r[i]) is not None for r in ds.rows if r[i] is not None)
    ]
    if not numeric:
        return None
    measure = numeric[-1]
    if (pair := compared(ds)) is not None:
        # A comparison: this period, not the period compared, which is written last.
        measure = pair[0]
    return measure, [i for i in range(len(ds.columns)) if i not in numeric]


def _numbers_read(ws: Workspace, last: Dataset) -> list[b.KpiDraft]:
    """What the turn's one-number results answer, when the writer showed none: the ratio a step
    computed of two metrics, else the metric read last for each of its periods. The last reading
    alone was the whole's revenue for "chiếm bao nhiêu phần trăm tổng doanh thu", and one year of
    "2012 so với 2011" (DS-AW eval, 03-04/12/2026)."""
    if b.one_value(last) is None:
        return []
    computed = next(
        (
            d
            for d in reversed(list(ws.datasets.values()))
            if d.tool == "analyze" and not d.inference
        ),
        None,
    )
    found = b.one_value(computed) if computed is not None else None
    if (
        computed is not None
        and found is not None
        and not b.is_change(found[1], b.period_changes(ws))
    ):
        return [b.KpiDraft(label=computed.title, dataset=computed.id, column=found[0])]
    metric = (last.reading or {}).get("metric")
    by_period: dict[str, tuple[Dataset, str]] = {}
    for d in ws.datasets.values():
        reading, one = d.reading or {}, b.one_value(d)
        if metric and one and reading.get("metric") == metric and reading.get("period"):
            # A period's filed figure beside its current one (BR-39) is a figure of its own: keyed
            # by the period alone, the filed one stood in for the current one (C4).
            filed = ", số đã nộp" if reading.get("filed") else ""
            by_period[f"{reading['period']}{filed}"] = (d, one[0])
    if len(by_period) < 2:
        return []
    return [
        b.KpiDraft(label=f"{column} {period}", dataset=d.id, column=column)
        for period, (d, column) in by_period.items()
    ]


def _data_block(s: State, block_id: str) -> dict[str, Any] | None:
    """The last dataset the turn read of the metric the question names, else the last it read,
    shown: a KPI for one number, else its table. The last alone was the calls read beside "Tỷ lệ
    sự cố trên 100 cuộc gọi", shown as its answer (DS-AW eval, 07/12/2026)."""
    assert s.ctx is not None
    ws = s.ctx.ws
    read = [d for d in ws.datasets.values() if d.tool in FETCHING and _holds_figures(d)]
    named = {d.id for d in b.named_readings(ws, s.ctx.question)}
    ds = next(
        (d for d in reversed(read) if d.id in named),
        read[-1] if read else None,
    )
    if ds is None or (found := _measure(ds)) is None:
        return None
    measure, names = found
    column = ds.columns[measure]
    kpis = _numbers_read(ws, ds)
    draft = (
        b.BlockDraft(type="kpi", kpis=kpis)
        if kpis
        else b.BlockDraft(type="kpi", kpis=[b.KpiDraft(label=column, dataset=ds.id, column=column)])
        if len(ds.rows) == 1 and not names and compared(ds) is None
        # A comparison shows both periods: a KPI of one row said this year alone (18/11).
        else b.BlockDraft(type="table", dataset=ds.id)
    )
    try:
        return b.materialize(draft, ws, block_id)
    except b.BlockError:
        return None
