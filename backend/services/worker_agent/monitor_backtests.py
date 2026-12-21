"""Backtesting a monitor's rule (UC-08-01 step 3, BR-32): the monitor agent's half of
POST /v1/monitors, a rule PATCH and POST /v1/monitors/{id}:backtest.

The api writes monitor.backtest = {"status": "pending", "periods": n, "requested_at": t} and the
event (monitor.created, monitor.updated or monitor.backtest_requested, all three in
monitor.outbox); this reads the metric's series once through the semantic compiler and the Query
engine, as the monitor's owner (their row scope holds, BR-07), cut by the monitor's split and
filtered by its filters, and judges the rule on the last n complete periods that hold a figure:

- threshold: the period fires when a member is past the value (answer/thresholds.py decides,
  the early-warning band does not fire);
- change_vs_previous: when a member moved more than `value` percent, the way `direction` says,
  from the period before it in the series (a period without a figure, or a zero, is not compared);
- seasonal_anomaly (DA-03): a member's move from the period before (March over February) less
  the same move a year before (last March over last February) is set against that difference in
  every earlier period by robust z (median and MAD, the anomaly skill's measure); the period
  fires when |z| is past the rule's sensitivity (low 4.5, medium 3.5, high 2.5). The season and
  the trend are in both moves and cancel; a level shift fires in its period and is the base of
  the next. Fewer than MIN_SEASONAL_HISTORY earlier differences, or none that vary, and the
  period is not judged rather than judged quiet.

The judge (figures_at: which members are past the rule in one period) is the one the monitor
runtime fires alerts with (monitor_runs.py, AL-10), so a backtest counts what the schedule would
have raised.

The result replaces the pending request only while it is still the one that was read (a PATCH
during the run asks again), so a redelivered event, or the created/updated event of a backtest
already done, changes nothing. {"periods", "fired"} is what the api's rules.noise_warning reads
(over 30% fired is BR-32's warning). The queries are recorded as caller_kind `eval` with the
monitor's id: query_run has no monitor caller, and a backtest is an evaluation of the rule.
"""

from __future__ import annotations

import datetime
import decimal
import itertools
import logging
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, update

from libs.dataagent_db import scoped_session, space_schema
from libs.dataagent_db.models import catalog, monitor
from libs.dataagent_db.outbox_relay import Event, Handler
from libs.sql_guard import SqlRejected
from services.worker_agent import quality_gate
from services.worker_agent.answer import thresholds
from services.worker_agent.housekeeping import LATE
from services.worker_agent.query.executor import run_query
from services.worker_agent.query.scope import can_ask_data_space
from services.worker_agent.questions import (
    QUERYABLE,
    _internal_workspace_source,
    dialect_for_source,
    secrets,
)
from services.worker_agent.semantic import compiler as c
from services.worker_agent.semantic.loader import load

logger = logging.getLogger(__name__)

REQUESTED = "monitor.backtest_requested"
CREATED = "monitor.created"
UPDATED = "monitor.updated"
ROLE = thresholds.ROLE  # svc_monitor: the monitor agent's role
LAYER_ROLE = "svc_qa"
DEFAULT_PERIODS = 12  # UC-08-01 step 3
GRAINS = ("day", "week", "month", "quarter", "year")
WHOLE = ""  # the member of an unsplit series

Series = Mapping[str, Mapping[str, decimal.Decimal | None]]

# seasonal_anomaly: the |robust z| past which a change from the same period last year fires, by
# the sensitivity the watch screen offers, and how many earlier such changes it needs.
SENSITIVITY_Z = {
    "low": decimal.Decimal("4.5"),
    "medium": decimal.Decimal("3.5"),
    "high": decimal.Decimal("2.5"),
}
MIN_SEASONAL_HISTORY = 6
# MAD to a standard deviation of a normal series (the anomaly skill's constant).
_MAD_SCALE = decimal.Decimal("1.4826")


class Unjudgeable(Exception):
    """The backtest cannot run; the message, in Vietnamese, is the result's reason."""


class Unsupported(Unjudgeable):
    """The rule kind is not backtested by this worker."""


