"""A skill version retired (UC-03-06 steps 2-4): the `skill_version.retired` handler.

POST /v1/skill-versions/{id}:retire ends the version (its 30-day transition, BR-97) and may name
a later published version of the same skill whose parameters the old one's runs can keep
passing (replaced_by_version_id). Here what used it moves and its owners are told:

* the session tiles that run the retired version (kind skill_run, spec.skill_version_id) are
  pointed at the replacement and marked for a rerun, so the sessions and the reports rendered
  from them run it from now on;
* agents list a skill, not a version (agent_config.skill_ids): they run whichever version is
  published, so they reach the replacement by themselves, and no catalogue offers the retired
  one any more (only published versions run, modules/skill/routes._runnable);
* every owner concerned (of the agents, the sessions and the reports made from them) is told
  once, in the app, with nothing of the data.

A run already under way finishes on the version it was started with: a run names its version
when it is queued and skill_runs reads it by id, whatever its status since (AC-03-06-03).
Redelivered, the tiles have already moved and each owner was told: nothing happens twice.
"""

from __future__ import annotations

import logging
import uuid

from sqlalchemy import any_, literal, select, update

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import agent, monitor, notify
from libs.dataagent_db.models import workspace as w
from libs.dataagent_db.outbox_relay import Event, Handler

logger = logging.getLogger(__name__)

EVENT_TYPE = "skill_version.retired"


async def retired(event: Event) -> None:
    p = event.payload
    org = event.org_id
    old = uuid.UUID(str(p["skill_version_id"]))
    skill_id = uuid.UUID(str(p["skill_id"]))
    new = uuid.UUID(str(p["replaced_by_version_id"])) if p.get("replaced_by_version_id") else None
    actor = uuid.UUID(str(p["retired_by"])) if p.get("retired_by") else None

    async with scoped_session("svc_workspace", org, actor) as session:
        tiles = (
            await session.execute(
                select(w.Tile.id, w.Tile.spec, w.Workspace.id, w.Workspace.owner_id)
                .join(w.Workspace, w.Workspace.id == w.Tile.workspace_id)
                .where(
                    w.Tile.org_id == org,
                    w.Tile.kind == "skill_run",
                    w.Tile.deleted_at.is_(None),
                    w.Tile.spec["skill_version_id"].astext == str(old),
                )
            )
        ).all()
        if new is not None:
            for tile_id, spec, _, _ in tiles:
                await session.execute(
                    update(w.Tile)
                    .where(w.Tile.id == tile_id)
                    .values(spec={**(spec or {}), "skill_version_id": str(new)}, stale=True)
                )
    sessions = {ws for _, _, ws, _ in tiles}
    owners = {owner for *_, owner in tiles}
    async with scoped_session("svc_agent", org, actor) as session:
        d, c = agent.AgentDef, agent.AgentConfig
        owners |= set(
            (
                await session.scalars(
                    select(d.owner_user_id)
                    .join(c, (c.agent_id == d.id) & (c.version == d.current_config_version))
                    .where(
                        d.org_id == org,
                        d.status != "retired",
                        literal(skill_id) == any_(c.skill_ids),
                    )
                )
            ).all()
        )
    if sessions:
        async with scoped_session("svc_monitor", org) as session:
            owners |= set(
                (
                    await session.scalars(
                        select(monitor.ReportSchedule.owner_id).where(
                            monitor.ReportSchedule.org_id == org,
                            monitor.ReportSchedule.workspace_id.in_(sessions),
                            monitor.ReportSchedule.deleted_at.is_(None),
                        )
                    )
                ).all()
            )
    name = str(p.get("skill_name") or "Kỹ năng")
    title = (
        f"{name}: bản {p.get('version')} ngừng dùng, đã chuyển sang bản {p.get('replaced_by_version')}"
        if new is not None
        else f"{name}: bản {p.get('version')} ngừng dùng sau 30 ngày; chọn bản khác"
    )
    async with scoped_session("svc_notify", org) as session:
        told = set(
            (
                await session.scalars(
                    select(notify.Notification.user_id).where(
                        notify.Notification.source_ref == old,
                        notify.Notification.user_id.in_(owners),
                    )
                )
            ).all()
        )
        for owner in sorted(owners - told, key=str):
            session.add(
                notify.Notification(
                    id=uuid7(),
                    org_id=org,
                    user_id=owner,
                    kind="system",
                    title=title,
                    source_ref=old,
                )
            )
    logger.info(
        "worker-agent | skill version %s retired: %d tiles moved, %d owners told",
        old,
        len(tiles) if new is not None else 0,
        len(owners - told),
    )


HANDLERS: dict[str, Handler] = {EVENT_TYPE: retired}
