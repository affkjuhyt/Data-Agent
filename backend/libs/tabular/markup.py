"""A JSON or XML file read as tables (DA-13, the survey's markup extraction, §3.1).

Systems export records as JSON or XML far more than as spreadsheets: an API's dump, an e-invoice,
an order with its lines. The survey's markup extraction turns such a tree into a relational view;
here by rule, no model, since a file's structure says it:

- the records are the largest list of objects in the file (a top-level list, or the list under a
  key such as {"data": [...]});
- a nested object becomes columns named by their path ("khach_hang.ten"); a list of scalars one
  text column, its items joined;
- a list of objects inside a record (an order's lines) is a child table of its own: one row per
  item, with `dong_cha`, the number of the record it belongs to, which the main table also has
  (`dong`) when it has children;
- XML is read the same way after being turned into that tree: an element's children by tag, a
  tag repeated a list, attributes as fields "@name". A file that declares a DOCTYPE or an ENTITY
  is refused: entity expansion is how an XML file is made to eat a server's memory.

`tables(content, suffix)` gives every table the file holds, the main one first; each is a header
row and rows, which the upload reads as any sheet (libs/tabular/layout).
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any

MAX_DEPTH = 6
SEP = "."
ROW = "dong"
PARENT_ROW = "dong_cha"


class MarkupError(ValueError):
    """The file cannot be read as records; the message says why, for the upload's 422."""


@dataclass
class Table:
    path: str  # where in the file: "" for the main records, "dong_hang" for a child list
    columns: list[str] = field(default_factory=list)
    rows: list[list[Any]] = field(default_factory=list)

    @property
    def grid(self) -> list[list[Any]]:
        return [list(self.columns), *self.rows]


def _records(node: Any, path: str = "", depth: int = 0) -> list[tuple[str, list[dict[str, Any]]]]:
    """Every list of objects in the tree, with its path, outermost first."""
    if depth > MAX_DEPTH:
        return []
    found: list[tuple[str, list[dict[str, Any]]]] = []
    if isinstance(node, list):
        objects = [x for x in node if isinstance(x, dict)]
        if objects and len(objects) >= len(node) / 2:
            found.append((path, objects))
        return found
    if isinstance(node, dict):
        for key, value in node.items():
            found += _records(value, f"{path}{SEP}{key}" if path else str(key), depth + 1)
    return found


def _flat(
    record: dict[str, Any],
    prefix: str = "",
    depth: int = 0,
    lists: frozenset[str] = frozenset(),
) -> tuple[dict[str, Any], dict[str, list[dict[str, Any]]]]:
    """A record's scalar fields by path, and its lists of objects (child tables) by path. A path in
    `lists` is a list even where this record holds one object: XML writes one <line> as an
    element and two as a list, and the single line was spread into the order's columns."""
    out: dict[str, Any] = {}
    children: dict[str, list[dict[str, Any]]] = {}
    for key, value in record.items():
        name = f"{prefix}{SEP}{key}" if prefix else str(key)
        if isinstance(value, dict) and name in lists:
            value = [value]
        if isinstance(value, dict) and depth < MAX_DEPTH:
            scalars, nested = _flat(value, name, depth + 1, lists)
            out.update(scalars)
            children.update(nested)
        elif isinstance(value, list):
            objects = [x for x in value if isinstance(x, dict)]
            if objects:
                children[name] = objects
            else:
                out[name] = "; ".join(str(x) for x in value if x is not None)
        else:
            out[name] = value
    return out, children


def _table(path: str, records: list[dict[str, Any]]) -> tuple[Table, dict[str, Table]]:
    """The records as a table, and their child lists as tables keyed by path."""
    lists = frozenset(path for r in records for path in _flat(r)[1])
    flats = [_flat(r, lists=lists) for r in records]
    columns = list(dict.fromkeys(k for scalars, _ in flats for k in scalars))
    kids: dict[str, Table] = {}
    for n, (_, nested) in enumerate(flats, start=1):
        for child_path, items in nested.items():
            child = kids.setdefault(child_path, Table(child_path))
            for item in items:
                scalars, _deeper = _flat(item)
                child.rows.append([n, scalars])  # columns settled below
    for child in kids.values():
        names = list(dict.fromkeys(k for _, scalars in child.rows for k in scalars))
        child.columns = [PARENT_ROW, *names]
        child.rows = [[n, *(scalars.get(k) for k in names)] for n, scalars in child.rows]
    main = Table(path, columns, [[scalars.get(k) for k in columns] for scalars, _ in flats])
    if kids:
        main.columns = [ROW, *main.columns]
        main.rows = [[n, *row] for n, row in enumerate(main.rows, start=1)]
    return main, kids


def _xml(content: bytes) -> Any:
    # Anywhere in the file: a DOCTYPE may come after a long comment. Without one, no entity can
    # be declared, so neither expansion nor an external entity reaches the parser.
    lowered = content.lower()
    if b"<!doctype" in lowered or b"<!entity" in lowered:
        raise MarkupError("an XML file with a DOCTYPE or an ENTITY is not read")
    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise MarkupError(f"the XML does not parse: {exc}") from exc
    return {_tag(root): _element(root)}


def _tag(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _element(element: ET.Element) -> Any:
    children = list(element)
    attributes = {f"@{_tag_name(k)}": v for k, v in element.attrib.items()}
    text = (element.text or "").strip()
    if not children:
        return {**attributes, "#text": text} if attributes else text
    grouped: dict[str, list[Any]] = {}
    for child in children:
        grouped.setdefault(_tag(child), []).append(_element(child))
    node: dict[str, Any] = dict(attributes)
    for tag, values in grouped.items():
        node[tag] = values if len(values) > 1 else values[0]
    # A container of one repeated tag (<orders><order/><order/></orders>) is that list.
    if len(grouped) == 1 and not attributes and len(next(iter(grouped.values()))) > 1:
        return next(iter(grouped.values()))
    return node


def _tag_name(name: str) -> str:
    return name.rsplit("}", 1)[-1]


def tables(content: bytes, suffix: str) -> list[Table]:
    """The file's tables, the main records first, then their child lists."""
    if suffix == ".json":
        try:
            data = json.loads(content.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MarkupError(f"the JSON does not parse: {exc}") from exc
    elif suffix == ".xml":
        data = _xml(content)
    else:
        raise MarkupError(f"{suffix} is not JSON or XML")
    if isinstance(data, list) and data and all(isinstance(x, dict) for x in data):
        found = [("", data)]
    else:
        found = _records(data)
    if not found:
        if isinstance(data, dict):
            found = [("", [data])]  # one record: a table of one row
        else:
            raise MarkupError("the file holds no records (no list of objects)")
    path, records = max(found, key=lambda f: len(f[1]))
    main, kids = _table(path, records)
    return [main, *kids.values()]
