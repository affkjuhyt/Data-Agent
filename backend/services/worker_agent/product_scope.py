"""Data products and what answers them (UC-07-13).

`classify`: whether an answer is in the scope of a data product (BR-175). Only in a Data Space
that has a data product (active or suspended); elsewhere there is no commitment to be in or out
of, and the answer stays not_applicable.
* in_scope: every shown figure is read through a metric version, every such metric is a member
  of one active product, and every figure is sealed in the receipt, which names that product.
* out_of_scope: a metric is in no active product. The answer carries "Ngoài phạm vi data
  product", and "data product đang tạm ngưng" when the product it would be in is suspended.
  Per the 13/12/2026 decision on AC-07-13-07, it keeps its receipt (AE-05), which names no
  product. The note goes on each figure, so it travels with the number to sessions, reports and
  bulletins.

`suspend`: a member losing its certification suspends the active products built on it (AC-07-13-04),
through context.data_product_on_member_decertified. The products' owner and steward are told.
Its triggers:
* `metric.retired` (the metric deleted or retired);
* `metric.decertified` (its certified version broke on a removed column, schema_changes.py);
* `catalog.dataset_version.certification_revoked` (the dataset). The knowledge pages served
  from that version also lose their certification effect, with a finding for the lint
  (context.knowledge_on_dataset_decertified, AC-07-11-04).
"""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import context, notify
from libs.dataagent_db.outbox_relay import Event
from services.worker_agent.receipts import Product

logger = logging.getLogger(__name__)

ROLE = "svc_context"
NOTIFY_ROLE = "svc_notify"
OUTSIDE = "Ngoài phạm vi data product"
SUSPENDED = "data product đang tạm ngưng"
COUNTED = ("active", "suspended")
METRIC_RETIRED = "metric.retired"
METRIC_DECERTIFIED = "metric.decertified"
DATASET_REVOKED = "catalog.dataset_version.certification_revoked"
REASON = {
    METRIC_RETIRED: "chỉ số {name} đã ngừng",
    METRIC_DECERTIFIED: "chỉ số {name} mất chứng nhận",
    DATASET_REVOKED: "dataset {name} bị thu hồi chứng nhận",
}


@dataclass(frozen=True)
class Scope:
    scope: str = "not_applicable"
    product: Product | None = None
    note: str | None = None


def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


async def classify(
    org_id: uuid.UUID, space_id: uuid.UUID, figures: Sequence[dict[str, Any]]
) -> Scope:
    shown = [f for f in figures if f.get("value") is not None]
    versions = {v for f in shown if (v := _uuid(f.get("metric_version_id"))) is not None}
    if not versions:
        return Scope()
    # A shown figure read some other way (a query the model wrote, a computation) is not what a
    # product commits to: the answer cannot be in scope, whatever its other figures read.
    ungoverned = any(_uuid(f.get("metric_version_id")) is None for f in shown)
    dp, member = context.DataProduct, context.DataProductMember
    async with scoped_session(ROLE, org_id) as session:
        products = (
            await session.execute(
                select(dp.id, dp.code, dp.version, dp.status).where(
                    dp.data_space_id == space_id, dp.status.in_(COUNTED)
                )
            )
        ).all()
        if not products:
            return Scope()
        metrics = set(
            (
                await session.scalars(
                    select(context.MetricVersion.metric_id).where(
                        context.MetricVersion.id.in_(versions)
                    )
                )
            ).all()
        )
        members: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
        for product_id, ref in await session.execute(
            select(member.data_product_id, member.member_ref).where(
                member.data_product_id.in_([p.id for p in products]),
                member.member_kind == "metric",
            )
        ):
            members[product_id].add(ref)
    for p in products:
        if p.status == "active" and metrics and not ungoverned and metrics <= members[p.id]:
            return Scope("in_scope", Product(p.id, p.code, p.version))
    held = any(p.status == "suspended" and metrics & members[p.id] for p in products)
    return Scope("out_of_scope", note=f"{OUTSIDE}: {SUSPENDED}" if held else OUTSIDE)


