"""A skill's first step fixes its metric for every run (skill_runs.with_step_defaults)."""

from __future__ import annotations

import pytest

from services.worker_agent.skill_runs import with_step_defaults

pytestmark = pytest.mark.unit

STEPS = [{"kind": "decompose", "name": "Phân rã biên gộp Internet", "metric": "BIEN_GOP_INTERNET"}]


def test_the_step_names_the_metric_the_caller_did_not() -> None:
    assert with_step_defaults(STEPS, {"period": "2013-12"}) == {
        "metric": "BIEN_GOP_INTERNET",
        "period": "2013-12",
    }


def test_the_callers_params_win_and_an_empty_one_does_not_erase() -> None:
    assert with_step_defaults(STEPS, {"metric": "DOANH_THU", "period": "2013-12"})["metric"] == (
        "DOANH_THU"
    )
    assert with_step_defaults(STEPS, {"metric": "", "period": "2013-12"})["metric"] == (
        "BIEN_GOP_INTERNET"
    )
    assert with_step_defaults([], {"period": "2013-12"}) == {"period": "2013-12"}
