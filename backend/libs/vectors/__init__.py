"""The document chunks' vectors in Qdrant, through qdrant-client: what worker-document writes and
what worker-agent's and the api's document search read.

Three services spoke Qdrant's REST API by hand, the two readers with the same copied search on
/points/search, which Qdrant has deprecated for /points/query. This is the one place that knows
the layout the writer and the readers share:

- one Qdrant collection per document collection, cosine distance, a keyword index on
  document_id (what a re-processed document's stale points are found by);
- a point's id is its chunk's id, so a search hit is a chunk id;
- every point carries embed_model, and a search reads only the points of the collection's
  current model (BR-18: vectors of two embedding models are never compared).
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from qdrant_client import AsyncQdrantClient, models
from qdrant_client.http.exceptions import UnexpectedResponse

from libs.vectors.sparse import Sparse


def connect(url: str, *, timeout: float = 15.0) -> AsyncQdrantClient:
    # REST, as the cluster serves it; no version handshake at start, so a worker comes up while
    # Qdrant is still starting and a search simply finds nothing until it answers.
    return AsyncQdrantClient(
        url=url, timeout=int(timeout), prefer_grpc=False, check_compatibility=False
    )


@dataclass(frozen=True)
class Target:
    """A Qdrant collection to search and the embedding model its current points were made with."""

    collection: str
    embed_model: str


# The named sparse vector on a document collection. Dense stays the collection's default
# vector, so points written before sparse existed are still read by a dense query.
SPARSE_NAME = "sparse"
# Qdrant's RRF default k is 2 and its rank starts at 0. The keyword fusion in retrieve and
# in /v1/search/documents uses k = 60; the same constant here, or the sparse list would
# outweigh dense.
RRF_K = 60


@dataclass(frozen=True)
class ChunkPoint:
    chunk_id: uuid.UUID
    vector: Sequence[float]
    payload: dict[str, Any]
    # Lexical weights of the same chunk (bge-m3 sparse). None keeps a dense-only point.
    sparse: Sparse | None = None


def _missing(exc: UnexpectedResponse) -> bool:
    return bool(exc.status_code == 404)


async def nearest(
    client: AsyncQdrantClient, targets: Iterable[Target], vector: Sequence[float], limit: int
) -> list[tuple[uuid.UUID, float]]:
    """(chunk id, cosine) best first, at most `limit`, over the targets' points of their model.
    A collection Qdrant does not have yet (nothing indexed there) adds nothing."""
    hits: list[tuple[uuid.UUID, float]] = []
    for target in targets:
        try:
            found = await client.query_points(
                collection_name=target.collection,
                query=list(vector),
                limit=limit,
                query_filter=_model_filter(target.embed_model),
                with_payload=False,
            )
        except UnexpectedResponse as exc:
            if _missing(exc):
                continue
            raise
        except ValueError as exc:
            # The in-process client says a missing collection this way.
            if "not found" in str(exc).lower():
                continue
            raise
        hits.extend((uuid.UUID(str(point.id)), float(point.score)) for point in found.points)
    hits.sort(key=lambda hit: -hit[1])
    return hits[:limit]


async def fused(
    client: AsyncQdrantClient,
    targets: Iterable[Target],
    vector: Sequence[float],
    sparse: Sparse,
    limit: int,
) -> list[tuple[uuid.UUID, float]]:
    """Dense and sparse as one list: Qdrant prefetches each, then RRF with k = 60.

    A collection that cannot take the sparse query contributes its dense neighbours instead,
    so a half-migrated collection still answers."""
    hits: list[tuple[uuid.UUID, float]] = []
    dense = list(vector)
    sparse_query = models.SparseVector(indices=list(sparse.indices), values=list(sparse.values))
    for target in targets:
        query_filter = _model_filter(target.embed_model)
        try:
            if not await _has_sparse(client, target.collection):
                found = await client.query_points(
                    collection_name=target.collection,
                    query=dense,
                    limit=limit,
                    query_filter=query_filter,
                    with_payload=False,
                )
            else:
                found = await client.query_points(
                    collection_name=target.collection,
                    prefetch=[
                        models.Prefetch(query=dense, filter=query_filter, limit=limit),
                        models.Prefetch(
                            query=sparse_query,
                            using=SPARSE_NAME,
                            filter=query_filter,
                            limit=limit,
                        ),
                    ],
                    query=models.RrfQuery(rrf=models.Rrf(k=RRF_K)),
                    limit=limit,
                    with_payload=False,
                )
        except UnexpectedResponse as exc:
            if _missing(exc):
                continue
            raise
        except ValueError as exc:
            if "not found" in str(exc).lower():
                continue
            raise
        hits.extend((uuid.UUID(str(point.id)), float(point.score)) for point in found.points)
    hits.sort(key=lambda hit: -hit[1])
    return hits[:limit]


def _model_filter(embed_model: str) -> models.Filter:
    return models.Filter(
        must=[
            models.FieldCondition(key="embed_model", match=models.MatchValue(value=embed_model))
        ]
    )


def _point_vector(point: ChunkPoint) -> list[float] | dict[str, Any]:
    dense = list(point.vector)
    sparse = point.sparse
    if sparse is None or not sparse.indices:
        return dense
    return {
        "": dense,
        SPARSE_NAME: models.SparseVector(indices=list(sparse.indices), values=list(sparse.values)),
    }


async def _has_sparse(client: AsyncQdrantClient, name: str) -> bool:
    info = await client.get_collection(name)
    sparse = info.config.params.sparse_vectors or {}
    return SPARSE_NAME in sparse


async def _ensure_sparse(client: AsyncQdrantClient, name: str) -> None:
    """Add the sparse vector to a collection that was created dense-only."""
    if await _has_sparse(client, name):
        return
    await client.update_collection(
        collection_name=name,
        sparse_vectors_config={SPARSE_NAME: models.SparseVectorParams()},
    )


async def ensure_collection(client: AsyncQdrantClient, name: str, dimension: int) -> bool:
    """Create the collection (and its document_id index) when it is missing; True if it was.

    A collection that already exists gains the sparse vector if it does not have one, so a
    re-index can write bge-m3 lexical weights beside the dense points already there."""
    if await client.collection_exists(name):
        await _ensure_sparse(client, name)
        return False
    await client.create_collection(
        name,
        vectors_config=models.VectorParams(size=dimension, distance=models.Distance.COSINE),
        sparse_vectors_config={SPARSE_NAME: models.SparseVectorParams()},
    )
    await client.create_payload_index(
        name, field_name="document_id", field_schema=models.PayloadSchemaType.KEYWORD, wait=True
    )
    return True


async def delete_chunks(
    client: AsyncQdrantClient, name: str, chunk_ids: Iterable[uuid.UUID]
) -> None:
    ids: list[models.ExtendedPointId] = [str(i) for i in chunk_ids]
    if ids:
        await client.delete(name, points_selector=models.PointIdsList(points=ids), wait=True)


async def tei_rerank(
    url: str | None,
    query: str,
    texts: list[str],
    *,
    timeout: float = 15.0,  # noqa: ASYNC109 — httpx enforces it per request
) -> list[float] | None:
    """One relevance score per text, in input order. None when the reranker is not configured
    or does not answer: the caller ranks on keywords and dense neighbours instead."""
    if not url or not texts:
        return None
    import httpx

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                f"{url.rstrip('/')}/rerank",
                json={"query": query, "texts": texts, "truncate": True},
            )
            response.raise_for_status()
            scores = [0.0] * len(texts)
            for item in response.json():
                scores[int(item["index"])] = float(item["score"])
            return scores
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
        log.warning("document reranker unavailable", exc_info=True)
        return None


# Server-side RRF with an explicit k. The pinned image (qdrant v1.13.6) rejects `k` and its
# default is 2, which is not the k = 60 the keyword path fuses with. A process that has seen
# that refusal fuses the two lists itself and does not ask again.
_rrf_k: dict[int, bool] = {}


def _filter(embed_model: str) -> models.Filter:
    return models.Filter(
        must=[models.FieldCondition(key="embed_model", match=models.MatchValue(value=embed_model))]
    )


async def hybrid_nearest(
    client: AsyncQdrantClient,
    targets: Iterable[Target],
    dense: Sequence[float],
    sparse: tuple[Sequence[int], Sequence[float]],
    limit: int,
) -> list[tuple[uuid.UUID, float]]:
    """Dense and bge-m3 sparse neighbours, fused with reciprocal rank k = 60.

    Prefetch on the server when it accepts `rrf.k` (1.16+). Otherwise the two lists are read
    and fused here with the same k, and the Postgres full-text list stays a third list fused
    by the caller."""
    indices, values = [int(i) for i in sparse[0]], [float(v) for v in sparse[1]]
    if not indices or _rrf_k.get(id(client)) is False:
        return await _fuse_halves(client, targets, dense, indices, values, limit)
    try:
        found = await _prefetch(client, targets, dense, indices, values, limit)
    except (UnexpectedResponse, ValueError):
        # v1.13.6 rejects rrf.k (its default k is 2). Fuse here with k = 60 and do not ask again.
        _rrf_k[id(client)] = False
        log.info("qdrant rrf k is not accepted; fusing dense and sparse in process")
        return await _fuse_halves(client, targets, dense, indices, values, limit)
    _rrf_k[id(client)] = True
    return found


async def _prefetch(
    client: AsyncQdrantClient,
    targets: Iterable[Target],
    dense: Sequence[float],
    indices: list[int],
    values: list[float],
    limit: int,
) -> list[tuple[uuid.UUID, float]]:
    from libs.language.rank import RRF_K

    sparse = models.SparseVector(indices=indices, values=values)
    hits: list[tuple[uuid.UUID, float]] = []
    for target in targets:
        filt = _filter(target.embed_model)
        try:
            found = await client.query_points(
                collection_name=target.collection,
                prefetch=[
                    models.Prefetch(query=list(dense), filter=filt, limit=limit),
                    models.Prefetch(query=sparse, using=SPARSE, filter=filt, limit=limit),
                ],
                query=models.RrfQuery(rrf=models.Rrf(k=RRF_K)),
                limit=limit,
                query_filter=filt,
                with_payload=False,
            )
        except UnexpectedResponse as exc:
            # A collection with nothing indexed yet is not a refusal of rrf.k.
            if _missing(exc):
                continue
            raise
        except ValueError as exc:
            if "not found" in str(exc).lower():
                continue
            raise
        hits.extend((uuid.UUID(str(point.id)), float(point.score)) for point in found.points)
    hits.sort(key=lambda hit: (-hit[1], str(hit[0])))
    return hits[:limit]


async def _fuse_halves(
    client: AsyncQdrantClient,
    targets: Iterable[Target],
    dense: Sequence[float],
    indices: list[int],
    values: list[float],
    limit: int,
) -> list[tuple[uuid.UUID, float]]:
    from libs.language.rank import RRF_K, merge

    dense_hits = await nearest(client, targets, dense, limit)
    sparse_hits = await _sparse_nearest(client, targets, indices, values, limit)
    fused = merge([[chunk for chunk, _ in dense_hits], [chunk for chunk, _ in sparse_hits]], RRF_K)
    ordered = sorted(fused, key=lambda chunk: (-fused[chunk], str(chunk)))
    return [(chunk, fused[chunk]) for chunk in ordered[:limit]]


async def _sparse_nearest(
    client: AsyncQdrantClient,
    targets: Iterable[Target],
    indices: list[int],
    values: list[float],
    limit: int,
) -> list[tuple[uuid.UUID, float]]:
    if not indices:
        return []
    sparse = models.SparseVector(indices=indices, values=values)
    hits: list[tuple[uuid.UUID, float]] = []
    for target in targets:
        try:
            found = await client.query_points(
                collection_name=target.collection,
                query=sparse,
                using=SPARSE,
                limit=limit,
                query_filter=_filter(target.embed_model),
                with_payload=False,
            )
        except UnexpectedResponse as exc:
            if _missing(exc):
                continue
            return []
        except ValueError as exc:
            if "not found" in str(exc).lower() or "sparse" in str(exc).lower():
                continue
            return []
        hits.extend((uuid.UUID(str(point.id)), float(point.score)) for point in found.points)
    hits.sort(key=lambda hit: -hit[1])
    return hits[:limit]


SPARSE = "sparse"


async def ensure_sparse(client: AsyncQdrantClient, name: str) -> None:
    """Add the sparse vector name to a collection that was created dense-only. A collection
    that already has it is left as it is."""
    info = await client.get_collection(name)
    present = info.config.params.sparse_vectors or {}
    if SPARSE in present:
        return
    await client.update_collection(
        collection_name=name,
        sparse_vectors_config={SPARSE: models.SparseVectorParams()},
    )


async def upsert_chunks(client: AsyncQdrantClient, name: str, points: Iterable[ChunkPoint]) -> None:
    rows = list(points)
    if any(p.sparse for p in rows):
        await ensure_sparse(client, name)
    batch = [
        models.PointStruct(id=str(p.chunk_id), vector=_point_vector(p), payload=p.payload)
        for p in points
    ]
    if batch:
        await client.upsert(name, points=batch, wait=True)


def _vector(point: ChunkPoint) -> list[float] | dict[str, Any]:
    dense = list(point.vector)
    if not point.sparse:
        return dense
    return {
        "": dense,
        SPARSE: models.SparseVector(
            indices=[int(i) for i in point.sparse[0]], values=[float(v) for v in point.sparse[1]]
        ),
    }
