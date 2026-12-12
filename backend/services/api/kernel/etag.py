"""A1.5 ETag and If-Match, for every module at once.

Every successful JSON GET carries an ETag: a hash of the body it returns, so it changes whenever
anything the caller can see of the resource changes. A PATCH, a PUT or a POST /…/{id}:{verb}
that sends If-Match is checked against the resource as the same caller would read it now (a GET
of /…/{id} with their headers, run in-process); a mismatch answers 412 precondition_failed before
the handler runs. A write whose resource has no GET route, or that sends no If-Match, is not
checked here: A1 makes If-Match a "should", and a route that requires one (POST
/v1/me/clients/{id}:confirm) checks its own.

DF-18 (AUD-09): a PATCH of a context asset (REQUIRED below: what answers are built from or how
they are shown) must send If-Match; without it the write is refused with 428
precondition_required, so two editors of one metric or data product cannot overwrite each other
blind. The frontend sends the ETag of its last GET of the resource (lib/v1/client.ts).

The comparison is not a lock: two writers that both read the same ETag can still both pass the
check within milliseconds of each other. Tables where that matters keep their own OCC (D5.3,
invariant "OCC thay cho last-write-wins"), or call still_current once their row is locked: the
lock orders the two writers, and the second reads the resource again after the first committed
(C6, 13/12/2026: two PATCHes of a data product with the same ETag both wrote). This gives every
other resource the lost-update guard A1 asks for without a version column on each table.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Request, Response

from services.api.kernel.problems import Problem, problem_response

_VERB = re.compile(r"^(?P<resource>/v1/.+/[^/:]+):[a-z][a-z-]*$")
# DF-18: the PATCH routes that require If-Match. A monitor is not here: the api has no GET
# /v1/monitors/{id}, so there is no version to compare an If-Match with.
REQUIRED = re.compile(r"^/v1/(pipelines|data-products|datasets|metrics|workspaces)/[^/:]+$")
_WRITES = ("PATCH", "PUT")
# Read back with the caller's own identity and Data Space, nothing else of the write.
_FORWARDED = ("authorization", "x-data-space", "accept-language")


def etag_of(body: bytes) -> str:
    return f'W/"{hashlib.sha256(body).hexdigest()[:32]}"'


def _resource_of(request: Request) -> str | None:
    path = request.url.path
    if request.method in _WRITES:
        return path if path.startswith("/v1/") else None
    if request.method == "POST":
        match = _VERB.match(path)
        return match.group("resource") if match else None
    return None


def _matches(if_match: str, current: str) -> bool:
    # RFC 9110 If-Match uses the strong comparison, but these tags are all weak hashes of the
    # same representation, so they are compared by value; "*" matches any existing resource.
    wanted = {tag.strip().removeprefix("W/") for tag in if_match.split(",")}
    return "*" in wanted or current.removeprefix("W/") in wanted


async def _current_etag(request: Request, resource: str) -> str | None:
    """The ETag a GET of `resource` would carry for this caller, read through the app itself."""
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

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        nonlocal status, etag
        if message["type"] == "http.response.start":
            status = message["status"]
            for key, value in message.get("headers", []):
                if key.decode().lower() == "etag":
                    etag = value.decode()

    await request.app(scope, receive, send)
    return etag if status == 200 else None


STALE = "The resource changed since you read it; read it again before writing."


async def still_current(request: Request) -> None:
    """In the write's transaction, once its row is locked FOR UPDATE: the If-Match it sent must
    still be the ETag of the resource read now. The read is the in-process GET, on its own
    connection, so it sees what an earlier writer committed and nothing of this transaction's.
    No If-Match, or no GET of the resource: nothing to compare, as in the middleware."""
    if_match = request.headers.get("If-Match")
    resource = _resource_of(request) if if_match else None
    if not if_match or resource is None:
        return
    current = await _current_etag(request, resource)
    if current is not None and not _matches(if_match, current):
        raise Problem(412, "precondition_failed", STALE)


async def etag_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    if_match = request.headers.get("If-Match")
    # Only for a resource the caller can read: one they cannot gets the route's own 404 or 403,
    # not a 428 that would say it exists.
    if (
        request.method == "PATCH"
        and not if_match
        and REQUIRED.match(request.url.path)
        and await _current_etag(request, request.url.path) is not None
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
        current = await _current_etag(request, resource)
        if current is not None and not _matches(if_match, current):
            return problem_response(Problem(412, "precondition_failed", STALE))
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
