"""A chart in a document read into a table (DA-16, the survey's chart-to-table, §3.2).

A report states many of its figures only as a chart: revenue by region as bars, a share as a pie.
Docling finds the picture; the vision model behind the LiteLLM role `vision`
(DOCUMENT_VISION_MODEL) reads it into categories and series, and this module decides, by rule,
whether that reading is a table:

- the model says whether the picture is a chart at all; a photo, a logo or a diagram is left
  a picture;
- every series has one value per category, the values are finite, most are read, the labels are
  unique and short: anything else is refused, the picture stays a picture, the reason is logged;
- the model says whether it read figures printed on the chart (`chart_labels`) or estimated them
  against the axis (`chart_axis`); the table carries that as its origin, and every reader of it
  (the collection's table dataset, sum_document_tables) says which figures came from a chart.

The table is an ordinary document table afterwards: a header row (the category label and the
series), one row per category, the unit and scale read from the model's unit text as a caption's
("triệu đồng" → 10^6 VND). Every cell points at the picture's box, so a cited figure outlines the
chart it came from.

A vision endpoint that refuses images (vLLM serves agent-main with images off until its
--limit-mm-per-prompt allows them) or is down leaves every picture a picture; the first refusal
is logged and the rest of the document is not asked.
"""

from __future__ import annotations

import base64
import decimal
import io
import json
import logging
import math
import os
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field, ValidationError

from services.worker_document import tables
from services.worker_document.docling_adapter import Element

log = logging.getLogger(__name__)

DEFAULT_MODEL = "vision"
# Pictures smaller than this (in pixels of the rendered crop) are icons and logos, not charts.
MIN_SIDE = 120
# At most this many pictures of one document are sent: a brochure of 200 photos is not 200 calls.
MAX_PICTURES = 40
MAX_CATEGORIES = 60
MAX_SERIES = 12
MAX_LABEL = 120
# The longest side of the image sent, in pixels: enough for a chart's tick labels.
MAX_IMAGE_SIDE = 1600
# Below this share of values read, a "table" is mostly holes: the chart is left a picture.
MIN_READ_SHARE = 0.5

Origin = Literal["chart_labels", "chart_axis"]


class Series(BaseModel):
    name: str = Field(max_length=MAX_LABEL)
    values: list[float | None]


class ChartReading(BaseModel):
    """What the vision model answers about one picture."""

    is_chart: bool
    title: str | None = Field(default=None, max_length=300)
    # The unit the chart states ("triệu đồng", "USD", "%"), as written; None when it states none.
    unit: str | None = Field(default=None, max_length=60)
    # What the categories are ("Vùng", "Năm"): the first column's header.
    category_label: str | None = Field(default=None, max_length=MAX_LABEL)
    categories: list[str] = Field(default_factory=list)
    series: list[Series] = Field(default_factory=list)
    # labels: every value is printed on the chart; axis: some were estimated against the axis.
    values_from: Literal["labels", "axis"] = "axis"


PROMPT = """You read a picture taken from a business document.
If it is not a chart with figures (bar, column, line, pie, area, stacked or grouped), answer
{"is_chart": false}.
If it is, read it into a table and answer JSON with:
- is_chart: true
- title: the chart's title as written, or null
- unit: the unit and scale the chart states as written (e.g. "triệu đồng", "USD", "%"), or null
- category_label: what the categories are (the x axis title, or the legend's subject), or null
- categories: the category labels in the order shown (x axis ticks, pie slices, line points)
- series: one entry per series (legend item; a single unnamed series is named after the unit or
  the title), each with values in the same order as categories, null where none is shown
- values_from: "labels" when every value is printed on the chart, "axis" when you estimated any
  value from the axis
Write labels exactly as they appear, in their language. Numbers as plain numbers: no thousands
separators, no unit, a percent as its number (12.5 for 12,5 %)."""

SCHEMA = ChartReading.model_json_schema()


@dataclass(frozen=True)
class Refusal:
    reason: str


def checked(reading: ChartReading) -> ChartReading | Refusal:
    """The reading when it is a table, else why not."""
    if not reading.is_chart:
        return Refusal("not_a_chart")
    labels = [c.strip() for c in reading.categories]
    if not labels or len(labels) > MAX_CATEGORIES:
        return Refusal("categories")
    if any(not c or len(c) > MAX_LABEL for c in labels) or len(set(labels)) != len(labels):
        return Refusal("category_labels")
    if not reading.series or len(reading.series) > MAX_SERIES:
        return Refusal("series")
    names = [s.name.strip() for s in reading.series]
    if any(not n for n in names) or len(set(names)) != len(names):
        return Refusal("series_names")
    values = [v for s in reading.series for v in s.values]
    if any(len(s.values) != len(labels) for s in reading.series):
        return Refusal("shape")
    if any(v is not None and not math.isfinite(v) for v in values):
        return Refusal("values")
    if sum(v is not None for v in values) < MIN_READ_SHARE * len(values):
        return Refusal("mostly_unread")
    return reading.model_copy(
        update={
            "categories": labels,
            "series": [
                Series(name=n, values=s.values) for n, s in zip(names, reading.series, strict=True)
            ],
        }
    )


def origin_of(reading: ChartReading) -> Origin:
    return "chart_labels" if reading.values_from == "labels" else "chart_axis"


