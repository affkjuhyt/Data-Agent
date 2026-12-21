"""The knowledge lint (UC-07-11): every night at 01:30, or when asked (POST /v1/knowledge-runs kind
lint), each served knowledge page of a Data Space is checked by rules. No model is called.

Per page, on the claims of its served version:
* expired_claim (medium): a claim whose valid_to has passed is no longer used to answer (BR-161);
  its page says something it can no longer back.
* stale_condition (high): a qualitative claim ("NH B có lãi suất cao nhất nhóm") keeps a
  figure_condition, {"left": …, "op": …, "right": …}; the figures are computed now, as the page's
  owner reads them (knowledge_figures.py), and a condition that no longer holds is a finding. The
  finding names the figures and their query runs, not their values: whoever opens it reads the
  figures under their own policies. A
  side names a figure by its token, by `fN` (the N-th figure of the version, in the order it was
  written) or is a number. A figure that cannot be computed leaves the claim unjudged.
* orphan_page (low): no other page links to it and nobody has read it for 90 days. Shown on the
  findings screen only, no card (AC-07-11-05).

Each finding has a severity, a fingerprint (its kind and object) and a suggested action. A
finding whose fingerprint is already open or actioned only gets its detail refreshed; one
dismissed within its 90 days is not raised again (BR-166, the guard trigger).

Findings of medium or high severity go to the inbox as kind knowledge_finding, one card per page
for its page owner, at most 50 cards a run (AC-07-11-02); the rest stay open on the findings
screen and are carded by a later run. A card is closed when none of its findings is open any
more (`finding_handled`).

A run has 30 minutes. Past them it ends partial with what it found, and resume_after_page_id
names the last page it checked: the next run starts after it (AC-07-11-06).
"""

from __future__ import annotations

import datetime
import decimal
import hashlib
import logging
import operator
import time
import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import context, inbox
from libs.dataagent_db.outbox_relay import Event
from services.worker_agent import knowledge_figures

logger = logging.getLogger(__name__)

ROLE = "svc_context"
INBOX_ROLE = "svc_inbox"
LINT_CRON = "30 1 * * *"
BUDGET = datetime.timedelta(minutes=30)
MAX_CARDS = 50
ORPHAN_AFTER = datetime.timedelta(days=90)
SERVED = ("active", "stale")
CARDED = ("medium", "high")
REQUESTED = "knowledge_run.requested"
HANDLED = (
    "context.knowledge_finding.actioned",
    "context.knowledge_finding.resolved",
    "context.knowledge_finding.dismissed",
)
SUGGESTED = {
    "expired_claim": "propose_edit",
    "stale_condition": "propose_edit",
    "orphan_page": "retire_page",
}
_OPS: dict[str, Callable[[Any, Any], bool]] = {
    ">": operator.gt,
    ">=": operator.ge,
    "<": operator.lt,
    "<=": operator.le,
    "=": operator.eq,
    "!=": operator.ne,
}
_SEVERITY_RANK = {"low": 0, "medium": 1, "high": 2}


@dataclass(frozen=True)
class Found:
    kind: str
    severity: str
    page_id: uuid.UUID
    fingerprint: str
    detail: dict[str, Any]


@dataclass
class Outcome:
    run_id: uuid.UUID
    status: str = "completed"
    pages: int = 0
    raised: int = 0
    refreshed: int = 0
    cards: int = 0
    resume_after: uuid.UUID | None = None
    found: list[Found] = field(default_factory=list)


def fingerprint(kind: str, *parts: object) -> str:
    return hashlib.sha256(":".join([kind, *map(str, parts)]).encode()).hexdigest()


def _finding(kind: str, page_id: uuid.UUID, key: object, detail: dict[str, Any]) -> Found:
    severity = {"stale_condition": "high", "expired_claim": "medium"}.get(kind, "low")
    return Found(
        kind,
        severity,
        page_id,
        fingerprint(kind, page_id, key),
        {**detail, "suggested_action": SUGGESTED[kind]},
    )


