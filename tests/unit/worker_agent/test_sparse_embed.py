"""TEI's sparse route is optional: a gateway that only proxies dense embeddings is not a failure."""

from __future__ import annotations

import pytest

from libs.vectors.sparse import parse_sparse, sparse_endpoint

pytestmark = [pytest.mark.unit]


def test_the_sparse_route_sits_beside_v1_not_under_it() -> None:
    assert sparse_endpoint("http://tei:8003/v1") == "http://tei:8003/embed_sparse"
    assert sparse_endpoint("http://tei:8003") == "http://tei:8003/embed_sparse"


def test_a_list_of_pairs_is_one_vector_per_input() -> None:
    body = [[{"index": 3, "value": 0.5}, {"index": 9, "value": 0.1}]]
    parsed = parse_sparse(body, 1)
    assert parsed[0].indices == (3, 9)
    assert parsed[0].values == (0.5, 0.1)


def test_a_short_body_is_refused() -> None:
    with pytest.raises(ValueError):
        parse_sparse({"embeddings": []}, 1)