def grain_of(rule_kind: str, rule: Any, time_grain: str | None) -> str:
    """The period ("kỳ") the rule is judged on: a change's base ("so với tuần trước"), else a
    month, or the metric's own grain when it is coarser (a quarterly figure has no months).
    time_grain is the finest grain a metric can be read at, 'day' by default, not its period. A
    fiscal grain labels periods 'FY…', which do not order against the current period's label, so
    it is judged by calendar month."""
    base = rule.get("base") if isinstance(rule, dict) else None
    if rule_kind == "change_vs_previous" and base in GRAINS:
        return str(base)
    return str(time_grain) if time_grain in ("quarter", "year") else "month"


def complete_before(today: datetime.date, grain: str) -> str:
    """The label of the first period not yet complete on `today`, as the compiler writes labels
    (semantic/compiler._at_grain): every label below it is a complete period."""
    if grain == "day":
        return today.isoformat()
    if grain == "week":
        # A week labelled by its first day is complete once seven days have passed from it.
        return (today - datetime.timedelta(days=6)).isoformat()
    if grain == "quarter":
        return f"{today.year}-Q{(today.month - 1) // 3 + 1}"
    if grain == "year":
        return f"{today:%Y}"
    return f"{today:%Y-%m}"


def _number(raw: Any) -> decimal.Decimal | None:
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        value = decimal.Decimal(str(raw))
    except decimal.InvalidOperation:
        return None
    return value if value.is_finite() else None


@dataclass(frozen=True)
class Figure:
    """One member past the rule in one period: its value, what it was compared to (the threshold,
    or the period before) and the change (to the threshold, or in percent)."""

    member: str
    value: decimal.Decimal
    compared_to: decimal.Decimal
    change: decimal.Decimal


def _threshold(rule: Any) -> thresholds.Threshold:
    t = thresholds.threshold_of(rule)
    if t is None:
        raise Unjudgeable("Luật ngưỡng thiếu hướng (lớn hơn/nhỏ hơn) hoặc giá trị.")
    return t


def _change_rule(rule: Any) -> tuple[str, decimal.Decimal]:
    rule = rule if isinstance(rule, dict) else {}
    direction, percent = rule.get("direction"), _number(rule.get("value"))
    if direction not in ("up", "down") or percent is None or percent < 0:
        raise Unjudgeable("Luật thay đổi thiếu hướng (tăng/giảm) hoặc phần trăm.")
    return str(direction), percent


def _seasonal_rule(rule: Any) -> decimal.Decimal:
    sensitivity = (rule if isinstance(rule, dict) else {}).get("sensitivity") or "medium"
    if sensitivity not in SENSITIVITY_Z:
        raise Unjudgeable("Luật bất thường theo mùa vụ có độ nhạy không hợp lệ (thấp/vừa/cao).")
    return SENSITIVITY_Z[str(sensitivity)]


def check_rule(rule_kind: str, rule: Any) -> None:
    """Refuses a rule that cannot be judged, or a kind this worker does not judge, before any
    query."""
    if rule_kind == "threshold":
        _threshold(rule)
    elif rule_kind == "change_vs_previous":
        _change_rule(rule)
    elif rule_kind == "seasonal_anomaly":
        _seasonal_rule(rule)
    else:
        raise Unsupported(f"Chưa chạy thử được luật loại {rule_kind}.")


_MONTH_LABEL = re.compile(r"^(\d{4})-(\d{2})$")
_QUARTER_LABEL = re.compile(r"^(\d{4})-Q([1-4])$")
_YEAR_LABEL = re.compile(r"^(\d{4})$")


def year_before(label: str) -> str | None:
    """The label of the same period a year before, as the compiler writes labels; None for a
    label that is not a month, quarter or year (a day or a week has no year-ago label of its own
    in a series read by month)."""
    if m := _MONTH_LABEL.match(label):
        return f"{int(m.group(1)) - 1:04d}-{m.group(2)}"
    if m := _QUARTER_LABEL.match(label):
        return f"{int(m.group(1)) - 1:04d}-Q{m.group(2)}"
    if m := _YEAR_LABEL.match(label):
        return f"{int(m.group(1)) - 1:04d}"
    return None


def _median(values: list[decimal.Decimal]) -> decimal.Decimal:
    ordered = sorted(values)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


