"""What the document routes need from outside Postgres, behind small interfaces.

The document object store uses the deployment's S3-compatible MinIO endpoint and the vector port
the deployment's Qdrant, with the query embedded through LiteLLM. The secret port writes a
document source's account to OpenBao with the api's AppRole, and refuses without one; tests
replace every port with a fake.
"""

from __future__ import annotations

import functools
import logging
import os
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, BinaryIO, Protocol

if TYPE_CHECKING:
    from qdrant_client import AsyncQdrantClient
import asyncio
import re
from urllib.parse import urlparse

from services.api.kernel import openbao
from services.api.kernel.problems import Problem

# D4: originals in da-raw-docs (immutable, invariant 1), page images in da-doc-derived.
RAW_BUCKET = "da-raw-docs"
DERIVED_BUCKET = "da-doc-derived"


class ObjectStore(Protocol):
    async def exists(self, bucket: str, key: str) -> bool: ...

    async def put(
        self, bucket: str, key: str, data: BinaryIO, size: int, content_type: str
    ) -> None: ...

    async def presign_get(self, bucket: str, key: str, ttl_seconds: int) -> str: ...

    async def download(self, bucket: str, key: str) -> bytes: ...


class SecretStore(Protocol):
    async def write(self, org_id: uuid.UUID, name: str, values: dict[str, str]) -> str:
        """Stores the values and returns the reference kept in secret_ref."""
        ...


@dataclass(frozen=True)
class VectorTarget:
    qdrant_collection: str
    embed_model: str


class VectorSearch(Protocol):
    async def search(
        self, targets: list[VectorTarget], query: str, limit: int
    ) -> list[tuple[uuid.UUID, float]]:
        """(qdrant_point_id, score) of the nearest chunks, best first."""
        ...


def _unavailable(what: str) -> Problem:
    return Problem(503, "source_unavailable", f"{what} is not configured.")


class UnconfiguredStore:
    async def exists(self, bucket: str, key: str) -> bool:
        raise _unavailable("File storage")

    async def put(
        self, bucket: str, key: str, data: BinaryIO, size: int, content_type: str
    ) -> None:
        raise _unavailable("File storage")

    async def presign_get(self, bucket: str, key: str, ttl_seconds: int) -> str:
        raise _unavailable("File storage")

    async def download(self, bucket: str, key: str) -> bytes:
        raise _unavailable("File storage")


class MinioObjectStore:
    """S3-compatible store used for immutable originals and derived previews."""

    def __init__(self, url: str) -> None:
        parsed = urlparse(url)
        self._endpoint = f"{parsed.scheme}://{parsed.hostname}"
        if parsed.port:
            self._endpoint += f":{parsed.port}"
        self._key = parsed.username
        self._secret = parsed.password

    def _client(self) -> Any:
        import aioboto3
        from botocore.config import Config

        return aioboto3.Session().client(
            "s3",
            endpoint_url=self._endpoint,
            aws_access_key_id=self._key,
            aws_secret_access_key=self._secret,
            config=Config(signature_version="s3v4"),
        )

    async def exists(self, bucket: str, key: str) -> bool:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            async with self._client() as client:
                await client.head_object(Bucket=bucket, Key=key)
                return True
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                return False
            raise Problem(503, "source_unavailable", "File storage is unavailable.") from exc
        except BotoCoreError as exc:
            raise Problem(503, "source_unavailable", "File storage is unavailable.") from exc

    async def put(
        self, bucket: str, key: str, data: BinaryIO, size: int, content_type: str
    ) -> None:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            async with self._client() as client:
                await client.put_object(
                    Bucket=bucket,
                    Key=key,
                    Body=data,
                    ContentLength=size,
                    ContentType=content_type,
                )
        except (BotoCoreError, ClientError) as exc:
            raise Problem(503, "source_unavailable", "File storage is unavailable.") from exc

    async def presign_get(self, bucket: str, key: str, ttl_seconds: int) -> str:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            async with self._client() as client:
                # Typed: aioboto3 is untyped, so what it returns is Any to mypy.
                url: str = await client.generate_presigned_url(
                    "get_object",
                    Params={"Bucket": bucket, "Key": key},
                    ExpiresIn=ttl_seconds,
                )
                return url
        except (BotoCoreError, ClientError) as exc:
            raise Problem(503, "source_unavailable", "File storage is unavailable.") from exc

    async def download(self, bucket: str, key: str) -> bytes:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            async with self._client() as client:
                response = await client.get_object(Bucket=bucket, Key=key)
                data: bytes = await response["Body"].read()
                return data
        except ClientError as exc:
            # A missing original is the document's fault, not the store's: 404, not 503.
            if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                raise Problem(404, "not_found", "The document's original file is missing.") from exc
            raise Problem(503, "source_unavailable", "File storage is unavailable.") from exc
        except BotoCoreError as exc:
            raise Problem(503, "source_unavailable", "File storage is unavailable.") from exc


