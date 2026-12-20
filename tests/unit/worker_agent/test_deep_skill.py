"""Deep analysis skill: on only when the asker chose Kỹ."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.worker_agent.agentic import deep_skill as deep

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("answer_depth", "purpose", "on"),
    [("careful", None, True), ("fast", None, False), ("fast", "deep analysis report", False)],
)
def test_only_the_askers_choice_turns_the_skill_on(
    answer_depth: str, purpose: str | None, on: bool
) -> None:
    question = SimpleNamespace(answer_depth=answer_depth, purpose=purpose)
    assert deep.requested(question) is on  # type: ignore[arg-type]


def test_inject_adds_methodology_only_when_active() -> None:
    base = "# Vai trò\nplanner"
    assert deep.inject(base, active=False) == base
    out = deep.inject(base, active=True)
    assert "phân tích sâu" in out
    assert "CẤM" in out
    assert out.startswith(base)
