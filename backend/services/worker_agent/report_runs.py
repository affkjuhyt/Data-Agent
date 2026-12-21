"""Scheduled reports (UC-08-03, UC-02-04): the `report_run.requested` handler.

A run comes from POST /v1/reports/{id}:run-now or from its Temporal schedule
(schedules/targets.py) when the schedule's cron fires. It renders the workspace's tiles once per permission group (BR-34: the
North group's file holds no South rows), runs the pre-send checks when the schedule asks for
them, stores each rendering in MinIO and tells every recipient in the app. Each stored output
lists its sections (AL-13): every tile's title, the query run it was read by and the datasets it
read at their versions, so a report can be traced and run again at those versions.

Rights. A recipient row carries the hash of its permission set taken when the schedule was saved
(rules.permission_group in the api). Each group is rendered with one member's rights, its
representative, and every other member must run each tile's query as the very same SQL
(executor.bound_sql); one who would not, because their scope or a policy differs since, is left
out of that rendering, named in the run's checks, and the owner is told. Nobody receives figures
computed with someone else's rights.

What is not done yet, and fails or is reported rather than pretended:
- `kind=digest` is digests.py's: built for its owner alone, stored and told the same way;
- the queries run on the source as it is now: a tile reads live data, so `as_of` (from the
  schedule's as_of_rule) dates the report, it does not move the data back (tiles.HISTORY);
- question tiles are listed, not answered; text tiles carry their text;
- a report is rendered as html (the default) and xlsx; a pdf is not made (the api refuses it since
  AL-13, an older row's output says `not_supported`); the email and Teams copies are
  a card with the report's title, date and link, never a figure or a file, sent on the channels
  the recipient has bound and verified (channels/gateway.py); Zalo is not wired. A recipient not
  reached on what they asked for makes the run `partially_sent`.
"""

from __future__ import annotations

import datetime
import html
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, or_, select

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import catalog, context, inbox, monitor, notify
from libs.dataagent_db.models import org as org_models
from libs.dataagent_db.models import query as q
from libs.dataagent_db.models import workspace as w
from libs.dataagent_db.outbox_relay import Event, Handler
from libs.sql_guard import SqlRejected
from services.worker_agent import digests, report_conclusion, storage
from services.worker_agent.channels import gateway
from services.worker_agent.channels.cards import report_card
from services.worker_agent.exports import Sheet, write_xlsx
from services.worker_agent.query.executor import ROLE as QUERY_ROLE
from services.worker_agent.query.executor import QueryOutcome, bound_sql, run_query
from services.worker_agent.query_runs import Unbuildable, dataset_sql, datasets_read, sql_source
from services.worker_agent.questions import secrets
from services.worker_agent.session_reports import personal_columns, personal_tables

logger = logging.getLogger(__name__)

