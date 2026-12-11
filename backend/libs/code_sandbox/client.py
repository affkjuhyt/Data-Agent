"""The worker's side of the python-sandbox service: the code and its datasets go in, one
Execution comes back. The service applies the same static check; it is run here first so a
refused code costs no round trip.

The answer is read as untrusted: code that got past the checks controls what the pod sends, so
the body is capped while it is read and its shape is checked before anything in it is used.

AL-04: the datasets go as Arrow IPC streams in a frame (libs/code_sandbox/wire.py,
libs/snapshot/ipc.py); the JSON body of before stays for one release behind
AGENT_SANDBOX_TRANSPORT=json. The result comes back as JSON whatever the request: a compressed
stream from the pod could unpack to far more than the 8 MiB read here (a decompression bomb), and
2 000 rows need no compression."""

from __future__ import annotations

import json
import os
from typing import Any

import httpx

from libs.code_sandbox import wire
from libs.code_sandbox.local import MAX_RESULT_ROWS, MAX_STDOUT, TIMEOUT_S, Execution, check
from libs.snapshot import ipc

# The service's own timeout, plus the time to send the datasets and read the answer.
REQUEST_TIMEOUT_S = TIMEOUT_S + 10
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_COLUMNS = 200
SCALARS = (str, int, float, bool, type(None))


def _failed(why: str) -> Execution:
    return Execution(False, [], [], False, "", why)


def _unreached(why: str) -> Execution:
    return Execution(False, [], [], False, "", why, reached=False)


def _shaped(body: Any) -> Execution:
    if not isinstance(body, dict):
        return _failed("sandbox trả kết quả sai dạng")
    columns, rows = body.get("columns") or [], body.get("rows") or []
    error, stdout = body.get("error"), body.get("stdout") or ""
    if (
        not isinstance(columns, list)
        or len(columns) > MAX_COLUMNS
        or not all(isinstance(c, str) for c in columns)
        or not isinstance(rows, list)
        or len(rows) > MAX_RESULT_ROWS
        or not all(
            isinstance(r, list)
            and len(r) == len(columns)
            and all(isinstance(v, SCALARS) for v in r)
            for r in rows
        )
        or not (error is None or isinstance(error, str))
        or not isinstance(stdout, str)
    ):
        return _failed("sandbox trả kết quả sai dạng")
    return Execution(
        ok=body.get("ok") is True,
        columns=columns,
        rows=rows,
        truncated=body.get("truncated") is True,
        stdout=stdout[:MAX_STDOUT],
        error=error[:500] if error else None,
    )


def transport() -> str:
    """arrow (the default) or json, the body of before, kept one release (AL-04)."""
    chosen = os.environ.get("AGENT_SANDBOX_TRANSPORT", "arrow").strip().lower()
    return "json" if chosen == "json" else "arrow"


def request_body(
    code: str, datasets: dict[str, dict[str, Any]], limits: dict[str, int] | None = None
) -> tuple[bytes, str]:
    """The body and its Content-Type for the transport in use."""
    extra = {"limits": limits} if limits else {}
    if transport() == "json":
        body = json.dumps(
            {"code": code, "datasets": datasets, **extra}, ensure_ascii=False, default=str
        )
        return body.encode(), "application/json"
    names = list(datasets)
    parts = [ipc.encode(datasets[n]["columns"], datasets[n]["rows"]) for n in names]
    return wire.pack({"code": code, "datasets": names, **extra}, parts), wire.CONTENT_TYPE


async def run(
    url: str,
    code: str,
    datasets: dict[str, dict[str, Any]],
    limits: dict[str, int] | None = None,
) -> Execution:
    check(code)
    content, content_type = request_body(code, datasets, limits)
    try:
        async with (
            httpx.AsyncClient(
                timeout=REQUEST_TIMEOUT_S
                if not limits
                else max(REQUEST_TIMEOUT_S, int(limits.get("timeout_s") or 0) + 10)
            ) as client,
            client.stream(
                "POST",
                url.rstrip("/") + "/run",
                content=content,
                headers={"Content-Type": content_type},
            ) as response,
        ):
            if response.status_code != 200:
                return _unreached(f"sandbox trả {response.status_code}")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > MAX_RESPONSE_BYTES:
                    return _failed("kết quả của sandbox quá lớn")
    except httpx.HTTPError as exc:
        return _unreached(f"sandbox không trả lời ({type(exc).__name__})")
    try:
        return _shaped(json.loads(body))
    except ValueError:
        return _failed("không đọc được kết quả của sandbox")