def _side(
    ref: Any,
    figures: list[context.KnowledgeFigure],
    values: dict[str, knowledge_figures.Value],
) -> tuple[str, decimal.Decimal | None]:
    """A condition side's label and value: a token, fN, or a number."""
    if isinstance(ref, int | float | decimal.Decimal) and not isinstance(ref, bool):
        return str(ref), decimal.Decimal(str(ref))
    text = str(ref)
    token = text
    if text.startswith("f") and text[1:].isdigit():
        n = int(text[1:])
        token = figures[n - 1].token if 0 < n <= len(figures) else text
    found = values.get(token)
    return token, found.value if found else None


def judge_condition(
    condition: Any,
    figures: list[context.KnowledgeFigure],
    values: dict[str, knowledge_figures.Value],
) -> dict[str, Any] | None:
    """The detail of a condition that no longer holds; None when it holds or cannot be judged."""
    if not isinstance(condition, dict) or condition.get("op") not in _OPS:
        return None
    left, left_value = _side(condition.get("left"), figures, values)
    right, right_value = _side(condition.get("right"), figures, values)
    if left_value is None or right_value is None:
        return None
    if _OPS[condition["op"]](left_value, right_value):
        return None
    # The figures were computed as the page owner reads them; whoever opens the finding may not
    # be allowed them, so the detail names them and their query runs, never their values.
    return {"condition": condition, "left": {"figure": left}, "right": {"figure": right}}


def _tokens_of(condition: Any, figures: list[context.KnowledgeFigure]) -> set[str]:
    if not isinstance(condition, dict):
        return set()
    out = set()
    for ref in (condition.get("left"), condition.get("right")):
        if isinstance(ref, str):
            if ref.startswith("f") and ref[1:].isdigit():
                n = int(ref[1:])
                if 0 < n <= len(figures):
                    out.add(figures[n - 1].token)
            else:
                out.add(ref)
    return out


async def check_page(
    org_id: uuid.UUID,
    space_id: uuid.UUID,
    page: context.KnowledgePage,
    today: datetime.date,
    now: datetime.datetime,
) -> list[Found]:
    async with scoped_session(ROLE, org_id) as session:
        claims = (
            await session.scalars(
                select(context.KnowledgeClaim)
                .where(context.KnowledgeClaim.page_version_id == page.current_version_id)
                .order_by(context.KnowledgeClaim.anchor)
            )
        ).all()
        figures = list(
            (
                await session.scalars(
                    select(context.KnowledgeFigure)
                    .where(context.KnowledgeFigure.page_version_id == page.current_version_id)
                    # The order the writer gave the figures in, which fN counts: one version is
                    # written in one transaction (same created_at), its ids are uuid7.
                    .order_by(context.KnowledgeFigure.created_at, context.KnowledgeFigure.id)
                )
            ).all()
        )
        linked = await session.scalar(
            select(
                exists().where(
                    context.KnowledgeLink.to_page_id == page.id,
                    context.KnowledgeLink.from_version_id
                    == context.KnowledgePage.current_version_id,
                    context.KnowledgePage.id == context.KnowledgeLink.from_page_id,
                    context.KnowledgePage.status != "retired",
                )
            )
        )
    found: list[Found] = []
    for claim in claims:
        if claim.valid_to is not None and claim.valid_to <= today:
            found.append(
                _finding(
                    "expired_claim",
                    page.id,
                    f"{claim.anchor}:{claim.valid_to}",
                    {
                        "anchor": claim.anchor,
                        "statement": claim.statement,
                        "valid_to": claim.valid_to.isoformat(),
                    },
                )
            )
    conditioned = [
        c for c in claims if c.figure_condition and (c.valid_to is None or c.valid_to > today)
    ]
    if conditioned:
        wanted = set().union(*(_tokens_of(c.figure_condition, figures) for c in conditioned))
        bindings = [
            knowledge_figures.Binding(f.token, f.metric_code, f.params or {})
            for f in figures
            if f.token in wanted
        ]
        values = await knowledge_figures.values(org_id, space_id, page.owner_id, bindings)
        for claim in conditioned:
            broken = judge_condition(claim.figure_condition, figures, values)
            if broken is not None:
                found.append(
                    _finding(
                        "stale_condition",
                        page.id,
                        claim.anchor,
                        {
                            "anchor": claim.anchor,
                            "statement": claim.statement,
                            **broken,
                            "query_run_ids": [
                                str(v.query_run_id) for v in values.values() if v.query_run_id
                            ],
                        },
                    )
                )
    last_seen = page.last_read_at or page.created_at
    if not linked and last_seen is not None and now - last_seen >= ORPHAN_AFTER:
        found.append(
            _finding(
                "orphan_page",
                page.id,
                "",
                {"last_read_at": page.last_read_at.isoformat() if page.last_read_at else None},
            )
        )
    return found