def _surprises(
    series: Series, labels: list[str], member: str
) -> dict[str, tuple[decimal.Decimal, decimal.Decimal]]:
    """For each period of a member that can be read: how far its move from the period before
    differs from the same move a year earlier (March over February this year against March over
    February last year), and that year-ago move. One pass over the series: the judge asks for
    every period, and a split series has up to 10 000 rows."""
    growth: dict[str, decimal.Decimal] = {}
    for before, label in itertools.pairwise(labels):
        now, then = series[label].get(member), series[before].get(member)
        if now is not None and then is not None and then != 0:
            growth[label] = now / then
    out: dict[str, tuple[decimal.Decimal, decimal.Decimal]] = {}
    for label, move in growth.items():
        lag = year_before(label)
        if lag is not None and lag in growth:
            out[label] = (move - growth[lag], growth[lag])
    return out


def _seasonal_z(
    surprises: dict[str, tuple[decimal.Decimal, decimal.Decimal]], label: str
) -> tuple[decimal.Decimal, decimal.Decimal, decimal.Decimal] | None:
    """(robust z of the period's surprise against the surprises before it, the year-ago move,
    the usual surprise); None when it cannot be read or there is too little to compare with."""
    if label not in surprises:
        return None
    surprise, year_ago = surprises[label]
    history = [x for h, (x, _) in surprises.items() if h < label]
    if len(history) < MIN_SEASONAL_HISTORY:
        return None
    median = _median(history)
    mad = _median([abs(x - median) for x in history])
    if mad == 0:
        return None
    return (surprise - median) / (_MAD_SCALE * mad), year_ago, median


def _seasonal(rule: Any, series: Series, label: str) -> list[Figure] | None:
    """The members whose move from the period before is unlike the move the same period made a
    year before, measured against how far those two usually differ. A level shift fires once,
    in the period it happens, and is the new normal from the next period on: a rule on the change
    from a year before fired every month of the year after AdventureWorks' 2013 jump (DS-AW,
    12/2026), the same event eleven times. A year after a period that fired, its move is no
    season to expect again (the jump would echo as "the jump did not happen"): that period is not
    judged. The figure compares the value with the normal (the period before, moved as the same
    period moved a year before, plus the usual difference) and `change` is the percent off it."""
    z_past = _seasonal_rule(rule)
    labels = sorted(series)
    at = labels.index(label)
    lag = year_before(label)
    out: list[Figure] = []
    judged = False
    for member, value in series[label].items():
        if value is None or lag is None or at == 0:
            continue
        surprises = _surprises(series, labels, member)
        found = _seasonal_z(surprises, label)
        if found is None:
            continue
        echo = _seasonal_z(surprises, lag)
        if echo is not None and abs(echo[0]) > z_past:
            continue
        z, year_ago, median = found
        judged = True
        previous = series[labels[at - 1]][member]
        assert previous is not None  # its move was read
        normal = previous * (year_ago + median)
        if abs(z) > z_past and normal != 0:
            out.append(Figure(member, value, normal, (value - normal) / abs(normal) * 100))
    return out if judged else None


def figures_at(
    rule_kind: str, rule: Any, series: Series, label: str, previous: str | None
) -> list[Figure] | None:
    """The members past the rule in period `label` (`previous` is the period before it in the
    series), or None when the period cannot be judged: no figure, or nothing to compare with."""
    check_rule(rule_kind, rule)
    if rule_kind == "seasonal_anomaly":
        return _seasonal(rule, series, label)
    out: list[Figure] = []
    judged = False
    if rule_kind == "threshold":
        t = _threshold(rule)
        for member, value in series[label].items():
            if value is None:
                continue
            judged = True
            if thresholds.state(value, t) == "breach":
                out.append(Figure(member, value, t.value, value - t.value))
        return out if judged else None
    direction, percent = _change_rule(rule)
    if previous is None:
        return None
    for member, value in series[label].items():
        before = series[previous].get(member)
        if value is None or before is None or before == 0:
            continue
        judged = True
        change = (value - before) / abs(before) * 100
        if change > percent if direction == "up" else -change > percent:
            out.append(Figure(member, value, before, change))
    return out if judged else None


