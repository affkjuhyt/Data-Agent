"""A scheduled report's conclusion (UC-08-03, AC-08-03-01): what changed, why, what to decide.

Written by the server from the report's own figures, not by a model. As decided on 13/12/2026, a
report states no cause, so "why" names where the difference comes from.
* Điều gì đổi: the tiles whose figures differ from the previous run's, each with its widest move.
* Vì sao: the members contributing most to those differences, by how much. A member is a row's
  labels, for example a branch. This is not a cause; finding one is an investigation's job.
* Cần quyết gì: the pre-send checks that failed and the alerts of the Data Space still open.

Each permission group's figures are kept beside its own rendering in the store
(`report-runs/<run>/<group>.figures.json`), and its next run compares with them. A group never
reads another group's numbers, and the run row (read by the owner) holds none.
"""

from __future__ import annotations

import decimal
import json
import logging
import uuid
from collections.abc import Sequence
from typing import Any, Protocol

from sqlalchemy import func, select

from libs import language
from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import monitor
from services.worker_agent import storage

logger = logging.getLogger(__name__)

ROLE = "svc_monitor"
BUCKET = "da-results"
SENT = ("sent", "partially_sent")
TOP = 3
WHOLE = "tổng"


class Tile(Protocol):
    title: str
    columns: list[str]
    rows: list[list[Any]]
    ok: bool


Figures = dict[str, dict[str, str]]


def _number(value: Any) -> decimal.Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return decimal.Decimal(str(value))
    except decimal.InvalidOperation:
        return None


def tile_figures(tiles: Sequence[Tile]) -> Figures:
    """Each tile's figure per member: the last column whose every cell is a number, labelled by
    the row's other cells."""
    out: Figures = {}
    for tile in tiles:
        if not tile.ok or not tile.columns or not tile.rows:
            continue
        numeric = [
            i
            for i in range(len(tile.columns))
            if all(_number(row[i]) is not None for row in tile.rows if row[i] is not None)
            and any(row[i] is not None for row in tile.rows)
        ]
        if not numeric:
            continue
        measure = numeric[-1]
        members: dict[str, str] = {}
        for row in tile.rows:
            value = _number(row[measure])
            if value is None:
                continue
            label = " / ".join(
                str(cell) for i, cell in enumerate(row) if i != measure and cell is not None
            )
            members[label or WHOLE] = str(value)
        out[tile.title] = members
    return out


def _said(value: decimal.Decimal) -> str:
    places = 0 if value == value.to_integral() else 2
    return language.number(value, places, "vi-VN")


def _signed(value: decimal.Decimal) -> str:
    return ("+" if value > 0 else "-") + _said(abs(value))


def conclusion(now: Figures, before: Figures | None, decide: Sequence[str]) -> list[str]:
    """The three lines, each starting with its question."""
    moves: list[tuple[decimal.Decimal, str, str, decimal.Decimal, decimal.Decimal]] = []
    changed: list[str] = []
    if before:
        for title, members in now.items():
            earlier = before.get(title)
            if not earlier:
                continue
            tile_moves = []
            for member, raw in members.items():
                was = _number(earlier.get(member))
                value = _number(raw)
                if was is None or value is None or was == value:
                    continue
                tile_moves.append((value - was, title, member, was, value))
            if tile_moves:
                widest = max(tile_moves, key=lambda m: abs(m[0]))
                changed.append(
                    f"{title} ({len(tile_moves)}/{len(members)} dòng đổi, lớn nhất"
                    f" {widest[2]}: {_said(widest[3])} → {_said(widest[4])})"
                )
                moves += tile_moves
    if before is None:
        what = "Điều gì đổi: đây là kỳ đầu tiên của báo cáo, chưa có kỳ trước để so."
    elif changed:
        what = "Điều gì đổi: " + "; ".join(changed) + "."
    else:
        what = "Điều gì đổi: không mục nào khác kỳ trước."
    if moves:
        top = sorted(moves, key=lambda m: abs(m[0]), reverse=True)[:TOP]
        why = (
            "Vì sao: chênh lệch đến nhiều nhất từ "
            + ", ".join(f"{member} ({_signed(delta)})" for delta, _, member, _, _ in top)
            + "; nguyên nhân cần mở điều tra để xác định."
        )
    else:
        why = "Vì sao: không có chênh lệch cần giải thích."
    act = (
        "Cần quyết gì: " + "; ".join(decide) + "."
        if decide
        else "Cần quyết gì: không có việc cần quyết từ báo cáo này."
    )
    return [what, why, act]


def _key(run_id: uuid.UUID, group: str) -> str:
    return f"report-runs/{run_id}/{group}.figures.json"


async def previous(
    org_id: uuid.UUID, schedule_id: uuid.UUID, run_id: uuid.UUID, group: str
) -> Figures | None:
    """The group's figures in the last run of the schedule that was sent, if it kept any."""
    async with scoped_session(ROLE, org_id) as session:
        last = await session.scalar(
            select(monitor.ReportRun.id)
            .where(
                monitor.ReportRun.report_schedule_id == schedule_id,
                monitor.ReportRun.id != run_id,
                monitor.ReportRun.status.in_(SENT),
                monitor.ReportRun.kind == "report",
            )
            .order_by(monitor.ReportRun.created_at.desc())
            .limit(1)
        )
    if last is None:
        return None
    try:
        body = await storage.store().get(BUCKET, _key(last, group))
    except storage.StoreUnavailable as exc:
        logger.warning("worker-agent | report %s: previous figures unread: %s", run_id, exc)
        return None
    if body is None:
        return None
    found = json.loads(body)
    return found if isinstance(found, dict) else None


async def keep(run_id: uuid.UUID, group: str, figures: Figures) -> None:
    try:
        await storage.store().put(
            BUCKET, _key(run_id, group), json.dumps(figures).encode(), "application/json"
        )
    except storage.StoreUnavailable as exc:
        logger.warning("worker-agent | report %s: figures not kept: %s", run_id, exc)


async def open_alerts(org_id: uuid.UUID, space_id: uuid.UUID) -> int:
    async with scoped_session(ROLE, org_id) as session:
        return int(
            await session.scalar(
                select(func.count())
                .select_from(monitor.Alert)
                .join(monitor.Monitor, monitor.Monitor.id == monitor.Alert.monitor_id)
                .where(
                    monitor.Monitor.data_space_id == space_id,
                    monitor.Alert.status.in_(("open", "ack", "assigned")),
                )
            )
            or 0
        )
