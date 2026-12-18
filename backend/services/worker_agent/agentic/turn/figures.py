"""Caveats, conflicts and the figures an answer shows."""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Mapping
from typing import Any

from services.worker_agent.agentic import (
    answer_conflicts,
    reconciled,
    verify,
)
from services.worker_agent.agentic import blocks as b
from services.worker_agent.agentic.tools import ToolContext
from services.worker_agent.agentic.tools import query as query_tool
from services.worker_agent.agentic.turn.state import State
from services.worker_agent.agentic.workspace import (
    TRUST_LABEL,
    Dataset,
    compared,
    number,
)

logger = logging.getLogger(__name__)


FETCHING = frozenset(
    {
        "query_metric",
        "run_verified_query",
        "explore_sql",
        "search_documents",
        "forecast_metric",
        "count_documents",
        "sum_document_tables",
    }
)


def _append_caveats(s: State) -> None:
    assert s.ctx is not None
    ws = s.ctx.ws
    items = []
    used = {blk.get("dataset") for blk in s.composition} | {
        it.get("dataset")
        for blk in s.composition
        for it in blk.get("items", [])
        if isinstance(it, dict)
    }
    for ds in ws.datasets.values():
        if ds.id in used and ds.consensus is not None:
            # How many ways of writing the SQL agreed: the exploratory label says it.
            agreeing, written = ds.consensus
            items.append(
                f"{ds.title}: {TRUST_LABEL[ds.trust]}; {agreeing}/{written} cách viết cho cùng"
                " kết quả."
                + (
                    ""
                    if ds.agreement_clear
                    else " Nên kiểm lại trước khi dùng: các cách viết" " chưa đồng thuận rõ."
                )
            )
        elif ds.id in used and ds.tool == "group_by_meaning":
            # DA-02: the groups are a model's reading of names; the answer always says so.
            mapping = ws.get(str((ds.reading or {}).get("mapping") or ds.id))
            items.append(
                f"{ds.title}: nhóm do mô hình xếp theo nghĩa của tên (Khám phá), số do máy cộng"
                + (f"; giá trị nào vào nhóm nào xem ở “{mapping.title}”." if mapping else ".")
            )
        elif ds.id in used and ds.tool == "match_by_meaning":
            # DA-08: rows of two tables put side by side on pairs; a pair a steward approved is
            # no model's, so the model is named only when it made some.
            mapping = ws.get(str((ds.reading or {}).get("mapping") or ds.id))
            by_model = mapping is not None and any(r[-1] == "mô hình" for r in mapping.rows)
            items.append(
                f"{ds.title}: hai bảng nối theo cặp tên"
                + (
                    ", phần không trùng chữ do mô hình ghép theo nghĩa (Khám phá)"
                    if by_model
                    else " trùng chữ hoặc đã được duyệt"
                )
                + (f"; các cặp ở “{mapping.title}”." if mapping else ".")
            )
        elif used and ds.tool == "filter_by_meaning" and (ds.reading or {}).get("keep"):
            # DA-07: once the model picked the members, every figure read on them stands on that
            # pick, also a certified metric read again with them as filters; said once, by the
            # list of what was kept.
            reading = ds.reading or {}
            items.append(
                f"Các {reading.get('column')} thuộc “{reading.get('keep')}” do mô hình chọn theo"
                f" nghĩa của tên (Khám phá); danh sách ở “{ds.title}”."
            )
        elif ds.id in used and ds.tool == "forecast_metric":
            reading = ds.reading or {}
            algo = reading.get("algorithm") or "chưa rõ"
            cutoff = reading.get("cutoff_at") or "?"
            if reading.get("scenario_notice"):
                # A what-if: conditional, not causal (BR-173), in the studio's own words.
                items.append(f"{ds.title}: {reading['scenario_notice']}")
            else:
                items.append(
                    f"{ds.title}: dự báo thăm dò (mean + khoảng 80%/95%), không phải chỉ số "
                    f"chuẩn; mô hình {algo}; cắt dữ liệu tại {cutoff}."
                )
        elif ds.id in used and ds.trust not in ("certified", "verified"):
            items.append(f"{ds.title}: {TRUST_LABEL[ds.trust]}.")
        if ds.id in used and ds.coverage:
            items.append(f"{ds.title}: {ds.coverage}")
        if ds.id in used and ds.truncated:
            items.append(f"{ds.title}: kết quả bị cắt bớt, chỉ hiển thị một phần.")
    items += s.signals.caveats
    items += s.notes
    # Sentences the number check dropped are not said here: they were the draft's, the reader
    # never saw them, and the count stays in number_check and on the write_answer step.
    # A failed step is said only when it was to fetch data and nothing fetched with that tool
    # afterwards: a computation that failed, or a query a later one replaced, is on the timeline
    # and casts no doubt on figures that were all traced.
    steps = s.plan.steps if s.plan else []
    fetched = {st.tool for st in steps if st.status == "done"}
    failed = [
        st
        for st in steps
        if st.status == "failed" and st.tool in FETCHING and st.tool not in fetched
    ]
    if failed:
        items.append(
            f"{len(failed)} bước không thành công: "
            + "; ".join(st.instruction for st in failed)[:300]
        )
    if items:
        s.composition.append(
            {
                "type": "caveats",
                "id": f"b{len(s.composition) + 1}",
                "composed": True,
                "items": list(dict.fromkeys(items)),
            }
        )


