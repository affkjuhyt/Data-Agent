"""The access policies that hold for a dataset: its own and those of the table it reads.

A source table is several datasets (its scan in each Data Space, its loaded copies) and a policy is
the table's. Whoever reads data asks here, never governance.access_policy, which names only the
dataset the policy was set on.
"""

from __future__ import annotations

import datetime
import re
import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy import ARRAY, Text, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import DeclarativeBase, Mapped, aliased, mapped_column
from sqlalchemy.orm.attributes import set_committed_value
from sqlalchemy.sql import ColumnElement

from libs.dataagent_db.models import catalog, governance
from libs.tabular import physical_name

# column_meta.pii_evidence of a loaded copy's column no scan has seen yet: withheld until one
# labels it (fail closed). worker-ingest writes it, and the first load after the scan clears it.
AWAITING_SCAN = {"awaiting_scan": True}


class _Views(DeclarativeBase):
    """Apart from Base, whose tables are the generated ones."""


class PolicyInForce(_Views):
    """A draft or active policy, once per dataset it holds for (`dataset_id`)."""

    __tablename__ = "policy_in_force"
    __table_args__ = ({"schema": "governance"},)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    dataset_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    org_id: Mapped[uuid.UUID]
    data_space_id: Mapped[uuid.UUID]
    name: Mapped[str]
    kind: Mapped[str]
    applies_to: Mapped[Any] = mapped_column(JSONB)
    condition_expr: Mapped[str | None]
    columns: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    mask_method: Mapped[str | None]
    version: Mapped[int]
    status: Mapped[str]
    updated_at: Mapped[datetime.datetime]
    from_dataset_id: Mapped[uuid.UUID]
    # Set in the Data Space of the table's source: its mask wins over one set elsewhere.
    from_home: Mapped[bool]
    # Among `columns`, lower case: those no scan has seen yet (_columns_of).
    unscanned = frozenset[str]()


Policy = governance.AccessPolicy | PolicyInForce


async def policies_in_force(
    session: AsyncSession, *where: ColumnElement[bool]
) -> list[PolicyInForce]:
    """The active policies among policies_held."""
    return await policies_held(session, PolicyInForce.status == "active", *where)


async def policies_held(session: AsyncSession, *where: ColumnElement[bool]) -> list[PolicyInForce]:
    """The draft and active policies `where` picks, the source Data Space's first, their columns
    named as the dataset read names them. `session`'s role reads governance and catalog.

    A column a load brought before any scan saw it may be a covered one under a new name, so every
    column and mask policy of the table covers it too, unless one names it."""
    found = list(
        (
            await session.scalars(
                select(PolicyInForce)
                .where(*where)
                .order_by(PolicyInForce.from_home.desc(), PolicyInForce.id)
                # Read twice in a session, the columns added below would pass for the policy's own.
                .execution_options(populate_existing=True)
            )
        ).all()
    )
    covering = [p for p in found if p.columns]
    if not covering:
        return found
    names, unscanned = await _columns_of(
        session, {i for p in covering for i in (p.dataset_id, p.from_dataset_id)}
    )
    named: dict[uuid.UUID, set[str]] = defaultdict(set)
    for p in covering:
        columns = list(p.columns or [])
        if p.from_dataset_id != p.dataset_id:
            columns = _as_named(columns, names[p.from_dataset_id], names[p.dataset_id])
            set_committed_value(p, "columns", columns)
        named[p.dataset_id].update(c.lower() for c in columns)
    for p in covering:
        added = [c for c in unscanned[p.dataset_id] if c.lower() not in named[p.dataset_id]]
        p.unscanned = frozenset(c.lower() for c in added)
        set_committed_value(p, "columns", [*(p.columns or []), *added])
    return found


def mask_of(policy: Policy, column: str) -> str:
    """How a mask policy masks one of its columns. An unscanned one is blanked: the policy's method
    was chosen for another column, and two policies on the table would not agree on one."""
    if isinstance(policy, PolicyInForce) and column.lower() in policy.unscanned:
        return "null"
    return str(policy.mask_method)


