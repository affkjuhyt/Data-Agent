"""A source's allowed scan window (BR-103, UC-04-05): when its scans may run, peak hours being
what the window leaves out. Read by the api when a schedule is saved and by worker-agent's
scheduler when one fires, so both apply one rule.
"""

from __future__ import annotations

import re
from typing import Any

_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class WindowInvalid(ValueError):
    """scan_window is neither {day: [start, end]} nor {"start", "end"}, each HH:MM."""


def _minutes(value: Any, where: str) -> int:
    match = _HHMM.match(str(value or ""))
    if match is None:
        raise WindowInvalid(f"{where} is HH:MM")
    return int(match.group(1)) * 60 + int(match.group(2))


def _span(start: int, end: int) -> int:
    return (end - start) % (24 * 60) or 24 * 60


def window_spans(window: Any) -> dict[str, tuple[int, int]]:
    """The allowed scan window per day, minutes from midnight (start, end), in the source's time
    zone (BR-103). scan_window is {day: ["HH:MM", "HH:MM"]} for the days named (mon..sun), or
    {"start": "HH:MM", "end": "HH:MM"} for every day; a window may run past midnight (22:00 to
    05:00). Peak hours are what it leaves out. Empty when there is none."""
    if not window:
        return {}
    if not isinstance(window, dict):
        raise WindowInvalid("scan_window is an object")
    if "start" in window or "end" in window:
        start = _minutes(window.get("start"), "scan_window.start")
        end = _minutes(window.get("end"), "scan_window.end")
        return dict.fromkeys(DAYS, (start, end))
    spans: dict[str, tuple[int, int]] = {}
    for day, bounds in window.items():
        if day not in DAYS or not isinstance(bounds, list) or len(bounds) != 2:
            raise WindowInvalid(f"scan_window.{day} is [HH:MM, HH:MM] for a day mon..sun")
        spans[day] = (
            _minutes(bounds[0], f"scan_window.{day}[0]"),
            _minutes(bounds[1], f"scan_window.{day}[1]"),
        )
    return spans


def window_minutes(window: Any) -> int | None:
    """How long the allowed scan window is, in minutes (the shortest day's), or None."""
    spans = window_spans(window)
    return min(_span(s, e) for s, e in spans.values()) if spans else None


def in_window(window: Any, day: str, minute: int) -> bool:
    """Whether a scan may run at `minute` past midnight on `day` (mon..sun): always without a
    window; on a day the window does not name, never."""
    spans = window_spans(window)
    if not spans:
        return True
    yesterday = DAYS[(DAYS.index(day) - 1) % 7]
    for d, (start, end) in spans.items():
        if start < end and d == day and start <= minute < end:
            return True
        # A window past midnight: the evening of its day, and the early hours of the next.
        if start >= end and ((d == day and minute >= start) or (d == yesterday and minute < end)):
            return True
    return False
