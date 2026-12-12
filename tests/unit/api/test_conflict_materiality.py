"""AC-07-04-07: BR-120's materiality thresholds, the default and a source authority's own."""

from __future__ import annotations

import pytest

from services.api.modules.conflict.rules import is_material

pytestmark = [pytest.mark.unit]


@pytest.mark.req("AC-07-04-07")
def test_the_default_threshold_is_005_percent_of_an_amount_and_no_difference_of_a_count() -> None:
    # Amounts: 0.04 % is under the default 0.05 %, 0.06 % over it.
    assert is_material(400, 0.04) is False
    assert is_material(600, 0.06) is True
    # Counts: any difference is material.
    assert is_material(1, None, counted=True) is True
    assert is_material(0, None, counted=True) is False
    # A difference not known is not judged.
    assert is_material(None, None) is None


@pytest.mark.req("AC-07-04-07")
def test_a_source_authoritys_own_threshold_overrides_the_default() -> None:
    own = {"amount_pct": 0.001, "count": 2}
    assert is_material(600, 0.06, own) is False
    assert is_material(1_200, 0.12, own) is True
    assert is_material(1, None, own, counted=True) is False
    assert is_material(3, None, own, counted=True) is True
