"""DF-28 pha 2 (2A): the business-condition REST surface — CRUD, ETag/If-Match OCC, the dependency
guard, and the submit transition — against PostgreSQL. Reuses the context-route harness."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from .test_context_reads import Ctx, client, ctx  # noqa: F401  (ctx is a fixture)

pytestmark = [pytest.mark.integration]

LEAF: dict[str, Any] = {
    "op": "leaf",
    "leaf": {"dimension": "kenh", "op": "=", "values": ["RETAIL"]},
}


def _dimension(c: Ctx, code: str = "kenh") -> uuid.UUID:
    return c.seed.row(
        "context.semantic_dimension",
        org_id=c.org,
        data_space_id=c.space,
        entity_id=c.rows["customer"],
        code=code,
        name=code,
        expression=code,
    )


def _metric_using(c: Ctx, code: str) -> uuid.UUID:
    metric = c.seed.row(
        "context.metric",
        org_id=c.org,
        data_space_id=c.space,
        code="M_BL",
        owner_id=c.users["steward"],
        current_version=1,
        status="active",
    )
    c.seed.row(
        "context.metric_version",
        org_id=c.org,
        metric_id=metric,
        version=1,
        display_name="M",
        expression="x",
        period_semantics="sum_over_period",
        status="certified",
        certified_by=c.users["steward"],
        certified_at="2026-10-01T00:00:00Z",
        valid_from="2026-10-01T00:00:00Z",
        business_condition_codes=[code],
    )
    return metric


async def test_crud_occ_dependency_and_submit(ctx: Ctx) -> None:  # noqa: F811
    _dimension(ctx)
    async with client(ctx) as api:
        made = await api.post(
            "/v1/business-conditions",
            json={"code": "CHI_BAN_LE", "display_name": "Chỉ bán lẻ", "definition": {"tree": LEAF}},
            headers=ctx.headers("steward"),
        )
        assert made.status_code == 201, made.text
        bc = made.json()
        bc_id = bc["id"]
        assert bc["status"] == "active" and bc["versions"][0]["status"] == "draft"

        # Capability: a user with neither ask nor steward is refused.
        denied = await api.post(
            "/v1/business-conditions",
            json={"code": "NOPE", "display_name": "x"},
            headers=ctx.headers("nocap"),
        )
        assert denied.status_code == 403, denied.text

        # A tree on a dimension outside the Data Space is refused before anything is written.
        bad = await api.post(
            "/v1/business-conditions",
            json={
                "code": "BAD",
                "display_name": "b",
                "definition": {
                    "tree": {
                        "op": "leaf",
                        "leaf": {"dimension": "khong_co", "op": "=", "values": ["z"]},
                    }
                },
            },
            headers=ctx.headers("steward"),
        )
        assert bad.status_code == 422, bad.text

        # GET carries an ETag (the kernel's OCC token); the route is in etag.REQUIRED so a blind
        # PATCH is refused by the middleware (that 428/412 path is covered generically by
        # test_etag; this ctx harness does not drive the middleware's nested GET). Here: PATCH
        # with the current ETag updates the metadata.
        got = await api.get(f"/v1/business-conditions/{bc_id}", headers=ctx.headers("steward"))
        etag = got.headers["ETag"]
        ok = await api.patch(
            f"/v1/business-conditions/{bc_id}",
            json={"display_name": "Đổi"},
            headers={**ctx.headers("steward"), "If-Match": etag},
        )
        assert ok.status_code == 200 and ok.json()["display_name"] == "Đổi", ok.text

        # Submit v1 → pending_review; the create event is on the outbox for the review path.
        sub = await api.post(
            f"/v1/business-conditions/{bc_id}/versions/1:submit", headers=ctx.headers("steward")
        )
        assert sub.status_code == 200 and sub.json()["status"] == "pending_review", sub.text
        kinds = [e for e, _ in ctx.events(bc_id)]
        assert "business_condition.created" in kinds

        # Dependency guard: a metric's version in force references the code → cannot retire.
        _metric_using(ctx, "CHI_BAN_LE")
        retire = await api.delete(
            f"/v1/business-conditions/{bc_id}", headers=ctx.headers("steward")
        )
        assert retire.status_code == 409, retire.text
