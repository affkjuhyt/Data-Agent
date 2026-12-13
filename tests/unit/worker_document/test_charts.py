"""DA-16: a chart in a document read into a table (worker_document/charts.py): the vision model's
reading checked by rule, turned into a table with its unit and scale, and its origin said; an
endpoint that refuses images leaves every picture a picture and is asked once."""

from __future__ import annotations

import decimal
import json
from typing import Any

import httpx
import pytest

pytest.importorskip("docling_core")

from docling_core.types.doc import (  # noqa: E402
    BoundingBox,
    DocItemLabel,
    DoclingDocument,
    ImageRef,
    ProvenanceItem,
)
from PIL import Image  # noqa: E402

from services.worker_document import charts  # noqa: E402
from services.worker_document import docling_adapter as da  # noqa: E402

pytestmark = [pytest.mark.unit, pytest.mark.req("DA-16")]

BARS = {
    "is_chart": True,
    "title": "Doanh thu Internet theo nhóm vùng",
    "unit": "triệu đồng",
    "category_label": "Nhóm vùng",
    "categories": ["Europe", "North America", "Pacific"],
    "series": [
        {"name": "2012", "values": [1969.4, 1744.7, 2128.4]},
        {"name": "2013", "values": [4919.3, 6547.7, None]},
    ],
    "values_from": "labels",
}


def _reading(**changes: Any) -> charts.ChartReading:
    return charts.ChartReading.model_validate({**BARS, **changes})


def _picture() -> da.Element:
    box = {"l": 10.0, "t": 20.0, "r": 300.0, "b": 200.0, "coord_origin": "TOPLEFT"}
    return da.Element("#/pictures/0", 3, "picture", "", page_no=2, bbox=box)


def test_a_bar_chart_becomes_a_table_with_its_scale_unit_and_origin() -> None:
    reading = charts.checked(_reading())
    assert isinstance(reading, charts.ChartReading)
    table = charts.table_of(reading, _picture(), "Hình 3. Doanh thu theo vùng")
    assert (table.n_rows, table.n_cols, table.header_rows) == (4, 3, 1)
    assert table.origin == "chart_labels" and table.caption == "Hình 3. Doanh thu theo vùng"
    grid = {(c.row_idx, c.col_idx): c for c in table.cells}
    assert [grid[(0, n)].text for n in range(3)] == ["Nhóm vùng", "2012", "2013"]
    assert all(grid[(0, n)].is_header for n in range(3))
    assert grid[(2, 0)].text == "North America" and not grid[(2, 0)].is_header
    # "triệu đồng": the figure times 10^6, in VND, as a table's caption would say it.
    assert grid[(2, 2)].numeric_value == decimal.Decimal("6547.7") * 10**6
    assert grid[(2, 2)].unit == "VND" and grid[(2, 2)].text == "6547.7"
    # A value the chart does not show is an empty cell, not a zero.
    assert grid[(3, 2)].numeric_value is None and grid[(3, 2)].text == ""
    assert table.numeric_share == decimal.Decimal("0.8333")
    # Every cell points at the chart, so a cited figure outlines it.
    assert {(c.page_no, c.bbox["l"]) for c in table.cells} == {(2, 10.0)}


