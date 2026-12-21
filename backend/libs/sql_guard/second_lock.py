"""The guard's second lock: a READ ONLY transaction with a server-side statement timeout.

Every path that runs a query someone wrote (a person, the model, a skill) takes one of these, so a
construct `check_read_only` does not know still cannot write, and a query that runs away is
cancelled by the server, not left until someone kills it.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


def timeout_ms(timeout_s: float) -> int:
    return max(int(timeout_s * 1000), 1)


async def read_only_session(session: AsyncSession, timeout_s: float) -> None:
    """Turns the session's open transaction READ ONLY, its statements cut after `timeout_s`."""
    await session.execute(text("SET TRANSACTION READ ONLY"))
    await session.execute(
        text("SELECT set_config('statement_timeout', :ms, true)"),
        {"ms": str(timeout_ms(timeout_s))},
    )


@asynccontextmanager
async def read_only_transaction(conn: Any, timeout_s: float) -> AsyncIterator[None]:
    """An asyncpg connection's READ ONLY transaction, its statements cut after `timeout_s`."""
    async with conn.transaction(readonly=True):
        await conn.execute(f"SET LOCAL statement_timeout = {timeout_ms(timeout_s)}")
        yield
