"""Connections (UC-04-01) against PostgreSQL: one address and account, shared by its sources, changed
in one place. The connector worker is not running: the tests assert the outbox, not the test."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from .test_catalog import Org, _create_source, _no_secret, _ref, client
from .test_catalog import o as o

pytestmark = [pytest.mark.integration, pytest.mark.contract]


async def _connection(api: httpx.AsyncClient, o: Org, **extra: Any) -> dict[str, Any]:  # noqa: F811
    body = {
        "name": "Core DB",
        "kind": "postgresql",
        "host": "core.bank.local",
        "database_name": "core",
        "sslmode": "require",
        "credentials": _ref(o),
        **extra,
    }
    made = await api.post("/v1/connections", json=body, headers=o.headers("admin"))
    assert made.status_code == 201, made.text
    out: dict[str, Any] = made.json()
    return out


async def _patch(
    api: httpx.AsyncClient,
    headers: dict[str, str],
    connection_id: str,
    **body: Any,
) -> httpx.Response:
    url = f"/v1/connections/{connection_id}"
    tag = (await api.get(url, headers=headers)).headers["ETag"]
    return await api.patch(url, json=body, headers={**headers, "If-Match": tag})


def _status(o: Org, source_id: str, status: str) -> None:  # noqa: F811
    with o.seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE catalog.source SET status = %s, last_checked_at = now() WHERE id = %s",
            (status, source_id),
        )


async def test_a_new_address_reaches_every_source_and_stops_them_until_tested(o: Org) -> None:  # noqa: F811
    async with client(o) as api:
        h = o.headers("admin")
        made = await _connection(api, o)
        _no_secret(made)
        assert (made["status"], made["has_credentials"], made["shared"]) == (
            "untested",
            True,
            False,
        )
        sources = {}
        for status in ("active", "paused", "archived"):
            body = {"name": status, "connection_id": made["id"]}
            source = (await api.post("/v1/sources", json=body, headers=h)).json()
            assert (source["kind"], source["host"]) == ("postgresql", "core.bank.local")
            assert source["conn_options"] == {"sslmode": "require"}
            _status(o, source["id"], status)
            sources[status] = source["id"]

        # A name is a label: nothing is tested again.
        renamed = await _patch(api, h, made["id"], name="Core DB 2")
        assert renamed.status_code == 200, renamed.text
        assert (
            o.one("SELECT status FROM catalog.source WHERE id = %s", sources["active"]) == "active"
        )

        moved = await _patch(api, h, made["id"], host="new.bank.local", credentials=_ref(o, "v2"))
        assert moved.status_code == 200, moved.text
        _no_secret(moved.json())
        assert (moved.json()["status"], moved.json()["source_count"]) == ("testing", 3)
        assert "connection.test_requested" in dict(o.events(made["id"]))
        cleared = "SELECT last_test IS NULL FROM catalog.connection WHERE id = %s"
        assert o.one(cleared, made["id"]) is True
        assert "secret/" not in str(o.events(made["id"]))
        for was, now in (("active", "draft"), ("paused", "draft"), ("archived", "archived")):
            view = (await api.get(f"/v1/sources/{sources[was]}", headers=h)).json()
            assert (view["status"], view["host"]) == (now, "new.bank.local")
            stored = o.one("SELECT secret_ref FROM catalog.source WHERE id = %s", sources[was])
            assert stored == f"secret/tenants/{o.org}/v2"
            asked = "source.test_requested" in dict(o.events(sources[was]))
            assert asked is (was == "active")


async def test_a_write_over_a_changed_connection_is_refused(o: Org) -> None:  # noqa: F811
    async with client(o) as api:
        h = o.headers("admin")
        made = await _connection(api, o)
        url = f"/v1/connections/{made['id']}"
        tag = (await api.get(url, headers=h)).headers["ETag"]
        assert (await _patch(api, h, made["id"], database_name="core2")).status_code == 200
        late = await api.patch(url, json={"database_name": "core3"}, headers={**h, "If-Match": tag})
        assert late.status_code == 412


async def test_another_data_space_uses_a_shared_connection_and_never_changes_it(o: Org) -> None:  # noqa: F811
    async with client(o) as api:
        h, there = o.headers("admin"), o.headers("admin", o.other)
        made = await _connection(api, o)
        url = f"/v1/connections/{made['id']}"
        use = {"name": "Core", "connection_id": made["id"]}
        assert (await api.get(url, headers=there)).status_code == 404
        assert (await api.get("/v1/connections", headers=there)).json()["items"] == []
        assert (await api.post("/v1/sources", json=use, headers=there)).status_code == 404

        assert (await _patch(api, h, made["id"], shared=True)).status_code == 200
        listed = (await api.get("/v1/connections", headers=there)).json()["items"]
        assert [c["id"] for c in listed] == [made["id"]]
        used = await api.post("/v1/sources", json=use, headers=there)
        assert used.status_code == 201, used.text
        assert (await _patch(api, there, made["id"], host="x")).status_code == 403
        assert (await api.post(f"{url}:test", headers=there)).status_code == 403
        assert (await api.delete(url, headers=there)).status_code == 403
        refs = (await api.get("/v1/secret-refs", headers=there)).json()["items"]
        assert refs == []
        # Nor through the source it made on it; the same TLS sent back changes nothing.
        source_url = f"/v1/sources/{used.json()['id']}"
        same = await api.patch(source_url, json={"sslmode": "require"}, headers=there)
        assert same.status_code == 200, same.text
        account = await api.patch(source_url, json={"credentials": _ref(o, "v2")}, headers=there)
        assert account.status_code == 409
        assert account.json()["errors"][0]["code"] == "connection_shared"

        # The owner sees that it is used, not by which source of the other Data Space.
        detail = (await api.get(url, headers=h)).json()
        assert (detail["source_count"], detail["sources"]) == (1, [])
        assert (await _patch(api, h, made["id"], shared=False)).status_code == 409
        foreign = o.headers("foreign", o.foreign_space)
        assert (await api.get(url, headers=foreign)).status_code == 404


async def test_a_source_made_with_an_address_gets_a_connection_that_outlives_it(
    o: Org,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from services.api.modules.catalog import vault

    purged: list[tuple[uuid.UUID, str]] = []

    def purge(org: uuid.UUID, owner: uuid.UUID, *, only: str = "", **_: Any) -> int:
        purged.append((owner, only))
        return 0

    monkeypatch.setattr(vault, "purge_accounts", purge)
    async with client(o) as api:
        h = o.headers("admin")
        source = await _create_source(api, o)
        connection = source["connection_id"]
        source_url, url = f"/v1/sources/{source['id']}", f"/v1/connections/{connection}"
        made = (await api.get(url, headers=h)).json()
        assert (made["name"], made["host"]) == ("Core banking", "core.bank.local")
        assert [s["id"] for s in made["sources"]] == [source["id"]]

        await api.patch(source_url, json={"status": "archived"}, headers=h)
        in_use = await api.delete(url, headers=h)
        assert in_use.status_code == 409 and in_use.json()["errors"][0]["message"] == "Core banking"
        assert (await api.delete(source_url, headers=h)).status_code == 204
        assert (await api.get(url, headers=h)).status_code == 200

        # Its name is taken, so the connection of the next "Core banking" is numbered.
        again = await _create_source(api, o)
        second = await api.get(f"/v1/connections/{again['connection_id']}", headers=h)
        assert second.json()["name"] == "Core banking (2)"

        assert (await api.delete(url, headers=h)).status_code == 204
        assert (await api.get(url, headers=h)).status_code == 404
        assert purged == [
            (uuid.UUID(source["id"]), "writeback-"),
            (uuid.UUID(connection), "account-"),
        ]


async def test_what_cannot_be_a_connection_is_refused(o: Org) -> None:  # noqa: F811
    async with client(o) as api:
        h = o.headers("admin")
        made = await _connection(api, o)
        for url, body in (
            ("/v1/connections", {"name": "S", "kind": "snowflake"}),
            ("/v1/connections", {"name": "M", "kind": "sqlserver", "sslmode": "verify-full"}),
            ("/v1/sources", {"name": "B", "connection_id": made["id"], "host": "x"}),
            ("/v1/sources", {"name": "N"}),
        ):
            assert (await api.post(url, json=body, headers=h)).status_code == 422, body
        same_name = {"name": "Core DB", "kind": "mysql"}
        assert (await api.post("/v1/connections", json=same_name, headers=h)).status_code == 409
        assert (await api.get("/v1/connections", headers=o.headers("analyst"))).status_code == 403


async def test_a_stored_account_never_follows_to_another_server(o: Org) -> None:  # noqa: F811
    async with client(o) as api:
        h = o.headers("admin")
        made = await _connection(api, o)
        stored = f"secret/tenants/{o.org}/sources/{uuid.uuid4()}/account-{uuid.uuid4()}"
        with o.seed.conn.cursor() as cur:
            cur.execute(
                "UPDATE catalog.connection SET secret_ref = %s WHERE id = %s", (stored, made["id"])
            )
        use = {"name": "Core", "connection_id": made["id"]}
        source = (await api.post("/v1/sources", json=use, headers=h)).json()
        for moved in ({"host": "mine.example"}, {"port": 6000}):
            refused = await _patch(api, h, made["id"], **moved)
            assert refused.status_code == 422, refused.text
            assert refused.json()["errors"][0]["field"] == "credentials"
        # The same server: its account stays.
        same = await _patch(api, h, made["id"], host="core.bank.local", database_name="core2")
        assert same.status_code == 200, same.text

        # Nor by its path, which is not listed either.
        assert (await api.get("/v1/secret-refs", headers=h)).json()["items"] == []
        account = {"credentials": {"secret_ref": stored}}
        there = {"name": "Mine", "kind": "postgresql", "host": "mine.example", **account}
        for url in ("/v1/connections", "/v1/sources"):
            assert (await api.post(url, json=there, headers=h)).status_code == 422
        moved = await _patch(api, h, made["id"], host="mine.example", **account)
        assert moved.status_code == 422

        # A write-back account is the server's too, and no route takes it again.
        with o.seed.conn.cursor() as cur:
            cur.execute(
                "UPDATE catalog.source SET writeback_secret_ref = 'secret/x' WHERE id = %s",
                (source["id"],),
            )
        writing = await _patch(api, h, made["id"], host="b.example", credentials=_ref(o, "v2"))
        assert writing.status_code == 409
        assert writing.json()["errors"][0]["code"] == "writeback_account"
        assert o.one("SELECT host FROM catalog.connection WHERE id = %s", made["id"]) == (
            "core.bank.local"
        )


async def test_an_operators_account_never_goes_to_a_second_server(o: Org) -> None:  # noqa: F811
    async with client(o) as api:
        h = o.headers("admin")
        made = await _connection(api, o)
        used = {"credentials": _ref(o)}
        await _connection(api, o, name="Dwh", host="CORE.bank.local", database_name="dwh")
        writer = await _connection(api, o, name="Mine", host="mine.example", credentials=None)

        there = {"name": "There", "kind": "postgresql", "host": "mine.example"}
        on_mine = {"name": "Writes", "connection_id": writer["id"]}
        refused = [
            await api.post("/v1/connections", json={**there, **used}, headers=h),
            await api.post("/v1/sources", json={**there, **used}, headers=h),
            await api.post(
                "/v1/sources", json={**on_mine, "writeback_credentials": _ref(o)}, headers=h
            ),
            await _patch(api, h, made["id"], host="mine.example", **used),
            await _patch(api, h, writer["id"], **used),
        ]
        source = (await api.post("/v1/sources", json=on_mine, headers=h)).json()
        refused.append(await api.patch(f"/v1/sources/{source['id']}", json=used, headers=h))
        for answer in refused:
            assert answer.status_code == 422, answer.text
            assert answer.json()["errors"][0]["code"] == "other_server"
            assert "core.bank.local" not in answer.text

        # Deleting the connections that used it does not free it.
        with o.seed.conn.cursor() as cur:
            cur.execute(
                "UPDATE catalog.connection SET deleted_at = now() WHERE org_id = %s", (o.org,)
            )
        late = await api.post("/v1/connections", json={**there, **used}, headers=h)
        assert late.status_code == 422


async def test_an_account_no_source_uses_is_named_only_by_the_organisations_admin(
    o: Org,  # noqa: F811
) -> None:
    body = {
        "name": "Hand placed",
        "kind": "postgresql",
        "host": "core.bank.local",
        "database_name": "core",
        "credentials": _ref(o, "hand-placed"),
    }
    async with client(o) as api:
        # A Data Space's data admin is not enough: the path could be any of the organisation's.
        refused = await api.post("/v1/connections", json=body, headers=o.headers("adminonly"))
        assert refused.status_code == 422, refused.text
        assert refused.json()["errors"][0]["code"] == "secret_ref_unbound"
        made = await api.post("/v1/connections", json=body, headers=o.headers("admin"))
        assert made.status_code == 201, made.text


async def test_an_account_one_data_space_uses_is_never_another_data_spaces(
    o: Org,  # noqa: F811
) -> None:
    async with client(o) as api:
        await _connection(api, o, credentials=_ref(o, "credit-core"))
        theirs = {
            "name": "Borrowed",
            "kind": "postgresql",
            "host": "core.bank.local",
            "database_name": "core",
            "credentials": _ref(o, "credit-core"),
        }
        # The same server, the organisation's admin, another Data Space: still refused.
        for url in ("/v1/connections", "/v1/sources"):
            refused = await api.post(url, json=theirs, headers=o.headers("admin", o.other))
            assert refused.status_code == 422, refused.text
            assert refused.json()["errors"][0]["code"] == "secret_ref_other_space"
        # Its own Data Space names it again, at the same server.
        again = await api.post(
            "/v1/connections", json={**theirs, "name": "Again"}, headers=o.headers("admin")
        )
        assert again.status_code == 201, again.text
