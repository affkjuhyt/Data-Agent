"""Workspace rules the database cannot hold: access levels and the tile dependency graph.

Pure functions, so they are unit-tested without Postgres; routes.py applies them.
"""

from __future__ import annotations

import datetime
import re
import uuid
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

RANK = {"view": 0, "comment": 1, "edit": 2, "owner": 3}

# ws_participant.role → the level it grants. agent_helper is an agent's seat, never a user's.
ROLE_PERMISSION = {"owner": "owner", "editor": "edit", "viewer": "view"}


def permission_of(
    *,
    is_owner: bool,
    share_permission: str | None,
    share_expires_at: datetime.datetime | None,
    participant_role: str | None,
    now: datetime.datetime,
) -> str | None:
    """The caller's level on a workspace, None when it has none.

    A user share is the grant and carries the expiry (BR-89); the participant row a share
    also creates is only the roster, so it never outlives an expired share.
    """
    if is_owner:
        return "owner"
    if share_permission is not None:
        if share_expires_at is not None and share_expires_at <= now:
            return None
        return share_permission
    if participant_role is not None:
        return ROLE_PERMISSION.get(participant_role)
    return None


def at_least(permission: str, needed: str) -> bool:
    return RANK[permission] >= RANK[needed]


class CycleError(ValueError):
    pass


def topological_order(
    tiles: Sequence[tuple[uuid.UUID, int, Iterable[uuid.UUID]]],
) -> list[uuid.UUID]:
    """Tiles (id, position, depends_on) in an order where every tile follows the ones it
    depends on (UC-02-02 step 2); ties keep the notebook order. A dependency on a tile not in
    the list (deleted) is ignored."""
    ids = {tile_id for tile_id, _, _ in tiles}
    position = {tile_id: pos for tile_id, pos, _ in tiles}
    deps = {
        tile_id: {d for d in depends_on if d in ids and d != tile_id}
        for tile_id, _, depends_on in tiles
    }
    order: list[uuid.UUID] = []
    ready = sorted((t for t, d in deps.items() if not d), key=lambda t: (position[t], t))
    remaining = {t: set(d) for t, d in deps.items() if d}
    while ready:
        current = ready.pop(0)
        order.append(current)
        freed = []
        for t, d in remaining.items():
            d.discard(current)
            if not d:
                freed.append(t)
        for t in freed:
            del remaining[t]
        ready = sorted([*ready, *freed], key=lambda t: (position[t], t))
    if remaining:
        raise CycleError("the tile dependencies form a cycle")
    return order


def dependents(graph: Mapping[uuid.UUID, Iterable[uuid.UUID]], root: uuid.UUID) -> set[uuid.UUID]:
    """Every tile that depends on `root`, directly or through other tiles."""
    found: set[uuid.UUID] = set()
    frontier = [root]
    while frontier:
        current = frontier.pop()
        for tile_id, depends_on in graph.items():
            if current in depends_on and tile_id not in found and tile_id != root:
                found.add(tile_id)
                frontier.append(tile_id)
    return found


def creates_cycle(
    graph: Mapping[uuid.UUID, Iterable[uuid.UUID]],
    tile_id: uuid.UUID,
    depends_on: Iterable[uuid.UUID],
) -> bool:
    """Would giving `tile_id` these dependencies close a loop?"""
    wanted = set(depends_on)
    return tile_id in wanted or bool(wanted & dependents(graph, tile_id))


def _param_names(params: Mapping[str, Any]) -> set[str]:
    return {
        str(key).casefold() for key, value in params.items() if not isinstance(value, dict | list)
    }


def tile_dimensions(spec: Any) -> set[str] | None:
    """None when the tile does not say which dimensions it can take."""
    if not isinstance(spec, dict) or "dimensions" not in spec:
        return None
    dims = spec.get("dimensions")
    if not isinstance(dims, list):
        return None
    return {str(item).casefold() for item in dims}


def params_apply_to(spec: Any, params: Mapping[str, Any]) -> bool:
    """Whether these session parameters change what the tile computes.

    A tile that lists its dimensions, and none of the parameters is one of them, keeps its
    result (AC-02-01-04). A tile that does not list dimensions is treated as affected.
    """
    dims = tile_dimensions(spec)
    if dims is None:
        return True
    names = _param_names(params)
    if not names:
        return False
    return bool(names & dims)


def tiles_to_rerun(
    tiles: Sequence[tuple[uuid.UUID, Iterable[uuid.UUID], Any]],
    params: Mapping[str, Any],
) -> set[uuid.UUID]:
    """Tiles a session-parameter change must recompile, and dependents that take one of those
    dimensions (AC-02-01-02). A tile the parameters do not apply to is left out (AC-02-01-04)."""
    specs = {tile_id: spec for tile_id, _, spec in tiles}
    graph = {tile_id: list(depends_on) for tile_id, depends_on, _ in tiles}
    affected = {tile_id for tile_id, _, spec in tiles if params_apply_to(spec, params)}
    rerun = set(affected)
    for tile_id in affected:
        for downstream in dependents(graph, tile_id):
            if params_apply_to(specs.get(downstream), params):
                rerun.add(downstream)
    return rerun


