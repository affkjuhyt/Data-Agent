"""What the Data Space itself holds, from what the asker may see: the data functions of the agent's
describe_space and list_members tools (agentic/tools/space.py). The agent writes the answer; these
only read: what the space is (its owner's name and description, the metrics, the cuts by name, the
documents, the readable and disabled tables) and whether the asker sees less than the whole space
(then the value index, which is every row's, is not shown to them).

Until 25/11/2026 this module also answered such questions by rule before any model (a word list
chose an overview, another a listing, and a template wrote the answer); wave 2 deleted that path.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db.models import catalog
from libs.dataagent_db.policies import PolicyInForce
from services.worker_agent.agentic.corpus import CorpusBrief
from services.worker_agent.understand.resolver import Vocabulary

_MAX_DISABLED = 30
TIME_CUT = "thời gian (ngày, tháng, quý, năm)"


@dataclass(frozen=True)
class SpaceOverview:
    readable: tuple[str, ...]
    disabled: tuple[str, ...]
    certified: tuple[str, ...]
    drafts: tuple[str, ...]
    documents: tuple[str, ...]
    # What the space is about, in its owner's words (org.data_space): the answer to "nói về gì".
    name: str = ""
    description: str = ""
    # The cuts a figure can be read by, by name (Nhóm sản phẩm, Khu vực, …); time ones last.
    dimensions: tuple[str, ...] = ()


def overview_of(
    brief: CorpusBrief,
    disabled: tuple[str, ...],
    *,
    name: str = "",
    description: str = "",
    dimensions: tuple[str, ...] = (),
) -> SpaceOverview:
    documents = tuple(doc.name for doc in brief.documents) or tuple(
        page.title for page in brief.pages
    )
    # One name once: two sources of the space may hold the same table (a test source that
    # registered the warehouse again, 25/11), and a name readable through one is readable.
    readable = tuple(dict.fromkeys(table.qualified for table in brief.tables))
    return SpaceOverview(
        readable=readable,
        disabled=tuple(n for n in dict.fromkeys(disabled) if n not in set(readable)),
        certified=tuple(dict.fromkeys(m.name for m in brief.metrics if m.certified)),
        drafts=tuple(dict.fromkeys(m.name for m in brief.metrics if not m.certified)),
        documents=tuple(dict.fromkeys(documents)),
        name=name,
        description=description,
        dimensions=tuple(dict.fromkeys(dimensions)),
    )


def cut_names(vocab: Vocabulary) -> tuple[str, ...]:
    """The cuts by name, the time ones said once: six date columns (order date, stock date, …)
    are one way of asking, by time."""
    names = [d.name for d in vocab.dimensions if not d.is_time]
    if any(d.is_time for d in vocab.dimensions):
        # First: every figure can be read by time, and a long list must not cut it off.
        names.insert(0, TIME_CUT)
    return tuple(names)


async def disabled_table_names(
    session: AsyncSession, space_id: uuid.UUID, principal_id: uuid.UUID
) -> tuple[str, ...]:
    """Tables in the catalog the asker may know about, which load_space leaves out because
    they are disabled. The same privacy filter: not someone else's personal table, and not
    one an active access policy covers."""
    covered = select(PolicyInForce.dataset_id).where(PolicyInForce.status == "active")
    rows = (
        await session.scalars(
            select(catalog.Dataset).where(
                catalog.Dataset.data_space_id == space_id,
                catalog.Dataset.enabled.is_(False),
                catalog.Dataset.deleted_at.is_(None),
                or_(
                    catalog.Dataset.scope != "personal",
                    catalog.Dataset.created_by == principal_id,
                ),
                catalog.Dataset.id.not_in(covered),
            )
        )
    ).all()
    return tuple(
        row.display_name or f"{row.schema_name}.{row.table_name}" for row in rows[:_MAX_DISABLED]
    )


async def sees_less(
    session: AsyncSession,
    layer: Any,
    space_id: uuid.UUID,
    principal: uuid.UUID,
    *,
    caller_kind: str = "question",
) -> bool:
    """Whether the asker may see less than the whole space: a row scope, or an access policy on
    any of its datasets that holds for `caller_kind`'s actor (an agent's question, a person's
    own read)."""
    from services.worker_agent.query.scope import OutOfScope, active_policies, active_row_scopes

    try:
        if (
            await active_row_scopes(session, data_space_id=space_id, principal_id=principal)
            is not None
        ):
            return True
        policies = await active_policies(
            session,
            principal_id=principal,
            datasets=list(layer.datasets.values()),
            caller_kind=caller_kind,
        )
    except OutOfScope:
        return True
    return bool(policies)