def judge(
    rule_kind: str, rule: Any, series: Series, *, periods: int, before: str
) -> dict[str, Any]:
    """{"periods", "fired", "fired_at"} of the rule over the last `periods` complete periods
    (labels below `before`) that could be judged."""
    check_rule(rule_kind, rule)
    labels = sorted(label for label in series if label < before)
    judged: dict[str, bool] = {}
    for previous, label in itertools.pairwise([None, *labels]):
        assert label is not None
        found = figures_at(rule_kind, rule, series, label, previous)
        if found is not None:
            judged[label] = bool(found)
    last = sorted(judged)[-periods:] if periods > 0 else []
    fired_at = [label for label in last if judged[label]]
    return {"periods": len(last), "fired": len(fired_at), "fired_at": fired_at}


def _scope(scope_filter: Any) -> tuple[str | None, dict[str, list[str]]]:
    """The monitor's split dimension and its filters ({dimension code: values})."""
    if not isinstance(scope_filter, dict):
        return None, {}
    split = scope_filter.get("split")
    raw = scope_filter.get("filters")
    filters = (
        {
            str(code): [str(v) for v in (values if isinstance(values, list) else [values])]
            for code, values in raw.items()
        }
        if isinstance(raw, dict)
        else {}
    )
    return (split if isinstance(split, str) and split and split != "none" else None), filters


def split_of(scope_filter: Any) -> str | None:
    """The dimension a monitor is split by, None for one series."""
    return _scope(scope_filter)[0]


def _today() -> datetime.date:
    return datetime.date.today()


class Blocked(Unjudgeable):
    """The metric's data is held back by its quality rules or contract (quality_gate)."""


@dataclass(frozen=True)
class Read:
    series: Series
    grain: str
    metric: str  # the metric's display name
    query_run_id: uuid.UUID


async def read_series(row: monitor.Monitor, *, gate: bool = False) -> Read:
    """The metric in force cut by period (and the monitor's split), read in place as the owner,
    with the grain of its periods. With `gate` (the runtime, not a backtest of the past) a dataset
    its quality rules hold back is not read: Blocked."""
    owner, space = row.owner_id, row.data_space_id
    split, filters = _scope(row.scope_filter)
    async with scoped_session(LAYER_ROLE, row.org_id, owner) as session:
        if not await can_ask_data_space(session, data_space_id=space, principal_id=owner):
            raise Unjudgeable("Chủ theo dõi không có quyền hỏi dữ liệu của Data Space này.")
        layer = await load(session, space)
        version = layer.versions.get(row.metric_id)
        if version is None or row.metric_id in layer.blocked_metric_ids:
            raise Unjudgeable("Chỉ số của theo dõi không có phiên bản đang dùng được để hỏi.")
        time_dim = c.time_dimension_of(version, layer.layer)
        if time_dim is None:
            raise Unjudgeable(f"{version.display_name} không có chiều thời gian để chạy thử.")
        grain = grain_of(row.rule_kind, row.rule, version.time_grain)
        request = c.Request(
            version,
            group_by=[time_dim.code] + ([split] if split else []),
            filters=filters,
            grain=grain,
        )
        try:
            probe = c.compile_metric(request, layer.layer, dialect="postgres")
            dataset = layer.datasets.get(probe.dataset_ids[0])
            if dataset is None:
                raise Unjudgeable(f"Bảng của {version.display_name} không có trong danh mục.")
            # A table materialised in the workspace schema is read on the platform database,
            # as questions.py does.
            source = (
                _internal_workspace_source(space, row.org_id)
                if space_schema.platform_dataset(dataset)
                else await session.get(catalog.Source, dataset.source_id)
            )
            if (
                gate
                and source is not None
                and source.status == "needs_fix"
                and (source.status_reason or "").startswith(LATE)
            ):
                # Past its freshness SLA (housekeeping.py): its figures are old, not wrong.
                raise Blocked(f"nguồn {source.name} {source.status_reason}")
            if source is None or source.mode != "federated" or source.status not in QUERYABLE:
                raise Unjudgeable("Bảng của chỉ số nằm trên một nguồn chưa được phép truy vấn.")
            compiled = c.compile_metric(
                request, layer.layer, dialect=dialect_for_source(source.kind)
            )
        except (c.CompileError, SqlRejected) as exc:
            # The compiler's message can name tables and columns the monitor's readers may not
            # see; it goes to the log, the result says only what failed.
            logger.warning("backtest %s: %s did not compile: %s", row.id, version.display_name, exc)
            raise Unjudgeable(f"Không biên dịch được {version.display_name}.") from exc
    if gate:
        held = await quality_gate.check(row.org_id, compiled.dataset_ids, owner)
        if held.blocked and quality_gate.blocking():
            raise Blocked(held.message)
    outcome = await run_query(
        org_id=row.org_id,
        data_space_id=space,
        principal_id=owner,
        caller_kind="eval",
        caller_id=row.id,
        source=source,
        sql=compiled.sql,
        secrets=secrets(),
        metric_version_ids=[version.id],
    )
    if not outcome.ok:
        raise Unjudgeable(f"Truy vấn chuỗi {version.display_name} không chạy được.")
    if outcome.truncated:
        raise Unjudgeable("Chuỗi của chỉ số quá dài để chạy thử (hơn 10.000 dòng).")
    names = [col["name"] for col in outcome.columns]
    at, value = names.index(time_dim.code), names.index("value")
    by = names.index(split) if split else None
    series: dict[str, dict[str, decimal.Decimal | None]] = {}
    for r in outcome.rows:
        if r[at] is None:
            continue
        member = WHOLE if by is None else str(r[by])
        series.setdefault(str(r[at]), {})[member] = _number(r[value])
    return Read(series, grain, version.display_name, outcome.query_run_id)