def test_estimated_figures_and_percent_say_so() -> None:
    reading = charts.checked(_reading(values_from="axis", unit="%"))
    assert isinstance(reading, charts.ChartReading)
    table = charts.table_of(reading, _picture(), None)
    assert table.origin == "chart_axis" and table.caption == BARS["title"]
    cell = next(c for c in table.cells if (c.row_idx, c.col_idx) == (1, 1))
    assert cell.unit == "percent" and cell.numeric_value == decimal.Decimal("1969.4")
    # No unit stated: the figures as read.
    plain = charts.checked(_reading(unit=None))
    assert isinstance(plain, charts.ChartReading)
    cell = next(c for c in charts.table_of(plain, _picture(), None).cells if c.row_idx == 1)
    assert cell.text == "Europe"
    figure = next(
        c
        for c in charts.table_of(plain, _picture(), None).cells
        if (c.row_idx, c.col_idx) == (1, 1)
    )
    assert figure.numeric_value == decimal.Decimal("1969.4") and figure.unit is None


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"is_chart": False}, "not_a_chart"),
        ({"categories": []}, "categories"),
        ({"categories": ["A", "A", "B"]}, "category_labels"),
        ({"categories": ["A", " ", "B"]}, "category_labels"),
        ({"series": []}, "series"),
        (
            {"series": [{"name": "x", "values": [1, 2, 3]}, {"name": "x", "values": [1, 2, 3]}]},
            "series_names",
        ),
        ({"series": [{"name": "x", "values": [1, 2]}]}, "shape"),
        ({"series": [{"name": "x", "values": [1, None, None]}]}, "mostly_unread"),
        ({"series": [{"name": "x", "values": [1, float("inf"), 2]}]}, "values"),
    ],
)
def test_a_reading_that_is_not_a_table_is_refused(changes: dict[str, Any], reason: str) -> None:
    result = charts.checked(_reading(**changes))
    assert isinstance(result, charts.Refusal) and result.reason == reason


def _answer(payload: dict[str, Any]) -> dict[str, Any]:
    return {"choices": [{"message": {"content": json.dumps(payload)}}]}


def _document(pictures: int = 2, side: int = 300) -> tuple[DoclingDocument, list[da.Element]]:
    doc = DoclingDocument(name="report")
    elements = []
    for n in range(pictures):
        image = Image.new("RGB", (side, side), "white")
        prov = ProvenanceItem(
            page_no=1, bbox=BoundingBox(l=0, t=side, r=side, b=0), charspan=(0, 0)
        )
        item = doc.add_picture(image=ImageRef.from_pil(image, dpi=72), prov=prov)
        elements.append(da.Element(item.self_ref, n, "picture", "", page_no=1))
    doc.add_text(label=DocItemLabel.TEXT, text="Ghi chú")
    return doc, elements


def test_charts_of_reads_each_picture_and_keeps_only_charts() -> None:
    seen: list[dict[str, Any]] = []
    answers = iter([_answer({"is_chart": False}), _answer(BARS)])

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body)
        return httpx.Response(200, json=next(answers))

    reader = charts.Reader(
        "http://litellm:8500", "key", "vision", transport=httpx.MockTransport(handler)
    )
    doc, elements = _document()
    found = charts.charts_of(doc, elements, reader)
    assert len(seen) == 2 and seen[0]["model"] == "vision"
    image = seen[0]["messages"][0]["content"][1]["image_url"]["url"]
    assert image.startswith("data:image/png;base64,")
    assert seen[0]["response_format"]["type"] == "json_schema"
    assert [t.element_ref for t in found] == [elements[1].ref]
    assert found[0].origin == "chart_labels"


def test_an_endpoint_that_refuses_images_is_asked_once() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            400, json={"error": {"message": "At most 0 image(s) may be provided"}}
        )

    reader = charts.Reader(
        "http://litellm:8500", "", "vision", transport=httpx.MockTransport(handler)
    )
    doc, elements = _document(pictures=3)
    assert charts.charts_of(doc, elements, reader) == []
    assert calls == 1 and reader.unavailable is not None and "400" in reader.unavailable


def test_an_icon_is_not_sent_and_an_answer_that_is_no_reading_is_skipped() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "<think>…</think> sorry"}}]}
        )

    reader = charts.Reader(
        "http://litellm:8500", "", "vision", transport=httpx.MockTransport(handler)
    )
    doc, elements = _document(pictures=1, side=40)
    assert charts.charts_of(doc, elements, reader) == [] and calls == 0
    doc, elements = _document(pictures=1)
    assert charts.charts_of(doc, elements, reader) == [] and calls == 1
    assert reader.unavailable is None


def test_the_reader_is_off_without_a_gateway_or_when_turned_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("LITELLM_BASE_URL", raising=False)
    assert charts.Reader.from_env() is None
    monkeypatch.setenv("LITELLM_BASE_URL", "http://litellm:8500")
    monkeypatch.setenv("DOCUMENT_VISION_MODEL", "off")
    assert charts.Reader.from_env() is None
    monkeypatch.delenv("DOCUMENT_VISION_MODEL")
    assert charts.Reader.from_env() is not None