async def suspend(
    org_id: uuid.UUID, member_kind: str, member_ref: uuid.UUID, why: str
) -> list[uuid.UUID]:
    """Suspends the active products whose primary member this is; returns them."""
    dp, member = context.DataProduct, context.DataProductMember
    async with scoped_session(ROLE, org_id) as session:
        hit = (
            await session.execute(
                select(dp.id, dp.name, dp.owner_id, dp.steward_id, dp.data_space_id)
                .where(
                    dp.status == "active",
                    dp.id.in_(
                        select(member.data_product_id).where(
                            member.role == "primary",
                            member.member_kind == member_kind,
                            member.member_ref == member_ref,
                        )
                    ),
                )
                .with_for_update()
            )
        ).all()
        if not hit:
            return []
        await session.execute(
            select(func.context.data_product_on_member_decertified(member_kind, member_ref))
        )
        for product_id, *_ in hit:
            session.add(
                context.Outbox(
                    id=uuid7(),
                    org_id=org_id,
                    aggregate_type="data_product",
                    aggregate_id=product_id,
                    event_type="data_product.suspended",
                    payload={
                        "data_product_id": str(product_id),
                        "member_kind": member_kind,
                        "member_ref": str(member_ref),
                        "why": why,
                    },
                )
            )
    async with scoped_session(NOTIFY_ROLE, org_id) as session:
        for product_id, name, owner, steward, space in hit:
            for user in dict.fromkeys(u for u in (owner, steward) if u is not None):
                session.add(
                    notify.Notification(
                        id=uuid7(),
                        org_id=org_id,
                        user_id=user,
                        data_space_id=space,
                        kind="system",
                        priority="high",
                        title=f"Data product «{name}» tạm ngưng",
                        body=(
                            f"Tạm ngưng vì {why}. Câu hỏi về nó lúc này mang nhãn"
                            f" «{OUTSIDE}: {SUSPENDED}» cho tới khi thành phần được chứng nhận lại."
                        ),
                        link=f"/data/answer_products/{product_id}",
                        source_ref=product_id,
                    )
                )
    logger.info(
        "worker-agent | %d data products suspended: %s %s, %s",
        len(hit),
        member_kind,
        member_ref,
        why,
    )
    return [row[0] for row in hit]


async def _metric_name(org_id: uuid.UUID, metric_id: uuid.UUID) -> str:
    async with scoped_session(ROLE, org_id) as session:
        code = await session.scalar(
            select(context.Metric.code).where(context.Metric.id == metric_id)
        )
    return code or str(metric_id)


async def member_decertified(event: Event) -> None:
    p = event.payload
    if event.event_type == DATASET_REVOKED:
        dataset = _uuid(p.get("dataset_id"))
        if dataset is None:
            return
        why = REASON[DATASET_REVOKED].format(name=p.get("dataset_version_id") or dataset)
        await suspend(event.org_id, "dataset", dataset, why)
        version = _uuid(p.get("dataset_version_id"))
        if version is not None:
            # BR-165 (AC-07-11-04): the knowledge pages served from that version lose their
            # certification effect now, each with a high source_decertified finding.
            async with scoped_session(ROLE, event.org_id) as session:
                await session.execute(
                    select(func.context.knowledge_on_dataset_decertified(version))
                )
        return
    metric = _uuid(p.get("metric_id"))
    if metric is None:
        return
    why = REASON[event.event_type].format(name=await _metric_name(event.org_id, metric))
    await suspend(event.org_id, "metric", metric, why)


CONTEXT_EVENTS = (METRIC_RETIRED, METRIC_DECERTIFIED)
HANDLERS = dict.fromkeys((*CONTEXT_EVENTS, DATASET_REVOKED), member_decertified)