# ---------------------------------------------------------------- persist


async def _record_conflict(s: State, ctx: ToolContext, answer_id: uuid.UUID) -> None:
    """The conflict the turn's comparison found, recorded with the answer (answer_conflicts.py).
    A failure to record it never takes the answer back."""
    found = s.reconciliation
    waiting = reconciled.waiting(ctx) if s.lost else None
    if found is None and waiting is None:
        return
    document = found.document if found is not None else waiting
    doc_ds = ctx.ws.get(document.figure_id) if document is not None else None
    cell = (doc_ds.cell or {}) if doc_ds is not None else {}
    data_ds = ctx.ws.get(found.data.figure_id.partition(":")[0]) if found is not None else None
    runs = data_ds.query_run_ids if data_ds is not None else []
    data_ref = next((u for raw in runs if (u := _as_uuid(raw)) is not None), None)
    try:
        await answer_conflicts.record(
            ctx.org_id,
            ctx.space_id,
            ctx.user_id,
            answer_id,
            found=found,
            data_ref=data_ref,
            document_ref=_as_uuid(cell.get("document_id")),
            waiting=waiting,
            lost="; ".join(s.lost) or None,
            run_ids=[u for raw in runs if (u := _as_uuid(raw)) is not None],
            purpose=getattr(ctx, "purpose", None),
        )
    except Exception:
        logger.exception("question %s: its conflict was not recorded", s.question_id)


def _as_uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value is not None else None
    except ValueError:
        return None


def _scope_noted(s: State, figures: list[dict[str, Any]], note: str) -> None:
    """An answer outside a data product says so: on each figure, so the label goes where the
    number goes (sessions, reports, bulletins), and among the answer's caveats (AC-07-13-07)."""
    for figure in figures:
        figure["scope_note"] = note
    for blk in s.composition:
        if isinstance(blk, dict) and blk.get("type") == "caveats":
            blk["items"] = list(dict.fromkeys([note, *blk.get("items", [])]))
            return
    s.composition.append(
        {"type": "caveats", "id": f"b{len(s.composition) + 1}", "composed": True, "items": [note]}
    )


# Figures kept from a table or chart when the answer has no KPI: the receipt and the eval read
# them; the rest stays in the query run.
MAX_SHOWN_FIGURES = 50