class UnconfiguredSecrets:
    async def write(self, org_id: uuid.UUID, name: str, values: dict[str, str]) -> str:
        raise _unavailable("The secret store")


_SECRET_SEGMENT = re.compile(r"[A-Za-z0-9_-]+")


class OpenBaoSecrets:
    """A document source's account at secret/tenants/<org>/sources/<name>: the one subtree the
    api's AppRole may write and never read (dataagent-api-policy), and the one worker-agent's
    reader accepts for the organisation (query/secrets.py) when it syncs the source."""

    def __init__(self, vault: openbao.OpenBao) -> None:
        self._vault = vault

    async def write(self, org_id: uuid.UUID, name: str, values: dict[str, str]) -> str:
        segments = name.split("/")
        if not all(_SECRET_SEGMENT.fullmatch(s) for s in segments):
            raise ValueError("a secret name is plain segments")
        path = f"tenants/{org_id}/sources/{name}"
        try:
            await asyncio.to_thread(self._vault.write_kv, path, dict(values))
        except openbao.OpenBaoError as exc:
            # libs/openbao's message never carries the payload; the values are not repeated.
            raise Problem(
                503, "source_unavailable", "The secret store refused the credentials."
            ) from exc
        return f"secret/{path}"


class NoVectors:
    async def search(
        self, targets: list[VectorTarget], query: str, limit: int
    ) -> list[tuple[uuid.UUID, float]]:
        return []


@functools.cache
def _qdrant_client(url: str) -> AsyncQdrantClient:
    from libs import vectors

    return vectors.connect(url)


class QdrantVectors:
    """Nearest chunks over the collections' Qdrant indexes (worker_document writes them), through
    libs/vectors as worker-agent's search reads them.

    A failure here costs recall, not the answer: search still has its full-text half, so the
    port logs and contributes nothing rather than failing the request.
    """

    def __init__(self, qdrant_url: str, embed_url: str, embed_key: str, embed_route: str) -> None:
        # One client per Qdrant for the process: this port is built per request.
        self._qdrant = _qdrant_client(qdrant_url)
        self._embed_url = embed_url.rstrip("/")
        self._embed_key = embed_key
        self._route = embed_route

    async def search(
        self, targets: list[VectorTarget], query: str, limit: int
    ) -> list[tuple[uuid.UUID, float]]:
        import httpx
        from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

        from libs import vectors

        if not targets:
            return []
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.post(
                    f"{self._embed_url}/v1/embeddings",
                    headers={"Authorization": f"Bearer {self._embed_key}"},
                    json={"model": self._route, "input": [query]},
                )
                response.raise_for_status()
                vector = response.json()["data"][0]["embedding"]
                # The same sparse half worker-agent reads, when this TEI serves /embed_sparse.
                # A 404 is remembered in the process, so a dense-only embedder is not probed again.
                from libs.shared.embeddings import asparse

                lexical = await asparse(
                    [query],
                    base_url=self._embed_url,
                    api_key=self._embed_key,
                    client=client,
                    timeout=15.0,
                )
            sparse = lexical[0] if lexical else None
            found = [vectors.Target(t.qdrant_collection, t.embed_model) for t in targets]
            # BR-18: only points of each collection's current embedding model.
            if sparse:
                return await vectors.hybrid_nearest(self._qdrant, found, vector, sparse, limit)
            return await vectors.nearest(self._qdrant, found, vector, limit)
        except (
            httpx.HTTPError,
            ResponseHandlingException,
            UnexpectedResponse,
            KeyError,
            IndexError,
            ValueError,
        ):
            _log.warning("vector search unavailable; keyword results only", exc_info=True)
            return []


_log = logging.getLogger(__name__)
_STORE, _SECRETS, _VECTORS = UnconfiguredStore(), UnconfiguredSecrets(), NoVectors()


def object_store() -> ObjectStore:
    url = os.getenv("MINIO_URL", "").strip()
    return MinioObjectStore(url) if url else _STORE


def secret_store() -> SecretStore:
    vault = openbao.vault()
    return OpenBaoSecrets(vault) if vault is not None else _SECRETS


def vector_search() -> VectorSearch:
    qdrant = os.getenv("QDRANT_URL", "").strip()
    # Same endpoint worker_document embeds with (DOCUMENT_EMBED_URL, else the LiteLLM gateway).
    embed = (os.getenv("DOCUMENT_EMBED_URL") or os.getenv("LITELLM_BASE_URL") or "").strip()
    if not qdrant or not embed:
        return _VECTORS
    return QdrantVectors(
        qdrant,
        embed,
        os.getenv("LITELLM_API_KEY", ""),
        # The LiteLLM route serving collection.embed_model; the same one worker_document embeds with.
        os.getenv("DOCUMENT_EMBED_ROUTE", "embedder"),
    )
