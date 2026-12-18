"""The agent turn's modules (agentic/engine.py and agentic/turn/) read as one namespace.

Each node module binds the helpers it imports, so a test that replaces a helper must replace it in
every module that holds it: `turn.patch` does, as patching the one engine module did before.
"""

from __future__ import annotations

from types import ModuleType
from typing import Any

import pytest

from services.worker_agent.agentic import engine
from services.worker_agent.agentic.turn import (
    act,
    compose,
    drafts,
    figures,
    grounding,
    persist,
    planner,
    planning,
    prepare,
    state,
    text_checks,
)

MODULES: tuple[ModuleType, ...] = (
    state,
    prepare,
    planner,
    planning,
    act,
    figures,
    grounding,
    drafts,
    text_checks,
    compose,
    persist,
    engine,
)


class _Turn:
    def __getattr__(self, name: str) -> Any:
        for module in MODULES:
            if name in vars(module):
                return vars(module)[name]
        raise AttributeError(name)

    def patch(self, monkeypatch: pytest.MonkeyPatch, name: str, value: Any) -> None:
        holders = [module for module in MODULES if name in vars(module)]
        assert holders, f"no turn module holds {name}"
        for module in holders:
            monkeypatch.setattr(module, name, value)


turn = _Turn()
