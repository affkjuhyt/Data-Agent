"""Where this worker's Temporal is: the schedules (schedules/clock.py) and the eval runs
(eval_jobs/) share the server and the namespace."""

from __future__ import annotations

import os


def address() -> str | None:
    return os.environ.get("TEMPORAL_ADDRESS") or None


def namespace() -> str:
    return os.environ.get("TEMPORAL_NAMESPACE", "dataagent")