def table_of(reading: ChartReading, element: Element, caption: str | None) -> tables.Table:
    """The checked reading as a document table: a header row, then one row per category."""
    scale = tables.scale_of(f"({reading.unit})") if reading.unit else None
    page, box = element.page_no, element.bbox

    def cell(row: int, col: int, text: str, header: bool) -> tables.Cell:
        return tables.Cell(row, col, 1, 1, text, header, page_no=page, bbox=box)

    cells = [cell(0, 0, reading.category_label or "", True)]
    cells += [cell(0, n, s.name, True) for n, s in enumerate(reading.series, start=1)]
    for r, category in enumerate(reading.categories, start=1):
        cells.append(cell(r, 0, category, False))
        for n, s in enumerate(reading.series, start=1):
            value = s.values[r - 1]
            c = cell(r, n, "" if value is None else _shown(value), False)
            if value is not None:
                number = decimal.Decimal(repr(value))
                if scale is not None and scale.unit == "percent":
                    c.numeric_value, c.unit = number, "percent"
                elif scale is not None:
                    c.numeric_value, c.unit = number * scale.factor, scale.unit
                else:
                    c.numeric_value = number
            cells.append(c)
    body = [c for c in cells if not c.is_header and c.col_idx > 0]
    read = sum(c.numeric_value is not None for c in body)
    return tables.Table(
        element_ref=element.ref,
        page_from=page,
        page_to=page,
        n_rows=len(reading.categories) + 1,
        n_cols=len(reading.series) + 1,
        header_rows=1,
        caption=caption or reading.title,
        cells=cells,
        numeric_share=(decimal.Decimal(read) / len(body)).quantize(decimal.Decimal("0.0001"))
        if body
        else None,
        origin=origin_of(reading),
    )


def _shown(value: float) -> str:
    """The figure as the cell's text: no exponent, no trailing zeros."""
    text = format(decimal.Decimal(repr(value)), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


class Reader:
    """Asks the vision model about pictures, through LiteLLM's OpenAI-compatible chat API."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        timeout: float = 180.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._transport = transport
        self._url = base_url.rstrip("/") + "/v1/chat/completions"
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._model = model
        self._timeout = timeout
        # Set on the first refusal of the endpoint: the rest of the document is not asked.
        self.unavailable: str | None = None

    @classmethod
    def from_env(cls) -> Reader | None:
        """None when no gateway is configured or DOCUMENT_VISION_MODEL is set to "off"."""
        base = os.getenv("LITELLM_BASE_URL", "").strip()
        model = os.getenv("DOCUMENT_VISION_MODEL", DEFAULT_MODEL).strip()
        if not base or model.lower() in ("", "off", "none"):
            return None
        return cls(base, os.getenv("LITELLM_API_KEY", ""), model)

    def read(self, png: bytes, caption: str | None) -> ChartReading | None:
        """The model's reading of one picture; None when the endpoint or the answer fails."""
        if self.unavailable is not None:
            return None
        hint = f"\nThe document captions it: {caption}" if caption else ""
        body = {
            "model": self._model,
            "temperature": 0,
            "max_tokens": 4000,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "chart_reading", "schema": SCHEMA},
            },
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": PROMPT + hint},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": "data:image/png;base64," + base64.b64encode(png).decode()
                            },
                        },
                    ],
                }
            ],
        }
        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                response = client.post(self._url, json=body, headers=self._headers)
        except httpx.HTTPError as exc:
            self.unavailable = f"{type(exc).__name__}: {exc}"
            log.warning("vision model unreachable, pictures stay pictures: %s", self.unavailable)
            return None
        if response.status_code >= 400:
            # A 400 that says images are off (vLLM's --limit-mm-per-prompt) is the endpoint's
            # state, not this picture's: no other picture of the document is sent.
            self.unavailable = f"{response.status_code}: {response.text[:300]}"
            log.warning("vision model refused, pictures stay pictures: %s", self.unavailable)
            return None
        try:
            content = response.json()["choices"][0]["message"]["content"] or ""
            return ChartReading.model_validate(json.loads(_json_part(content)))
        except (KeyError, IndexError, ValueError, ValidationError) as exc:
            log.info("vision model answer not a chart reading: %s", exc)
            return None


def _json_part(content: str) -> str:
    """The JSON object of an answer, past a <think> block or a code fence."""
    start, end = content.find("{"), content.rfind("}")
    return content[start : end + 1] if start >= 0 and end > start else content


def charts_of(
    doc: Any,
    elements: Sequence[Element],
    reader: Reader,
) -> list[tables.Table]:
    """Every picture of the document that the model reads as a chart and the rules accept, as a
    table, in reading order."""
    by_ref = {e.ref: e for e in elements}
    found: list[tables.Table] = []
    asked = 0
    for item in getattr(doc, "pictures", []):
        element = by_ref.get(item.self_ref)
        if element is None or element.kind != "picture":
            continue
        png = _png(item, doc)
        if png is None:
            continue
        if asked >= MAX_PICTURES:
            log.info("chart reading stopped at %d pictures", MAX_PICTURES)
            break
        asked += 1
        caption = " ".join(
            e.text for e in elements if e.kind == "caption" and e.parent_ref == element.ref
        )
        reading = reader.read(png, caption or None)
        if reader.unavailable is not None:
            break
        if reading is None:
            continue
        result = checked(reading)
        if isinstance(result, Refusal):
            if result.reason != "not_a_chart":
                log.info("chart on page %s not read: %s", element.page_no, result.reason)
            continue
        found.append(table_of(result, element, caption or None))
    return found


def _png(item: Any, doc: Any) -> bytes | None:
    """The picture as a PNG no larger than MAX_IMAGE_SIDE; None for an icon or no image."""
    try:
        image = item.get_image(doc)
    except Exception:  # noqa: BLE001 - a picture Docling cannot crop is left a picture
        return None
    if image is None or min(image.size) < MIN_SIDE:
        return None
    if max(image.size) > MAX_IMAGE_SIDE:
        image = image.copy()
        image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="PNG")
    return buffer.getvalue()
