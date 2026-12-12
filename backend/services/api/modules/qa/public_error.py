"""What a person is shown when a question is refused for rights (AC-01-01-04).

The worker's own error may name the table or column it could not read. That name stays in the
log. The body of the answer and every event of the stream say only that the data is out of
reach.
"""

from __future__ import annotations

import re
from typing import Any

_PERMISSION = re.compile(
    r"không có quyền|access_denied|out of scope|forbidden|policy_denied|not permitted",
    re.IGNORECASE,
)
# schema.table or table.column. A sentence with no permission words is left alone.
_QUALIFIED = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*\b")
_NAME_KEYS = frozenset(
    {"sql", "sql_generated", "sql_executed", "compiled_sql", "table", "tables", "column", "columns"}
)

DENIED = "Bạn không có quyền xem dữ liệu này."


def permission_denial(text: str) -> bool:
    return bool(_PERMISSION.search(text))


def public_message(text: str) -> str:
    """The sentence a person sees. A rights refusal never keeps a table or column name."""
    if permission_denial(text):
        return DENIED
    return text


def redact_payload(data: dict[str, Any]) -> dict[str, Any]:
    """An event payload. Untouched unless it is a rights refusal; then names are gone."""
    blob = " ".join(_strings(data))
    if not permission_denial(blob):
        return data
    return _clean(data)


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        out: list[str] = []
        for item in value.values():
            out.extend(_strings(item))
        return out
    if isinstance(value, list):
        out = []
        for item in value:
            out.extend(_strings(item))
        return out
    return []


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        if permission_denial(value) or _QUALIFIED.search(value):
            return DENIED if permission_denial(value) else _QUALIFIED.sub("…", value)
        return value
    if isinstance(value, list):
        return [_clean(item) for item in value]
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            if key in _NAME_KEYS:
                continue
            cleaned[key] = _clean(item)
        if "message" not in cleaned and permission_denial(" ".join(_strings(value))):
            cleaned["message"] = DENIED
        return cleaned
    return value
