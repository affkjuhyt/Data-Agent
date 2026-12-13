"""The REST connector's try (POST /v1/connectors/rest:try, UC-04-01), worker side.

Contract with the api (services/api/modules/catalog/rest_try.py): the request waits at
`connector:try:{id}` and its id in `connector:try:queue`; this worker BLMOVEs ids into
`connector:try:processing`, makes the call and RPUSHes one answer to `connector:try:{id}:result`
(60 s), which the api is BLPOPping: {"ok": {status, duration_ms, body, mapping}}, {"refused":
reason} or {"failed": reason}, the reasons in the screen's language. Nothing is written to a
table, the outbox or a log; the key is read from OpenBao for the call and dropped.

The person types the URL, so the call is held to what cannot turn it into a way in: https only,
to a host whose every address is public (not the cluster, this host, a private range or the
cloud metadata endpoint), connected to the address that was checked (a DNS answer that changes
between the check and the connection cannot move it inside) with TLS and Host still naming the
host. One GET, no redirect followed (it would carry the key elsewhere: its status is the answer),
TIMEOUT_SECONDS in all, at most MAX_BYTES read. An OAuth client's token request is held to the
same rules.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime
import json
import logging
import os
import re
import socket
import time
import unicodedata
import uuid
from typing import Any

import httpx

from libs import pii, rest_source
from services.worker_agent import questions
from services.worker_agent.query.secrets import SecretUnavailable

logger = logging.getLogger(__name__)

QUEUE = "connector:try:queue"
PROCESSING = "connector:try:processing"
TTL_SECONDS = 60
TIMEOUT_SECONDS = 10.0
MAX_BYTES = 256 * 1024
PREVIEW_CHARS = 4_000
MAX_FIELDS = 100
NESTED = "Giá trị lồng nhau, lưu dạng JSON"
EMPTY = "Bản ghi mẫu để trống trường này"
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}([T ][0-9:.]+(Z|[+-]\d{2}:?\d{2})?)?")


Refused = rest_source.Refused


def _transport() -> httpx.AsyncBaseTransport | None:
    """httpx's own transport; the tests answer through a MockTransport instead."""
    return None


async def _resolve(host: str, port: int) -> list[str]:
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        return []
    return [str(info[4][0]) for info in infos]


async def checked_address(url: str) -> str:
    return await rest_source.checked_address(url, _resolve)


def _with_query(url: str, query: str) -> str:
    """The URL with the form's query appended. A `{{last_run}}` placeholder (the incremental
    load's) is a day ago for a try."""
    since = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=1)).isoformat(
        timespec="seconds"
    )
    return rest_source.with_query(url, query, since)


async def _send(
    method: str,
    url: str,
    headers: dict[str, str],
    *,
    data: dict[str, str] | None = None,
) -> tuple[int, bytes, bool]:
    """One request to the checked address of `url`'s host: (status, body up to MAX_BYTES, cut)."""
    return await rest_source.send(
        method,
        url,
        headers,
        data=data,
        time_limit=TIMEOUT_SECONDS,
        max_bytes=MAX_BYTES,
        resolver=_resolve,
        transport=_transport,
    )


def check_rest_key(ref: str, org_id: Any, data_space_id: Any) -> None:
    rest_source.check_rest_key(ref, org_id, data_space_id)


async def _auth_headers(
    org_id: Any, data_space_id: Any, auth: str, secret_ref: str
) -> dict[str, str]:
    check_rest_key(secret_ref, org_id, data_space_id)
    try:
        fields = await questions.secrets().fields(org_id, secret_ref)
    except SecretUnavailable as exc:
        raise Refused("Không đọc được bí mật của secret_ref trong OpenBao.") from exc
    return await rest_source.auth_headers(fields, auth, _send)


def _column(name: str) -> str:
    plain = unicodedata.normalize("NFKD", name.replace("đ", "d").replace("Đ", "D"))
    ascii_ = plain.encode("ascii", "ignore").decode().lower()
    column = re.sub(r"[^a-z0-9]+", "_", ascii_).strip("_")[:63]
    return column or "field"


def _type(value: Any) -> tuple[str, str | None]:
    if isinstance(value, bool):
        return "boolean", None
    if isinstance(value, int | float):
        return "number", None
    if isinstance(value, str):
        return ("date" if _ISO_DATE.fullmatch(value.strip()) else "text"), None
    if value is None:
        return "text", EMPTY
    return "text", NESTED


