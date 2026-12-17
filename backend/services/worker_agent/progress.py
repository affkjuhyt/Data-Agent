"""Replayable progress events for the V3 question stream.

The API owns the HTTP SSE connection; worker-agent owns the question lifecycle. Redis
Streams bridge those processes and retain a short replay window for reconnects.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

logger = logging.getLogger(__name__)

_MAX_EVENTS = 100
_CANCEL_TTL_SECONDS = 900
_redis: Any = None


def _client() -> Any:
    global _redis
    if _redis is None:
        url = os.environ.get("REDIS_URL")
        if not url:
            return None
        import redis.asyncio as redis

        # Redis closes a client idle for 300 s (redis.conf `timeout`); the check pings a pooled
        # connection idle that long before using it, instead of failing the request on it.
        _redis = redis.from_url(url, decode_responses=True, health_check_interval=30)
    return _redis


async def publish(question_id: str, event: str, data: dict[str, Any]) -> str | None:
    """Append one lifecycle event, failing open when Redis is unavailable.

    The database remains the source of truth for the question and answer. Redis only
    improves live progress and reconnect latency, so a Redis outage must not roll back
    a committed answer or make the worker retry it.
    """
    client = _client()
    if client is None:
        return None
    try:
        entry_id = await client.xadd(
            f"sse:{question_id}",
            {"event": event, "data": json.dumps(data, ensure_ascii=False, default=str)},
            maxlen=_MAX_EVENTS,
            approximate=True,
        )
        return str(entry_id)
    except Exception:  # noqa: BLE001 - fail open by design (docstring): Redis is not the record
        logger.warning(
            "worker-agent | progress publish failed question=%s", question_id, exc_info=True
        )
        return None


async def request_cancel(question_id: str) -> bool:
    """Ask the worker to stop a question; Redis is deliberately only a control signal."""
    client = _client()
    if client is None:
        return False
    try:
        return bool(await client.set(f"cancel:{question_id}", "1", ex=_CANCEL_TTL_SECONDS))
    except Exception:  # noqa: BLE001 - cancellation must not break the worker
        logger.warning(
            "worker-agent | cancel request failed question=%s", question_id, exc_info=True
        )
        return False


async def is_cancel_requested(question_id: str) -> bool:
    client = _client()
    if client is None:
        return False
    try:
        return bool(await client.get(f"cancel:{question_id}"))
    except Exception:  # noqa: BLE001 - Redis outage falls back to normal processing
        logger.warning("worker-agent | cancel check failed question=%s", question_id, exc_info=True)
        return False


async def close() -> None:
    global _redis
    if _redis is not None:
        await _redis.aclose()
        _redis = None
