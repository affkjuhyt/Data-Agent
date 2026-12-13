"""A figure written in a locale's marks reads back as the same figure (1bf4c64d, 7130c28f: one
CLDR table for the writer of answers and the reader of uploads). The two used to keep their own
lists of decimal-comma languages, and a Romanian upload's "1.234,5" was read with the wrong mark.

Whatever the locale and the value, libs.language.number writes it and libs.tabular.to_number,
told the locale's decimal mark, reads back exactly the value rounded to the places written."""

from __future__ import annotations

import decimal

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from libs import language, tabular

pytestmark = [pytest.mark.unit]

# Real tags across the marks CLDR knows: a point or a comma, grouped by a comma, a point, a space,
# a narrow no-break space or an apostrophe; a tag Babel cannot read falls back to "," and ".".
LOCALES = [
    "vi-VN", "en-US", "en-GB", "fr-FR", "fr-CH", "de-DE", "de-CH", "de-AT", "es-ES", "es-MX",
    "it-IT", "pt-BR", "ro-RO", "hu-HU", "pl-PL", "cs-CZ", "ru-RU", "uk-UA", "el-GR", "nl-NL",
    "sv-SE", "nb-NO", "fi-FI", "id-ID", "th-TH", "ja-JP", "zh-CN", "ko-KR", "xx-YY",
]  # fmt: skip

VALUES = st.one_of(
    st.integers(-(10**15), 10**15).map(decimal.Decimal),
    st.decimals(
        min_value=-(10**12), max_value=10**12, allow_nan=False, allow_infinity=False, places=4
    ),
)


@settings(max_examples=400, deadline=None)
@given(value=VALUES, places=st.integers(0, 4), locale=st.sampled_from(LOCALES))
@example(value=decimal.Decimal("1234.5"), places=1, locale="ro-RO")
@example(value=decimal.Decimal("-1284.5"), places=1, locale="de-CH")
@example(value=decimal.Decimal("1234567.891"), places=2, locale="fr-FR")
def test_a_figure_written_in_a_locale_reads_back_in_that_locale(
    value: decimal.Decimal, places: int, locale: str
) -> None:
    written = language.number(value, places, locale)
    _, point = language.marks(locale)
    expected = value.quantize(decimal.Decimal(1).scaleb(-places), rounding=decimal.ROUND_HALF_UP)
    assert tabular.to_number(written, point) == expected, (written, point)
