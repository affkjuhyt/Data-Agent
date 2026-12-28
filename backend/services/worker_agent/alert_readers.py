"""What an alert shows its reader (docs/design/analytics.md §9): the digest and the alert's
notification ask here, the api's alert routes keep the same rule.

An alert is shown only on a metric its reader may ask about: not blocked by a policy and resolving
on what they may read. Its figures were read with the monitor owner's rights, so a reader who may
see less (a row scope, or an access policy as an agent or as themselves) is given the summary
without them, unless they own the monitor.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from libs.contracts.v1.alert import without_figures
from libs.dataagent_db import scoped_session
from services.worker_agent.ask.describe import sees_less
from services.worker_agent.query.scope import can_ask_data_space
from services.worker_agent.semantic import compiler as c
from services.worker_agent.semantic.loader import load

# An agent's read and a person's own (query/scope.actor_of): a policy may hold for only one.
KINDS_READ = ("question", "ad_hoc")


@dataclass(frozen=True)
class Reading:
    reader: uuid.UUID
    readable: frozenset[uuid.UUID]
    narrower: bool

    def shown(self, summary: str, kind: str, period: str | None, owner: uuid.UUID) -> str:
        if self.narrower and kind == "metric" and owner != self.reader:
            return without_figures(summary, period)
        return summary


async def reading(org: uuid.UUID, space: uuid.UUID, reader: uuid.UUID) -> Reading | None:
    """The metrics `reader` may be told alerts of, or None when they may not ask in the space."""
    async with scoped_session("svc_qa", org, reader) as session:
        if not await can_ask_data_space(session, data_space_id=space, principal_id=reader):
            return None
        layer = await load(session, space)
        narrower = any(
            [await sees_less(session, layer, space, reader, caller_kind=k) for k in KINDS_READ]
        )
    readable = frozenset(
        metric_id
        for metric_id, version in layer.versions.items()
        if metric_id not in layer.blocked_metric_ids and _compiles(version, layer.layer)
    )
    return Reading(reader, readable, narrower)


def _compiles(version: c.MetricVersion, layer: c.Layer) -> bool:
    """Whether the metric resolves on what the reader may read (its tables, filters, named
    conditions)."""
    try:
        c.compile_metric(c.Request(version, grain="month"), layer, dialect="postgres")
    except (c.CompileError, KeyError):
        return False
    return True
