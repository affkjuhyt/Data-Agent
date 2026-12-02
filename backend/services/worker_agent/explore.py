"""Periods by grain: what a period is called at a grain, and the bucket a date falls in. The
coverage probe (semantic/coverage.py) and the agent's data_coverage tool read where a metric has
data with them.

Until wave 2 (25/11/2026) this module also held the rule path's recovery step (answer for the
nearest period with data, look up a name missing from the value index); the agent does that with
data_coverage and its planner now.
"""

from __future__ import annotations

import datetime
import re
from typing import Any

from dateutil.relativedelta import relativedelta

from services.worker_agent.semantic.compiler import Period

D = datetime.date


def grain_of(period: Period) -> str:
    """The grain of the asked period: a year, a quarter, a month, a week or a day."""
    days = (period.end - period.start).days
    if days >= 360:
        return "year"
    if days >= 88:
        return "quarter"
    if days >= 28:
        return "month"
    if days >= 7:
        return "week"
    return "day"


def _add_months(start: D, months: int) -> D:
    # relativedelta ships no types: the sum is annotated so it stays a date to mypy.
    shifted: D = start + relativedelta(months=months)
    return shifted.replace(day=1)


def bucket(start: D, grain: str) -> Period:
    """The period one grain long that begins at `start` (a probe row's time bucket)."""
    if grain == "year":
        return Period(start, D(start.year + 1, start.month, start.day))
    if grain == "quarter":
        return Period(start, _add_months(start, 3))
    if grain == "month":
        return Period(start, _add_months(start, 1))
    if grain == "week":
        return Period(start, start + datetime.timedelta(days=7))
    return Period(start, start + datetime.timedelta(days=1))


# The compiler's time labels (semantic/compiler.py _at_grain): '2014', '2014-Q3', '2014-08',
# '2014-08-04'. A fiscal label ('FY…') is left out: its calendar start is not in the text.
_LABEL = re.compile(r"^(\d{4})(?:-Q([1-4])|-(\d{2})(?:-(\d{2}))?)?$")


def _as_date(value: Any) -> D | None:
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, D):
        return value
    if not isinstance(value, str):
        return None
    match = _LABEL.match(value[:10])
    if match is None:
        return None
    year, quarter, month, day = match.groups()
    try:
        if quarter:
            return D(int(year), 3 * int(quarter) - 2, 1)
        return D(int(year), int(month or 1), int(day or 1))
    except ValueError:
        return None
