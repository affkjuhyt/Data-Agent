"""How a row of an extraction target table is shown (AC-05-06-05).

The CCCD column is personal data. Someone without view-detail, AC01 included, sees it masked.
Someone who holds view-detail sees the value. Other columns are unchanged.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

# Names the schema uses for a citizen id (số CCCD), after dropping separators.
_CCCD = frozenset({"cccd", "socccd", "cccdnumber"})


def is_cccd_column(name: str) -> bool:
    key = re.sub(r"[^a-z0-9]", "", name.lower())
    return key in _CCCD or key.endswith("cccd")


def mask_cccd(value: str) -> str:
    """The last three characters stay, enough to tell two numbers apart."""
    if len(value) <= 3:
        return "•" * len(value)
    return "•" * (len(value) - 3) + value[-3:]


def present_target_row(row: Mapping[str, Any], *, view_detail: bool) -> dict[str, Any]:
    """The row a query of the target table returns for this caller."""
    if view_detail:
        return dict(row)
    shown: dict[str, Any] = {}
    for key, value in row.items():
        if value is not None and is_cccd_column(str(key)):
            shown[key] = mask_cccd(str(value))
        else:
            shown[key] = value
    return shown
