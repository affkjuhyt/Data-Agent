"""Every in-app link the backend writes is listed for the frontend, which checks each opens a page
(notifications.test.tsx). Regenerate the list in the repo suite's image (Python 3.12, pytest):
`docker run --rm -v "$PWD":/src -w /src dataagent-test/repo:latest python tests/unit/repo/test_notification_links.py`."""

from __future__ import annotations

import ast
import json
import pathlib

import pytest

pytestmark = [pytest.mark.unit]

ROOT = pathlib.Path(__file__).parents[3]
SERVICES = ROOT / "backend" / "services"
LISTED = ROOT / "frontend" / "src" / "features" / "notifications" / "backendLinks.json"


def _template(node: ast.expr) -> str | None:
    """`f"/data/source/{id}"` as `/data/source/<id>`; an absolute link drops its leading app URL."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        parts: list[str] = [node.value]
    elif isinstance(node, ast.JoinedStr):
        parts = [v.value if isinstance(v, ast.Constant) else "<id>" for v in node.values]
        if parts[0] == "<id>" and len(parts) > 1 and parts[1].startswith("/"):
            parts = parts[1:]
    else:
        return None
    link = "".join(parts)
    return link if link.startswith("/") else None


def _is_link(node: ast.expr) -> bool:
    return (isinstance(node, ast.Name) and node.id == "link") or (
        isinstance(node, ast.Attribute) and node.attr == "link"
    )


def _link_values(tree: ast.AST):
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.keyword)
            and node.arg == "link"
            or isinstance(node, ast.AnnAssign)
            and node.value is not None
            and _is_link(node.target)
        ):
            yield node.value
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if _is_link(target):
                    yield node.value
                elif isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple):
                    for name, value in zip(target.elts, node.value.elts, strict=False):
                        if _is_link(name):
                            yield value


def backend_links() -> list[str]:
    found = {
        link
        for path in SERVICES.rglob("*.py")
        for value in _link_values(ast.parse(path.read_text(encoding="utf-8")))
        if (link := _template(value))
    }
    return sorted(found)


def test_the_frontend_checks_every_link_the_backend_writes() -> None:
    listed = json.loads(LISTED.read_text(encoding="utf-8"))
    assert (
        listed == backend_links()
    ), f"{LISTED.relative_to(ROOT)} is stale: regenerate it (this module's docstring)"


if __name__ == "__main__":
    LISTED.write_text(json.dumps(backend_links(), indent=2) + "\n", encoding="utf-8")
