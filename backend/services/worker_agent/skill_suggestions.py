"""The nightly skill-suggestion scan (UC-03-07 steps 1-2, BR-98).

Once a night per organisation (schedules/targets.py, kind skill-suggestions) the analysis sessions
of the last WINDOW are read as chains of steps: each live tile but a text one, in the session's
order, as its kind, the metric it reads and the operation it applies. A chain of at least
MIN_STEPS seen in MIN_SESSIONS sessions of one Data Space, by MIN_PEOPLE people, becomes one
skill_suggestion: its pattern (the steps, a name drawn from them, the parameters the sessions
declare), the sessions and how many people. Three sessions of one person are their own habit, not
a shared way of working, and suggest nothing.

The pattern is structure only (BR-98): no tile title, SQL, code, value or result of any session,
since whoever reads the suggestion may not have written them. A session whose owner has left the
Data Space still counts, and gives nothing of its own beyond its steps' shape: not even the names
of its parameters (AC-03-07-04).

The pattern carries `key`, a hash of the chain, so a later night finds its suggestion again: an
open one gets the sessions seen since, an accepted one is left alone, and a dismissed one is not
suggested again before its dismissed_until (90 days, AC-03-07-03). `python -m
services.worker_agent.skill_suggestions <org_id>` runs it once by hand.
"""

from __future__ import annotations

import asyncio
import datetime
import hashlib
import json
import logging
import sys
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import and_, or_, select

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import org, skill
from libs.dataagent_db.models import workspace as w

logger = logging.getLogger(__name__)

WORKSPACE_ROLE = "svc_workspace"
SKILL_ROLE = "svc_skill"
# svc_agent reads schema org (org_read): who is still a member of the Data Space.
MEMBER_ROLE = "svc_agent"
WINDOW = datetime.timedelta(days=30)
MIN_STEPS = 2
MIN_SESSIONS = 3
MIN_PEOPLE = 2
# What a step's shape is read from: the metric a tile reads and the operation it applies. The
# rest of a spec (its SQL, code, question, labels) is the session's content.
METRIC_KEYS = ("metric", "metric_code")
OP_KEYS = ("op", "operation")
KIND_LABEL = {
    "question": "Câu hỏi",
    "sql": "Truy vấn",
    "table": "Bảng",
    "chart": "Biểu đồ",
    "skill_run": "Kỹ năng",
    "agent_result": "Kết quả agent",
}
SKIP = frozenset({"text"})


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def step_of(kind: str, spec: Any) -> dict[str, str]:
    """A tile's shape: its kind, and the metric and operation when it names them."""
    spec = spec if isinstance(spec, dict) else {}
    step = {"kind": kind}
    metric = next((spec[k] for k in METRIC_KEYS if isinstance(spec.get(k), str)), None)
    op = next((spec[k] for k in OP_KEYS if isinstance(spec.get(k), str)), None)
    if kind == "chart" and isinstance(spec.get("type"), str):
        op = op or spec["type"]
    if kind == "skill_run":
        op = op or "skill"
    if isinstance(spec.get("python"), str):
        step["kind"] = "python"
    if metric:
        step["metric"] = metric[:80]
    if op:
        step["op"] = op[:40]
    return step


def chain_key(steps: list[dict[str, str]]) -> str:
    return hashlib.sha256(json.dumps(steps, sort_keys=True).encode()).hexdigest()[:32]


@dataclass
class _Seen:
    steps: list[dict[str, str]]
    sessions: list[uuid.UUID] = field(default_factory=list)
    owners: set[uuid.UUID] = field(default_factory=set)
    # (owner, the session's parameter names), for the parameters of members only.
    params: list[tuple[uuid.UUID, list[str]]] = field(default_factory=list)


