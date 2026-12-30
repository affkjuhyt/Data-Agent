"""Data is read under governance.policy_in_force (libs/dataagent_db/policies.py). A lookup of
access_policy itself misses the policies that follow a table from another dataset of it."""

from __future__ import annotations

import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[3] / "backend"
# Where a policy itself is written or managed, not data read under it.
MANAGES_POLICIES = {
    "libs/dataagent_db/policies.py",
    "libs/dataagent_db/models/governance.py",
    "services/api/modules/governance/policies.py",
    "services/worker_agent/policy_backtests.py",
}


def test_only_the_policy_screens_read_access_policy_itself() -> None:
    files = [p for part in ("libs", "services") for p in (BACKEND / part).rglob("*.py")]
    assert len(files) > 100
    found = {
        str(path.relative_to(BACKEND))
        for path in files
        if re.search(
            r"\bAccessPolicy\b|\b(FROM|JOIN) governance\.access_policy\b", path.read_text()
        )
    }
    assert found == MANAGES_POLICIES
