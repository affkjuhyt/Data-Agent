"""What other api modules may ask the workspace module.

ADR-28: a module asks through the owner's public interface. The agent module records background
tasks whose results land in a session (UC-08-07); svc_agent reads no workspace table, so it asks
here and the answer comes from svc_workspace's own connection.
"""

from __future__ import annotations

import contextlib
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from libs.dataagent_db.models import workspace as ws
from services.api.kernel.auth import Principal
from services.api.kernel.db import transaction
from services.api.modules.workspace import rules
from services.api.modules.workspace.routes import (
    ROLE,
    _hidden_snapshots,
    _permission,
    _snapshot_datasets,
)


async def session_takes_results(
    principal: Principal, data_space: uuid.UUID, workspace_id: uuid.UUID
) -> bool:
    """True when the session is of this Data Space, not deleted, and the caller may edit it."""
    async with transaction(ROLE, principal) as session:
        item = await session.scalar(
            select(ws.Workspace).where(
                ws.Workspace.id == workspace_id,
                ws.Workspace.org_id == principal.org_id,
                ws.Workspace.data_space_id == data_space,
                ws.Workspace.deleted_at.is_(None),
            )
        )
        if item is None:
            return False
        permission = await _permission(session, principal, item)
    return permission is not None and rules.at_least(permission, "edit")


async def session_readable(
    principal: Principal, data_space: uuid.UUID, workspace_id: uuid.UUID
) -> bool:
    """True when the session is of this Data Space, not deleted, and the caller may view it: a
    conversation is put in it (qa.conversation.workspace_id) only then."""
    async with transaction(ROLE, principal) as session:
        item = await session.scalar(
            select(ws.Workspace).where(
                ws.Workspace.id == workspace_id,
                ws.Workspace.org_id == principal.org_id,
                ws.Workspace.data_space_id == data_space,
                ws.Workspace.deleted_at.is_(None),
            )
        )
        if item is None:
            return False
        return await _permission(session, principal, item) is not None


async def tiles_running_skill_versions(
    principal: Principal, version_ids: list[uuid.UUID]
) -> list[tuple[uuid.UUID, uuid.UUID, str, uuid.UUID]]:
    """(tile, workspace, workspace title, owner) of the skill_run tiles on one of these skill
    versions (UC-03-06: where a skill version is used)."""
    if not version_ids:
        return []
    async with transaction(ROLE, principal) as session:
        rows = (
            await session.execute(
                select(ws.Tile.id, ws.Workspace.id, ws.Workspace.title, ws.Workspace.owner_id)
                .join(ws.Workspace, ws.Workspace.id == ws.Tile.workspace_id)
                .where(
                    ws.Tile.org_id == principal.org_id,
                    ws.Tile.kind == "skill_run",
                    ws.Tile.deleted_at.is_(None),
                    ws.Workspace.deleted_at.is_(None),
                    ws.Tile.spec["skill_version_id"].astext.in_([str(v) for v in version_ids]),
                )
            )
        ).all()
    return [(r[0], r[1], r[2], r[3]) for r in rows]


@dataclass(frozen=True)
class SessionTile:
    """A tile as a skill drawn from its session sees it (UC-03-03): what it does, how its last
    run ended, and what that run read. `summary` is None when the run is not the caller's to see
    (a policy limits a table it read for them, AC-02-03-02)."""

    id: uuid.UUID
    kind: str
    title: str | None
    spec: dict[str, Any]
    author_kind: str
    status: str | None
    summary: dict[str, Any] | None
    datasets: frozenset[uuid.UUID]


@dataclass(frozen=True)
class SessionForSkill:
    title: str
    params: dict[str, Any]
    tiles: list[SessionTile]


async def session_for_skill(
    principal: Principal, data_space: uuid.UUID, workspace_id: uuid.UUID
) -> SessionForSkill | None:
    """The live tiles of a session the caller may view, in their order, or None when it is not
    theirs to view or not of this Data Space."""
    async with transaction(ROLE, principal) as session:
        item = await session.scalar(
            select(ws.Workspace).where(
                ws.Workspace.id == workspace_id,
                ws.Workspace.org_id == principal.org_id,
                ws.Workspace.data_space_id == data_space,
                ws.Workspace.deleted_at.is_(None),
            )
        )
        if item is None or await _permission(session, principal, item) is None:
            return None
        tiles = list(
            (
                await session.scalars(
                    select(ws.Tile)
                    .where(ws.Tile.workspace_id == item.id, ws.Tile.deleted_at.is_(None))
                    .order_by(ws.Tile.position, ws.Tile.id)
                )
            ).all()
        )
        latest = [t.latest_snapshot_id for t in tiles if t.latest_snapshot_id is not None]
        snaps = {
            s.id: s
            for s in (
                await session.scalars(select(ws.TileSnapshot).where(ws.TileSnapshot.id.in_(latest)))
            ).all()
        }
        hidden = await _hidden_snapshots(session, principal, list(snaps.values()))
        out = []
        for tile in tiles:
            snap = snaps.get(tile.latest_snapshot_id) if tile.latest_snapshot_id else None
            spec = dict(tile.spec) if isinstance(tile.spec, dict) else {}
            read = _snapshot_datasets(snap) if snap is not None else set()
            # A table tile names its dataset before it has run.
            with contextlib.suppress(ValueError):
                read |= {uuid.UUID(str(spec["dataset_id"]))} if spec.get("dataset_id") else set()
            shown = snap is not None and snap.id not in hidden
            out.append(
                SessionTile(
                    id=tile.id,
                    kind=tile.kind,
                    title=tile.title,
                    spec=spec,
                    author_kind=tile.author_kind,
                    status=snap.status if snap is not None else None,
                    summary=dict(snap.summary or {}) if shown and snap is not None else None,
                    datasets=frozenset(read),
                )
            )
        return SessionForSkill(
            title=item.title,
            params=dict(item.params) if isinstance(item.params, dict) else {},
            tiles=out,
        )
