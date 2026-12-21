"""The Data Space's reusable value-domains as the planner reads them (agentic/data_elements.py, DF-36):
the elements the question names come first, each with its type and domain (unit, decimals, range,
allowed values, example)."""

from __future__ import annotations

import pytest

from services.worker_agent.agentic import data_elements
from services.worker_agent.agentic.data_elements import DataElement

pytestmark = pytest.mark.unit


def _el(code: str, name: str, match_norm: str, **kw: object) -> DataElement:
    base: dict[str, object] = {
        "code": code,
        "name": name,
        "match_norm": match_norm,
        "description": "",
        "base_type": "text",
        "unit": None,
        "decimals": None,
        "value_format": None,
        "min_value": None,
        "max_value": None,
        "min_length": None,
        "max_length": None,
        "validation_pattern": None,
        "allowed_values": (),
        "example_value": None,
    }
    base.update(kw)
    return DataElement(**base)  # type: ignore[arg-type]


TIEN = _el(
    "TIEN_VND",
    "Số tiền (VND)",
    "tien_vnd so tien vnd",
    description="Số tiền bằng đồng, không âm",
    base_type="decimal",
    unit="đồng",
    decimals=0,
    min_value="0",
    example_value="1000000",
)
STATUS = _el(
    "MA_TRANG_THAI",
    "Mã trạng thái",
    "ma_trang_thai ma trang thai",
    base_type="enum",
    allowed_values=("MO", "DONG", "HUY"),
)


def test_the_element_the_question_names_comes_first_with_its_domain() -> None:
    block = data_elements.render("Tổng số tiền giải ngân?", [STATUS, TIEN])
    lines = block.splitlines()
    assert lines[0] == "<data_elements>" and lines[-1] == "</data_elements>"
    # TIEN_VND is named by the question ("tiền"), so it leads.
    assert lines[1].startswith("- TIEN_VND (Số tiền (VND)): kiểu decimal")
    assert "đơn vị đồng" in lines[1]
    assert "0 chữ số thập phân" in lines[1]
    assert "khoảng 0…+∞" in lines[1]
    assert "ví dụ 1000000" in lines[1]
    assert lines[2].startswith("- MA_TRANG_THAI (Mã trạng thái): kiểu enum")
    assert "giá trị: MO, DONG, HUY" in lines[2]


def test_no_elements_render_to_empty() -> None:
    assert data_elements.render("bất kỳ", []) == ""
