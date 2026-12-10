"""Deterministic VERIFY before PRESENT (OP-5 / AGC-11).

Compose must not invent figures when nothing was fetched, named members were dropped, every
measure is empty, or tables are out of time. A gate the replanner cannot pass ends the turn with
the agent's own refusal and the hit's code; no other path answers instead (25/11/2026). A quantity the catalogue does not name is
exploratory SQL, not a gate. Column mismatches on kpi/chart/table drafts are also a gate
(output contract: right calc, wrong column → replan or hand over, not a silent full-table
fallback).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from services.worker_agent.agentic import blocks as b
from services.worker_agent.agentic.workspace import Workspace, compared, number

FIGURE_BLOCKS = frozenset({"kpi", "chart", "table"})


@dataclass(frozen=True)
class GateHit:
    target: str
    detail: dict[str, Any]
    feedback: str
    # The refusal the turn ends with when the replanner could not pass the gate
    # (libs/contracts/v1/errors.ErrorCode): the agent says why, no other path answers instead.
    code: str = "INSUFFICIENT_EVIDENCE"


# Tools whose datasets list names (a dimension's members, the space's tables): they hold no
# measure by nature, so they say nothing of whether the figures read are empty.
LISTING_TOOLS = frozenset({"list_members", "describe_space"})


def no_figure(ws: Workspace) -> bool:
    """True when datasets came back but none holds a measure other than zero or empty. A turn
    that only listed names (LISTING_TOOLS) has no measure to be empty."""
    measures: list[float | None] = []
    read = [d for d in ws.datasets.values() if d.tool not in LISTING_TOOLS]
    for d in read:
        numeric = [
            i
            for i in range(len(d.columns))
            if d.rows and all(number(r[i]) is not None for r in d.rows if r[i] is not None)
        ]
        if numeric:
            # A comparison is read by the period asked: with nothing in the period compared, its
            # last column is empty and a figure that was read counted as none.
            pair = compared(d)
            measure = pair[0] if pair is not None else numeric[-1]
            measures += [number(r[measure]) for r in d.rows]
    return bool(read) and all(m in (None, 0) for m in measures)


def empty_base(ws: Workspace) -> GateHit | None:
    """A comparison with nothing in the period compared, while no other reading fills it: "tháng
    7/2011 so với tháng 3/2011" was read against June, which has no data, and answered that March
    has none (DS-AW eval, 04/12/2026). The planner knows whether that period was the one asked."""
    readings = [(d, pair) for d in ws.datasets.values() if d.rows and (pair := compared(d))]
    if not readings or len(readings) < len([d for d in ws.datasets.values() if d.reading]):
        return None
    if any(number(r[pair[1]]) is not None for d, pair in readings for r in d.rows):
        return None
    periods = [str((d.reading or {}).get("base_period") or "so sánh") for d, _ in readings]
    said = ", ".join(dict.fromkeys(periods))
    return GateHit(
        target=f"Kỳ so sánh {said} không có số liệu",
        detail={"base_period": periods},
        feedback=(
            f"kỳ so sánh đã đọc ({said}) không có số liệu. Câu hỏi so với một kỳ khác: đọc lại chỉ"
            " số với compare_period là đúng kỳ câu hỏi nêu, compare_to null. Đúng là kỳ đó: giữ"
            " nguyên các bước đã xong, không thêm bước"
        ),
        code="NO_DATA_FOR_PERIOD",
    )


def draft_column_errors(drafts: list[b.BlockDraft], ws: Workspace) -> list[str]:
    """Reasons figure drafts name columns (or datasets) the workspace does not hold."""
    errors: list[str] = []
    for d in drafts:
        if d.type not in FIGURE_BLOCKS:
            continue
        try:
            b.materialize(d, ws, "contract")
        except b.BlockError as exc:
            errors.append(f"{d.type}: {exc}")
    return errors


def before_write(
    *,
    mode: str,
    ws: Workspace,
    dropped_members: list[str],
    unnamed: list[str],
    out_of_time: list[str],
    plan_steps: list[dict[str, Any]] | None = None,
    denied: bool = False,
) -> GateHit | None:
    """First failing check before the reporter writes. None means PRESENT may proceed.

    `unnamed` stays on the signature because compose still passes the quantity words. Those
    words no longer stop the answer: an uncatalogued quantity is explore_sql.
    """
    if out_of_time:
        return GateHit(
            # Out of date (BR-178) or held back by its quality rules (DF-08): refused, naming
            # which tables.
            target=f"Dữ liệu {', '.join(out_of_time)} chưa dùng được (quá hạn cập nhật hoặc bị"
            " chặn vì chất lượng).",
            detail={"out_of_time": out_of_time},
            feedback="",  # BR-178: refused immediately, no replan
            code="STALE_SOURCE",
        )
    nothing = not ws.citations and not any(d.rows for d in ws.datasets.values())
    if mode == "analyze" and nothing and denied:
        # AC-01-01-04: nothing was read because the asker may not read it. Said as such, naming
        # no table or column, and not replanned: another way to the same data is not looked for
        # (invariant 13).
        return GateHit(
            target="Bạn không có quyền xem dữ liệu này.",
            detail={},
            feedback="",
            code="ACCESS_DENIED",
        )
    if mode == "analyze" and nothing:
        return GateHit(
            target="Chưa lấy được số liệu",
            detail={"steps": plan_steps or []},
            feedback=(
                "chưa bước nào lấy được số liệu; xem lại mã chỉ số, chiều, kỳ (data_coverage), hoặc"
                " dùng explore_sql"
            ),
        )
    if dropped_members:
        joined = ", ".join(dropped_members)
        return GateHit(
            target=f"Chưa lọc theo {joined}",
            detail={"dropped": dropped_members},
            feedback=(
                f"câu hỏi nêu {joined} mà chưa dataset nào lọc hay chia theo đó; tìm giá"
                " trị bằng search_values rồi truy vấn lại có lọc"
            ),
            code="UNRESOLVED_ENTITY",
        )
    if mode == "analyze" and no_figure(ws):
        return GateHit(
            target="Không có số liệu cho kỳ hoặc bộ lọc được hỏi",
            detail={"datasets": list(ws.datasets)},
            feedback=(
                "mọi số liệu lấy được đều rỗng hoặc bằng 0 cho kỳ hoặc bộ lọc được hỏi; xem lại"
                " bộ lọc và kỳ (ngày cuối loại trừ), gọi data_coverage để biết kỳ có dữ liệu; kỳ"
                " được hỏi không có dữ liệu thì không đọc kỳ khác thay thế mà hỏi lại người hỏi"
                " (mode ask) với các kỳ có dữ liệu gần nhất"
            ),
            code="NO_DATA_FOR_PERIOD",
        )
    return None


def after_drafts(
    *,
    mode: str,
    drafts: list[b.BlockDraft],
    made: int,
    ws: Workspace,
) -> GateHit | None:
    """When every figure draft fails the column contract, stop instead of inventing a layout."""
    if mode != "analyze" or made > 0 or not drafts:
        return None
    errors = draft_column_errors(drafts, ws)
    if not errors:
        return None
    return GateHit(
        target="Khối số liệu không khớp cột của dataset",
        detail={"errors": errors[:8]},
        feedback=(
            "các khối kpi/chart/table trỏ dataset hoặc cột không có trong kết quả đã lấy;"
            " chọn đúng id dataset và tên cột từ <datasets>, hoặc lấy lại đúng cột"
        ),
        code="CONTRACT_MISMATCH",
    )
