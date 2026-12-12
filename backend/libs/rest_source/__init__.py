"""Calling a REST source the platform does not run (UC-04-01 try, UC-04-06 load).

The person types the URL, so every call is held to what cannot turn it into a way in: https only,
to a host whose every address is public (not the cluster, this host, a private range or the cloud
metadata endpoint), connected to the address that was checked (a DNS answer that changes between
the check and the connection cannot move it inside) with TLS and Host still naming the host. No
redirect is followed (it would carry the key elsewhere: its status is the answer), the time and
the bytes read are bounded. The key is read from OpenBao by the caller, from a path under the
Data Space's REST keys only (check_rest_key), and sent as the source's auth says.

worker-agent tries a request (services/worker_agent/rest_tries.py); worker-ingest loads from it
(services/worker_ingest/worker.py). Both go through here.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import re
import socket
import uuid
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

import httpx

TIMEOUT_SECONDS = 10.0
MAX_BYTES = 256 * 1024
# Names that resolve inside the cluster or the host (crawler/fetch.py keeps the same list).
INTERNAL_SUFFIXES = (".localhost", ".local", ".internal", ".svc", ".cluster.local")
# Never sent from the form's headers: the key is the secret_ref's (the api refuses them first),
# and the connection is the caller's to set.
CREDENTIAL_HEADERS = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "cookie",
        "x-api-key",
        "api-key",
        "apikey",
        "x-auth-token",
        "x-access-token",
        "host",
        "connection",
        "content-length",
        "transfer-encoding",
    }
)
KEY_SEGMENT = re.compile(r"[A-Za-z0-9_-]+")
HEADER_NAME = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]{1,100}")

Resolve = Callable[[str, int], Awaitable[list[str]]]
Transport = Callable[[], httpx.AsyncBaseTransport | None]


class Refused(Exception):
    """The request may not be made; the message is the reason the screen shows."""


async def resolve(host: str, port: int) -> list[str]:
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        return []
    return [str(info[4][0]) for info in infos]


def no_transport() -> httpx.AsyncBaseTransport | None:
    """httpx's own transport; tests answer through a MockTransport instead."""
    return None


def public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified)


async def checked_address(url: str, resolver: Resolve = resolve) -> str:
    """The address to connect to for `url`, or Refused: not https, credentials in the URL, a host
    inside the platform by name, or one of its addresses not public. IPv4 first."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().rstrip(".")
    if parts.scheme != "https" or not host:
        raise Refused("Chỉ gọi được địa chỉ https.")
    if parts.username or parts.password:
        raise Refused("Không ghi tài khoản trong URL; dùng secret_ref.")
    if host == "localhost" or host.endswith(INTERNAL_SUFFIXES):
        raise Refused("Không gọi được địa chỉ nội bộ; chỉ địa chỉ công khai.")
    try:
        literal: str | None = str(ipaddress.ip_address(host))
    except ValueError:
        literal = None
    addresses = [literal] if literal else await resolver(host, parts.port or 443)
    if not addresses:
        raise Refused("Không phân giải được tên máy chủ của API.")
    if not all(public(a) for a in addresses):
        raise Refused("Không gọi được địa chỉ nội bộ; chỉ địa chỉ công khai.")
    v4 = [a for a in addresses if ":" not in a]
    return (v4 or addresses)[0]


def with_query(url: str, query: str, since: str) -> str:
    """The URL with the request's query appended, its `{{last_run}}` placeholder (an incremental
    load's updated_since) replaced by `since`."""
    if not query:
        return url
    query = query.lstrip("?&").replace("{{last_run}}", quote(since, safe=""))
    parts = urlsplit(url)
    joined = f"{parts.query}&{query}" if parts.query else query
    return urlunsplit((parts.scheme, parts.netloc, parts.path, joined, ""))


async def send(
    method: str,
    url: str,
    headers: dict[str, str],
    *,
    data: dict[str, str] | None = None,
    time_limit: float = TIMEOUT_SECONDS,
    max_bytes: int = MAX_BYTES,
    resolver: Resolve = resolve,
    transport: Transport = no_transport,
) -> tuple[int, bytes, bool]:
    """One request to the checked address of `url`'s host: (status, body up to max_bytes, cut)."""
    address = await checked_address(url, resolver)
    parts = urlsplit(url)
    host = parts.hostname or ""
    pinned_host = f"[{address}]" if ":" in address else address
    netloc = f"{pinned_host}:{parts.port}" if parts.port else pinned_host
    pinned = urlunsplit((parts.scheme, netloc, parts.path or "/", parts.query, ""))
    sent = {**headers, "Host": f"{host}:{parts.port}" if parts.port else host}
    async with httpx.AsyncClient(
        timeout=time_limit, follow_redirects=False, trust_env=False, transport=transport()
    ) as client:
        request = client.build_request(
            method, pinned, headers=sent, data=data, extensions={"sni_hostname": host}
        )
        response = await client.send(request, stream=True)
        try:
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > max_bytes:
                    return response.status_code, bytes(body[:max_bytes]), True
            return response.status_code, bytes(body), False
        finally:
            await response.aclose()


