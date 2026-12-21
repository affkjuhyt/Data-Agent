"""What the context routes share: the role, the outbox, paging, name normalisation and the
reader settings of BR-163.

Every write goes to schema `context` as svc_context. Effects on other schemas (the eval set and
eval run of a data product, the inbox proposal of a submitted version) are outbox events whose
ids are reserved here, the way the agent module reserves an eval run: the owner creates the row
with that id when it consumes the event (D1.2).
"""

from __future__ import annotations

import datetime
import json
import uuid
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Annotated, Any, TypeVar

from fastapi import Depends, Query, Response
from pydantic import BaseModel
from sqlalchemy import Select, and_, func, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from libs import language
from libs.dataagent_db import uuid7
from libs.dataagent_db.models import context, org
from libs.dataagent_db.session import READER_CLEARANCE, reader_settings_for
from libs.sql_guard import expression_columns, has_aggregate
from services.api.kernel.auth import Principal
from services.api.kernel.db import transaction
from services.api.kernel.pagination import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    PageRequest,
    decode_page_token,
    encode_page_token,
    invalid_page_token,
)
from services.api.kernel.problems import FieldError, Problem

ROLE = "svc_context"
POLL_AFTER_MS = 2_000

# app.clearance ranks (context.classification_rank).
CLEARANCE = {"public": 0, "internal": 1, "confidential": 2, "restricted": 3}
# No table of the design holds a reader's clearance yet (org.app_user, org.role and
# org.data_space_member carry no classification), so every reader reads at `internal`: pages
# whose strictest source is confidential or restricted stay hidden (BR-163 fails closed).
DEFAULT_CLEARANCE = CLEARANCE["internal"]
# reader_settings_for carries this rank as text. The two must stay the same clearance.
if str(DEFAULT_CLEARANCE) != READER_CLEARANCE:
    raise RuntimeError("reader clearance drifted from DEFAULT_CLEARANCE")


def collection_classification(pii_policy: str) -> str:
    """A collection that keeps personal data for authorised readers holds it unmasked."""
    return "confidential" if pii_policy == "keep_for_authorized" else "internal"


T = TypeVar("T", bound=BaseModel)


def now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


# A change the worker opened no proposal for in this time lost its event: it no longer blocks.
UNANSWERED_CHANGE = datetime.timedelta(hours=1)


def waiting_change(pending: dict[str, Any] | None) -> dict[str, Any] | None:
    """An entity's pending_change while it still waits; one opened as a proposal ends with it."""
    if (
        pending
        and not pending.get("proposal_id")
        and now() - datetime.datetime.fromisoformat(pending["requested_at"]) > UNANSWERED_CHANGE
    ):
        return None
    return pending