async def _claim_run(
    org_id: uuid.UUID,
    space_id: uuid.UUID,
    run_id: uuid.UUID | None,
    trigger: str,
    now: datetime.datetime,
) -> tuple[uuid.UUID, uuid.UUID | None] | None:
    """The run this lint is (a queued one, or a new one) and the page to resume after; None when
    another lint of the Data Space is running (one at a time, the partial unique index)."""
    kr = context.KnowledgeRun
    try:
        async with scoped_session(ROLE, org_id) as session:
            previous = (
                await session.execute(
                    select(kr.status, kr.resume_after_page_id)
                    .where(
                        kr.data_space_id == space_id,
                        kr.kind == "lint",
                        kr.trigger.in_(("schedule", "manual")),
                        kr.status.in_(("completed", "partial")),
                    )
                    .order_by(kr.created_at.desc())
                    .limit(1)
                )
            ).first()
            resume = previous[1] if previous and previous[0] == "partial" else None
            if run_id is not None:
                claimed = await session.scalar(
                    update(kr)
                    .where(kr.id == run_id, kr.status == "queued")
                    .values(status="analyzing", started_at=now)
                    .returning(kr.id)
                )
                if claimed is None:
                    return None
                return run_id, resume
            new_id = uuid7()
            session.add(
                kr(
                    id=new_id,
                    org_id=org_id,
                    data_space_id=space_id,
                    kind="lint",
                    trigger=trigger,
                    status="analyzing",
                    started_at=now,
                )
            )
            await session.flush()
            return new_id, resume
    except IntegrityError:
        logger.info("worker-agent | knowledge lint of %s already running", space_id)
        return None


async def _record(
    org_id: uuid.UUID, space_id: uuid.UUID, run_id: uuid.UUID, found: list[Found]
) -> tuple[int, int]:
    """Writes the findings: new ones raised, open ones with the same fingerprint refreshed."""
    raised = refreshed = 0
    f = context.KnowledgeLintFinding
    async with scoped_session(ROLE, org_id) as session:
        for item in found:
            current = await session.scalar(
                select(f)
                .where(
                    f.data_space_id == space_id,
                    f.fingerprint == item.fingerprint,
                    or_(
                        f.status.in_(("open", "actioned")),
                        (f.status == "dismissed") & (f.suppressed_until > func.now()),
                    ),
                )
                .with_for_update()
            )
            if current is not None:
                if current.status != "dismissed":
                    # AC-07-11-02: the same finding is not raised twice; its detail is current.
                    current.detail = item.detail
                    refreshed += 1
                continue
            session.add(
                f(
                    id=uuid7(),
                    org_id=org_id,
                    run_id=run_id,
                    data_space_id=space_id,
                    page_id=item.page_id,
                    kind=item.kind,
                    severity=item.severity,
                    fingerprint=item.fingerprint,
                    detail=item.detail,
                )
            )
            raised += 1
    return raised, refreshed


