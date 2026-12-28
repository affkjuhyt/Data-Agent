"""The organisation's AI settings (governance.ai_setting): one versioned row per key, every write
audited with the value it replaced."""

from __future__ import annotations

import datetime
import json
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db import uuid7
from libs.dataagent_db.models import governance
from services.api.kernel.auth import Principal
from services.api.kernel.problems import Problem

# Tasks that never go to a frontier model (model_config CHECK, BR-180).
LOCAL_ONLY_TASKS = {"embedding", "reranking", "ocr", "pii_classification", "sql_generation"}


def _outbox(
    session: AsyncSession,
    principal: Principal,
    aggregate_type: str,
    aggregate_id: Any,
    event_type: str,
    **payload: Any,
) -> None:
    session.add(
        governance.Outbox(
            id=uuid7(),
            org_id=principal.org_id,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            event_type=event_type,
            payload=json.loads(json.dumps(payload, default=str)),
        )
    )


async def setting(
    session: AsyncSession, org_id: uuid.UUID, key: str, *, lock: bool = False
) -> governance.AiSetting | None:
    query = select(governance.AiSetting).where(
        governance.AiSetting.org_id == org_id, governance.AiSetting.key == key
    )
    row: governance.AiSetting | None = await session.scalar(
        query.with_for_update() if lock else query
    )
    return row


async def write_setting(
    session: AsyncSession,
    principal: Principal,
    key: str,
    value: Any,
    *,
    expected_version: int | None = None,
) -> governance.AiSetting:
    """Set `key` to `value` (a new version), with the old value in the audit trail. With
    `expected_version` (0: never set) a write over a version the caller did not read is a 409."""
    stamp = datetime.datetime.now(datetime.UTC)
    row = await setting(session, principal.org_id, key, lock=True)
    if expected_version is not None and expected_version != (row.version if row else 0):
        raise Problem(409, "conflict", "Quy định này vừa được người khác đổi; tải lại rồi lưu lại.")
    before = None
    if row is None:
        row = governance.AiSetting(
            id=uuid7(),
            org_id=principal.org_id,
            key=key,
            value=value,
            version=1,
            created_by=principal.user_id,
            updated_by=principal.user_id,
            created_at=stamp,
            updated_at=stamp,
        )
        session.add(row)
    else:
        before = {"value": row.value, "version": row.version}
        row.value = value
        row.version += 1
        row.updated_by, row.updated_at = principal.user_id, stamp
    await session.flush()
    _outbox(
        session,
        principal,
        "ai_setting",
        row.id,
        "audit.requested",
        action="ai_setting.put",
        object_kind="ai_setting",
        object_id=row.id,
        actor_id=principal.user_id,
        client_id=principal.client_id,
        before=before,
        after={"value": row.value, "version": row.version},
    )
    _outbox(
        session, principal, "ai_setting", row.id, "ai_setting.changed", key=key, version=row.version
    )
    return row