def jsonable(payload: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = json.loads(json.dumps(payload, default=str))
    return out


def emit(
    session: AsyncSession,
    principal: Principal,
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    event_type: str,
    **payload: Any,
) -> None:
    """One context.outbox row in the caller's transaction (D1 rule 8)."""
    session.add(
        context.Outbox(
            id=uuid7(),
            org_id=principal.org_id,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            event_type=event_type,
            payload=jsonable(payload),
        )
    )


def audit(
    session: AsyncSession,
    principal: Principal,
    *,
    action: str,
    object_kind: str,
    object_id: uuid.UUID,
    after: dict[str, Any] | None = None,
) -> None:
    """Audit lives in its own database (D1.1): the row is requested through the outbox, in the
    shape the qa module uses. The reason a person gives (retire, suspend) goes here, not into the
    domain event."""
    emit(
        session,
        principal,
        object_kind,
        object_id,
        "audit.requested",
        action=action,
        object_kind=object_kind,
        object_id=object_id,
        actor_id=principal.user_id,
        client_id=principal.client_id,
        before=None,
        after=after,
    )


def accepted(response: Response, location: str, row_id: uuid.UUID, status: str) -> dict[str, Any]:
    """A1.6: 202 with Location and {id, status, poll_after_ms}."""
    response.headers["Location"] = location
    return {"id": row_id, "status": status, "poll_after_ms": POLL_AFTER_MS}


def context_page(
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    page_token: Annotated[str, Query(max_length=2048)] = "",
    cursor: Annotated[
        str | None, Query(max_length=2048, description="A3's name for page_token")
    ] = None,
) -> PageRequest:
    """A1.4 paging; A3 names the token `cursor` on the context lists, so both are accepted."""
    return PageRequest(page_size=page_size, cursor=decode_page_token(cursor or page_token))


ContextPage = Annotated[PageRequest, Depends(context_page)]


async def keyset_page(
    session: AsyncSession,
    query: Select[Any],
    model: Any,
    page: PageRequest,
    view: Callable[[Any], T],
) -> tuple[list[T], str]:
    """Newest first on (created_at, id); the token is the sort key of the last row served."""
    if page.cursor:
        try:
            after = (
                datetime.datetime.fromisoformat(page.cursor["created_at"]),
                uuid.UUID(page.cursor["id"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise invalid_page_token() from exc
        query = query.where(tuple_(model.created_at, model.id) < after)
    query = query.order_by(model.created_at.desc(), model.id.desc()).limit(page.page_size + 1)
    rows = list((await session.scalars(query)).all())
    more = len(rows) > page.page_size
    rows = rows[: page.page_size]
    token = (
        {"created_at": rows[-1].created_at.isoformat(), "id": str(rows[-1].id)} if more else None
    )
    return [view(r) for r in rows], encode_page_token(token)


def normalize(phrase: str) -> str:
    """phrase_norm / term_norm (tab 3b D4.5): the form the worker matches a question in
    (libs/language, GEN-31): no accents (đ → d), lower case, punctuation to spaces."""
    return language.norm(phrase)


def field_error(field: str, message: str, code: str = "invalid") -> Problem:
    return Problem(
        422,
        "validation_failed",
        message,
        errors=[FieldError(field=field, code=code, message=message)],
    )


async def require_active_users(
    session: AsyncSession, principal: Principal, users: dict[str, uuid.UUID | None]
) -> None:
    """Each named user is an active person of the caller's organisation (svc_context reads org
    through org_read); 422 naming the field otherwise."""
    wanted = {k: v for k, v in users.items() if v is not None}
    if not wanted:
        return
    found = set(
        (
            await session.scalars(
                select(org.AppUser.id).where(
                    org.AppUser.id.in_(set(wanted.values())),
                    org.AppUser.org_id == principal.org_id,
                    org.AppUser.status == "active",
                )
            )
        ).all()
    )
    for name, user in wanted.items():
        if user not in found:
            raise field_error(name, f"{name} is not an active user of this organisation.")


async def readable_data_spaces(session: AsyncSession, principal: Principal) -> list[uuid.UUID]:
    """The Data Spaces the caller is a current member of, directly or through a group (BR-142),
    which is what BR-163 checks a page's sources against."""
    member = org.DataSpaceMember
    groups = select(org.UserGroupMember.group_id).where(
        org.UserGroupMember.user_id == principal.user_id
    )
    query = (
        select(member.data_space_id)
        .join(org.DataSpace, org.DataSpace.id == member.data_space_id)
        .where(
            member.org_id == principal.org_id,
            org.DataSpace.deleted_at.is_(None),
            org.DataSpace.status != "archived",
            or_(member.valid_until.is_(None), member.valid_until > func.now()),
            or_(
                and_(
                    member.principal_type.in_(("user", "agent")),
                    member.principal_id == principal.user_id,
                ),
                and_(member.principal_type == "group", member.principal_id.in_(groups)),
            ),
        )
        .distinct()
    )
    return sorted(set((await session.scalars(query)).all()), key=str)


def page_readable(
    required_data_space_ids: Sequence[uuid.UUID], classification: str, spaces: Iterable[uuid.UUID]
) -> bool:
    """BR-163 for one page, in Python, where the transaction is not a reader one: the reader holds
    every Data Space its sources come from, at a clearance not below its classification."""
    return set(required_data_space_ids) <= set(spaces) and (
        CLEARANCE.get(classification, 99) <= DEFAULT_CLEARANCE
    )


async def reader_settings(principal: Principal) -> dict[str, str]:
    """app.knowledge_reader, app.data_space_ids and app.clearance for a reader transaction
    (docs/design/database.md §3.2): with them svc_context sees knowledge rows only
    as the caller may (BR-163)."""
    async with transaction(ROLE, principal) as session:
        spaces = await readable_data_spaces(session, principal)
    return reader_settings_for(spaces)


# ---------------------------------------------------------------- an entity's parts (UI-36)

AGGREGATE_SQL = {"sum": "SUM", "count": "COUNT", "avg": "AVG", "min": "MIN", "max": "MAX"}


def aggregate(expression: str, aggregation: str, dialect: str = "postgres") -> str:
    """A measure's stored aggregate: `agg(expr)`, or `expr` as written when it aggregates already;
    ValueError when it is not one SQL expression, or is `last` without its own aggregate."""
    if has_aggregate(expression, dialect):
        return expression
    if aggregation == "count_distinct":
        return f"COUNT(DISTINCT {expression})"
    if aggregation == "last":
        raise ValueError("agg last needs its own expression")
    return f"{AGGREGATE_SQL[aggregation]}({expression})"


@dataclass
class InUse:
    """Locked: a certified or pending_review metric version reads the part, so only its name (and
    a measure's unit) change. Removable: nothing that would be left dangling names it."""

    locked: bool = False
    removable: bool = True
    reasons: list[str] = field(default_factory=list)

    def by(self, reason: str, *, locks: bool) -> None:
        self.locked |= locks
        self.removable = False
        self.reasons.append(reason)


LOCKING_VERSIONS = ("certified", "pending_review")


def _leaf_dimensions(node: Any) -> Iterator[str]:
    if isinstance(node, dict):
        if isinstance(leaf := node.get("leaf"), dict) and leaf.get("dimension"):
            yield str(leaf["dimension"])
        for child in node.get("children") or ():
            yield from _leaf_dimensions(child)


async def parts_in_use(session: AsyncSession, entity: context.SemanticEntity) -> dict[str, InUse]:
    """What uses each dimension and measure of the entity, by code: the versions (not superseded)
    of its Data Space's live metrics, and for removal also the live synonyms, the business
    conditions whose leaves name a dimension, and child dimensions."""
    dimension, measure = context.SemanticDimension, context.SemanticMeasure
    dimensions = dict(
        (
            await session.execute(
                select(dimension.id, dimension.code).where(dimension.entity_id == entity.id)
            )
        )
        .tuples()
        .all()
    )
    measures = dict(
        (
            await session.execute(
                select(measure.id, measure.code).where(measure.entity_id == entity.id)
            )
        )
        .tuples()
        .all()
    )
    uses = {code: InUse() for code in [*dimensions.values(), *measures.values()]}
    space = entity.data_space_id
    metric, version = context.Metric, context.MetricVersion
    versions = await session.execute(
        select(
            metric.code,
            version.version,
            version.status,
            version.expression,
            version.filters,
            version.allowed_dimensions,
            version.time_dimension_id,
        )
        .join(metric, metric.id == version.metric_id)
        .where(
            metric.data_space_id == space,
            metric.status != "retired",
            version.status != "superseded",
        )
        .order_by(metric.code, version.version)
    )
    measure_codes = {code.lower(): code for code in measures.values()}
    for code, number, status, expression, filters, allowed, time_dimension in versions:
        try:
            read = {
                measure_codes[c.lower()]
                for c in expression_columns(expression)
                if c.lower() in measure_codes
            }
        except ValueError:
            read = set()
        named = {str(f.get("dimension")) for f in filters or [] if isinstance(f, dict)}
        named |= {dimensions[d] for d in [*(allowed or []), time_dimension] if d in dimensions}
        for part in sorted(read | (named & set(dimensions.values()))):
            uses[part].by(f"metric {code} v{number} ({status})", locks=status in LOCKING_VERSIONS)
    parts = {**dimensions, **measures}
    synonyms = await session.execute(
        select(context.Synonym.target_id, context.Synonym.phrase).where(
            context.Synonym.data_space_id == space,
            context.Synonym.target_kind.in_(("dimension", "value", "measure")),
            context.Synonym.target_id.in_(parts),
            context.Synonym.status.in_(("active", "pending_review")),
        )
    )
    for target, phrase in synonyms:
        uses[parts[target]].by(f"synonym {phrase!r}", locks=False)
    condition, condition_version = context.BusinessCondition, context.BusinessConditionVersion
    trees = await session.execute(
        select(condition.code, condition_version.tree)
        .join(condition, condition.id == condition_version.business_condition_id)
        .where(
            condition.data_space_id == space,
            condition.status != "retired",
            condition_version.status != "superseded",
        )
    )
    for code, tree in trees:
        for named_dimension in set(_leaf_dimensions(tree)) & set(dimensions.values()):
            uses[named_dimension].by(f"business condition {code}", locks=False)
    children = await session.execute(
        select(dimension.parent_dimension_id, dimension.code).where(
            dimension.parent_dimension_id.in_(dimensions)
        )
    )
    for parent, child in children:
        uses[dimensions[parent]].by(f"child dimension {child}", locks=False)
    return uses
