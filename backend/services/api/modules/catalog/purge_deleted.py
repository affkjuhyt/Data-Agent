"""The OpenBao accounts left behind by deleted sources and connections, purged.

Deleting a source or a connection purges its accounts after the commit; one deleted
before that existed, or while OpenBao failed, still has them. This sweeps an organisation's
deleted ones; it is a list only unless --apply, and running it again finds nothing.

    python -m services.api.modules.catalog.purge_deleted --org <id> [--apply]

(`make purge-deleted-sources`.)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import uuid
from typing import Any

from sqlalchemy import select

from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import catalog
from services.api.kernel import openbao
from services.api.modules.catalog.common import ROLE, refs_in_use
from services.api.modules.catalog.vault import ACCOUNT, WRITEBACK, purge_accounts


def _only(source: catalog.Source) -> str:
    """A source's account is its connection's, which may live on; its write-back one is its own."""
    return WRITEBACK if source.connection_id else ""


async def run(org_id: uuid.UUID, apply: bool) -> dict[str, Any]:
    async with scoped_session(ROLE, org_id, None) as session:
        sources = await session.scalars(
            select(catalog.Source).where(
                catalog.Source.org_id == org_id, catalog.Source.deleted_at.is_not(None)
            )
        )
        connections = await session.scalars(
            select(catalog.Connection).where(
                catalog.Connection.org_id == org_id, catalog.Connection.deleted_at.is_not(None)
            )
        )
        deleted = [(s.id, s.name, _only(s)) for s in sources]
        deleted += [(c.id, c.name, ACCOUNT) for c in connections]
        used = await refs_in_use(session, org_id)
    if openbao.vault() is None:
        raise SystemExit("OpenBao is not configured for the api")
    left: dict[str, int] = {}
    for owner_id, name, only in deleted:
        count = await asyncio.to_thread(
            purge_accounts, org_id, owner_id, only=only, keep=used, apply=apply
        )
        if count:
            left[f"{name} ({owner_id})"] = count
    return {"applied": apply, "deleted": len(deleted), "accounts": left}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--org", type=uuid.UUID, required=True)
    parser.add_argument("--apply", action="store_true", help="purge; without it, only list")
    args = parser.parse_args(argv)
    print(json.dumps(asyncio.run(run(args.org, args.apply)), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