# Shown instead of a number the reader may not see (AC-02-03-02).
REDACTED_TILE_SPEC: dict[str, str] = {"summary": "không có quyền"}


def hidden_for_reader(
    reads: Mapping[uuid.UUID, Iterable[uuid.UUID]],
    readable: Iterable[uuid.UUID],
) -> set[uuid.UUID]:
    """Tiles whose last result read a Data Space the reader is not in."""
    allowed = set(readable)
    return {tile_id for tile_id, spaces in reads.items() if not set(spaces) <= allowed}


def share_block_message(reason: str | None) -> str | None:
    """Why a share must not be written. None means the grant may be saved.

    A person who is not in the Data Space gets no workspace_share; the screen asks for an
    access request instead (AC-02-03-03). Someone outside the organisation is sent to a
    reviewed report (AC-02-03-05).
    """
    if reason == "not_data_space_member":
        return "Người nhận chưa là thành viên Data Space. Gửi yêu cầu cấp quyền."
    if reason == "not_in_organisation":
        return "Người nhận ở ngoài tổ chức. Dùng báo cáo có duyệt."
    return None


def visible_mentions(
    mentions: Sequence[uuid.UUID],
    viewers: Iterable[uuid.UUID],
    agents: Iterable[uuid.UUID],
) -> list[uuid.UUID]:
    """Mentions that may receive the comment. A person who cannot open the session does not
    (AC-02-05-05); an agent seated in the session still does."""
    allowed = set(viewers) | set(agents)
    return [mention for mention in mentions if mention in allowed]


def comment_on_changed_tile(
    tile_updated_at: datetime.datetime, comment_created_at: datetime.datetime
) -> bool:
    """The comment was written on an earlier version of the tile (AC-02-05-06)."""
    return tile_updated_at > comment_created_at


# A quoted figure: the whole line is only a number, or a number in quotes. Prose that mentions
# a version ("lần 2") stays; the tile link on the row is the citation (AC-02-05-07).
_QUOTED_FIGURE = re.compile(
    r"""^["'«“]?\s*[+-]?\d{1,3}(?:[.\s]\d{3})*(?:[,.]\d+)?\s*%?\s*["'»”]?$"""
)
_INLINE_FIGURE = re.compile(r"""[«“"]\s*[+-]?\d[\d.\s,]*%?\s*[»”"]""")


def stored_comment_body(body: str) -> str:
    """Drop a quoted figure. The comment row already points at the tile."""
    text = _INLINE_FIGURE.sub("ô này", body)
    kept = [line for line in text.splitlines() if not _QUOTED_FIGURE.match(line.strip())]
    text = "\n".join(kept).strip()
    if not text or _QUOTED_FIGURE.match(text):
        return "Trích ô"
    return text


def dismissed_suggestion(decision: str) -> bool:
    """A dismissed agent suggestion leaves no tile (AC-02-06-03). Accepting keeps it."""
    return decision == "dismissed"


# Someone else wrote the tile this recently: the next editor waits (AC-02-06-07).
EDIT_LOCK = datetime.timedelta(minutes=5)


def edit_locked(
    updated_by: uuid.UUID | None,
    updated_at: datetime.datetime | None,
    caller: uuid.UUID,
    now: datetime.datetime,
) -> bool:
    """True while another person's last edit is still inside the five-minute lock."""
    if updated_by is None or updated_by == caller or updated_at is None:
        return False
    if updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=datetime.UTC)
    return now - updated_at < EDIT_LOCK


_REVIEW_LABEL = "đang kiểm tra"


def _texts(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        found: list[str] = []
        for item in value.values():
            found.extend(_texts(item))
        return found
    if isinstance(value, list):
        found = []
        for item in value:
            found.extend(_texts(item))
        return found
    return []


def under_review(checks: Any, markdown: str | None) -> bool:
    """A section still labelled đang kiểm tra cannot be published (AC-02-07-07)."""
    blob = "\n".join([*_texts(checks), markdown or ""])
    return _REVIEW_LABEL in blob.casefold()


def failed_checks(checks: Any) -> list[str]:
    """Names of the session-report checks that did not pass. A check is "pass"/"fail" or an
    object with a "status" (the worker adds details beside it)."""
    if not isinstance(checks, dict):
        return []
    failed = []
    for name, value in checks.items():
        status = value.get("status") if isinstance(value, dict) else value
        if status != "pass":
            failed.append(str(name))
    return sorted(failed)
