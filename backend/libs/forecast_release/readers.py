"""Who may read a model version's figures (predictions, intervals, backtest, accuracy).

They are a function of the series the version learned, read as the metric's owner with the owner's
row scope and access policies; a reader limited more narrowly than that must not see them. Each
block gathers the reader's facts its own way (the worker's query/scope, the api's governance and
org modules) and asks `may_read`.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

# Model card keys written at training: the tables the series read and who it was read as.
SERIES_TABLES = "series_dataset_ids"
READ_AS = "series_read_as"
POLICY_HASH = "scope_policy_hash"
_USER_ATTRIBUTE = re.compile(r":user\.")


@dataclass(frozen=True)
class Policy:
    id: str
    version: int
    # A condition on the reader's own attributes reads other rows for each person who holds it.
    binds_user: bool


def policy(id: Any, version: Any, condition: str | None) -> Policy:
    return Policy(str(id), int(version), bool(condition and _USER_ATTRIBUTE.search(condition)))


def policy_hash(policies: Iterable[Policy]) -> str:
    """sha256 of the policies by id and version: a version trained under other ones differs."""
    pairs = sorted({(p.id, p.version) for p in policies})
    return hashlib.sha256(json.dumps(pairs).encode()).hexdigest()


def series_tables(card: Any) -> list[uuid.UUID] | None:
    """The tables the version's series read; None for a version trained before they were kept,
    whose reader is then judged on every table of the Data Space."""
    raw = card.get(SERIES_TABLES) if isinstance(card, Mapping) else None
    return [uuid.UUID(str(i)) for i in raw] if isinstance(raw, list) else None


def read_as(card: Any, metric_owner: uuid.UUID | None) -> uuid.UUID | None:
    raw = card.get(READ_AS) if isinstance(card, Mapping) else None
    return uuid.UUID(str(raw)) if raw else metric_owner


def may_read(
    card: Any,
    *,
    reader: uuid.UUID,
    metric_owner: uuid.UUID | None,
    row_scoped: bool,
    policies: Iterable[Policy],
) -> bool:
    """The series' own reader; anyone who reads its tables whole; or, with no row scope, anyone
    held by exactly the policies it was read under, none of them on the reader's attributes.
    `policies` are those that hold for the reader on `series_tables(card)`."""
    if reader == read_as(card, metric_owner):
        return True
    held = list(policies)
    if row_scoped:
        return False
    if not held:
        return True
    if series_tables(card) is None or any(p.binds_user for p in held):
        return False
    return isinstance(card, Mapping) and policy_hash(held) == card.get(POLICY_HASH)
