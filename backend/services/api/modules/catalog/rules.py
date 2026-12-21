"""Pure rules of the catalog module: OpenBao references, source status changes.

No database and no FastAPI here, so each rule is tested on its own.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from libs import source_drivers
from libs.source_drivers import registry

# DF-12: the kinds a federated query can reach in place are those a driver reads in place
# (libs/source_drivers/registry.py); the others are ingest only (UC-04-01 step 3). A source is
# registered for a kind with a driver, or for a REST API (its own connector, catalog/rest_try).
QUERYABLE_KINDS = registry.federated_kinds()
NON_DRIVER_KINDS = frozenset({"rest_api"})
REGISTRABLE_KINDS = frozenset(registry.REGISTRY) | NON_DRIVER_KINDS


def default_mode(kind: str) -> str:
    return "federated" if kind in QUERYABLE_KINDS else "ingest"


def tls_refused(kind: str, sslmode: str | None) -> str | None:
    if sslmode is None or sslmode in source_drivers.ssl_modes(kind):
        return None
    allowed = " or ".join(source_drivers.ssl_modes(kind))
    return f"A {kind} source takes sslmode {allowed}; its driver cannot verify the certificate."


# --- OpenBao references (BR-14) -----------------------------------------------------------------

# tab 1 §8.5: source accounts live in KV v2 `secret/`, under `tenants/{tenant_id}/` so one
# organisation's paths never overlap another's. svc roles read any path the deploy grants, so
# the org boundary of a reference is enforced here, where the reference enters the system.
_SEGMENT = re.compile(r"^[A-Za-z0-9._-]+$")
_UUID = r"[0-9a-fA-F-]{36}"
# An account the api stored: of a source or connection (vault.account_ref), or of a document
# source (document/ports.OpenBaoSecrets).
_STORED_ACCOUNT = re.compile(
    rf"/sources/(document-source/{_UUID}|{_UUID}/(account|writeback)-{_UUID})$"
)


class SecretRefOutsideOrg(ValueError):
    """The reference is not a path under the caller organisation's OpenBao namespace."""


def tenant_prefix(org_id: uuid.UUID) -> str:
    return f"secret/tenants/{org_id}/"


def check_secret_ref(ref: str, org_id: uuid.UUID) -> str:
    """The reference, if it names a secret of `org_id`; raises SecretRefOutsideOrg otherwise.

    `..`, empty segments and anything but [A-Za-z0-9._-] in a segment are refused, so a path
    that starts with the prefix cannot climb out of it."""
    prefix = tenant_prefix(org_id)
    if not ref.startswith(prefix):
        raise SecretRefOutsideOrg(f"secret_ref must start with {prefix}")
    rest = ref[len(prefix) :]
    segments = rest.split("/")
    if not rest or any(s in ("", ".", "..") or not _SEGMENT.match(s) for s in segments):
        raise SecretRefOutsideOrg("secret_ref is not a plain path under the organisation")
    if is_stored_account(ref):
        raise SecretRefOutsideOrg("an account typed for one connection is not another's to name")
    return ref


def is_stored_account(ref: str) -> bool:
    """Whether the api stored it, for one address: named by a caller, it could be sent to another."""
    return _STORED_ACCOUNT.search(ref) is not None


# --- source status (PATCH /v1/sources/{id}) -----------------------------------------------------


def status_change(current: str, target: str, *, tested: bool) -> str | None:
    """Why a caller may not move a source from `current` to `target`, or None when allowed.

    Only a passed connection test makes a source active (UC-04-01 step 2): a person pauses,
    resumes a paused source that had passed its test, archives, or restores an archived source to
    draft, which is read again only once a new connection test passes."""
    if current == target:
        return None
    if current == "archived":
        if target == "draft":
            return None
        return "An archived source is restored to draft, then tested; it cannot change status."
    if target == "archived":
        return None
    if target == "paused":
        if current in ("active", "needs_fix"):
            return None
        return f"A {current} source cannot be paused."
    if target == "active":
        if current == "paused" and tested:
            return None
        return "Only a paused source that passed its connection test can be resumed; test it first."
    return f"Status {target} is set by the system, not by a person."


# --- PII masking (UC-04-02 step 4) --------------------------------------------------------------

MASK = "***"


def mask_profile_values(top_values: Any) -> Any:
    """Top values of a personal-data column with each value masked, counts kept.

    The scan masks before it stores; this holds even for a profile written before the column
    was labelled."""
    if not isinstance(top_values, list):
        return None if top_values is None else MASK
    return [{**item, "value": MASK} if isinstance(item, dict) else MASK for item in top_values]


# --- the scan window (BR-103, UC-04-05; the window itself is libs/cron/window.py) ---------------


def split_tables(tables: list[tuple[str, int]], groups: int) -> list[list[str]]:
    """Tables (name, estimated rows) dealt into `groups` groups of about the same size, the
    largest first, each group's names sorted: one schedule per group (AC-04-05-03)."""
    loads = [0] * groups
    out: list[list[str]] = [[] for _ in range(groups)]
    for name, rows in sorted(tables, key=lambda t: (-t[1], t[0])):
        smallest = loads.index(min(loads))
        out[smallest].append(name)
        loads[smallest] += max(rows, 1)
    return [sorted(g) for g in out if g]