def _figure(
    key: str,
    label: str,
    value: float | None,
    unit: str | None,
    trust_label: str | None,
    runs: list[str],
    dimensions: dict[str, Any],
    origin: Mapping[str, Any] | None = None,
    version: str | None = None,
) -> dict[str, Any]:
    figure: dict[str, Any] = {
        "key": key,
        "label": label,
        "value": None if value is None else format(value, "f"),
        "unit": unit,
        "decimals": verify._decimals(value) if value is not None else 0,
        "dimensions": dimensions,
        "trust": trust_label,
        "display_state": "shown",
        "query_run_id": runs[0] if runs else None,
        "source": {"query_run_id": runs[0] if runs else None},
    }
    if version is not None:
        # The metric version the figure was compiled from: an export states its definition.
        figure["metric_version_id"] = version
    forecast = (origin or {}).get("forecast")
    if isinstance(forecast, Mapping):
        # AL-16: a forecast figure is exploratory and flagged, traced to its model version, not to
        # a query run.
        figure["flags"] = list(b.FORECAST_FLAGS)
        figure["model_version_id"] = forecast.get("model_version_id")
        figure["source"] = {"kind": "forecast", **forecast}
    return figure


# AL-16: a forecast's figures are its mean and the bounds of its 95% interval, each its own figure.
FORECAST_FIGURES = ("mean", "lo95", "hi95")


def _version_of(s: State, shown: Mapping[str, Any]) -> str | None:
    """The one metric version a block or KPI's dataset was read at, if it was read at one."""
    ws = s.ctx.ws if s.ctx is not None else None
    ds = ws.datasets.get(str(shown.get("dataset") or "")) if ws is not None else None
    versions = getattr(ds, "metric_version_ids", None) or []
    return str(versions[0]) if len(versions) == 1 else None


def _block_dataset(s: State, blk: Mapping[str, Any]) -> Dataset | None:
    ws = getattr(s.ctx, "ws", None)
    return ws.datasets.get(str(blk.get("dataset") or "")) if ws is not None else None


def _pair_shown(s: State, blk: Mapping[str, Any]) -> tuple[str, str] | None:
    """The columns of the period asked and of the one compared, when a block shows a comparison."""
    ds = _block_dataset(s, blk)
    found = compared(ds) if ds is not None else None
    return None if ds is None or found is None else (ds.columns[found[0]], ds.columns[found[1]])


def _unit_shown(s: State, blk: Mapping[str, Any], column: str) -> str | None:
    ds = _block_dataset(s, blk)
    return ds.unit_of(column) if ds is not None else blk.get("unit")


def _figures(s: State) -> list[dict[str, Any]]:
    """The answer's figures, each traced to its query runs (the receipt, the trust label and the
    eval read them): its KPIs, unless they only pick rows out of the breakdown it shows; else the
    measure of the first table or chart it shows (_shown_figures)."""
    out = []
    for blk in s.composition:
        if blk["type"] != "kpi":
            continue
        for i, it in enumerate(blk["items"]):
            out.append(
                _figure(
                    f"{blk['id']}-{i}",
                    it["label"],
                    it.get("value"),
                    it.get("unit"),
                    it.get("trust_label"),
                    it.get("query_run_ids") or [],
                    {},
                    it,
                    _version_of(s, it),
                )
            )
    shown = _shown_figures(s)
    if out and not _highlights(out, shown):
        return out
    return shown


# A question that asks for a part of a total: its share column is the answer, not a column beside it.
_SHARE_ASKED = re.compile(r"tỷ trọng|tỉ trọng|cơ cấu|chiếm|phần trăm|%|\bshare\b", re.IGNORECASE)


def _share_asked(s: State) -> bool:
    return bool(_SHARE_ASKED.search(str(getattr(s.ctx, "question", "") or "")))


def _analysis_column(column: str) -> bool:
    """A share an analysis adds beside the measure ("Tỷ trọng", explain_change's "Tỷ trọng đóng
    góp (%)"): "Vì sao doanh thu tháng 3 khác tháng 2" was scored on the contributions' shares
    (re5, 10/12/2026). A running sum is not one: it is asked for ("luỹ kế theo quý"), and taken
    out it left "Doanh thu đại lý luỹ kế theo quý năm 2012" scored on the quarters (re6)."""
    return column == query_tool.SHARE_COLUMN or column.startswith("Tỷ trọng")


