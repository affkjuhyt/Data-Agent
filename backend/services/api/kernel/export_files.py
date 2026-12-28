"""Answer and audit export files (BR-86): worker-agent writes them to MinIO `da-exports/{org_id}/…`;
the api streams one to its requester. A presigned link named the in-cluster MinIO host, which a
browser outside the cluster cannot reach."""

from __future__ import annotations

import contextlib
import os
import uuid
from collections.abc import AsyncIterator
from typing import Any, Protocol
from urllib.parse import urlparse

from fastapi import Request
from fastapi.responses import StreamingResponse

from services.api.kernel.problems import Problem

EXPORT_BUCKET = "da-exports"
CHUNK = 64 * 1024
MEDIA_TYPES = {
    "csv": "text/csv; charset=utf-8",
    "jsonl": "application/x-ndjson",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
    "png": "image/png",
}


class ExportFiles(Protocol):
    async def open(self, key: str) -> AsyncIterator[bytes]:
        """The file's bytes; a missing file or store is a Problem before the first chunk."""
        ...


class UnconfiguredExportFiles:
    async def open(self, key: str) -> AsyncIterator[bytes]:
        raise Problem(503, "source_unavailable", "Export storage is not configured.")


class MinioExportFiles:
    def __init__(self, url: str) -> None:
        parsed = urlparse(url)
        self._endpoint = f"{parsed.scheme}://{parsed.hostname}" + (
            f":{parsed.port}" if parsed.port else ""
        )
        self._key, self._secret = parsed.username, parsed.password

    def _client(self) -> Any:
        # Keep the api image importable without the S3 client until a file is asked for.
        import aioboto3
        from botocore.config import Config

        return aioboto3.Session().client(
            "s3",
            endpoint_url=self._endpoint,
            aws_access_key_id=self._key,
            aws_secret_access_key=self._secret,
            config=Config(signature_version="s3v4"),
        )

    async def open(self, key: str) -> AsyncIterator[bytes]:
        from botocore.exceptions import BotoCoreError, ClientError

        # The client stays open while the response streams; chunks() closes it.
        stack = contextlib.AsyncExitStack()
        try:
            client = await stack.enter_async_context(self._client())
            body = (await client.get_object(Bucket=EXPORT_BUCKET, Key=key))["Body"]
        except ClientError as exc:
            await stack.aclose()
            if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                raise Problem(410, "gone", "The export's file is no longer kept (BR-86).") from exc
            raise Problem(503, "source_unavailable", "Export storage is unavailable.") from exc
        except BotoCoreError as exc:
            await stack.aclose()
            raise Problem(503, "source_unavailable", "Export storage is unavailable.") from exc

        async def chunks() -> AsyncIterator[bytes]:
            async with stack:
                while chunk := await body.read(CHUNK):
                    yield chunk

        return chunks()


def _configured(request: Request) -> ExportFiles:
    # A test sets its own store on app.state.export_files.
    found: ExportFiles | None = getattr(request.app.state, "export_files", None)
    if found is not None:
        return found
    url = os.getenv("MINIO_URL", "").strip()
    return MinioExportFiles(url) if url else UnconfiguredExportFiles()


async def open_in_org(request: Request, org_id: uuid.UUID, key: str | None) -> AsyncIterator[bytes]:
    """The file at `key`, only when it lies under `{org_id}/`, whatever the row says."""
    if not key or not key.startswith(f"{org_id}/"):
        raise Problem(404, "not_found", "The export has no file in this organisation.")
    return await _configured(request).open(key)


def file_response(chunks: AsyncIterator[bytes], key: str) -> StreamingResponse:
    name = key.rsplit("/", 1)[-1]
    return StreamingResponse(
        chunks,
        media_type=MEDIA_TYPES.get(name.rsplit(".", 1)[-1], "application/octet-stream"),
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )
