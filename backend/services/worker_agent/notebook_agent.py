"""An agent asked in a notebook tile (UC-02-06 step 2): the `tile.agent_requested` handler.

A person adds a question tile naming an agent invited to the session (POST /v1/workspaces/{id}/
tiles with spec.agent_id; the api checks it is one of the session's agent_helper participants).
The agent answers it as an Ask turn does (questions.py, agentic/engine.py), with two bounds:

* the rights are the person's who asked (BR-07): every query runs as them, so an agent that may
  read the whole country, asked by someone who may read the North, reads the North
  (AC-02-06-06);
* the agent's own data_scope narrows what its tools read (data_scope.py), as an agent version's
  eval run does: a table outside it is refused before anything runs (AC-02-06-05).

The turn is recorded as one run of that agent, at its configuration in force (turn_trace.turn),
and the tile names the run. What it found becomes the agent's tiles (AC-02-06-01): one SQL tile per
query its figures were read from (the SQL as compiled, before the person's row policies were
bound in), and a chart drawn from the first; each is the agent's (author_kind agent), depends on
the tile asked and names it in spec.derived_from_tile_id. A turn refused for want of rights
leaves the tile failed, saying so and pointing at the access request; any other refusal says why.

The conversation the turn needs is the person's, tied to the session (workspace_id). Redelivered,
a tile that already names its run is left as it is.
"""

from __future__ import annotations

import datetime
import logging
import uuid
from typing import Any

from sqlalchemy import func, select

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import agent
from libs.dataagent_db.models import query as q
from libs.dataagent_db.models import workspace as w
from services.worker_agent import asking, questions, turn_trace
from services.worker_agent.events import Event, Handler
from services.worker_agent.query.executor import ROLE as QUERY_ROLE

logger = logging.getLogger(__name__)

EVENT_TYPE = "tile.agent_requested"
WORKSPACE_ROLE = "svc_workspace"
MAX_TILES = 200
NOT_RUNNABLE = frozenset({"retired", "locked", "paused"})
# What a tile asked of an agent that may not read the data says, instead of a result.
NO_RIGHTS = (
    "Agent không có quyền đọc dữ liệu ô này cần. Gửi yêu cầu quyền (Yêu cầu quyền truy cập) tới"
    " người phụ trách Data Space, hoặc giao ô cho agent có quyền."
)


async def agent_requested(event: Event) -> None:
    p = event.payload
    org = event.org_id
    tile_id = uuid.UUID(str(p["tile_id"]))
    workspace_id = uuid.UUID(str(p["workspace_id"]))
    space = uuid.UUID(str(p["data_space_id"]))
    agent_id = uuid.UUID(str(p["agent_id"]))
    asker = uuid.UUID(str(p["requested_by"]))

    async with scoped_session(WORKSPACE_ROLE, org, asker) as session:
        tile = await session.get(w.Tile, tile_id)
        item = await session.get(w.Workspace, workspace_id)
        # The event names the tile, its session and its Data Space; all three must agree.
        if (
            tile is None
            or tile.deleted_at is not None
            or item is None
            or tile.workspace_id != item.id
            or item.data_space_id != space
        ):
            return
        spec = dict(tile.spec) if isinstance(tile.spec, dict) else {}
        if spec.get("question_id"):
            return  # redelivered: the tile was asked already
        instruction = str(spec.get("question") or "").strip()
    async with scoped_session(turn_trace.AGENT_ROLE, org, asker) as session:
        owner = await session.get(agent.AgentDef, agent_id)
        config = (
            await session.scalar(
                select(agent.AgentConfig).where(
                    agent.AgentConfig.agent_id == agent_id,
                    agent.AgentConfig.version == owner.current_config_version,
                )
            )
            if owner is not None and owner.current_config_version is not None
            else None
        )
    # An agent of another Data Space, or one that may not run now, is not asked.
    if (
        owner is None
        or config is None
        or owner.data_space_id != space
        or owner.status in NOT_RUNNABLE
        or not instruction
    ):
        await _failed(org, asker, tile_id, "Agent này chưa sẵn sàng nhận việc trong phiên.")
        return

    conversation = await asking.open_conversation(
        org, space, asker, title=instruction, workspace_id=workspace_id, channel="web"
    )
    question = await asking.add_question(org, conversation, asker, 1, instruction)
    turn = asking.received(org, question, asker, {"data_scope": dict(config.data_scope or {})})
    async with turn_trace.turn(org, question, asker, (owner.id, config.version)) as trace:
        await questions._run(turn, question, edited_plan_id=None)
    run_id = trace.run_id
    answer = await asking.answer_of(org, asker, question)
    marks = {
        "agent_run_id": str(run_id) if run_id else None,
        "agent_id": str(agent_id),
        "question_id": str(question),
    }
    if answer is None or answer.kind == "refusal":
        refusal = (answer.number_check or {}).get("refusal") if answer is not None else None
        denied = isinstance(refusal, dict) and refusal.get("code") == "ACCESS_DENIED"
        reason = NO_RIGHTS if denied else (answer.text if answer is not None else "")
        await _failed(org, asker, tile_id, reason or "Agent chưa trả lời được ô này.", marks)
        return
    runs = asking.figure_runs(answer.figures)
    async with scoped_session(QUERY_ROLE, org, asker) as session:
        sql_of = dict(
            (
                await session.execute(
                    select(q.QueryRun.id, q.QueryRun.sql_generated).where(
                        q.QueryRun.id.in_([uuid.UUID(r) for r in runs])
                    )
                )
            )
            .tuples()
            .all()
        )
    sqls = [sql_of[uuid.UUID(r)] for r in runs if uuid.UUID(r) in sql_of]
    await _add_tiles(org, asker, tile_id, workspace_id, owner.name, sqls, marks)


async def _may_edit(session: Any, item: w.Workspace, asker: uuid.UUID) -> bool:
    """Whether the asker may still edit the session, as the api decides it
    (workspace/rules.permission_of): its owner, a live edit share, or, with no share of theirs,
    an editor's seat; and the session is active."""
    if item.deleted_at is not None or item.status != "active":
        return False
    if item.owner_id == asker:
        return True
    share = await session.scalar(
        select(w.WorkspaceShare).where(
            w.WorkspaceShare.workspace_id == item.id,
            w.WorkspaceShare.principal_type == "user",
            w.WorkspaceShare.principal_id == asker,
        )
    )
    if share is not None:
        live = share.expires_at is None or share.expires_at > datetime.datetime.now(datetime.UTC)
        return bool(live and share.permission == "edit")
    role = await session.scalar(
        select(w.WsParticipant.role).where(
            w.WsParticipant.workspace_id == item.id,
            w.WsParticipant.principal_type == "user",
            w.WsParticipant.principal_id == asker,
        )
    )
    return role in ("owner", "editor")


async def _add_tiles(
    org: uuid.UUID,
    asker: uuid.UUID,
    origin: uuid.UUID,
    workspace_id: uuid.UUID,
    agent_name: str,
    sqls: list[str],
    marks: dict[str, Any],
) -> None:
    async with scoped_session(WORKSPACE_ROLE, org, asker) as session:
        item = await session.get(w.Workspace, workspace_id, with_for_update=True)
        tile = await session.get(w.Tile, origin, with_for_update=True)
        # Checked again when writing: the session may have been archived, the tile deleted or
        # the asker's rights taken away while the agent answered.
        if (
            item is None
            or tile is None
            or tile.deleted_at is not None
            or not await _may_edit(session, item, asker)
        ):
            return
        tile.spec = {**(tile.spec or {}), **marks}
        room = MAX_TILES - item.tile_count
        wanted = sqls[: max(room - 1, 0)]
        if not wanted:
            return
        last = await session.scalar(
            select(func.max(w.Tile.position)).where(w.Tile.workspace_id == workspace_id)
        )
        position = 0 if last is None else last + 1
        made: list[uuid.UUID] = []
        for n, sql in enumerate(wanted, 1):
            tile_id = uuid7()
            session.add(
                w.Tile(
                    id=tile_id,
                    org_id=org,
                    workspace_id=workspace_id,
                    position=position,
                    kind="sql",
                    title=f"{agent_name}: truy vấn {n}",
                    spec={"sql": sql, "derived_from_tile_id": str(origin), **marks},
                    depends_on=[origin],
                    author_kind="agent",
                    stale=True,
                    created_by=asker,
                    updated_by=asker,
                )
            )
            made.append(tile_id)
            position += 1
        session.add(
            w.Tile(
                id=uuid7(),
                org_id=org,
                workspace_id=workspace_id,
                position=position,
                kind="chart",
                title=f"{agent_name}: biểu đồ",
                spec={"type": "bar", "derived_from_tile_id": str(origin), **marks},
                depends_on=[made[0]],
                author_kind="agent",
                stale=True,
                created_by=asker,
                updated_by=asker,
            )
        )
        item.tile_count = item.tile_count + len(made) + 1


async def _failed(
    org: uuid.UUID,
    asker: uuid.UUID,
    tile_id: uuid.UUID,
    reason: str,
    marks: dict[str, Any] | None = None,
) -> None:
    async with scoped_session(WORKSPACE_ROLE, org, asker) as session:
        tile = await session.get(w.Tile, tile_id, with_for_update=True)
        item = await session.get(w.Workspace, tile.workspace_id) if tile is not None else None
        if (
            tile is None
            or item is None
            or tile.deleted_at is not None
            or not await _may_edit(session, item, asker)
        ):
            return
        snapshot = w.TileSnapshot(
            id=uuid7(), org_id=org, tile_id=tile_id, query_run_ids=[], status="failed", error=reason
        )
        session.add(snapshot)
        await session.flush()
        tile.latest_snapshot_id = snapshot.id
        if marks:
            tile.spec = {**(tile.spec or {}), **marks}
    logger.info("worker-agent | notebook agent tile %s: %s", tile_id, reason[:80])


HANDLERS: dict[str, Handler] = {EVENT_TYPE: agent_requested}
