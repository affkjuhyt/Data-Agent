"""What other api modules may ask the governance module.

ADR-28: modules call each other through public interfaces. The catalog module hands out a dataset
version's raw Parquet snapshot only when no access policy shapes what its readers see (DF-05):
it asks here instead of reading governance.access_policy itself.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select

from libs.dataagent_db.models import governance
from services.api.kernel.auth import Principal
from services.api.kernel.db import transaction

ROLE = "svc_governance"


async def dataset_has_access_policies(principal: Principal, dataset_id: uuid.UUID) -> bool:
    """True when a row, column or mask policy, active or about to be, covers the dataset.

    Drafts count: a policy is written before it is switched on, and a file handed out before then
    would outlive the switch."""
    ap = governance.AccessPolicy
    async with transaction(ROLE, principal) as session:
        found = await session.scalar(
            select(ap.id)
            .where(ap.dataset_id == dataset_id, ap.status.in_(("draft", "active")))
            .limit(1)
        )
    return found is not None


async def hidden_datasets(
    principal: Principal,
    dataset_ids: set[uuid.UUID],
    kinds: tuple[str, ...] = ("row", "column", "mask"),
) -> set[uuid.UUID]:
    """The datasets among `dataset_ids` an active access policy (row, column or mask) limits for
    the caller, as they read data themselves (actor person): a result someone else computed on
    one is not theirs to see, whatever part of it the policy would have kept from them. A tile
    built on one shows "không có quyền" instead of its result (AC-02-03-02)."""
    if not dataset_ids:
        return set()
    from services.api.modules.governance.policies import _applies, _subject

    ap = governance.AccessPolicy
    async with transaction(ROLE, principal) as session:
        rows = (
            await session.execute(
                select(ap.dataset_id, ap.applies_to).where(
                    ap.dataset_id.in_(dataset_ids), ap.status == "active", ap.kind.in_(kinds)
                )
            )
        ).all()
        if not rows:
            return set()
        user, roles, groups = await _subject(session, principal, principal.user_id)
    return {d for d, applies_to in rows if _applies(applies_to, user.id, roles, groups, "person")}


async def cover_renamed_columns(
    principal: Principal, dataset_id: uuid.UUID, renames: dict[str, str]
) -> int:
    """A source renamed columns of a dataset ({old: new}, AC-04-07-01): every column or mask
    policy on an old name covers the new one too, before the renamed version is read (the old
    name stays, the version before still has it). A row policy's condition is left as it is: one
    naming the old column fails the query, it never lets rows through. Returns how many policies
    now name a new column."""
    p = governance.AccessPolicy
    async with transaction(ROLE, principal) as session:
        policies = (
            await session.scalars(
                select(p)
                .where(
                    p.org_id == principal.org_id,
                    p.dataset_id == dataset_id,
                    p.kind.in_(("column", "mask")),
                    p.status != "disabled",
                )
                .with_for_update()
            )
        ).all()
        changed = 0
        for policy in policies:
            columns = list(policy.columns or [])
            # Names compared as the policies are applied: without regard to case.
            named = {c.lower() for c in columns}
            added = [
                new
                for old, new in renames.items()
                if old.lower() in named and new.lower() not in named
            ]
            if added:
                policy.columns = [*columns, *added]
                changed += 1
    return changed
