"""Every grant worker-agent opens tools by (data_scope.GRANTED_TOOLS) is a code of the tool
register: a code GET /v1/tools never lists could never be given to an agent."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

pytestmark = [pytest.mark.unit]

ROOT = Path(__file__).resolve().parents[3]


def _granted_keys() -> set[str]:
    source = (ROOT / "backend/services/worker_agent/data_scope.py").read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.AnnAssign | ast.Assign):
            targets = [node.target] if isinstance(node, ast.AnnAssign) else node.targets
            if any(isinstance(t, ast.Name) and t.id == "GRANTED_TOOLS" for t in targets):
                assert isinstance(node.value, ast.Dict)
                return {ast.literal_eval(k) for k in node.value.keys if k is not None}
    raise AssertionError("GRANTED_TOOLS not found")


def test_every_grant_that_opens_tools_is_a_registered_tool() -> None:
    seed = json.loads((ROOT / "backend/alembic/seed/tool_def.json").read_text(encoding="utf-8"))
    registered = {row["code"] for row in seed}
    assert _granted_keys() <= registered
