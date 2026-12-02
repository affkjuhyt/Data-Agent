"""Which code computed an answer's derived figures (AL-01, qa.compute_run, BR-177).

The rule path worked out figures from others by arithmetic (answer/insights.py: shares, changes,
totals, the threshold and the filed-versus-current gaps), each with its expression, and recorded
one compute run per answer with the hash of the code that computed them. The rule path was deleted
in wave 2 (25/11/2026), its comparison module with it; its receipts still replay, and a replay
whose recomputed figures differ says whether the code is no longer the code that ran
(CODE_SHA256, replay.py).
"""

from __future__ import annotations

import hashlib
import pathlib

_ANSWER = pathlib.Path(__file__).parent / "answer"
# The modules that work out a derived figure; a change to any of them is a change of the code.
COMPUTE_MODULES = ("insights.py", "thresholds.py")


def _code_sha256() -> str:
    digest = hashlib.sha256()
    for name in COMPUTE_MODULES:
        digest.update(name.encode() + b"\0" + (_ANSWER / name).read_bytes() + b"\0")
    return digest.hexdigest()


CODE_SHA256 = _code_sha256()
