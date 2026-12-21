"""What an upload's check was computed for, so a result is only kept, or committed, for the same."""

from __future__ import annotations

import hashlib
import json
from typing import Any

# The file_upload fields the worker's check reads besides the file itself; the layout lives in
# `validation`, which the check also writes.
FIELDS = ("column_map", "sheet", "header_row", "encoding", "decimal_sep")


def upload_inputs(upload: Any) -> str:
    """A fingerprint of the choices the check of `upload` depends on (file_upload row or alike)."""
    validation = upload.validation if isinstance(upload.validation, dict) else {}
    chosen = {name: getattr(upload, name) for name in FIELDS}
    chosen["layout"] = validation.get("layout")
    canonical = json.dumps(chosen, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()
