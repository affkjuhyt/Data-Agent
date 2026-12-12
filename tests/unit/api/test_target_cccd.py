"""A CCCD column of the extraction target table (AC-05-06-05)."""

from __future__ import annotations

import pytest

from services.api.modules.document.target_view import present_target_row

pytestmark = pytest.mark.unit

ROW = {
    "so_hop_dong": "HD-0187",
    "so_tien_vay": "1250000000",
    "so_cccd": "079123456789",
}


@pytest.mark.req("AC-05-06-05")
def test_cccd_is_hidden_without_view_detail_and_shown_with_it() -> None:
    hidden = present_target_row(ROW, view_detail=False)
    assert hidden["so_cccd"] == "•••••••••789"
    assert hidden["so_hop_dong"] == "HD-0187"
    assert hidden["so_tien_vay"] == "1250000000"
    assert "079123456789" not in hidden["so_cccd"]

    shown = present_target_row(ROW, view_detail=True)
    assert shown["so_cccd"] == "079123456789"
    assert shown["so_tien_vay"] == "1250000000"