async def backtest(event: Event) -> None:
    monitor_id = uuid.UUID(str(event.payload.get("monitor_id") or event.aggregate_id))
    async with scoped_session(ROLE, event.org_id) as session:
        row = await session.scalar(
            select(monitor.Monitor).where(
                monitor.Monitor.id == monitor_id, monitor.Monitor.deleted_at.is_(None)
            )
        )
        if row is not None:
            session.expunge(row)
    asked = row.backtest if row is not None else None
    # A created or updated monitor whose backtest is not waiting (a PATCH of the schedule, an
    # event delivered again after the result) has nothing to run.
    if row is None or not isinstance(asked, dict) or asked.get("status") != "pending":
        return
    periods = asked.get("periods")
    periods = periods if isinstance(periods, int) and periods > 0 else DEFAULT_PERIODS
    requested_at = asked.get("requested_at")
    result: dict[str, Any] = {"requested_at": requested_at, "requested_periods": periods}
    try:
        # A rule that cannot be judged (or a kind not backtested here) is refused before any query.
        check_rule(row.rule_kind, row.rule)
        read = await read_series(row)
        result |= {"status": "done", "grain": read.grain}
        result |= judge(
            row.rule_kind,
            row.rule,
            read.series,
            periods=periods,
            before=complete_before(_today(), read.grain),
        )
        if not result["periods"] and row.rule_kind == "seasonal_anomaly":
            result |= {
                "status": "failed",
                "reason": (
                    f"Luật bất thường theo mùa vụ cần ít nhất {MIN_SEASONAL_HISTORY} kỳ có số của"
                    " cùng kỳ năm trước (với chuỗi tháng: khoảng một năm rưỡi dữ liệu) và các thay"
                    " đổi so với cùng kỳ không giống hệt nhau; chuỗi của chỉ số chưa đủ."
                ),
            }
        elif not result["periods"]:
            result |= {"status": "failed", "reason": "Không có kỳ nào có số để chạy thử."}
    except Unsupported as exc:
        result |= {"status": "unsupported", "reason": str(exc)}
    except Unjudgeable as exc:
        result |= {"status": "failed", "reason": str(exc)}
    result["ran_at"] = datetime.datetime.now(datetime.UTC).isoformat()
    asked_at = monitor.Monitor.backtest["requested_at"].astext
    async with scoped_session(ROLE, event.org_id) as session:
        written = await session.scalar(
            update(monitor.Monitor)
            .where(
                monitor.Monitor.id == monitor_id,
                monitor.Monitor.backtest["status"].astext == "pending",
                asked_at.is_(None) if requested_at is None else asked_at == str(requested_at),
            )
            .values(backtest=result)
            .returning(monitor.Monitor.id)
        )
    if written is not None:
        logger.info("worker-agent | monitor %s backtest %s", monitor_id, result["status"])


HANDLERS: dict[str, Handler] = {REQUESTED: backtest, CREATED: backtest, UPDATED: backtest}
