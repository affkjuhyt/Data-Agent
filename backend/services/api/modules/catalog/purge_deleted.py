"""The OpenBao accounts left behind by deleted sources, purged.

Deleting a source purges its accounts after the commit (routes.delete_source); a source deleted
before that existed, or while OpenBao failed, still has them. This sweeps an organisation's
deleted sources; it is a list only unless --apply, and running it again finds nothing.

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
from services.api.modules.catalog.routes import ROLE
from services.api.modules.catalog.vault import accounts_folder, purge_accounts


async def run(org_id: uuid.UUID, apply: bool) -> dict[str, Any]:
    async with scoped_session(ROLE, org_id, None) as session:
        deleted = (
            await session.execute(
                select(catalog.Source.id, catalog.Source.name).where(
                    catalog.Source.org_id == org_id, catalog.Source.deleted_at.is_not(None)
                )
            )
        ).all()
    store = openbao.vault()
    if store is None:
        raise SystemExit("OpenBao is not configured for the api")
    left: dict[str, int] = {}
    for source_id, name in deleted:
        count = (
            await asyncio.to_thread(purge_accounts, org_id, source_id)
            if apply
            else len(await asyncio.to_thread(store.list_kv, accounts_folder(org_id, source_id)))
        )
        if count:
            left[f"{name} ({source_id})"] = count
    return {"applied": apply, "deleted_sources": len(deleted), "accounts": left}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--org", type=uuid.UUID, required=True)
    parser.add_argument("--apply", action="store_true", help="purge; without it, only list")
    args = parser.parse_args(argv)
    print(json.dumps(asyncio.run(run(args.org, args.apply)), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