async def _columns_of(
    session: AsyncSession, dataset_ids: set[uuid.UUID]
) -> tuple[dict[uuid.UUID, list[str]], dict[uuid.UUID, list[str]]]:
    """The columns of each dataset, and those of them no scan has seen yet."""
    meta = catalog.ColumnMeta
    names: dict[uuid.UUID, list[str]] = defaultdict(list)
    unscanned: dict[uuid.UUID, list[str]] = defaultdict(list)
    for dataset_id, name, evidence in await session.execute(
        select(meta.dataset_id, meta.name, meta.pii_evidence)
        .where(meta.dataset_id.in_(dataset_ids), meta.removed_in_version.is_(None))
        .order_by(meta.dataset_id, meta.ordinal)
    ):
        names[dataset_id].append(name)
        if evidence == AWAITING_SCAN:
            unscanned[dataset_id].append(name)
    return names, unscanned


def _numbered(source: str, loaded: str) -> bool:
    """`loaded` is what physical_names calls `source` when another column took its plain name, or
    when it has no Latin letter: the plain name (or "column") and a position."""
    plain = physical_name(source, "") or "column"
    cut = re.escape(plain[:55]) + (".*" if len(plain) > 55 else "")
    return re.fullmatch(cut + r"(_\d+){1,2}", loaded) is not None


def _as_named(columns: Sequence[str], held: Sequence[str], read: Sequence[str]) -> list[str]:
    """`columns` of the dataset a policy was set on, with what the dataset read calls them: a loaded
    copy has "Order Date" as order_date (libs/tabular.physical_names). A numbered name no other
    column explains is taken as covered: positions move between loads, and hiding one column too
    many is safer than one too few."""
    covered = {c.lower() for c in columns}
    held_otherwise = {physical_name(h, "") for h in held if h.lower() not in covered}
    read_plainly = {physical_name(r, "") for r in read}

    def same(policy_name: str, name: str) -> bool:
        return (
            physical_name(policy_name, "") == name
            or physical_name(name, "") == policy_name
            or (name not in held_otherwise and _numbered(policy_name, name))
            or (policy_name not in read_plainly and _numbered(name, policy_name))
        )

    return [
        *columns,
        *(r for r in read if r.lower() not in covered and any(same(c, r) for c in covered)),
    ]


def covered(columns: Iterable[str], renames: dict[str, str]) -> list[str]:
    """The new names a policy on `columns` must add after `renames` ({old: new}): compared as the
    policies are applied, without regard to case. An old name also counts by what a loaded copy
    calls it; the new one is added unless it is there to the letter."""
    named = {c.lower() for c in columns}
    loaded = {physical_name(c, "") for c in columns} - {""}
    return [
        new
        for old, new in renames.items()
        if (old.lower() in named or physical_name(old, "") in loaded) and new.lower() not in named
    ]


async def cover_renamed_columns(
    session: AsyncSession, dataset_id: uuid.UUID, renames: dict[str, str]
) -> int:
    """A source renamed columns of a table (AC-04-07-01): every column or mask policy on an old
    name, wherever it was set on this table, covers the new one too, before the renamed version is
    read (the old name stays, the version before still has it). A row policy's condition is left as
    it is: one naming the old column fails the query, it never lets rows through. Returns how many
    policies now name a new column."""
    renamed, sibling = aliased(catalog.Dataset), aliased(catalog.Dataset)
    table = (
        select(sibling.id)
        .join(
            renamed,
            func.coalesce(renamed.origin_dataset_id, renamed.id)
            == func.coalesce(sibling.origin_dataset_id, sibling.id),
        )
        .where(renamed.id == dataset_id)
    )
    p = governance.AccessPolicy
    policies = await session.scalars(
        select(p)
        .where(p.dataset_id.in_(table), p.kind.in_(("column", "mask")), p.status != "disabled")
        .with_for_update()
    )
    changed = 0
    for policy in policies.all():
        added = covered(policy.columns or [], renames)
        if added:
            policy.columns = [*(policy.columns or []), *added]
            changed += 1
    return changed
