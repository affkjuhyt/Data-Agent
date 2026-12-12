"""Which datasets are the platform's own tables (libs/dataagent_db/space_schema), and what a scan
leaves out (security review of 57f42317)."""

from __future__ import annotations

import types
import uuid

import pytest

from libs.dataagent_db import space_schema
from services.worker_agent import schema_scans

pytestmark = [pytest.mark.unit]

SPACE = uuid.uuid4()


def _dataset(schema: str, source: uuid.UUID | None, space: uuid.UUID = SPACE) -> object:
    return types.SimpleNamespace(schema_name=schema, source_id=source, data_space_id=space)


@pytest.mark.req("AC-04-06-05")
def test_a_source_schema_named_like_the_platforms_is_never_read_on_the_platform() -> None:
    own = space_schema.schema_for(SPACE)
    # An upload: the shared schema, no source.
    assert space_schema.platform_dataset(_dataset("workspace", None))
    # A loaded copy: its own Data Space's schema, whatever source it came from.
    assert space_schema.platform_dataset(_dataset(own, uuid.uuid4()))
    # A source's schema called workspace, or another Data Space's name: the source's tables.
    assert not space_schema.platform_dataset(_dataset("workspace", uuid.uuid4()))
    assert not space_schema.platform_dataset(_dataset(space_schema.schema_for(uuid.uuid4()), None))
    assert not space_schema.platform_dataset(_dataset("sales", None))


def test_a_scan_leaves_out_a_schema_named_like_the_platforms() -> None:
    found = [
        {"schema_name": "workspace", "table_name": "orders"},
        {"schema_name": space_schema.schema_for(SPACE), "table_name": "rates"},
        {"schema_name": "sales", "table_name": "orders"},
    ]
    kept, refused = schema_scans.not_platform_named(found)
    assert [f"{k['schema_name']}.{k['table_name']}" for k in kept] == ["sales.orders"]
    assert [r["table"] for r in refused] == [
        "workspace.orders",
        f"{space_schema.schema_for(SPACE)}.rates",
    ]