def mapping_of(data: Any, records_path: str | None) -> list[dict[str, Any]]:
    """The fields of the first record: under `records_path` (dotted, "result.items") when the
    request names one, else the top-level array, the first array of objects of the top-level
    object, or that object itself. Paths read as the mapping's: "data[].card_id"."""
    prefix = ""
    node = data
    if records_path:
        for part in records_path.strip(".").split("."):
            node = node.get(part) if isinstance(node, dict) else None
        prefix = f"{records_path.strip('.')}"
    elif isinstance(data, dict):
        for key, value in data.items():
            if isinstance(value, list) and value and isinstance(value[0], dict):
                node, prefix = value, key
                break
    if isinstance(node, list):
        if not node or not isinstance(node[0], dict):
            return []
        record, prefix = node[0], f"{prefix}[]."
    elif isinstance(node, dict):
        record, prefix = node, f"{prefix}." if prefix else ""
    else:
        return []
    out = []
    for key, value in list(record.items())[:MAX_FIELDS]:
        kind, note = _type(value)
        out.append(
            {"path": f"{prefix}{key}", "column": _column(str(key)), "type": kind, "note": note}
        )
    return out


def _preview(body: bytes, cut: bool, records_path: str | None) -> tuple[str, list[dict[str, Any]]]:
    text = body.decode("utf-8", errors="replace")
    if cut:
        # Half a JSON document parses as nothing: show its start and say why there is no mapping.
        masked, _ = pii.mask(text[:PREVIEW_CHARS])
        return f"{masked}\n… (phản hồi dài hơn 256 KB, đã cắt; không gợi ý được ánh xạ)", []
    try:
        data = json.loads(text)
    except ValueError:
        masked, _ = pii.mask(text[:PREVIEW_CHARS])
        return masked, []
    # Personal data in the answer is masked before it reaches the screen; the mapping reads the
    # types from the unmasked values.
    shown, _ = pii.mask_deep(data)
    pretty = json.dumps(shown, ensure_ascii=False, indent=2)
    if len(pretty) > PREVIEW_CHARS:
        pretty = pretty[:PREVIEW_CHARS] + "\n…"
    return pretty, mapping_of(data, records_path)


async def try_request(job: dict[str, Any]) -> dict[str, Any]:
    """The answer to one try, never raising: ok, refused or failed."""
    request = job.get("request") or {}
    try:
        url = _with_query(str(request.get("url") or ""), str(request.get("query") or ""))
        await checked_address(url)
        headers = rest_source.form_headers(request)
        started = time.monotonic()
        async with asyncio.timeout(TIMEOUT_SECONDS):
            auth = await _auth_headers(
                job["org_id"],
                job.get("data_space_id"),
                str(request.get("auth")),
                str(request.get("secret_ref") or ""),
            )
            status, body, cut = await _send("GET", url, {**headers, **auth})
        duration_ms = int((time.monotonic() - started) * 1000)
    except Refused as exc:
        return {"refused": str(exc)}
    except TimeoutError:
        return {"failed": f"API không trả lời trong {int(TIMEOUT_SECONDS)} giây."}
    except (httpx.HTTPError, OSError) as exc:
        # The library's message can name the address or quote the request; the type is enough.
        return {"failed": f"Không kết nối được tới API ({type(exc).__name__})."}
    preview, mapping = _preview(body, cut, request.get("records_path"))
    return {
        "ok": {"status": status, "duration_ms": duration_ms, "body": preview, "mapping": mapping}
    }


def _key(try_id: str) -> str:
    return f"connector:try:{try_id}"


async def handle(redis: Any, try_id: str) -> None:
    raw = await redis.get(_key(try_id))
    if raw is None:
        return  # the api stopped waiting and dropped it
    try:
        job = json.loads(raw)
        job["org_id"] = uuid.UUID(str(job["org_id"]))
        answer = await try_request(job)
    except (ValueError, KeyError, TypeError):
        answer = {"refused": "Yêu cầu gọi thử không hợp lệ."}
    async with redis.pipeline(transaction=True) as pipe:
        pipe.rpush(f"{_key(try_id)}:result", json.dumps(answer, ensure_ascii=False))
        pipe.expire(f"{_key(try_id)}:result", TTL_SECONDS)
        pipe.delete(_key(try_id))
        await pipe.execute()


async def run(redis: Any, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            try_id = await redis.blmove(QUEUE, PROCESSING, 1, "RIGHT", "LEFT")
        except Exception:  # noqa: BLE001 - Redis down: keep the loop, retry after a pause
            logger.warning("worker-agent | connector try queue unavailable", exc_info=True)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=2)
            continue
        if try_id is None:
            continue
        try:
            await handle(redis, str(try_id))
        except Exception as exc:  # noqa: BLE001 - one try must not stop the loop; the api times out
            # The type only: a message could quote the request's headers.
            logger.warning("worker-agent | connector try failed (%s)", type(exc).__name__)
        finally:
            await redis.lrem(PROCESSING, 1, try_id)


def redis_from_env() -> Any | None:
    url = os.environ.get("REDIS_URL")
    if not url:
        return None
    import redis.asyncio as redis

    # Redis closes a client idle for 300 s (redis.conf `timeout`); the check pings a pooled
    # connection idle that long before using it, instead of failing the request on it.
    return redis.from_url(url, decode_responses=True, health_check_interval=30)