ROLE = "svc_monitor"
NOTIFY_ROLE = "svc_notify"
EVENT_TYPE = "report_run.requested"
# Under a table read with an access policy applied for its readers (AC-02-04-07).
NOT_PERMITTED = "Phần số liệu người nhận không có quyền xem đã được bỏ khỏi bảng này."
DELIVERED = "report.delivered"
BUCKET = "da-results"
ROWS = 1_000
QUERIED = frozenset({"sql", "table", "chart"})
CONTENT_TYPES = {
    "html": "text/html; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def as_of_for(rule: str | None, today: datetime.date) -> datetime.date | None:
    """The report's date from the schedule's as_of_rule; None for a rule this worker does not
    know (the run then fails saying so, rather than dating the report wrongly)."""
    if rule in (None, "", "today"):
        return today
    if rule == "end_of_previous_day":
        return today - datetime.timedelta(days=1)
    if rule == "end_of_previous_month":
        return today.replace(day=1) - datetime.timedelta(days=1)
    if rule == "end_of_previous_quarter":
        first = today.replace(month=(today.month - 1) // 3 * 3 + 1, day=1)
        return first - datetime.timedelta(days=1)
    return None


@dataclass
class Rendered:
    """One tile as one permission group reads it."""

    title: str
    columns: list[str] = field(default_factory=list)
    rows: list[list[Any]] = field(default_factory=list)
    note: str | None = None
    sql: str | None = None
    source: catalog.Source | None = None
    ok: bool = True
    query_run_id: uuid.UUID | None = None
    dataset_versions: list[dict[str, Any]] = field(default_factory=list)

    def section(self) -> dict[str, Any]:
        """What the run's output records of this section (AL-13)."""
        return {
            "title": self.title,
            "query_run_id": str(self.query_run_id) if self.query_run_id else None,
            "dataset_versions": self.dataset_versions,
            "ok": self.ok,
        }


async def _tile_sql(
    org: uuid.UUID, space: uuid.UUID, user: uuid.UUID, tile: w.Tile
) -> tuple[catalog.Source, str, list[dict[str, Any]]]:
    """The tile's SQL, the source it runs on and the datasets it reads at their versions."""
    spec = tile.spec if isinstance(tile.spec, dict) else {}
    async with scoped_session(QUERY_ROLE, org, user) as session:
        if tile.kind == "table":
            source, sql = await dataset_sql(session, space, spec)
        else:
            sql = str(spec.get("sql") or "")
            if not sql:
                raise Unbuildable("Ô chưa có câu SQL.")
            source = await sql_source(session, space, sql)
        return source, sql, await datasets_read(session, space, source, sql)


async def _render(
    org: uuid.UUID, space: uuid.UUID, user: uuid.UUID, tile: w.Tile, run_id: uuid.UUID
) -> Rendered:
    title = tile.title or f"Ô {tile.position}"
    spec = tile.spec if isinstance(tile.spec, dict) else {}
    if tile.kind == "text":
        return Rendered(title, note=str(spec.get("md") or spec.get("text") or ""))
    if tile.kind not in QUERIED or (tile.kind == "chart" and not spec.get("sql")):
        return Rendered(title, note="Ô này chưa được đưa vào báo cáo định kỳ.")
    try:
        source, sql, versions = await _tile_sql(org, space, user, tile)
    except (Unbuildable, SqlRejected, KeyError, ValueError) as exc:
        return Rendered(title, note=str(exc), ok=False)
    outcome: QueryOutcome = await run_query(
        org_id=org,
        data_space_id=space,
        principal_id=user,
        caller_kind="tile",
        caller_id=tile.id,
        source=source,
        sql=sql,
        secrets=secrets(),
        limit=int(spec.get("limit") or ROWS),
        # DF-08: a held-back table is left out of the report, which says so in its place.
        quality_gate=True,
    )
    if not outcome.ok:
        return Rendered(
            title,
            note=outcome.error,
            sql=sql,
            source=source,
            ok=False,
            query_run_id=outcome.query_run_id,
            dataset_versions=versions,
        )
    async with scoped_session(QUERY_ROLE, org, user) as session:
        limited = await session.scalar(
            select(func.cardinality(q.QueryRun.policies_applied)).where(
                q.QueryRun.id == outcome.query_run_id
            )
        )
    return Rendered(
        title,
        [str(c["name"]) for c in outcome.columns],
        [list(r) for r in outcome.rows],
        # AC-02-04-07: what this group may not see is left out and said to be, never shown.
        note=NOT_PERMITTED if limited else None,
        sql=sql,
        source=source,
        query_run_id=outcome.query_run_id,
        dataset_versions=versions,
    )


async def _same_rights(
    org: uuid.UUID,
    space: uuid.UUID,
    member: uuid.UUID,
    representative: uuid.UUID,
    tiles: list[Rendered],
) -> bool:
    """Whether `member` would run every query of the rendering as the representative does."""
    for tile in tiles:
        if tile.sql is None or tile.source is None:
            continue
        try:
            async with scoped_session(QUERY_ROLE, org, member) as session:
                theirs = await bound_sql(
                    session,
                    sql=tile.sql,
                    source=tile.source,
                    data_space_id=space,
                    principal_id=member,
                    caller_kind="tile",
                )
            async with scoped_session(QUERY_ROLE, org, representative) as session:
                ours = await bound_sql(
                    session,
                    sql=tile.sql,
                    source=tile.source,
                    data_space_id=space,
                    principal_id=representative,
                    caller_kind="tile",
                )
        except SqlRejected:
            return False
        if theirs.executed != ours.executed:
            return False
    return True


def render_html(
    title: str,
    as_of: datetime.date,
    tiles: list[Rendered],
    conclusion: list[str] | None = None,
) -> bytes:
    parts = [
        '<!doctype html><html lang="vi"><head><meta charset="utf-8">',
        f"<title>{html.escape(title)}</title></head><body>",
        f"<h1>{html.escape(title)}</h1><p>Số liệu tính đến ngày {as_of:%d/%m/%Y}.</p>",
    ]
    if conclusion:
        parts.append("<h2>Kết luận</h2>")
        parts += [f"<p>{html.escape(line)}</p>" for line in conclusion]
    for tile in tiles:
        parts.append(f"<h2>{html.escape(tile.title)}</h2>")
        if tile.note:
            parts.append(f"<p>{html.escape(tile.note)}</p>")
        if tile.columns:
            head = "".join(f"<th>{html.escape(c)}</th>" for c in tile.columns)
            body = "".join(
                "<tr>"
                + "".join(f"<td>{html.escape('' if v is None else str(v))}</td>" for v in row)
                + "</tr>"
                for row in tile.rows
            )
            parts.append(f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>")
    parts.append("</body></html>")
    return "".join(parts).encode()


def render_xlsx(
    as_of: datetime.date, tiles: list[Rendered], conclusion: list[str] | None = None
) -> bytes:
    sheets = [
        Sheet(t.title or f"Ô {i}", t.columns, t.rows) for i, t in enumerate(tiles, 1) if t.columns
    ] or [Sheet("Báo cáo", ["Ghi chú"], [[t.note or ""] for t in tiles])]
    if conclusion:
        sheets.insert(0, Sheet("Kết luận", ["Kết luận"], [[line] for line in conclusion]))
    return write_xlsx(sheets, [["Số liệu tính đến ngày", as_of.strftime("%d/%m/%Y")]])


async def _recipients(
    org: uuid.UUID, schedule_id: uuid.UUID
) -> dict[str, list[tuple[uuid.UUID, list[str]]]]:
    """Permission group → its active users and the channels each is reached on; a group
    recipient stands for its members."""
    async with scoped_session(ROLE, org) as session:
        rows = (
            await session.scalars(
                select(monitor.ReportRecipient).where(
                    monitor.ReportRecipient.report_schedule_id == schedule_id
                )
            )
        ).all()
        groups: dict[str, dict[uuid.UUID, list[str]]] = {}
        for row in rows:
            if row.principal_type == "user":
                users = [row.principal_id]
            else:
                users = list(
                    (
                        await session.scalars(
                            select(org_models.UserGroupMember.user_id).where(
                                org_models.UserGroupMember.group_id == row.principal_id
                            )
                        )
                    ).all()
                )
            active = (
                set(
                    (
                        await session.scalars(
                            select(org_models.AppUser.id).where(
                                org_models.AppUser.id.in_(users),
                                org_models.AppUser.status == "active",
                            )
                        )
                    ).all()
                )
                if users
                else set()
            )
            members = groups.setdefault(row.permission_group, {})
            for user in sorted(active, key=str):
                members.setdefault(user, [])
                members[user] = sorted(set(members[user]) | set(row.channels or []))
    return {g: sorted(m.items(), key=lambda kv: str(kv[0])) for g, m in groups.items()}


async def _checks(
    org: uuid.UUID, owner: uuid.UUID, space: uuid.UUID, renderings: dict[str, list[Rendered]]
) -> dict[str, dict[str, str]]:
    """The pre-send checks of a report (require_publish_check): every tile of every rendering
    ran, none reads a column the catalogue labels personal data (BR-35), and none reads a table
    of personal scope (BR-111, AC-06-02-04)."""
    failed_tiles = sorted({t.title for tiles in renderings.values() for t in tiles if not t.ok})
    pii: set[str] = set()
    own: set[str] = set()
    async with scoped_session(QUERY_ROLE, org, owner) as session:
        for tiles in renderings.values():
            for t in tiles:
                if t.sql and t.source:
                    try:
                        found = await personal_columns(session, owner, t.sql, t.source, space)
                        tables = await personal_tables(session, owner, t.sql, t.source, space)
                    except SqlRejected:
                        found = {"không xác định được cột"}
                        tables = {"không xác định được bảng"}
                    pii |= {f"{t.title}: {c}" for c in found}
                    own |= {f"{t.title}: {name}" for name in tables}
    return {
        "grounded": {
            "status": "fail",
            "title": "Số có nguồn",
            "detail": "Ô chạy lỗi: " + ", ".join(failed_tiles),
        }
        if failed_tiles
        else {"status": "pass", "title": "Số có nguồn", "detail": "Mọi ô đều chạy được"},
        "personal_data": {
            "status": "fail",
            "title": "Dữ liệu cá nhân",
            "detail": "; ".join(sorted(pii)),
        }
        if pii
        else {
            "status": "pass",
            "title": "Dữ liệu cá nhân",
            "detail": "Không ô nào đọc cột dữ liệu cá nhân",
        },
        "shared_tables": {
            "status": "fail",
            "title": "Bảng dùng chung",
            "detail": "Bảng phạm vi cá nhân, nâng lên phạm vi Data Space qua duyệt trước khi"
            " gửi: " + "; ".join(sorted(own)),
        }
        if own
        else {
            "status": "pass",
            "title": "Bảng dùng chung",
            "detail": "Mọi bảng của các ô đều dùng chung trong Data Space",
        },
    }


async def _tell(
    org: uuid.UUID,
    users: list[uuid.UUID],
    space: uuid.UUID,
    run_id: uuid.UUID,
    title: str,
    body: str | None,
    kind: str = "report",
) -> None:
    async with scoped_session(NOTIFY_ROLE, org) as session:
        for user in users:
            session.add(
                notify.Notification(
                    id=uuid7(),
                    org_id=org,
                    user_id=user,
                    data_space_id=space,
                    kind=kind,
                    title=title,
                    # The body holds no figures (notify.notification.body): the report is read
                    # through GET /v1/report-runs/{id}, which shows each reader their rendering.
                    body=body,
                    link=f"/analyst/digest/{run_id}",
                    source_ref=run_id,
                )
            )


async def _deliver(
    org: uuid.UUID,
    user: uuid.UUID,
    channels: list[str],
    space: uuid.UUID,
    run_id: uuid.UUID,
    title: str,
    as_of: datetime.date,
    kind: str = "report",
) -> bool:
    """Tell one recipient on the channels their recipient row names: in the app, and on email or
    Teams when they have bound and verified one (the channel gateway's delivery, with its
    hand-over to another bound channel and a channel_delivery row per attempt). False when an
    outside channel was asked for and none took the card: the run is then partially_sent."""
    notification_id = uuid7()
    async with scoped_session(NOTIFY_ROLE, org) as session:
        session.add(
            notify.Notification(
                id=notification_id,
                org_id=org,
                user_id=user,
                data_space_id=space,
                kind=kind,
                title=f"{title}: {'bản tin' if kind == 'digest' else 'báo cáo'} ngày {as_of:%d/%m/%Y}",
                # The body holds no figures (notify.notification.body): the report is read
                # through GET /v1/report-runs/{id}, which shows each reader their rendering.
                body=None,
                link=f"/analyst/digest/{run_id}",
                source_ref=run_id,
            )
        )
    external = [c for c in channels if c != "in_app"]
    if not external:
        return True
    card = report_card(
        title=title,
        as_of=f"{as_of:%d/%m/%Y}",
        link=f"{gateway.app_url().rstrip('/')}/analyst/digest/{run_id}",
    )
    sent = await gateway.deliver(
        org,
        user,
        external,
        await gateway.bindings(org, user),
        card,
        notification_id=notification_id,
        hitl_request_id=None,
    )
    # The gateway sends the card once, handing over to another bound channel when one fails:
    # reached when one of them took it. None bound, or Zalo only, sends nothing.
    return any(status == "sent" for _, status in sent)


async def _finish(
    org: uuid.UUID,
    run_id: uuid.UUID,
    status: str,
    checks: dict[str, Any],
    outputs: list[dict[str, Any]],
) -> None:
    async with scoped_session(ROLE, org) as session:
        run = await session.get(monitor.ReportRun, run_id, with_for_update=True)
        if run is None or run.status != "running":
            return
        run.status, run.checks, run.outputs = status, checks, outputs
        run.finished_at = datetime.datetime.now(datetime.UTC)
        session.add(
            monitor.Outbox(
                id=uuid7(),
                org_id=org,
                aggregate_type="report_run",
                aggregate_id=run_id,
                event_type=DELIVERED,
                payload={"report_run_id": str(run_id), "status": status},
            )
        )


async def outside_the_space(
    org: uuid.UUID, space: uuid.UUID, users: set[uuid.UUID]
) -> set[uuid.UUID]:
    """The recipients with no seat in the Data Space, in their own name or through a group."""
    if not users:
        return set()
    member = org_models.DataSpaceMember
    async with scoped_session(ROLE, org) as session:
        groups = (
            await session.execute(
                select(
                    org_models.UserGroupMember.user_id, org_models.UserGroupMember.group_id
                ).where(org_models.UserGroupMember.user_id.in_(users))
            )
        ).all()
        seated = set(
            (
                await session.scalars(
                    select(member.principal_id).where(
                        member.data_space_id == space,
                        member.principal_id.in_(users | {g for _, g in groups}),
                        # A seat past its end is no seat (query/scope.can_ask_data_space).
                        or_(member.valid_until.is_(None), member.valid_until > func.now()),
                    )
                )
            ).all()
        )
        # The steward holds the Data Space without a seat in it (query/scope.can_ask_data_space).
        space_row = await session.get(org_models.DataSpace, space)
    inside = {u for u in users if u in seated} | {u for u, g in groups if g in seated}
    if space_row is not None and space_row.steward_id is not None:
        inside.add(space_row.steward_id)
    return users - inside


async def _not_ready(org: uuid.UUID, owner: uuid.UUID, rendered: list[Rendered]) -> list[str]:
    """AC-02-04-05: the sections of the report read from a table whose data product has the
    period missing or overdue (data_product_member.freshness_state, as BR-178 reads it)."""
    read = {
        t.title: {
            uuid.UUID(str(v["dataset_id"]))
            for v in t.dataset_versions
            if isinstance(v, dict) and v.get("dataset_id")
        }
        for t in rendered
    }
    ids = {i for ds in read.values() for i in ds}
    if not ids:
        return []
    async with scoped_session(ROLE, org, owner) as session:
        late = set(
            (
                await session.scalars(
                    select(context.DataProductMember.member_ref).where(
                        context.DataProductMember.member_kind == "dataset",
                        context.DataProductMember.member_ref.in_(ids),
                        context.DataProductMember.freshness_state.in_(("overdue", "missing")),
                    )
                )
            ).all()
        )
    return sorted(title for title, ds in read.items() if ds & late)


def approval_id(run_id: uuid.UUID) -> uuid.UUID:
    """The one report_publish request of a held run: a redelivered run asks once."""
    return uuid.uuid5(run_id, "report_publish")


def external_run_id(run_id: uuid.UUID) -> uuid.UUID:
    """The one run an approval of a held run starts: a repeated decision starts no other."""
    return uuid.uuid5(run_id, "report_publish_run")


async def _ask_to_send_outside(
    org: uuid.UUID, schedule: monitor.ReportSchedule, run_id: uuid.UUID, held: list[uuid.UUID]
) -> None:
    """AC-02-04-06: a report reaches no one outside its Data Space without a person's approval,
    whatever the autonomy of who set it up. The Data Space's steward decides in the inbox (a data
    admin when the steward owns the report); approved, publish_decided sends it to them."""
    async with scoped_session(ROLE, org) as session:
        space = await session.get(org_models.DataSpace, schedule.data_space_id)
        steward = space.steward_id if space is not None else None
        assignee: dict[str, Any] = (
            {"assignee_id": str(steward), "assignee_capability": None}
            if steward is not None and steward != schedule.owner_id
            else {"assignee_id": None, "assignee_capability": "admin_data"}
        )
        session.add(
            monitor.Outbox(
                id=uuid7(),
                org_id=org,
                aggregate_type="report_run",
                aggregate_id=run_id,
                event_type="hitl.requested",
                payload={
                    "hitl_request_id": str(approval_id(run_id)),
                    "data_space_id": str(schedule.data_space_id),
                    "kind": "report_publish",
                    "risk": "high",
                    "title": f"{schedule.title}: gửi cho {len(held)} người ngoài Data Space?",
                    # Who exactly is approved: the run an approval starts sends to them only.
                    "context": {
                        "report_schedule_id": str(schedule.id),
                        "held": [str(u) for u in sorted(held, key=str)],
                    },
                    "options": [],
                    "source_service": "monitor",
                    "source_ref": str(run_id),
                    "subject": {"kind": "report_schedule", "id": str(schedule.id)},
                    "created_by": str(schedule.owner_id),
                    **assignee,
                    "assignee_group": None,
                    "approval_steps": [],
                    "excluded_approver_ids": [str(schedule.owner_id)],
                    "due_at": None,
                    "parent_run_label": None,
                },
            )
        )


async def publish_decided(event: Event) -> None:
    """hitl.resolved of a report_publish request: approved, one run sends the report to the
    recipients that request held back, computed with its owner's rights; otherwise nothing.
    The request must be the held run's own, and the people sent to are the ones it named."""
    p = event.payload
    if p.get("status") != "approved":
        return
    held_run = uuid.UUID(str(p["source_ref"]))
    request_id = uuid.UUID(str(p["hitl_request_id"]))
    if request_id != approval_id(held_run):
        logger.warning("worker-agent | report_publish %s is not run %s's", request_id, held_run)
        return
    async with scoped_session("svc_inbox", event.org_id) as session:
        request = await session.get(inbox.HitlRequest, request_id)
        approved = ((request.context or {}).get("held") if request is not None else None) or []
    async with scoped_session(ROLE, event.org_id) as session:
        first = await session.get(monitor.ReportRun, held_run)
        run_id = external_run_id(held_run)
        already = await session.get(monitor.ReportRun, run_id)
        if first is None or not approved or already is not None:
            return
        session.add(
            monitor.ReportRun(
                id=run_id,
                org_id=event.org_id,
                report_schedule_id=first.report_schedule_id,
                kind=first.kind,
                as_of=first.as_of,
                trigger="run_now",
                status="running",
            )
        )
        await session.flush()
        session.add(
            monitor.Outbox(
                id=uuid7(),
                org_id=event.org_id,
                aggregate_type="report_run",
                aggregate_id=run_id,
                event_type=EVENT_TYPE,
                payload={
                    "report_run_id": str(run_id),
                    "only_external": True,
                    "approved_recipients": approved,
                    "approved_by": p.get("resolved_by"),
                },
            )
        )


async def run_requested(event: Event) -> None:
    org = event.org_id
    run_id = uuid.UUID(str(event.payload["report_run_id"]))
    async with scoped_session(ROLE, org) as session:
        run = await session.get(monitor.ReportRun, run_id)
        if run is None or run.status != "running":
            return  # redelivered, or already ended
        schedule = await session.get(monitor.ReportSchedule, run.report_schedule_id)
    if schedule is None:
        await _finish(org, run_id, "failed", {"error": "Không còn lịch báo cáo."}, [])
        return
    if run.kind == "digest":
        await _digest(org, run_id, schedule, run.as_of)
        return
    if schedule.workspace_id is None:
        await _finish(org, run_id, "failed", {"error": "Báo cáo chưa gắn phiên nào."}, [])
        return
    owner, space, as_of = schedule.owner_id, schedule.data_space_id, run.as_of
    async with scoped_session("svc_workspace", org, owner) as session:
        tiles = list(
            (
                await session.scalars(
                    select(w.Tile)
                    .where(
                        w.Tile.workspace_id == schedule.workspace_id, w.Tile.deleted_at.is_(None)
                    )
                    .order_by(w.Tile.position)
                )
            ).all()
        )
    groups = await _recipients(org, schedule.id)
    # AC-02-04-06: recipients outside the Data Space wait for a person's approval; an approved
    # run (publish_decided) sends to them only, computed with the owner's rights.
    only_external = bool(event.payload.get("only_external"))
    outside = await outside_the_space(org, space, {u for m in groups.values() for u, _ in m})
    held = [m for members in groups.values() for m in members if m[0] in outside]
    groups = (
        {}
        if only_external
        else {g: [m for m in members if m[0] not in outside] for g, members in groups.items()}
    )
    renderings: dict[str, list[Rendered]] = {}
    left_out: list[str] = []
    readers: dict[str, list[tuple[uuid.UUID, list[str]]]] = {}
    if only_external:
        # Only the people the approval named, and only while they are still outside.
        approved = {str(u) for u in event.payload.get("approved_recipients") or []}
        held = [m for m in held if str(m[0]) in approved]
    if only_external and held:
        renderings["external"] = [await _render(org, space, owner, t, run_id) for t in tiles]
        readers["external"] = sorted(dict(held).items(), key=lambda kv: str(kv[0]))
    for group, members in groups.items():
        if not members:
            continue
        representative = members[0][0]
        rendered = [await _render(org, space, representative, t, run_id) for t in tiles]
        renderings[group] = rendered
        kept = [members[0]]
        for user, channels in members[1:]:
            if await _same_rights(org, space, user, representative, rendered):
                kept.append((user, channels))
            else:
                left_out.append(str(user))
        readers[group] = kept
    # AC-08-03-04: a group whose rendering failed does not hold the others back. Its readers
    # are told it comes late and why; the run goes out to every other group.
    late_groups = {
        g: sorted({t.title for t in r if not t.ok})
        for g, r in renderings.items()
        if any(not t.ok for t in r)
    }
    if late_groups and len(late_groups) < len(renderings):
        for group, titles in late_groups.items():
            await _tell(
                org,
                [u for u, _ in readers.get(group, [])],
                space,
                run_id,
                f"{schedule.title}: bản của bạn gửi trễ",
                "Chưa dựng được bản theo quyền của bạn: các ô "
                + ", ".join(titles)
                + " chạy lỗi. Bản sẽ gửi ở lượt chạy sau.",
            )
            renderings.pop(group)
    else:
        late_groups = {}
    checks: dict[str, Any] = {}
    if schedule.require_publish_check:
        checks = await _checks(org, owner, space, renderings)
    if late_groups:
        checks["late_groups"] = {
            "status": "fail",
            "title": "Nhóm quyền gửi trễ",
            "detail": f"{len(late_groups)} nhóm quyền chưa dựng được bản, đã báo người nhận",
        }
    if left_out:
        checks["rights"] = {
            "status": "fail",
            "title": "Quyền người nhận",
            "detail": f"{len(left_out)} người nhận không cùng quyền với nhóm của mình nên không nhận bản này",
        }
    late = await _not_ready(org, owner, [t for r in renderings.values() for t in r])
    if late:
        # AC-02-04-05: the period's data is not all there; each recipient is told so instead of
        # receiving a report computed on part of it.
        checks["data_ready"] = {
            "status": "fail",
            "title": "Dữ liệu của kỳ",
            "detail": "Chưa đủ dữ liệu: " + ", ".join(late),
        }
        await _tell(
            org,
            sorted({u for members in readers.values() for u, _ in members}, key=str),
            space,
            run_id,
            f"{schedule.title}: chưa đủ dữ liệu ngày {as_of:%d/%m/%Y}",
            "Báo cáo kỳ này chưa gửi vì dữ liệu nguồn chưa về đủ.",
        )
        await _finish(org, run_id, "blocked_by_checks", checks, [])
        return
    if held and not only_external:
        checks["external_recipients"] = {
            "status": "fail",
            "title": "Người nhận ngoài Data Space",
            "detail": f"{len(held)} người nhận ngoài Data Space chờ duyệt trước khi gửi",
        }
        await _ask_to_send_outside(org, schedule, run_id, [u for u, _ in held])
    if any(
        c.get("status") == "fail" for k, c in checks.items() if k in ("grounded", "personal_data")
    ):
        # Do not send (UC-08-03): the owner reviews what failed.
        await _tell(
            org,
            [owner],
            space,
            run_id,
            f"{schedule.title}: chưa gửi vì không qua bước kiểm",
            None,
            "alert",
        )
        await _finish(org, run_id, "blocked_by_checks", checks, [])
        return
    outputs: list[dict[str, Any]] = []
    sent_to: list[uuid.UUID] = []
    missed = bool(left_out) or bool(late_groups)
    alerts_open = await report_conclusion.open_alerts(org, space)
    decide = [
        f"{c['title']}: {c['detail']}"
        for k, c in checks.items()
        if c.get("status") == "fail" and k not in ("grounded", "personal_data")
    ] + ([f"{alerts_open} cảnh báo đang mở trong Data Space"] if alerts_open else [])
    for group, rendered in renderings.items():
        # AC-08-03-01: the conclusion, from this group's figures against its previous run's.
        figures = report_conclusion.tile_figures(rendered)
        before = await report_conclusion.previous(org, schedule.id, run_id, group)
        lines = report_conclusion.conclusion(figures, before, decide)
        for fmt in schedule.formats or ["html"]:
            item: dict[str, Any] = {"permission_group": group, "format": fmt}
            if fmt not in CONTENT_TYPES:
                outputs.append({**item, "delivery": "not_supported"})
                missed = True
                continue
            body = (
                render_html(schedule.title, as_of, rendered, lines)
                if fmt == "html"
                else render_xlsx(as_of, rendered, lines)
            )
            key = f"report-runs/{run_id}/{group}.{fmt}"
            try:
                await storage.store().put(BUCKET, key, body, CONTENT_TYPES[fmt])
            except storage.StoreUnavailable as exc:
                logger.warning("worker-agent | report run %s: %s", run_id, exc)
                outputs.append({**item, "delivery": "store_unavailable"})
                missed = True
                continue
            outputs.append(
                {
                    **item,
                    "object_key": key,
                    "delivery": "stored",
                    "sections": [t.section() for t in rendered],
                }
            )
        if any(o.get("delivery") == "stored" for o in outputs if o["permission_group"] == group):
            await report_conclusion.keep(run_id, group, figures)
            for user, channels in readers.get(group, []):
                if await _deliver(org, user, channels, space, run_id, schedule.title, as_of):
                    sent_to.append(user)
                else:
                    missed = True
    if left_out:
        await _tell(
            org,
            [owner],
            space,
            run_id,
            f"{schedule.title}: có người nhận bị loại",
            checks["rights"]["detail"],
            "alert",
        )
    stored = any(o.get("delivery") == "stored" for o in outputs)
    status = (
        "blocked_by_checks"
        if held and not only_external and not sent_to
        else "failed"
        if not stored or not sent_to
        else "partially_sent"
        if missed or (held and not only_external)
        else "sent"
    )
    await _finish(org, run_id, status, checks, outputs)


async def _digest(
    org: uuid.UUID, run_id: uuid.UUID, schedule: monitor.ReportSchedule, as_of: datetime.date
) -> None:
    """A digest run (digests.py): built once with its owner's rights, for the recipients the api
    gave it (the owner), stored and told like a report."""
    owner, space = schedule.owner_id, schedule.data_space_id
    # AC-08-04-01: one digest for its reader, across every Data Space they may ask in (those
    # with a digest of their own excepted), each metric named with its Data Space.
    spaces = await digests.spaces_of(org, owner, space, schedule.id)
    names = await digests.space_names(org, spaces) if len(spaces) > 1 else {}
    found: list[digests.Kpi] = []
    fired: list[str] = []
    for each in spaces:
        ids = (
            await digests.metric_ids(org, schedule)
            if each == space
            else await digests.watched(org, owner, each)
        )
        kpis = await digests.kpis(org, each, owner, ids, as_of) if ids else []
        alerts = await digests.alerts(org, each, owner, as_of)
        if names:
            for k in kpis:
                k.name = f"{names.get(each, '')}: {k.name}"
            alerts = [f"{names.get(each, '')}: {a}" for a in alerts]
        found += kpis
        fired += alerts
    shown = [k for k in found if k.missing is None]
    dropped = [k for k in found if k.missing is not None]
    sentences = digests.summary(shown, fired, await digests.waiting(org, owner), as_of)
    checks: dict[str, Any] = {
        "grounded": {
            "status": "pass",
            "title": "Số có nguồn",
            "detail": "Mỗi số trong bản tin có lần chạy truy vấn"
            + (f"; bỏ {len(dropped)} chỉ số không truy được" if dropped else ""),
        },
        "aggregates_only": {
            "status": "pass",
            "title": "Chỉ số tổng hợp",
            "detail": "Bản tin chỉ có số tổng theo tháng, không có dòng chi tiết (BR-125)",
        },
    }
    body = digests.render(
        schedule.title, as_of, sentences, shown, dropped, fired, gateway.app_url().rstrip("/")
    )
    groups = await _recipients(org, schedule.id)
    outputs: list[dict[str, Any]] = []
    sent_to: list[uuid.UUID] = []
    missed = False
    for group, members in groups.items():
        # Read by its owner alone: a member other than the owner gets no copy of their figures.
        members = [(u, ch) for u, ch in members if u == owner]
        if not members:
            continue
        key = f"report-runs/{run_id}/{group}.html"
        try:
            await storage.store().put(BUCKET, key, body, CONTENT_TYPES["html"])
        except storage.StoreUnavailable as exc:
            logger.warning("worker-agent | digest run %s: %s", run_id, exc)
            outputs.append(
                {"permission_group": group, "format": "html", "delivery": "store_unavailable"}
            )
            continue
        outputs.append(
            {"permission_group": group, "format": "html", "object_key": key, "delivery": "stored"}
        )
        for user, channels in members:
            if await _deliver(org, user, channels, space, run_id, schedule.title, as_of, "digest"):
                sent_to.append(user)
            else:
                missed = True
    stored = any(o.get("delivery") == "stored" for o in outputs)
    status = "failed" if not stored or not sent_to else "partially_sent" if missed else "sent"
    await _finish(org, run_id, status, checks, outputs)


HANDLERS: dict[str, Handler] = {EVENT_TYPE: run_requested}
