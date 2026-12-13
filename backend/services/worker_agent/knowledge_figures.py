"""The value of a knowledge page's placeholder ({{metric:code|period=…|<dimension>=…}}, BR-162),
computed the way any figure is: the certified metric version compiled by the semantic compiler
and run in place as the person reading, under their row, column and mask policies.

A page never stores a number; the knowledge lint (knowledge_lint.py) reads the figures a claim's
condition names, and the composer (knowledge_composer.py) checks a placeholder still binds.

`params` holds `period` and dimension filters by dimension code. A period is `latest` (the last
month with a figure), `YYYY`, `YYYY-Qn`, `YYYY-MM`, `YYYY-Www` (ISO week) or `YYYY-MM-DD`. An
aggregate binding ({{agg:…}}, a consolidated dataset's table) is not computed here: its value is
None, and whatever reads it treats the figure as unknown, never as zero.
"""

from __future__ import annotations

import datetime
import decimal
import re
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from libs.dataagent_db import scoped_session, space_schema
from libs.dataagent_db.models import catalog
from services.worker_agent import questions
from services.worker_agent.query.executor import run_query
from services.worker_agent.query.scope import can_ask_data_space
from services.worker_agent.semantic import compiler as c
from services.worker_agent.semantic.loader import SpaceLayer, load

ROLE = "svc_qa"
LATEST = "latest"
_QUARTER = re.compile(r"^(\d{4})-Q([1-4])$")
_WEEK = re.compile(r"^(\d{4})-W(\d{2})$")


@dataclass(frozen=True)
class Binding:
    token: str
    metric_code: str | None
    params: Mapping[str, Any]


@dataclass
class Value:
    value: decimal.Decimal | None
    query_run_id: uuid.UUID | None = None
    # Why there is no value: the metric is gone, the period has no figure, the query failed.
    missing: str | None = None


def period_of(raw: str) -> c.Period | None:
    """A placeholder's period as the compiler's [start, end); None for `latest`."""
    text = raw.strip()
    if text == LATEST:
        return None
    if m := _QUARTER.match(text):
        year, quarter = int(m[1]), int(m[2])
        start = datetime.date(year, 3 * quarter - 2, 1)
        end = (
            datetime.date(year + 1, 1, 1)
            if quarter == 4
            else datetime.date(year, start.month + 3, 1)
        )
        return c.Period(start, end)
    if m := _WEEK.match(text):
        start = datetime.date.fromisocalendar(int(m[1]), int(m[2]), 1)
        return c.Period(start, start + datetime.timedelta(days=7))
    if re.fullmatch(r"\d{4}", text):
        year = int(text)
        return c.Period(datetime.date(year, 1, 1), datetime.date(year + 1, 1, 1))
    if re.fullmatch(r"\d{4}-\d{2}", text):
        start = datetime.date.fromisoformat(f"{text}-01")
        end = (start + datetime.timedelta(days=32)).replace(day=1)
        return c.Period(start, end)
    day = datetime.date.fromisoformat(text)
    return c.Period(day, day + datetime.timedelta(days=1))


def _number(value: Any) -> decimal.Decimal | None:
    try:
        return None if value is None else decimal.Decimal(str(value))
    except decimal.InvalidOperation:
        return None


def _version(layer: SpaceLayer, code: str) -> c.MetricVersion | None:
    # Tokens are lower case (the CHECK on knowledge_figure.token); metric codes are not.
    for version in layer.versions.values():
        if version.metric_code.lower() == code.lower():
            return version
    return None


async def values(
    org_id: uuid.UUID,
    space_id: uuid.UUID,
    reader: uuid.UUID,
    bindings: Iterable[Binding],
) -> dict[str, Value]:
    """Each binding's value, by token, read as `reader` in the Data Space."""
    out: dict[str, Value] = {}
    planned: list[tuple[Binding, c.Compiled, catalog.Source, uuid.UUID, bool]] = []
    async with scoped_session(ROLE, org_id, reader) as session:
        if not await can_ask_data_space(session, data_space_id=space_id, principal_id=reader):
            return {
                b.token: Value(None, missing="người đọc không hỏi được Data Space")
                for b in bindings
            }
        layer = await load(session, space_id)
        for binding in bindings:
            if binding.metric_code is None:
                out[binding.token] = Value(None, missing="chỗ giữ số không gắn chỉ số")
                continue
            version = _version(layer, binding.metric_code)
            if version is None:
                out[binding.token] = Value(None, missing="chỉ số không còn phiên bản hiệu lực")
                continue
            params = dict(binding.params)
            try:
                period_text = str(params.pop("period", LATEST))
                period = period_of(period_text)
                filters = {str(k): [str(v)] for k, v in params.items()}
                latest = period is None
                group_by: list[str] = []
                grain = None
                if latest:
                    time_dim = c.time_dimension_of(version, layer.layer)
                    if time_dim is None:
                        raise c.CompileError("NO_DATA_FOR_PERIOD", "no time dimension")
                    group_by, grain = [time_dim.code], "month"
                request = c.Request(
                    version, group_by=group_by, filters=filters, period=period, grain=grain
                )
                compiled = c.compile_metric(request, layer.layer, dialect="postgres")
                dataset = layer.datasets[compiled.dataset_ids[0]]
                source = (
                    questions._internal_workspace_source(space_id, org_id)
                    if space_schema.platform_dataset(dataset)
                    else await session.get(catalog.Source, dataset.source_id)
                )
                if source is None or source.status not in questions.QUERYABLE:
                    raise c.CompileError("TOOL_UNAVAILABLE", "source not queryable")
                compiled = c.compile_metric(
                    request, layer.layer, dialect=questions.dialect_for_source(source.kind)
                )
            except (c.CompileError, KeyError, ValueError) as exc:
                out[binding.token] = Value(None, missing=f"chưa tính được ({exc})")
                continue
            planned.append((binding, compiled, source, version.id, latest))
    for binding, compiled, source, version_id, latest in planned:
        outcome = await run_query(
            org_id=org_id,
            data_space_id=space_id,
            principal_id=reader,
            caller_kind="ad_hoc",
            caller_id=version_id,
            source=source,
            sql=compiled.sql,
            secrets=questions.secrets(),
            metric_version_ids=[version_id],
        )
        if not outcome.ok:
            out[binding.token] = Value(None, missing="truy vấn không chạy được")
            continue
        rows = [row for row in outcome.rows if row[-1] is not None]
        if latest:
            rows = sorted(rows, key=lambda row: str(row[0]))[-1:]
        value = _number(rows[-1][-1]) if rows else None
        out[binding.token] = Value(
            value,
            outcome.query_run_id,
            None if value is not None else "kỳ này chưa có số",
        )
    return out
