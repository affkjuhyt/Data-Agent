"""The accounts of connections and sources in OpenBao, written by the api: a connection's own, and a
source's write-back account. The database keeps only the path (BR-14).

Both are under tenants/<org>/sources/<owner id>/, the one subtree the api's policy may write. A
connection made for a source that existed before has the source's id, so they share a folder and a
purge names which of the two it removes."""

from __future__ import annotations

import uuid
from collections.abc import Collection

from libs.dataagent_db import uuid7
from services.api.kernel import openbao

ACCOUNT, WRITEBACK = "account-", "writeback-"


class SecretStoreError(Exception):
    """The account could not be stored. The message never contains a secret."""


def account_ref(
    org_id: uuid.UUID, source_id: uuid.UUID, version_id: uuid.UUID, *, writeback: bool
) -> str:
    # A fresh version on every write. The source row adopts the path only after the caller
    # is allowed to change that source, so a refused request cannot overwrite the account
    # the source already points at.
    kind = WRITEBACK if writeback else ACCOUNT
    return f"secret/tenants/{org_id}/sources/{source_id}/{kind}{version_id}"


def put_account(
    org_id: uuid.UUID,
    source_id: uuid.UUID,
    username: str,
    password: str,
    *,
    writeback: bool,
    vault: openbao.OpenBao | None = None,
    version_id: uuid.UUID | None = None,
) -> str:
    """Store ``user`` and ``password`` and return the path the source row keeps.

    ``password`` may be empty. The store is the api's own AppRole, write-only on tenant source
    paths (kernel/openbao.py); its errors never carry the payload (libs/openbao).
    """
    store = vault if vault is not None else openbao.vault()
    if store is None:
        raise SecretStoreError("the secret store is not configured")
    ref = account_ref(org_id, source_id, version_id or uuid7(), writeback=writeback)
    try:
        store.write_kv(ref.removeprefix("secret/"), {"user": username, "password": password})
    except openbao.OpenBaoError as exc:
        raise SecretStoreError("the secret store rejected the account or is unavailable") from exc
    return ref


def accounts_folder(org_id: uuid.UUID, source_id: uuid.UUID) -> str:
    """The KV folder that holds only this source's accounts (account_ref, without the mount)."""
    return f"tenants/{org_id}/sources/{source_id}/"


def purge_accounts(
    org_id: uuid.UUID,
    owner_id: uuid.UUID,
    *,
    only: str = "",
    keep: Collection[str] = (),
    apply: bool = True,
    vault: openbao.OpenBao | None = None,
) -> int:
    """Remove every account the source or connection ever stored (one path per write) with all
    their versions; how many. `only` names the ACCOUNT or the WRITEBACK ones, `keep` the references
    still in use elsewhere; without `apply` they are counted. A path the owner only referred to is
    not under its folder and stays. The api lists and deletes metadata there, and still reads no
    secret."""
    store = vault if vault is not None else openbao.vault()
    if store is None:
        return 0
    folder = accounts_folder(org_id, owner_id)
    try:
        keys = [
            key
            for key in store.list_kv(folder)
            if key.startswith(only) and f"secret/{folder}{key}" not in keep
        ]
        for key in keys if apply else ():
            store.purge_kv(folder + key)
    except openbao.OpenBaoError as exc:
        raise SecretStoreError("the secret store did not remove the source's accounts") from exc
    return len(keys)
