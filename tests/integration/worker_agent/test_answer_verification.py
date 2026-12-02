"""R0-8 on the answer path: an answered question carries its deterministic checks in
number_check.verification, written once with the answer; a refusal carries none."""

from __future__ import annotations

from typing import Any

import pytest

from . import test_answers
from .conftest import Seed
from .test_answers import activate, answer_of, build, drain

pytestmark = [pytest.mark.integration]

warehouse = test_answers.warehouse


def checks_of(seed: Seed, answer_id: Any) -> dict[str, Any]:
    return seed.one("SELECT number_check FROM qa.answer WHERE id = %s", answer_id)  # type: ignore[return-value]


async def test_a_refusal_carries_no_verification(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    activate(bank)
    q = bank.ask("Giá vàng hôm nay là bao nhiêu?")
    await drain()
    status, kind, _, _, _, answer_id = answer_of(seed, q)
    assert kind in ("refusal", "clarification"), (status, kind)
    assert "verification" not in (checks_of(seed, answer_id) or {})
