"""Where the platform keeps the tables it materialises (AC-04-06-05).

Loaded data lands in a schema of its Data Space, ws_<the space's id as hex>, made on first write
by public.da_checked_schema (backend/schema/csdl/routines/workspace.sql), the one gate every
writer goes through. Uploads, pipelines and derived tables are still in the shared schema
workspace. A dataset in either is read on the platform database, whether or not a source stands
behind it (an ingested copy names the source it was loaded from).
"""

from __future__ import annotations

import re
import uuid
from typing import Any

SHARED = "workspace"
# The Data Spaces' schemas, as a SQL LIKE pattern (an underscore escaped).
LIKE = "ws\\_%"
_SPACE = re.compile(r"ws_[0-9a-f]{32}")


def schema_for(space_id: uuid.UUID) -> str:
    """The schema a Data Space's loaded tables are in."""
    return f"ws_{space_id.hex}"


def on_platform(schema_name: str | None) -> bool:
    """Whether a dataset in this schema is a table the platform wrote, read on its database."""
    return schema_name == SHARED or bool(schema_name and _SPACE.fullmatch(schema_name))


def platform_dataset(dataset: Any) -> bool:
    """Whether a catalog dataset is a table the platform wrote, read on its database: one in the
    shared schema with no source behind it (an upload, a pipeline's), or one in its own Data
    Space's schema (a loaded copy). Never one a scan found on a source, whatever its schema is
    called there: a remote schema named workspace or ws_... is the source's, not the platform's
    (security review of 57f42317)."""
    if dataset.schema_name == SHARED:
        return dataset.source_id is None
    return bool(dataset.data_space_id) and dataset.schema_name == schema_for(dataset.data_space_id)