def _highlights(kpis: list[dict[str, Any]], shown: list[dict[str, Any]]) -> bool:
    """Whether the KPIs are a few rows picked out of the breakdown the answer shows (its first and
    last month, its largest): "Số chuyến taxi vàng theo tháng trong quý 1/2024" showed the three
    months and two KPIs, and its figures were the two (re5, 10/12/2026)."""
    if len(shown) <= len(kpis):
        return False
    values = [float(f["value"]) for f in shown if f.get("value") is not None]
    return all(
        k.get("value") is not None
        and any(abs(float(k["value"]) - v) <= 1e-9 * max(1.0, abs(v)) for v in values)
        for k in kpis
    )


def _shown_figures(s: State) -> list[dict[str, Any]]:
    """The measure of the first table or chart the answer shows, row by row in the order shown,
    with the row's other cells as the figure's dimensions."""
    out: list[dict[str, Any]] = []
    for blk in s.composition:
        if blk["type"] == "chart":
            spec = blk["spec"]
            rows = spec["data"]
            measures = [y for y in spec["y_keys"] if _share_asked(s) or not _analysis_column(y)]
            measure = (measures or spec["y_keys"])[0]
            # Two periods are drawn the earlier first; the figure is the period asked's.
            if (pair := _pair_shown(s, blk)) is not None and pair[0] in spec["y_keys"]:
                measure = pair[0]
        elif blk["type"] == "table":
            rows = blk["rows"]
            numeric = [
                c
                for c in blk["columns"]
                if rows and all(number(r.get(c)) is not None for r in rows if r.get(c) is not None)
            ]
            if not numeric:
                continue
            # The aggregate is written last (a year or a code may be a number too); in a
            # comparison the last is the period compared, so this period is read first and, for
            # one row, both are the figures ("Doanh thu Internet năm 2013 so với cùng kỳ năm
            # trước" gave only last year's, 18/11).
            # A share or running sum beside the metric is not the figure: "Lãi gộp đại lý theo
            # loại đại lý" was scored on its shares, the metric's values read as dimensions
            # (re5, 10/12/2026).
            measures = [c for c in numeric if _share_asked(s) or not _analysis_column(c)]
            measure = (measures or numeric)[-1]
            pair = _pair_shown(s, blk)
            if pair is not None and pair[0] in numeric:
                measure = pair[0]
                if len(rows) == 1 and pair[1] in numeric:
                    return [
                        _figure(
                            f"{blk['id']}-{i}",
                            col,
                            number(rows[0].get(col)),
                            _unit_shown(s, blk, col),
                            blk.get("trust_label"),
                            blk.get("query_run_ids") or [],
                            {},
                            version=_version_of(s, blk),
                        )
                        for i, col in enumerate(pair)
                    ]
        else:
            continue
        # A forecast's last column is its upper bound, not what it forecasts.
        shown = (
            [c for c in FORECAST_FIGURES if rows and c in rows[0]]
            if blk.get("forecast")
            else [measure]
        ) or [measure]
        for i, row in enumerate(rows[:MAX_SHOWN_FIGURES]):
            for j, column in enumerate(shown):
                out.append(
                    _figure(
                        f"{blk['id']}-{i}" if j == 0 else f"{blk['id']}-{i}-{column}",
                        column,
                        number(row.get(column)),
                        _unit_shown(s, blk, column),
                        blk.get("trust_label"),
                        blk.get("query_run_ids") or [],
                        {k: v for k, v in row.items() if k not in shown},
                        blk,
                        _version_of(s, blk),
                    )
                )
        return out
    return out


def _consensus(s: State) -> tuple[int, int] | None:
    """The agreement of the model-written SQL the answer shows, for its confidence meter (R1-14);
    the weakest when it shows several."""
    assert s.ctx is not None
    used = {blk.get("dataset") for blk in s.composition} | {
        it.get("dataset")
        for blk in s.composition
        for it in blk.get("items", [])
        if isinstance(it, dict)
    }
    votes = [
        d.consensus for d in s.ctx.ws.datasets.values() if d.id in used and d.consensus is not None
    ]
    return min(votes, key=lambda v: v[0] / v[1] if v[1] else 0) if votes else None


def _text(s: State) -> str:
    parts = [blk["content"] for blk in s.composition if blk["type"] == "markdown"]
    return "\n\n".join(parts) or s.headline or (s.refused or "")
