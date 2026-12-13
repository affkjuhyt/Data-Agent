"""An answer's text as claims with placeholders (services/api/modules/context/saveback.py,
UC-07-12): each figure's number is its placeholder, its period mention leaves with it, and what
cannot be written that way is a reason, never a half-saved page."""

from __future__ import annotations

import pytest

from services.api.modules.context import saveback

pytestmark = [pytest.mark.unit]

VERSION = "6b1c2d3e-0000-4000-8000-000000000001"
CODES = {VERSION: "LS_HUY_DONG_12T"}
NHB = "{{metric:ls_huy_dong_12t|period=2026-W41|ngan_hang=NHB}}"
MARKET = "{{metric:ls_huy_dong_12t|period=2026-W41}}"


def figure(value: str, decimals: int, **dimensions: str) -> dict[str, object]:
    return {
        "key": "F1",
        "label": "Lãi suất",
        "value": value,
        "decimals": decimals,
        "dimensions": {"tuan": "2026-W41", **dimensions},
        "query_run_id": "8c4a0000-0000-4000-8000-000000000002",
        "metric_version_id": VERSION,
        "display_state": "shown",
    }


@pytest.mark.req("AC-07-12-01")
def test_every_number_is_a_placeholder_of_its_metric_dimensions_and_period() -> None:
    saved = saveback.compose(
        "Tuần 41/2026, lãi suất huy động kỳ hạn một năm của NH B là 4,85%, cao hơn bình quân"
        " thị trường 4,62%.\n- NH B đứng đầu nhóm.",
        [figure("4.85", 2, ngan_hang="NHB"), figure("4.62", 2)],
        CODES,
    )
    assert saved.reasons == []
    assert saved.claims == [
        f"lãi suất huy động kỳ hạn một năm của NH B là {NHB}%, cao hơn bình quân thị trường"
        f" {MARKET}%.",
        "NH B đứng đầu nhóm.",
    ]
    assert [p.token for p in saved.placeholders] == [NHB, MARKET]
    assert saved.placeholders[0].params == {"period": "2026-W41", "ngan_hang": "NHB"}


def test_a_month_mention_leaves_with_the_figure_it_dates() -> None:
    saved = saveback.compose(
        "Dư nợ Miền Bắc tháng 9/2026 là 2.000 tỷ đồng.",
        [
            {
                **figure("2000", 0, vung="Miền Bắc"),
                "dimensions": {"thang": "2026-09", "vung": "Miền Bắc"},
            }
        ],
        CODES,
    )
    assert saved.reasons == []
    token = "{{metric:ls_huy_dong_12t|period=2026-09|vung=Miền Bắc}}"
    assert saved.claims == [f"Dư nợ Miền Bắc là {token} tỷ đồng."]


@pytest.mark.req("AC-07-12-04")
@pytest.mark.parametrize(
    ("text", "figures", "reason"),
    [
        # A number no figure accounts for.
        ("Lãi suất của NH B là 4,85%, của NH C là 5,10%.", [figure("4.85", 2)], "không truy được"),
        # Personal data.
        ("Khách hàng 079088000456 gửi 4,85%.", [figure("4.85", 2)], "dữ liệu cá nhân"),
        # A citizen ID as a dimension member: it would be a placeholder's parameter.
        (
            "Số dư của khách hàng là 4,85%.",
            [figure("4.85", 2, khach_hang="079088000456")],
            "dữ liệu cá nhân",
        ),
        # A placeholder or a link already in the text: it would pass for a traced number.
        (
            "Lãi suất là 4,85%, thị trường {{metric:ls_huy_dong_12t|period=2026-W41}}%.",
            [figure("4.85", 2)],
            "tự viết",
        ),
        ("Lãi suất là 4,85%, xem [[ngan-hang-b]].", [figure("4.85", 2)], "tự viết"),
        # A figure with no period to pin it to.
        (
            "Lãi suất là 4,85%.",
            [{**figure("4.85", 2), "dimensions": {"ngan_hang": "NHB"}}],
            "không gắn được kỳ",
        ),
        # A figure that is not a metric's (a computation, a forecast).
        ("Lãi suất là 4,85%.", [{**figure("4.85", 2), "metric_version_id": None}], "chỉ số"),
    ],
)
def test_what_cannot_be_a_placeholder_is_refused_with_its_reason(
    text: str, figures: list[dict[str, object]], reason: str
) -> None:
    saved = saveback.compose(text, figures, CODES)
    assert saved.reasons and reason in " ".join(saved.reasons)


def test_a_slug_is_plain_ascii() -> None:
    assert saveback.slug_of("Lãi suất huy động 12 tháng — Đà Nẵng", "ab12cd") == (
        "lai-suat-huy-dong-12-thang-da-nang-ab12cd"
    )