async def _chains(
    org_id: uuid.UUID, since: datetime.datetime
) -> dict[tuple[uuid.UUID, str], _Seen]:
    async with scoped_session(WORKSPACE_ROLE, org_id) as session:
        items = (
            await session.execute(
                select(
                    w.Workspace.id,
                    w.Workspace.data_space_id,
                    w.Workspace.owner_id,
                    w.Workspace.params,
                )
                .where(
                    w.Workspace.org_id == org_id,
                    w.Workspace.deleted_at.is_(None),
                    w.Workspace.updated_at >= since,
                )
                .order_by(w.Workspace.created_at, w.Workspace.id)
            )
        ).all()
        tiles = (
            (
                await session.execute(
                    select(w.Tile.workspace_id, w.Tile.kind, w.Tile.spec)
                    .where(
                        w.Tile.workspace_id.in_([i[0] for i in items]),
                        w.Tile.deleted_at.is_(None),
                    )
                    .order_by(w.Tile.workspace_id, w.Tile.position, w.Tile.id)
                )
            ).all()
            if items
            else []
        )
    steps_of: dict[uuid.UUID, list[dict[str, str]]] = defaultdict(list)
    for workspace_id, kind, spec in tiles:
        if kind not in SKIP:
            steps_of[workspace_id].append(step_of(kind, spec))
    seen: dict[tuple[uuid.UUID, str], _Seen] = {}
    for workspace_id, space, owner, params in items:
        steps = steps_of.get(workspace_id, [])
        if len(steps) < MIN_STEPS:
            continue
        found = seen.setdefault((space, chain_key(steps)), _Seen(steps))
        found.sessions.append(workspace_id)
        found.owners.add(owner)
        names = sorted(str(k) for k in params) if isinstance(params, dict) else []
        found.params.append((owner, names))
    return seen


async def _members(org_id: uuid.UUID, space: uuid.UUID, people: set[uuid.UUID]) -> set[uuid.UUID]:
    """Who of `people` is still a member of the Data Space, in person (a live seat)."""
    now = _now()
    member = org.DataSpaceMember
    async with scoped_session(MEMBER_ROLE, org_id) as session:
        return set(
            (
                await session.scalars(
                    select(member.principal_id).where(
                        member.data_space_id == space,
                        member.principal_type == "user",
                        member.principal_id.in_(people),
                        or_(member.valid_until.is_(None), member.valid_until > now),
                    )
                )
            ).all()
        )


def pattern_of(found: _Seen, key: str, members: set[uuid.UUID]) -> dict[str, Any]:
    """The suggestion's pattern: the steps' shape, a name made of them, and the parameters the
    sessions of members declare, as strings (the author of the skill sets their types)."""
    names = sorted({n for owner, ns in found.params if owner in members for n in ns})
    label = " → ".join(
        KIND_LABEL.get(s["kind"], s["kind"]) + (f" {s['metric']}" if s.get("metric") else "")
        for s in found.steps
    )
    return {
        "key": key,
        "name": label[:200],
        "category": "custom",
        "steps": found.steps,
        "params_schema": {
            "type": "object",
            "properties": {n: {"type": "string"} for n in names},
        },
    }


async def scan(org_id: uuid.UUID, now: datetime.datetime | None = None) -> int:
    """Writes this organisation's suggestions for tonight; returns how many it made or renewed."""
    now = now or _now()
    seen = await _chains(org_id, now - WINDOW)
    wanted = {
        (space, key): found
        for (space, key), found in seen.items()
        if len(found.sessions) >= MIN_SESSIONS and len(found.owners) >= MIN_PEOPLE
    }
    if not wanted:
        return 0
    done = 0
    for (space, key), found in wanted.items():
        members = await _members(org_id, space, found.owners)
        pattern = pattern_of(found, key, members)
        async with scoped_session(SKILL_ROLE, org_id) as session:
            s = skill.SkillSuggestion
            earlier = list(
                (
                    await session.scalars(
                        select(s)
                        .where(
                            s.org_id == org_id,
                            s.data_space_id == space,
                            s.pattern["key"].astext == key,
                            or_(
                                s.status.in_(("open", "accepted")),
                                and_(s.status == "dismissed", s.dismissed_until > now),
                            ),
                        )
                        .with_for_update()
                    )
                ).all()
            )
            if any(e.status != "open" for e in earlier):
                continue  # accepted, or dismissed until later (AC-03-07-03)
            if earlier:
                row = earlier[0]
                row.pattern, row.session_ids = pattern, found.sessions
                row.user_count, row.updated_at = len(found.owners), now
            else:
                session.add(
                    skill.SkillSuggestion(
                        id=uuid7(),
                        org_id=org_id,
                        data_space_id=space,
                        pattern=pattern,
                        session_ids=found.sessions,
                        user_count=len(found.owners),
                    )
                )
            done += 1
    logger.info("worker-agent | skill suggestions of %s: %d", org_id, done)
    return done


if __name__ == "__main__":  # pragma: no cover
    logging.basicConfig(level=logging.INFO)
    print(asyncio.run(scan(uuid.UUID(sys.argv[1]))))
