"""Pure rules of the catalog module: OpenBao references, source status changes.

No database and no FastAPI here, so each rule is tested on its own.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from libs.source_drivers import registry

# DF-12: the kinds a federated query can reach in place are those a driver reads in place
# (libs/source_drivers/registry.py); the others are ingest only (UC-04-01 step 3). A source is
# registered for a kind with a driver, or for a REST API (its own connector, catalog/rest_try).
QUERYABLE_KINDS = registry.federated_kinds()
NON_DRIVER_KINDS = frozenset({"rest_api"})
REGISTRABLE_KINDS = frozenset(registry.REGISTRY) | NON_DRIVER_KINDS


def default_mode(kind: str) -> str:
    return "federated" if kind in QUERYABLE_KINDS else "ingest"


# --- OpenBao references (BR-14) -----------------------------------------------------------------

# tab 1 §8.5: source accounts live in KV v2 `secret/`, under `tenants/{tenant_id}/` so one
# organisation's paths never overlap another's. svc roles read any path the deploy grants, so
# the org boundary of a reference is enforced here, where the reference enters the system.
_SEGMENT = re.compile(r"^[A-Za-z0-9._-]+$")


class SecretRefOutsideOrg(ValueError):
    """The reference is not a path under the caller organisation's OpenBao namespace."""


def tenant_prefix(org_id: uuid.UUID) -> str:
    return f"secret/tenants/{org_id}/"


def check_secret_ref(ref: str, org_id: uuid.UUID) -> str:
    """The reference, if it names a secret of `org_id`; raises SecretRefOutsideOrg otherwise.

    `..`, empty segments and anything but [A-Za-z0-9._-] in a segment are refused, so a path
    that starts with the prefix cannot climb out of it."""
    prefix = tenant_prefix(org_id)
    if not ref.startswith(prefix):
        raise SecretRefOutsideOrg(f"secret_ref must start with {prefix}")
    rest = ref[len(prefix) :]
    segments = rest.split("/")
    if not rest or any(s in ("", ".", "..") or not _SEGMENT.match(s) for s in segments):
        raise SecretRefOutsideOrg("secret_ref is not a plain path under the organisation")
    return ref


# --- source status (PATCH /v1/sources/{id}) -----------------------------------------------------


def status_change(current: str, target: str, *, tested: bool) -> str | None:
    """Why a caller may not move a source from `current` to `target`, or None when allowed.

    Only a passed connection test makes a source active (UC-04-01 step 2): a person pauses,
    resumes a paused source that had passed its test, or archives; archived is final."""
    if current == target:
        return None
    if current == "archived":
        return "An archived source cannot change status."
    if target == "archived":
        return None
    if target == "paused":
        if current in ("active", "needs_fix"):
            return None
        return f"A {current} source cannot be paused."
    if target == "active":
        if current == "paused" and tested:
            return None
        return "Only a paused source that passed its connection test can be resumed; test it first."
    return f"Status {target} is set by the system, not by a person."


# --- PII masking (UC-04-02 step 4) --------------------------------------------------------------

MASK = "***"


def mask_profile_values(top_values: Any) -> Any:
    """Top values of a personal-data column with each value masked, counts kept.

    The scan masks before it stores; this holds even for a profile written before the column
    was labelled."""
    if not isinstance(top_values, list):
        return None if top_values is None else MASK
    return [{**item, "value": MASK} if isinstance(item, dict) else MASK for item in top_values]


# --- the scan window (BR-103, UC-04-05) ----------------------------------------------------------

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


def split_tables(tables: list[tuple[str, int]], groups: int) -> list[list[str]]:
    """Tables (name, estimated rows) dealt into `groups` groups of about the same size, the
    largest first, each group's names sorted: one schedule per group (AC-04-05-03)."""
    loads = [0] * groups
    out: list[list[str]] = [[] for _ in range(groups)]
    for name, rows in sorted(tables, key=lambda t: (-t[1], t[0])):
        smallest = loads.index(min(loads))
        out[smallest].append(name)
        loads[smallest] += max(rows, 1)
    return [sorted(g) for g in out if g]
