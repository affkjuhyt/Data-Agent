"""DA-13: a JSON or XML file read as tables (libs/tabular/markup.py): the largest list of records,
nested objects as path columns, a list of objects inside a record as a child table joined by the
record's number, XML by tag and attribute; a DOCTYPE refused."""

from __future__ import annotations

import json

import pytest

from libs.tabular import markup

pytestmark = [pytest.mark.unit, pytest.mark.req("DA-13")]

ORDERS = {
    "exported_at": "2026-12-13",
    "data": [
        {
            "so_don": "DH-1",
            "khach_hang": {"ten": "Cty A", "vung": "Bắc"},
            "nhan": ["gấp", "VIP"],
            "dong_hang": [{"sp": "Xe đạp", "sl": 2}, {"sp": "Mũ", "sl": 1}],
        },
        {"so_don": "DH-2", "khach_hang": {"ten": "Cty B"}, "dong_hang": [{"sp": "Bình", "sl": 5}]},
    ],
}


def test_records_nested_objects_and_a_child_list() -> None:
    main, lines = markup.tables(json.dumps(ORDERS).encode(), ".json")
    assert main.path == "data"
    assert main.columns == ["dong", "so_don", "khach_hang.ten", "khach_hang.vung", "nhan"]
    assert main.rows == [
        [1, "DH-1", "Cty A", "Bắc", "gấp; VIP"],
        [2, "DH-2", "Cty B", None, None],
    ]
    assert lines.path == "dong_hang"
    assert lines.grid == [
        ["dong_cha", "sp", "sl"],
        [1, "Xe đạp", 2],
        [1, "Mũ", 1],
        [2, "Bình", 5],
    ]


def test_a_top_level_list_and_a_single_record() -> None:
    [only] = markup.tables(b'[{"a": 1}, {"a": 2, "b": "x"}]', ".json")
    assert only.grid == [["a", "b"], [1, None], [2, "x"]]
    [one] = markup.tables(b'{"ten": "Cty A", "von": 10}', ".json")
    assert one.grid == [["ten", "von"], ["Cty A", 10]]


def test_xml_by_tag_attribute_and_repeated_elements() -> None:
    xml = (
        b'<?xml version="1.0"?><orders><order id="1"><customer>Cty A</customer>'
        b"<line><sp>Xe</sp><sl>2</sl></line><line><sp>Mu</sp><sl>1</sl></line></order>"
        b'<order id="2"><customer>Cty B</customer><line><sp>Binh</sp><sl>5</sl></line></order></orders>'
    )
    main, *children = markup.tables(xml, ".xml")
    assert main.columns[:3] == ["dong", "@id", "customer"]
    assert [r[1:3] for r in main.rows] == [["1", "Cty A"], ["2", "Cty B"]]
    # One <line> is an element and two a list in XML: both orders' lines are child rows.
    assert children[0].grid[1:] == [[1, "Xe", "2"], [1, "Mu", "1"], [2, "Binh", "5"]]
    assert "line.sp" not in main.columns


@pytest.mark.parametrize(
    "content",
    [
        b'<!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>',
        b"<!-- " + b"y" * 5000 + b' --><!DOCTYPE x SYSTEM "file:///etc/passwd"><x/>',
    ],
)
def test_an_xml_file_with_a_doctype_is_refused(content: bytes) -> None:
    with pytest.raises(markup.MarkupError, match="DOCTYPE"):
        markup.tables(content, ".xml")


def test_a_file_that_is_no_records_is_refused() -> None:
    with pytest.raises(markup.MarkupError):
        markup.tables(b"[1, 2, 3]", ".json")
    with pytest.raises(markup.MarkupError):
        markup.tables(b"{not json", ".json")


def test_a_utf16_doctype_is_refused_by_the_parser() -> None:
    """A byte scan for "<!doctype" missed one in UTF-16 (the security review of 91caa904)."""
    xml = '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE x [<!ENTITY a "aa">]><x>&a;</x>'
    with pytest.raises(markup.MarkupError, match="DOCTYPE"):
        markup.tables(xml.encode("utf-16"), ".xml")


def test_wide_or_long_files_are_capped_and_a_first_read_builds_few_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wide = json.dumps([{f"k{i}": i} for i in range(markup.MAX_COLUMNS + 1)]).encode()
    with pytest.raises(markup.MarkupError, match="fields"):
        markup.tables(wide, ".json")
    monkeypatch.setattr(markup, "MAX_RECORDS", 10)
    with pytest.raises(markup.MarkupError, match="rows"):
        markup.tables(json.dumps([{"a": i} for i in range(11)]).encode(), ".json")
    monkeypatch.setattr(markup, "MAX_RECORDS", 500_000)
    [first] = markup.tables(json.dumps([{"a": i} for i in range(50)]).encode(), ".json", max_rows=5)
    assert len(first.rows) == 5 and first.total == 50