async def _cards(org_id: uuid.UUID, space_id: uuid.UUID) -> int:
    """One inbox card per page for its open medium and high findings not yet on a card, for the
    page's owner, at most MAX_CARDS; the pages with the most severe findings first."""
    f = context.KnowledgeLintFinding
    async with scoped_session(ROLE, org_id) as session:
        rows = (
            await session.execute(
                select(f, context.KnowledgePage.title, context.KnowledgePage.owner_id)
                .join(context.KnowledgePage, context.KnowledgePage.id == f.page_id)
                .where(
                    f.data_space_id == space_id,
                    f.status == "open",
                    f.severity.in_(CARDED),
                    f.hitl_request_id.is_(None),
                )
                .order_by(f.created_at, f.id)
                .with_for_update(of=f)
            )
        ).all()
        by_page: dict[uuid.UUID, list[context.KnowledgeLintFinding]] = defaultdict(list)
        pages: dict[uuid.UUID, tuple[str, uuid.UUID]] = {}
        for finding, title, owner in rows:
            by_page[finding.page_id].append(finding)
            pages[finding.page_id] = (title, owner)
        ranked = sorted(
            by_page,
            key=lambda p: (
                -max(_SEVERITY_RANK[x.severity] for x in by_page[p]),
                -len(by_page[p]),
                str(p),
            ),
        )[:MAX_CARDS]
        for page_id in ranked:
            findings = by_page[page_id]
            title, owner = pages[page_id]
            request_id = uuid7()
            high = any(x.severity == "high" for x in findings)
            session.add(
                context.Outbox(
                    id=uuid7(),
                    org_id=org_id,
                    aggregate_type="knowledge_page",
                    aggregate_id=page_id,
                    event_type="hitl.requested",
                    payload={
                        "hitl_request_id": str(request_id),
                        "data_space_id": str(space_id),
                        "kind": "knowledge_finding",
                        "risk": "medium" if high else "low",
                        "title": f"{len(findings)} phát hiện trên trang «{title}»",
                        "context": {
                            "page_id": str(page_id),
                            "finding_ids": [str(x.id) for x in findings],
                            "kinds": sorted({x.kind for x in findings}),
                            "subtitle": "Mở trang phát hiện để sửa, đánh dấu cần xem lại hoặc"
                            " bỏ qua kèm lý do.",
                        },
                        "options": [],
                        "source_service": "context",
                        "source_ref": str(page_id),
                        "subject": {"kind": "knowledge_page", "id": str(page_id)},
                        "created_by": None,
                        "assignee_id": str(owner),
                        "assignee_group": None,
                        "assignee_capability": None,
                        "approval_steps": [],
                        "excluded_approver_ids": [],
                        "due_at": None,
                        "parent_run_label": None,
                    },
                )
            )
            for finding in findings:
                finding.hitl_request_id = request_id
        return len(ranked)


