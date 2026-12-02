"""A recorded computation (compute_runs.py, AL-01): how a replay tells a change of code from a
change of data."""

from __future__ import annotations

import types

import pytest

from services.worker_agent import compute_runs, replay

pytestmark = [pytest.mark.unit]


def test_a_replay_blames_the_code_only_when_it_changed() -> None:
    same = types.SimpleNamespace(code_sha256=compute_runs.CODE_SHA256)
    older = types.SimpleNamespace(code_sha256="0" * 64)
    assert not replay._code_changed(same)  # type: ignore[arg-type]
    assert replay._code_changed(older)  # type: ignore[arg-type]
    assert not replay._code_changed(None)
