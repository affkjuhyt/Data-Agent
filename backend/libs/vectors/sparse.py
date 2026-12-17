"""Sparse half of a bge-m3 embedding, as TEI's `/embed_sparse` returns it.

The dense half stays `POST {embed}/v1/embeddings`. TEI serves the lexical weights of the same
model at `{embed}/embed_sparse` when that route is on. A gateway that only proxies
`/v1/embeddings` answers 404, and retrieval keeps the dense list plus Postgres full-text:
a missing sparse half costs recall, never the answer.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import httpx

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Sparse:
    indices: tuple[int, ...]
    values: tuple[float, ...]


def sparse_endpoint(embed_url: str) -> str:
    base = embed_url.rstrip("/")
    if base.endswith("/v1"):
        base = base[:-3]
    return f"{base}/embed_sparse"


def parse_sparse(body: Any, expected: int) -> list[Sparse]:
    """One sparse vector per input, in order. Raises ValueError when the body is not that."""
    rows = body
    if isinstance(body, dict):
        rows = body.get("embeddings", body.get("data"))
    if not isinstance(rows, list) or len(rows) != expected:
        raise ValueError("sparse response does not carry one vector per input")
    out: list[Sparse] = []
    for row in rows:
        pairs = row.get("embedding") if isinstance(row, dict) else row
        if not isinstance(pairs, list):
            raise ValueError("sparse vector is not a list of index/value")
        indices: list[int] = []
        values: list[float] = []
        for pair in pairs:
            if not isinstance(pair, dict) or "index" not in pair or "value" not in pair:
                raise ValueError("sparse pair lacks index and value")
            indices.append(int(pair["index"]))
            values.append(float(pair["value"]))
        out.append(Sparse(tuple(indices), tuple(values)))
    return out


async def embed_sparse(
    client: httpx.AsyncClient,
    texts: list[str],
    *,
    base_url: str,
    api_key: str = "",
    timeout: float = 15.0,  # noqa: ASYNC109 -- httpx's per-request timeout, not a cancel scope
) -> list[Sparse] | None:
    """Sparse vectors for `texts`, or None when the endpoint is absent or unreadable."""
    if not texts or not base_url:
        return None
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        response = await client.post(
            sparse_endpoint(base_url),
            headers=headers,
            json={"inputs": texts, "truncate": True},
            timeout=timeout,
        )
        if response.status_code in {404, 405, 422, 501}:
            return None
        response.raise_for_status()
        return parse_sparse(response.json(), len(texts))
    except (httpx.HTTPError, ValueError, TypeError, KeyError):
        log.warning("sparse document embedding unavailable", exc_info=True)
        return None