async def run(
    org_id: uuid.UUID,
    space_id: uuid.UUID,
    *,
    trigger: str = "schedule",
    run_id: uuid.UUID | None = None,
    now: datetime.datetime | None = None,
    budget: datetime.timedelta = BUDGET,
    clock: Callable[[], float] = time.monotonic,
) -> Outcome | None:
    now = now or datetime.datetime.now(datetime.UTC)
    claimed = await _claim_run(org_id, space_id, run_id, trigger, now)
    if claimed is None:
        return None
    run_id, resume = claimed
    outcome = Outcome(run_id)
    try:
        async with scoped_session(ROLE, org_id) as session:
            query = select(context.KnowledgePage).where(
                context.KnowledgePage.data_space_id == space_id,
                context.KnowledgePage.status.in_(SERVED),
                context.KnowledgePage.current_version_id.is_not(None),
            )
            if resume is not None:
                query = query.where(context.KnowledgePage.id > resume)
            pages = list((await session.scalars(query.order_by(context.KnowledgePage.id))).all())
            for page in pages:
                session.expunge(page)
        started = clock()
        last: uuid.UUID | None = None
        for page in pages:
            if clock() - started >= budget.total_seconds():
                # AC-07-11-06: what was found stays; the next run starts after `last`.
                outcome.status, outcome.resume_after = "partial", last
                break
            found = await check_page(org_id, space_id, page, now.date(), now)
            raised, refreshed = await _record(org_id, space_id, run_id, found)
            outcome.raised += raised
            outcome.refreshed += refreshed
            outcome.found += found
            outcome.pages += 1
            last = page.id
        outcome.cards = await _cards(org_id, space_id)
    except Exception:
        await _finish(org_id, outcome, "failed", now)
        raise
    await _finish(org_id, outcome, outcome.status, now)
    logger.info(
        "worker-agent | knowledge lint %s of %s: %s, %d pages, %d raised, %d refreshed, %d cards",
        run_id,
        space_id,
        outcome.status,
        outcome.pages,
        outcome.raised,
        outcome.refreshed,
        outcome.cards,
    )
    return outcome


async def _finish(org_id: uuid.UUID, outcome: Outcome, status: str, now: datetime.datetime) -> None:
    async with scoped_session(ROLE, org_id) as session:
        await session.execute(
            update(context.KnowledgeRun)
            .where(context.KnowledgeRun.id == outcome.run_id)
            .values(
                status=status,
                pages_analyzed=outcome.pages,
                findings_count=outcome.raised,
                hitl_count=outcome.cards,
                resume_after_page_id=outcome.resume_after,
                finished_at=max(now, datetime.datetime.now(datetime.UTC)),
            )
        )


def served_pages() -> Any:
    """The Data Spaces with a served page, as a select (schedules/targets.py asks for one)."""
    return (
        select(context.KnowledgePage.data_space_id)
        .where(
            context.KnowledgePage.status.in_(SERVED),
            context.KnowledgePage.current_version_id.is_not(None),
        )
        .distinct()
    )


async def nightly(org_id: uuid.UUID, minute: datetime.datetime) -> int:
    """The 01:30 lint of every Data Space of the organisation with a served page."""
    async with scoped_session(ROLE, org_id) as session:
        spaces = (await session.scalars(served_pages())).all()
    done = 0
    for space_id in spaces:
        if await run(org_id, space_id, trigger="schedule", now=minute) is not None:
            done += 1
    return done


async def requested(event: Event) -> None:
    """A run asked for through POST /v1/knowledge-runs: a lint here, an ingest by the composer
    (knowledge_composer.py)."""
    payload = event.payload
    if payload.get("kind") == "ingest":
        from services.worker_agent import knowledge_composer

        await knowledge_composer.requested(event)
        return
    await run(
        event.org_id,
        uuid.UUID(str(payload["data_space_id"])),
        trigger="manual",
        run_id=uuid.UUID(str(payload["run_id"])),
    )


async def finding_handled(event: Event) -> None:
    """A card is answered once none of its findings is open any more."""
    request = event.payload.get("hitl_request_id")
    if not request:
        return
    request_id = uuid.UUID(str(request))
    f = context.KnowledgeLintFinding
    async with scoped_session(ROLE, event.org_id) as session:
        still_open = await session.scalar(
            select(func.count()).where(f.hitl_request_id == request_id, f.status == "open")
        )
    if still_open:
        return
    async with scoped_session(INBOX_ROLE, event.org_id) as session:
        await session.execute(
            update(inbox.HitlRequest)
            .where(
                inbox.HitlRequest.id == request_id,
                inbox.HitlRequest.status.in_(("open", "reassigned")),
            )
            .values(
                status="answered",
                response={"decision": "answer", "handled_in": "knowledge_findings"},
                resolved_at=datetime.datetime.now(datetime.UTC),
            )
        )


HANDLERS = {REQUESTED: requested, **dict.fromkeys(HANDLED, finding_handled)}
