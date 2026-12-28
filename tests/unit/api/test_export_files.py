"""An export file streams from MinIO in chunks and closes its client after the last one; a file
the store no longer keeps is gone (410), a store it cannot reach unavailable (503)."""

from __future__ import annotations

from typing import Any

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError

from services.api.kernel.export_files import CHUNK, MinioExportFiles, file_response
from services.api.kernel.problems import Problem

pytestmark = pytest.mark.unit


class _Body:
    def __init__(self, data: bytes) -> None:
        self.data = data

    async def read(self, size: int) -> bytes:
        chunk, self.data = self.data[:size], self.data[size:]
        return chunk


class _Client:
    def __init__(self, data: bytes | None = None, error: Exception | None = None) -> None:
        self.data, self.error, self.closed, self.asked = data, error, False, []

    async def __aenter__(self) -> _Client:
        return self

    async def __aexit__(self, *exc: Any) -> None:
        self.closed = True

    async def get_object(self, **kwargs: Any) -> Any:
        self.asked.append(kwargs)
        if self.error:
            raise self.error
        return {"Body": _Body(self.data or b"")}


def _files(monkeypatch: pytest.MonkeyPatch, client: _Client) -> MinioExportFiles:
    files = MinioExportFiles("http://key:secret@minio:8360")
    monkeypatch.setattr(files, "_client", lambda: client)
    return files


async def test_a_file_streams_whole_in_chunks_and_closes_its_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = bytes(range(256)) * (CHUNK // 100)
    client = _Client(data)
    chunks = [c async for c in await _files(monkeypatch, client).open("org/audit/x.xlsx")]
    assert b"".join(chunks) == data and len(chunks) > 1
    assert client.asked == [{"Bucket": "da-exports", "Key": "org/audit/x.xlsx"}]
    assert client.closed


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject"), 410),
        (ClientError({"Error": {"Code": "AccessDenied"}}, "GetObject"), 503),
        (EndpointConnectionError(endpoint_url="http://minio:8360"), 503),
    ],
)
async def test_a_file_that_does_not_open_is_a_problem_before_any_byte(
    monkeypatch: pytest.MonkeyPatch, error: Exception, status: int
) -> None:
    client = _Client(error=error)
    with pytest.raises(Problem) as raised:
        await _files(monkeypatch, client).open("org/x.csv")
    assert raised.value.status == status and client.closed


async def test_the_response_is_an_attachment_named_by_its_key() -> None:
    async def nothing() -> Any:
        yield b""

    response = file_response(nothing(), "org/audit/0190.jsonl")
    assert response.media_type == "application/x-ndjson"
    assert response.headers["content-disposition"] == 'attachment; filename="0190.jsonl"'
    assert response.headers["x-content-type-options"] == "nosniff"