Sender = Callable[..., Awaitable[tuple[int, bytes, bool]]]


async def oauth_token(fields: dict[str, str], sender: Sender) -> str:
    token_url = fields.get("token_url", "")
    # Its own fields only: a source account's user and password are not a client's credentials.
    client_id, client_secret = fields.get("client_id"), fields.get("client_secret")
    if not token_url or not client_id or not client_secret:
        raise Refused("Bí mật OAuth cần token_url, client_id và client_secret.")
    form = {"grant_type": "client_credentials"}
    if fields.get("scope"):
        form["scope"] = fields["scope"]
    status, body, _ = await sender(
        "POST",
        token_url,
        {"Accept": "application/json"},
        data={**form, "client_id": client_id, "client_secret": client_secret},
    )
    try:
        token = json.loads(body).get("access_token") if status == 200 else None
    except (ValueError, AttributeError):
        token = None
    if not isinstance(token, str) or not token:
        # The token endpoint's body is not repeated: it may echo the client secret.
        raise Refused(f"Máy chủ OAuth không cấp token (HTTP {status}).")
    return token


def check_rest_key(ref: str, org_id: Any, data_space_id: Any) -> None:
    """The api's allowlist again (catalog/rest_try.py check_rest_key): a worker's AppRole reads
    every secret of the organisation, so a request naming a database account or a model
    provider's key must not reach OpenBao, whatever put it there."""
    try:
        prefix = f"secret/tenants/{uuid.UUID(str(org_id))}/rest/{uuid.UUID(str(data_space_id))}/"
    except ValueError as exc:
        raise Refused("Yêu cầu gọi thử không nêu Data Space.") from exc
    rest = ref[len(prefix) :] if ref.startswith(prefix) else ""
    if not rest or not all(KEY_SEGMENT.fullmatch(s) for s in rest.split("/")):
        raise Refused(f"secret_ref phải là khoá REST của Data Space này, dưới {prefix}.")


async def auth_headers(fields: dict[str, str], auth: str, sender: Sender) -> dict[str, str]:
    """The headers that carry the key, as the source's auth says."""
    if auth == "bearer":
        # Never `password`: a source account's password would leave as a bearer token.
        token = fields.get("token") or fields.get("api_key")
        if not token:
            raise Refused("Bí mật không có token.")
        return {"Authorization": f"Bearer {token}"}
    if auth == "api_key":
        key = fields.get("api_key") or fields.get("token")
        header = fields.get("header") or "X-API-Key"
        if not key or not HEADER_NAME.fullmatch(header):
            raise Refused("Bí mật không có api_key (và header hợp lệ nếu có).")
        return {header: key}
    if auth == "oauth2_client":
        return {"Authorization": f"Bearer {await oauth_token(fields, sender)}"}
    raise Refused("Kiểu xác thực phải là bearer, api_key hoặc oauth2_client.")


def form_headers(request: dict[str, Any]) -> dict[str, str]:
    """The headers the person typed, minus any that would carry a credential or set the
    connection, and any with a line break."""
    return {
        str(h["name"]).strip(): str(h["value"])
        for h in request.get("headers") or []
        if isinstance(h, dict)
        and HEADER_NAME.fullmatch(str(h.get("name", "")).strip())
        and str(h.get("name", "")).strip().lower() not in CREDENTIAL_HEADERS
        and "\r" not in str(h.get("value", ""))
        and "\n" not in str(h.get("value", ""))
    }


def records(data: Any, records_path: str | None) -> list[dict[str, Any]]:
    """The records of an answer: under `records_path` (dotted, "result.items") when the request
    names one, else the top-level array, the first array of objects of the top-level object, or
    that object itself as one record."""
    node = data
    if records_path:
        for part in records_path.strip(".").split("."):
            node = node.get(part) if isinstance(node, dict) else None
    elif isinstance(data, dict):
        node = next(
            (v for v in data.values() if isinstance(v, list) and v and isinstance(v[0], dict)),
            data,
        )
    if isinstance(node, list):
        return [r for r in node if isinstance(r, dict)]
    return [node] if isinstance(node, dict) else []
