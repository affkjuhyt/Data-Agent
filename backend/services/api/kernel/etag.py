"""A1.5 ETag and If-Match, for every module at once.

Every successful JSON GET carries an ETag: a hash of the body it returns, so it changes whenever
anything the caller can see of the resource changes. A PATCH, a PUT or a POST /…/{id}:{verb}
that sends If-Match is checked against the resource as the same caller would read it now (a GET
of /…/{id} with their headers, run in-process); a mismatch answers 412 precondition_failed before
the handler runs. A write whose resource has no GET route, or that sends no If-Match, is not
checked here: A1 makes If-Match a "should", and a route that requires one (POST
/v1/me/clients/{id}:confirm) checks its own.

DF-18 (AUD-09): a PATCH of a context asset (REQUIRED below: what answers are built from or how
they are shown) or of an agent must send If-Match; without it the write is refused with 428
precondition_required, so two editors of one metric, data product or agent budget cannot
overwrite each other blind. The frontend sends the ETag of its last GET of the resource (lib/v1/client.ts).
The 428 needs the resource's GET to carry a top-level `updated_at`: one without it (a built-in
agent template) was never written, so nothing is refused.

The comparison is not a lock: two writers that both read the same ETag can still both pass the
check within milliseconds of each other. Tables where that matters keep their own OCC (D5.3,
invariant "OCC thay cho last-write-wins"), or call still_current with their row's updated_at
once it is locked: the lock orders the two writers, and the second finds the first's updated_at
(C6, 13/12/2026: two PATCHes of a data product with the same ETag both wrote). This gives every
other resource the lost-update guard A1 asks for without a version column on each table.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import re
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Request, Response

from services.api.kernel.problems import Problem, problem_response

_VERB = re.compile(r"^(?P<resource>/v1/.+/[^/:]+):[a-z][a-z-]*$")
# DF-18: the PATCH routes that require If-Match. A monitor is not here: the api has no GET
# /v1/monitors/{id}, so there is no version to compare an If-Match with.
REQUIRED = re.compile(
    r"^/v1/(pipelines|data-products|datasets|metrics|entities|workspaces|sources|connections|collections|agents|agent-templates|business-conditions)/[^/:]+$"
)
_WRITES = ("PATCH", "PUT")
# A POST that changes parts of a resource as one write of it: checked, and If-Match required, as a
# PATCH of the resource is.
_PARTS = re.compile(r"^(?P<resource>/v1/entities/[^/:]+)/parts$")
# Read back with the caller's own identity and Data Space, nothing else of the write.
_FORWARDED = ("authorization", "x-data-space", "accept-language")


def etag_of(body: bytes) -> str:
    return f'W/"{hashlib.sha256(body).hexdigest()[:32]}"'


def _resource_of(request: Request) -> str | None:
    path = request.url.path
    if request.method in _WRITES:
        return path if path.startswith("/v1/") else None
    if request.method == "POST":
        match = _VERB.match(path) or _PARTS.match(path)
        return match.group("resource") if match else None
    return None


def _matches(if_match: str, current: str) -> bool:
    # RFC 9110 If-Match uses the strong comparison, but these tags are all weak hashes of the
    # same representation, so they are compared by value; "*" matches any existing resource.
    wanted = {tag.strip().removeprefix("W/") for tag in if_match.split(",")}
    return "*" in wanted or current.removeprefix("W/") in wanted


def _updated_at(body: bytes) -> str | None:
    try:
        value = json.loads(body).get("updated_at")
    except (ValueError, AttributeError):
        return None
    return value if isinstance(value, str) else None


async def _current(request: Request, resource: str) -> tuple[str | None, str | None]:
    """The ETag and the `updated_at` of `resource` as a GET by this caller reads it now, through
    the app itself."""
    scope: dict[str, Any] = {
        **request.scope,
        "method": "GET",
        "path": resource,
        "raw_path": resource.encode(),
        "query_string": b"",
        "headers": [
            (k, v) for k, v in request.scope["headers"] if k.decode().lower() in _FORWARDED
        ],
    }
    for key in ("route", "endpoint", "path_params", "state"):
        scope.pop(key, None)
    status = 0
    etag: str | None = None
    body = bytearray()

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        nonlocal status, etag
        if message["type"] == "http.response.start":
            status = message["status"]
            for key, value in message.get("headers", []):
                if key.decode().lower() == "etag":
                    etag = value.decode()
        elif message["type"] == "http.response.body":
            body.extend(message.get("body", b""))

    await request.app(scope, receive, send)
    if status != 200:
        return None, None
    return etag, _updated_at(bytes(body))


STALE = "The resource changed since you read it; read it again before writing."


def still_current(request: Request, updated_at: datetime.datetime) -> None:
    """In the write's transaction, once its row is locked FOR UPDATE: the row's updated_at must
    still be the one of the representation whose ETag the If-Match matched in the middleware. The
    lock orders two writers that read the same ETag; the second finds the first's updated_at and
    gets 412. Compared on the locked row, not by reading the resource again: that read took a
    second pooled connection while the lock and the first were held, and concurrent PATCHes could
    starve the pool every route shares. No If-Match, or a representation without updated_at:
    nothing to compare, as in the middleware."""
    seen = getattr(request.state, "if_match_updated_at", None)
    if seen is None:
        return
    try:
        read = datetime.datetime.fromisoformat(seen)
    except ValueError:
        return
    if read != updated_at:
        raise Problem(412, "precondition_failed", STALE)


async def etag_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    if_match = request.headers.get("If-Match")
    # Only for a resource the caller can read: one they cannot gets the route's own 404 or 403,
    # not a 428 that would say it exists. One read with no updated_at was never written (a
    # built-in agent template) and no write can be lost on it: the route answers for itself.
    path = request.url.path
    required = REQUIRED.match(path) if request.method == "PATCH" else None
    parts = _PARTS.match(path) if request.method == "POST" else None
    if (
        not if_match
        and (required or parts)
        and (await _current(request, parts.group("resource") if parts else path))[1] is not None
    ):
        return problem_response(
            Problem(
                428,
                "precondition_required",
                "Send If-Match with the ETag of the resource as you read it (GET).",
            )
        )
    resource = _resource_of(request) if if_match else None
    if if_match and resource:
        current, updated_at = await _current(request, resource)
        if current is not None and not _matches(if_match, current):
            return problem_response(Problem(412, "precondition_failed", STALE))
        # What the handler compares its locked row with (still_current).
        request.state.if_match_updated_at = updated_at
    response = await call_next(request)
    if (
        request.method != "GET"
        or response.status_code != 200
        or response.media_type == "text/event-stream"
        or response.headers.get("content-type", "").startswith("text/event-stream")
        or "etag" in response.headers
    ):
        return response
    chunks = [chunk async for chunk in response.body_iterator]  # type: ignore[attr-defined]
    content = b"".join(c if isinstance(c, bytes) else c.encode() for c in chunks)
    headers = dict(response.headers)
    headers["ETag"] = etag_of(content)
    return Response(
        content=content,
        status_code=response.status_code,
        headers=headers,
        media_type=response.media_type,
    )
