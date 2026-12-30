"""Sources, scans, the dataset catalogue and the certification of consolidated dataset versions
(A2 "Nguồn và danh mục", UC-04-01..05, UC-14-05) against PostgreSQL.

Each test builds its own organisation: a data admin (AC04), the Data Space's steward (AC03), a
second steward-capable user who is not the Data Space's steward, the editor of a consolidation
spec, and an analyst who only asks; two Data Spaces and a second organisation for isolation.
The connector worker is not running: the tests assert the outbox event, not the effect.
"""

from __future__ import annotations

import datetime
import uuid
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from psycopg2.extras import Json

from services.api.app import create_app
from services.api.config import Settings

from .conftest import Seed

pytestmark = [pytest.mark.integration, pytest.mark.contract]


@dataclass
class Org:
    org: uuid.UUID
    space: uuid.UUID
    other: uuid.UUID
    users: dict[str, uuid.UUID]
    seed: Seed
    # The second organisation: its own Data Space, a member with every capability, a source.
    foreign_org: uuid.UUID = field(default_factory=uuid.uuid4)
    foreign_space: uuid.UUID = field(default_factory=uuid.uuid4)
    foreign_source: uuid.UUID = field(default_factory=uuid.uuid4)
    tokens: dict[str, uuid.UUID] = field(default_factory=dict)

    def headers(self, who: str, space: uuid.UUID | None = None) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token(who)}",
            "X-Data-Space": str(space or self.space),
        }

    def token(self, who: str) -> str:
        return f"kc-{who}-{self.org.hex[:8]}"

    def events(self, aggregate_id: object) -> list[tuple[str, dict[str, Any]]]:
        with self.seed.conn.cursor() as cur:
            cur.execute(
                "SELECT event_type, payload FROM catalog.outbox WHERE aggregate_id = %s"
                " ORDER BY created_at, id",
                (str(aggregate_id),),
            )
            return list(cur.fetchall())

    def one(self, sql: str, *params: object) -> Any:
        with self.seed.conn.cursor() as cur:
            cur.execute(sql, [str(p) if isinstance(p, uuid.UUID) else p for p in params])
            row = cur.fetchone()
            value = row[0] if row else None
            # Another suite may register psycopg2's uuid adapter: compare ids as text.
            return str(value) if isinstance(value, uuid.UUID) else value


def _user(o: Org, org: uuid.UUID, name: str, role: uuid.UUID, spaces: list[uuid.UUID]) -> uuid.UUID:
    token = f"kc-{name}-{o.org.hex[:8]}"
    user = o.seed.row(
        "org.app_user",
        org_id=org,
        external_id=token,
        username=f"{name}-{org.hex[:6]}",
        display_name=name,
        status="active",
    )
    o.tokens[token] = org
    o.seed.row("org.user_role", org_id=org, user_id=user, role_id=role, source="manual")
    for space in spaces:
        o.seed.row(
            "org.data_space_member",
            org_id=org,
            data_space_id=space,
            principal_type="user",
            principal_id=user,
            role_id=role,
        )
    return user


def _roles(seed: Seed, org: uuid.UUID) -> dict[str, uuid.UUID]:
    caps = {
        "ADMIN_DATA": ["ask", "admin_data"],
        "STEWARD": ["ask", "steward"],
        "ASK": ["ask"],
        # Holds admin_data but not ask: the 403 of the ask endpoints.
        "ADMIN_ONLY": ["admin_data"],
        "ALL": ["ask", "admin_data", "steward"],
        # The organisation's admin: the one who may name an account put in OpenBao by hand.
        "ORG_ADMIN": ["admin"],
    }
    return {
        code: seed.row("org.role", org_id=org, code=code, name=code, capabilities=c)
        for code, c in caps.items()
    }


@pytest.fixture
def o(seed: Seed) -> Org:
    org = seed.org()
    roles = _roles(seed, org)
    keeper = seed.row(
        "org.app_user",
        org_id=org,
        external_id=f"keeper-{org.hex[:6]}",
        username="keeper",
        display_name="Keeper",
    )
    space = seed.row("org.data_space", org_id=org, code="DS-TD", name="Tín dụng", steward_id=keeper)
    other = seed.row(
        "org.data_space", org_id=org, code="DS-TT", name="Thị trường", steward_id=keeper
    )
    out = Org(org, space, other, {}, seed)
    both = [space, other]
    out.users = {
        "admin": _user(out, org, "admin", roles["ADMIN_DATA"], both),
        "steward": _user(out, org, "steward", roles["STEWARD"], both),
        "steward2": _user(out, org, "steward2", roles["STEWARD"], both),
        "editor": _user(out, org, "editor", roles["STEWARD"], [space]),
        "analyst": _user(out, org, "analyst", roles["ASK"], [space]),
        "adminonly": _user(out, org, "adminonly", roles["ADMIN_ONLY"], [space]),
    }
    seed.row(
        "org.user_role",
        org_id=org,
        user_id=out.users["admin"],
        role_id=roles["ORG_ADMIN"],
        source="manual",
    )
    # The Data Space's data steward is `steward`, its backup `editor` (BR-156).
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE org.data_space SET steward_id = %s, backup_steward_id = %s WHERE id = %s",
            (str(out.users["steward"]), str(out.users["editor"]), str(space)),
        )
    # A second organisation, whose ids the first one must never reach.
    foreign = seed.org()
    out.foreign_org = foreign
    froles = _roles(seed, foreign)
    fkeeper = seed.row(
        "org.app_user",
        org_id=foreign,
        external_id=f"fkeeper-{foreign.hex[:6]}",
        username="fkeeper",
        display_name="Keeper",
    )
    out.foreign_space = seed.row(
        "org.data_space", org_id=foreign, code="DS-X", name="X", steward_id=fkeeper
    )
    out.users["foreign"] = _user(out, foreign, "foreign", froles["ALL"], [out.foreign_space])
    out.foreign_source = seed.row(
        "catalog.source",
        org_id=foreign,
        data_space_id=out.foreign_space,
        name="Core",
        kind="postgresql",
        secret_ref=f"secret/tenants/{foreign}/core",
        status="active",
    )
    return out


class Tokens:
    def __init__(self, o: Org) -> None:
        self.o = o

    def claims(self, token: str) -> dict[str, Any]:
        return {"sub": token, "org_id": str(self.o.tokens.get(token, self.o.org))}


def client(o: Org) -> httpx.AsyncClient:
    app = create_app(Settings(), token_verifier=Tokens(o))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api")


def _ref(o: Org, name: str = "core") -> dict[str, str]:
    return {"secret_ref": f"secret/tenants/{o.org}/{name}"}


def _source_body(o: Org, **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "name": "Core banking",
        "kind": "postgresql",
        "host": "core.bank.local",
        "port": 5432,
        "database_name": "core",
        "authority_level": "level_1",
        "scan_schemas": ["credit"],
        "credentials": _ref(o),
    }
    body.update(extra)
    return body


async def _create_source(api: httpx.AsyncClient, o: Org, **extra: Any) -> dict[str, Any]:
    made = await api.post("/v1/sources", json=_source_body(o, **extra), headers=o.headers("admin"))
    assert made.status_code == 201, made.text
    out: dict[str, Any] = made.json()
    return out


async def test_connection_picker_lists_catalogue_and_org_secret_refs_only(o: Org) -> None:
    _source_row(o, name="Core banking", secret_ref=f"secret/tenants/{o.org}/core")
    _source_row(o, space=o.other, name="Market data", secret_ref=f"secret/tenants/{o.org}/market")
    # A draft is not connected yet.
    _source_row(o, name="Nháp", status="draft", secret_ref=f"secret/tenants/{o.org}/draft")
    async with client(o) as api:
        connectors = await api.get("/v1/connectors", headers=o.headers("admin"))
        refs = await api.get("/v1/secret-refs", headers=o.headers("admin"))

    assert connectors.status_code == 200, connectors.text
    connector_items = connectors.json()["items"]
    # The open Data Space's connected sources: not the other space's, not the draft.
    by_code = {item["code"]: item for item in connector_items}
    assert by_code["postgresql"]["connected_count"] == 1
    # DF-12: a card per kind a driver reads, then REST and files; nothing a driver cannot read.
    assert [item["code"] for item in connector_items] == [
        "postgresql",
        "mysql",
        "sqlserver",
        "clickhouse",
        "rest_api",
        "file",
    ]
    assert all("password" not in str(item).lower() for item in connector_items)

    assert refs.status_code == 200, refs.text
    assert {item["ref"] for item in refs.json()["items"]} == {
        f"secret/tenants/{o.org}/core",
        f"secret/tenants/{o.org}/draft",
    }
    assert all(set(item) == {"ref", "label"} for item in refs.json()["items"])
    assert "secret_value" not in refs.text


async def test_connection_catalogue_and_secret_refs_require_admin_data(o: Org) -> None:
    async with client(o) as api:
        denied_catalogue = await api.get("/v1/connectors", headers=o.headers("analyst"))
        denied_refs = await api.get("/v1/secret-refs", headers=o.headers("analyst"))

    assert denied_catalogue.status_code == 403
    assert denied_refs.status_code == 403


class FakeTries:
    """worker-agent's side of the REST try channel: answers what it is told to."""

    def __init__(self, answer: dict[str, Any] | None) -> None:
        self.answer = answer
        self.jobs: list[dict[str, Any]] = []

    async def run(self, job: dict[str, Any], wait_seconds: float) -> dict[str, Any] | None:
        self.jobs.append(job)
        return self.answer


def _try_client(o: Org, tries: FakeTries | None) -> httpx.AsyncClient:
    from services.api.modules.catalog.rest_try import rest_tries

    app = create_app(Settings(), token_verifier=Tokens(o))
    app.dependency_overrides[rest_tries] = lambda: tries
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api")


def _try_body(o: Org, **request: Any) -> dict[str, Any]:
    return {
        "request": {
            "url": "https://api.example.test/v1/cards",
            "query": "page=1",
            "auth": "bearer",
            "secret_ref": f"secret/tenants/{o.org}/rest/{o.space}/cards",
            "headers": [{"name": "Accept", "value": "application/json"}],
            **request,
        }
    }


RESULT = {
    "status": 200,
    "duration_ms": 182,
    "body": '{\n  "data": []\n}',
    "mapping": [{"path": "data[].card_id", "column": "card_id", "type": "text", "note": None}],
}


# UC-04-01: the try is the worker's real call, answered in the same request; nothing is kept.
async def test_rest_try_answers_the_workers_real_call_and_keeps_nothing(o: Org) -> None:
    tries = FakeTries({"ok": RESULT})
    async with _try_client(o, tries) as api:
        response = await api.post(
            "/v1/connectors/rest:try", headers=o.headers("admin"), json=_try_body(o)
        )
    assert response.status_code == 200, response.text
    assert response.json() == RESULT
    [job] = tries.jobs
    assert job["org_id"] == str(o.org) and job["data_space_id"] == str(o.space)
    assert job["requested_by"] == str(o.users["admin"])
    assert job["request"] == {
        "url": "https://api.example.test/v1/cards",
        "query": "page=1",
        "auth": "bearer",
        "secret_ref": f"secret/tenants/{o.org}/rest/{o.space}/cards",
        "headers": [{"name": "Accept", "value": "application/json"}],
        "records_path": None,
    }
    assert o.one("SELECT count(*) FROM catalog.outbox WHERE org_id = %s", o.org) == 0


async def test_rest_try_refuses_secrets_in_the_request_and_foreign_accounts(o: Org) -> None:
    # A key in use elsewhere, and one in use nowhere: neither is a REST key of this Data Space.
    _source_row(o, secret_ref=f"secret/tenants/{o.org}/core-db")
    rest = {"kind": "rest_api", "mode": "ingest"}
    _source_row(o, **rest, secret_ref=f"secret/tenants/{o.org}/rest/cards")
    tries = FakeTries({"ok": RESULT})
    bad = [
        _try_body(o, url="http://api.example.test/v1/cards"),
        _try_body(o, headers=[{"name": "Authorization", "value": "Bearer do-not-send"}]),
        _try_body(o, headers=[{"name": "Cookie", "value": "session=1"}]),
        _try_body(o, secret_ref=f"secret/tenants/{uuid.uuid4()}/rest/{o.space}/cards"),
        _try_body(o, secret_ref=f"secret/tenants/{o.org}/rest/{o.space}/../../providers/x"),
        # A database account is never sent to an HTTP host as a token…
        _try_body(o, secret_ref=f"secret/tenants/{o.org}/core-db"),
        # …nor a secret no source uses (a model provider's key, an account not registered yet)…
        _try_body(o, secret_ref=f"secret/tenants/{o.org}/providers/openai"),
        # …nor a REST key outside this Data Space's prefix, even one a REST source names…
        _try_body(o, secret_ref=f"secret/tenants/{o.org}/rest/cards"),
        # …nor another Data Space's REST key.
        _try_body(o, secret_ref=f"secret/tenants/{o.org}/rest/{o.other}/cards"),
        _try_body(o, secret_ref=f"secret/tenants/{o.org}/rest/{o.space}"),
        _try_body(o, auth="basic"),
    ]
    async with _try_client(o, tries) as api:
        answers = [
            await api.post("/v1/connectors/rest:try", headers=o.headers("admin"), json=body)
            for body in bad
        ]
        denied = await api.post(
            "/v1/connectors/rest:try", headers=o.headers("analyst"), json=_try_body(o)
        )
        allowed = await api.post(
            "/v1/connectors/rest:try", headers=o.headers("admin"), json=_try_body(o)
        )
    assert [a.status_code for a in answers] == [422] * len(bad), [a.text for a in answers]
    assert "do-not-send" not in "".join(a.text for a in answers)
    assert denied.status_code == 403
    # A key under this Data Space's REST prefix may be tried, before its source exists.
    assert allowed.status_code == 200 and len(tries.jobs) == 1


async def test_a_rest_source_keeps_only_a_key_of_its_data_space(o: Org) -> None:
    source = _source_row(o, kind="rest_api", mode="ingest", secret_ref="")
    body = _try_body(o)
    async with client(o) as api:
        kept = await api.put(
            f"/v1/sources/{source}/api-config", headers=o.headers("admin"), json=body
        )
        other = await api.put(
            f"/v1/sources/{source}/api-config",
            headers=o.headers("admin"),
            json=_try_body(o, secret_ref=f"secret/tenants/{o.org}/providers/openai"),
        )
    assert kept.status_code == 200, kept.text
    # Saved, it would be sent by every run of the source: the same rule as the try.
    assert other.status_code == 422, other.text


async def test_rest_try_says_why_when_the_worker_could_not_call(o: Org) -> None:
    cases: list[tuple[FakeTries | None, int, str]] = [
        (FakeTries({"refused": "Chỉ gọi được địa chỉ công khai qua https."}), 422, "công khai"),
        (
            FakeTries({"failed": "Không kết nối được tới API (ConnectTimeout)."}),
            503,
            "ConnectTimeout",
        ),
        (FakeTries(None), 503, "worker"),
        (None, 503, "Redis"),
    ]
    for tries, status, said in cases:
        async with _try_client(o, tries) as api:
            response = await api.post(
                "/v1/connectors/rest:try", headers=o.headers("admin"), json=_try_body(o)
            )
        assert response.status_code == status, response.text
        assert said in response.json()["detail"]


def _source_row(o: Org, space: uuid.UUID | None = None, **values: Any) -> uuid.UUID:
    values.setdefault("name", f"src-{uuid.uuid4().hex[:6]}")
    values.setdefault("kind", "postgresql")
    values.setdefault("secret_ref", f"secret/tenants/{o.org}/x")
    values.setdefault("status", "active")
    return o.seed.row("catalog.source", org_id=o.org, data_space_id=space or o.space, **values)


def _no_secret(view: dict[str, Any]) -> None:
    # A3: every secret reference is dropped from a response (BR-14).
    text = str(view)
    assert "secret_ref" not in view and "writeback_secret_ref" not in view
    assert "secret/tenants" not in text


# --- sources ------------------------------------------------------------------------------------


# AC-04-01-05
@pytest.mark.req("AC-04-01-05")
async def test_admin_registers_a_source_as_a_draft_without_returning_its_secret(o: Org) -> None:
    async with client(o) as api:
        made = await _create_source(
            api,
            o,
            writeback_credentials=_ref(o, "core-write"),
            max_concurrency=8,
        )
        _no_secret(made)
        assert made["status"] == "draft" and made["mode"] == "federated"
        assert made["has_credentials"] is True and made["has_writeback_credentials"] is True
        assert made["authority_level"] == "level_1" and made["max_concurrency"] == 8
        # BR-99 default where the body is silent.
        assert made["query_timeout_s"] == 120
        # Only the OpenBao path is stored, never a password (BR-14).
        stored = o.one("SELECT secret_ref FROM catalog.source WHERE id = %s", made["id"])
        assert stored == f"secret/tenants/{o.org}/core"
        assert o.one("SELECT created_by FROM catalog.source WHERE id = %s", made["id"]) == str(
            o.users["admin"]
        )
        events = o.events(made["id"])
        assert [e for e, _ in events] == ["source.created"]
        assert events[0][1]["source_id"] == made["id"]
        assert events[0][1]["data_space_id"] == str(o.space)

        listed = await api.get("/v1/sources", headers=o.headers("admin"))
        assert listed.status_code == 200
        assert [s["id"] for s in listed.json()["items"]] == [made["id"]]
        _no_secret(listed.json())
        filtered = await api.get("/v1/sources?status=active", headers=o.headers("admin"))
        assert filtered.json()["items"] == []
        by_kind = await api.get("/v1/sources?kind=postgresql", headers=o.headers("admin"))
        assert len(by_kind.json()["items"]) == 1

        # The same name in the Data Space is the UNIQUE's 409.
        again = await api.post("/v1/sources", json=_source_body(o), headers=o.headers("admin"))
        assert again.status_code == 409, again.text
        assert again.json()["code"] == "conflict"
        # Another Data Space holds its own list.
        there = await api.get("/v1/sources", headers=o.headers("admin", o.other))
        assert there.json()["items"] == []


async def test_a_source_without_credentials_and_the_default_mode(o: Org) -> None:
    async with client(o) as api:
        made = await _create_source(api, o, name="Cổng API", kind="rest_api", credentials=None)
    # UC-04-01 step 3: an API is ingest only, and that is the default for it.
    assert made["mode"] == "ingest"
    assert made["has_credentials"] is False and made["has_writeback_credentials"] is False


# AC-04-01-02
@pytest.mark.req("AC-04-01-02")
@pytest.mark.req("DF-12")
async def test_a_kind_no_driver_reads_is_not_registered(o: Org) -> None:
    async with client(o) as api:
        refused = await api.post(
            "/v1/sources", json=_source_body(o, kind="snowflake"), headers=o.headers("admin")
        )
    assert refused.status_code == 422, refused.text
    assert refused.json()["errors"][0]["field"] == "kind"
    assert o.one("SELECT count(*) FROM catalog.source WHERE org_id = %s", o.org) == 0


async def test_federated_mode_on_an_ingest_only_kind_is_a_business_rule(o: Org) -> None:
    async with client(o) as api:
        refused = await api.post(
            "/v1/sources",
            json=_source_body(o, kind="rest_api", mode="federated"),
            headers=o.headers("admin"),
        )
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "business_rule_violated"
    assert o.one("SELECT count(*) FROM catalog.source WHERE org_id = %s", o.org) == 0


# AC-04-01-04
@pytest.mark.req("AC-04-01-04")
async def test_a_secret_path_outside_the_organisation_is_refused(o: Org) -> None:
    bad_refs = [
        f"secret/tenants/{o.foreign_org}/core",
        f"secret/tenants/{o.org}/../{o.foreign_org}/core",
        f"secret/tenants/{o.org}/",
        "secret/core",
        f"secret/tenants/{o.org}//core",
    ]
    async with client(o) as api:
        for ref in bad_refs:
            refused = await api.post(
                "/v1/sources",
                json=_source_body(o, credentials={"secret_ref": ref}),
                headers=o.headers("admin"),
            )
            assert refused.status_code == 422, (ref, refused.text)
            assert refused.json()["code"] == "validation_failed"
        writeback = await api.post(
            "/v1/sources",
            json=_source_body(
                o, writeback_credentials={"secret_ref": f"secret/tenants/{o.foreign_org}/w"}
            ),
            headers=o.headers("admin"),
        )
        assert writeback.status_code == 422
        # A password is never accepted, only a reference (BR-14).
        password = await api.post(
            "/v1/sources",
            json=_source_body(o, credentials={**_ref(o), "password": "s3cret"}),
            headers=o.headers("admin"),
        )
        assert password.status_code == 422
    # No source row is written for a refused reference (UC-04-01 E2).
    assert o.one("SELECT count(*) FROM catalog.source WHERE org_id = %s", o.org) == 0


# AC-04-01-06
@pytest.mark.req("AC-04-01-06")
async def test_load_limits_outside_br99_are_validation_errors(o: Org) -> None:
    async with client(o) as api:
        for extra in ({"max_concurrency": 0}, {"max_concurrency": 65}, {"query_timeout_s": 4}):
            refused = await api.post(
                "/v1/sources", json=_source_body(o, **extra), headers=o.headers("admin")
            )
            assert refused.status_code == 422, refused.text
            assert refused.json()["code"] == "validation_failed"
        made = await _create_source(api, o)
        assert made["max_concurrency"] == 4
        patched = await api.patch(
            f"/v1/sources/{made['id']}", json={"query_timeout_s": 3601}, headers=o.headers("admin")
        )
        assert patched.status_code == 422
        assert patched.json()["code"] == "validation_failed"


async def test_sources_need_admin_data(o: Org) -> None:
    source = _source_row(o)
    async with client(o) as api:
        for who in ("analyst", "steward"):
            h = o.headers(who)
            calls = [
                await api.get("/v1/sources", headers=h),
                await api.post("/v1/sources", json=_source_body(o), headers=h),
                await api.patch(f"/v1/sources/{source}", json={"name": "x"}, headers=h),
                await api.post(f"/v1/sources/{source}:test", headers=h),
                await api.put(f"/v1/sources/{source}/scan-schedule", json={}, headers=h),
                await api.post(f"/v1/sources/{source}/scans", json={}, headers=h),
                await api.get(f"/v1/scan-runs/{uuid.uuid4()}", headers=h),
            ]
            assert [c.status_code for c in calls] == [403] * len(calls), [c.text for c in calls]
    assert o.events(source) == []


async def test_a_source_of_another_data_space_or_organisation_is_not_found(o: Org) -> None:
    there = _source_row(o, o.other)
    async with client(o) as api:
        for source in (there, o.foreign_source):
            h = o.headers("admin")
            calls = [
                await api.patch(f"/v1/sources/{source}", json={"name": "x"}, headers=h),
                await api.post(f"/v1/sources/{source}:test", headers=h),
                await api.put(
                    f"/v1/sources/{source}/scan-schedule", json={"scan_cron": "@daily"}, headers=h
                ),
                await api.post(f"/v1/sources/{source}/scans", json={}, headers=h),
            ]
            assert [c.status_code for c in calls] == [404] * 4, [c.text for c in calls]
        # The foreign org's member cannot name our Data Space either.
        foreign = await api.get("/v1/sources", headers=o.headers("foreign"))
        assert foreign.status_code == 404
        listed = await api.get("/v1/sources", headers=o.headers("foreign", o.foreign_space))
        assert listed.status_code == 200
        _no_secret(listed.json())
        assert [s["id"] for s in listed.json()["items"]] == [str(o.foreign_source)]
    assert o.events(there) == [] and o.events(o.foreign_source) == []
    assert o.one("SELECT name FROM catalog.source WHERE id = %s", there).startswith("src-")


async def test_patch_updates_fields_and_status_rules(o: Org) -> None:
    async with client(o) as api:
        made = await _create_source(api, o)
        url = f"/v1/sources/{made['id']}"
        h = o.headers("admin")
        patched = await api.patch(
            url,
            json={"name": " Core T24 ", "max_concurrency": 2, "freshness_sla": "PT6H"},
            headers=h,
        )
        assert patched.status_code == 200, patched.text
        view = patched.json()
        _no_secret(view)
        assert view["name"] == "Core T24" and view["max_concurrency"] == 2
        assert o.one("SELECT max_concurrency FROM catalog.source WHERE id = %s", made["id"]) == 2
        updated = [p for e, p in o.events(made["id"]) if e == "source.updated"]
        assert updated[-1]["fields"] == ["freshness_sla", "max_concurrency", "name"]
        assert updated[-1]["source_id"] == made["id"]

        # A draft never passed its test: it cannot be made active nor paused by a person.
        to_active = await api.patch(url, json={"status": "active"}, headers=h)
        assert to_active.status_code == 409 and to_active.json()["code"] == "invalid_state"
        to_paused = await api.patch(url, json={"status": "paused"}, headers=h)
        assert to_paused.status_code == 409
        # draft, testing and needs_fix are the system's, not a person's.
        system = await api.patch(url, json={"status": "testing"}, headers=h)
        assert system.status_code == 422
        nulled = await api.patch(url, json={"name": None}, headers=h)
        assert nulled.status_code == 422
        removed = await api.patch(url, json={"credentials": None}, headers=h)
        assert removed.status_code == 422

        # A tested, active source is paused and resumed.
        o.seed.conn.cursor().execute(
            "UPDATE catalog.source SET status = 'active', last_checked_at = now() WHERE id = %s",
            (made["id"],),
        )
        paused = await api.patch(url, json={"status": "paused"}, headers=h)
        assert paused.status_code == 200 and paused.json()["status"] == "paused"
        resumed = await api.patch(url, json={"status": "active"}, headers=h)
        assert resumed.status_code == 200 and resumed.json()["status"] == "active"

        # A new account goes back to draft until it passes a test again (UC-04-01 E1).
        swapped = await api.patch(url, json={"credentials": _ref(o, "core-v2")}, headers=h)
        assert swapped.status_code == 200, swapped.text
        assert swapped.json()["status"] == "draft"
        assert swapped.json()["status_reason"] == "credentials_changed"
        assert swapped.json()["last_checked_at"] is None
        _no_secret(swapped.json())
        assert (
            o.one("SELECT secret_ref FROM catalog.source WHERE id = %s", made["id"])
            == f"secret/tenants/{o.org}/core-v2"
        )
        foreign_ref = await api.patch(
            url,
            json={"credentials": {"secret_ref": f"secret/tenants/{o.foreign_org}/core"}},
            headers=h,
        )
        assert foreign_ref.status_code == 422
        assert (
            o.one("SELECT secret_ref FROM catalog.source WHERE id = %s", made["id"])
            == f"secret/tenants/{o.org}/core-v2"
        )

        # Archived: it leaves the list and changes nothing but its way back to draft.
        archived = await api.patch(url, json={"status": "archived"}, headers=h)
        assert archived.status_code == 200 and archived.json()["status"] == "archived"
        back = await api.patch(url, json={"status": "paused"}, headers=h)
        assert back.status_code == 409
        account = await api.patch(url, json={"credentials": _ref(o, "core-v3")}, headers=h)
        assert account.status_code == 409

        # Renaming onto another source's name is the UNIQUE's 409.
        second = await _create_source(api, o, name="DWH")
        clash = await api.patch(f"/v1/sources/{second['id']}", json={"name": "Core T24"}, headers=h)
        assert clash.status_code == 409


async def test_other_schemas_are_read_only_after_a_new_test(o: Org) -> None:
    async with client(o) as api:
        h = o.headers("admin")
        made = await _create_source(api, o)
        o.seed.conn.cursor().execute(
            "UPDATE catalog.source SET status = 'active', last_checked_at = now() WHERE id = %s",
            (made["id"],),
        )
        url = f"/v1/sources/{made['id']}"
        same = await api.patch(url, json={"scan_schemas": ["credit"]}, headers=h)
        assert same.json()["status"] == "active"
        # The account may write in the added schema: only a test tells.
        wider = (await api.patch(url, json={"scan_schemas": ["credit", "sales"]}, headers=h)).json()
        assert (wider["status"], wider["status_reason"]) == ("draft", "schemas_changed")
        assert wider["last_checked_at"] is None


async def test_the_chosen_sslmode_is_kept_and_changing_it_needs_a_new_test(o: Org) -> None:
    async with client(o) as api:
        h = o.headers("admin")
        made = await _create_source(api, o, sslmode="require")
        assert made["conn_options"] == {"sslmode": "require"}
        # FreeTDS cannot verify a certificate: refused up front, not at test time.
        mssql = await api.post(
            "/v1/sources",
            json=_source_body(o, name="ERP", kind="sqlserver", port=1433, sslmode="verify-full"),
            headers=h,
        )
        assert mssql.status_code == 422 and mssql.json()["errors"][0]["field"] == "sslmode"

        url = f"/v1/sources/{made['id']}"
        o.seed.conn.cursor().execute(
            "UPDATE catalog.source SET status = 'active', last_checked_at = now() WHERE id = %s",
            (made["id"],),
        )
        o.seed.conn.cursor().execute(
            'UPDATE catalog.connection SET config = config || \'{"schema": "credit"}\' WHERE id = %s',
            (made["connection_id"],),
        )
        same = await api.patch(url, json={"sslmode": "require"}, headers=h)
        assert same.json()["status"] == "active"
        changed = await api.patch(url, json={"sslmode": "verify-full"}, headers=h)
        assert changed.status_code == 200, changed.text
        view = changed.json()
        assert (view["status"], view["status_reason"], view["last_checked_at"]) == (
            "draft",
            "tls_changed",
            None,
        )
        assert view["conn_options"] == {"schema": "credit", "sslmode": "verify-full"}
        assert [p for e, p in o.events(made["id"]) if e == "source.updated"][-1]["fields"] == [
            "sslmode"
        ]
        assert (await api.patch(url, json={"sslmode": None}, headers=h)).status_code == 422

        erp = await _create_source(api, o, name="ERP", kind="sqlserver", port=1433)
        verify = await api.patch(
            f"/v1/sources/{erp['id']}", json={"sslmode": "verify-ca"}, headers=h
        )
        assert verify.status_code == 422


async def test_an_archived_source_is_restored_to_draft_and_tested_again(o: Org) -> None:
    async with client(o) as api:
        h = o.headers("admin")
        made = await _create_source(api, o)
        url = f"/v1/sources/{made['id']}"
        o.seed.conn.cursor().execute(
            "UPDATE catalog.source SET status = 'active', last_checked_at = now(),"
            " db_version = '16.4' WHERE id = %s",
            (made["id"],),
        )
        assert (await api.patch(url, json={"status": "archived"}, headers=h)).status_code == 200
        # Only draft leads out of the archive; a person never sets draft otherwise.
        assert (await api.patch(url, json={"status": "active"}, headers=h)).status_code == 409
        restored = await api.patch(url, json={"status": "draft"}, headers=h)
        assert restored.status_code == 200, restored.text
        view = restored.json()
        assert (view["status"], view["status_reason"], view["last_checked_at"]) == (
            "draft",
            "restored",
            None,
        )
        event = [p for e, p in o.events(made["id"]) if e == "source.updated"][-1]
        assert (event["status"], event["previous_status"]) == ("draft", "archived")
        assert (await api.patch(url, json={"status": "draft"}, headers=h)).status_code == 200
        assert (await api.patch(url, json={"status": "paused"}, headers=h)).status_code == 409

        # Deleted only from the archive, then gone from every read; the row stays for history.
        assert (await api.delete(url, headers=h)).status_code == 409
        assert (await api.patch(url, json={"status": "archived"}, headers=h)).status_code == 200
        assert (await api.delete(url, headers=h)).status_code == 204
        assert (await api.get(url, headers=h)).status_code == 404
        listed = (await api.get("/v1/sources", headers=h)).json()["items"]
        assert made["id"] not in [s["id"] for s in listed]
        assert o.one("SELECT deleted_at IS NOT NULL FROM catalog.source WHERE id = %s", made["id"])
        assert [e for e, _ in o.events(made["id"])][-1] == "source.deleted"
        # Its name is free again, and still unique among the sources not deleted.
        again = await _create_source(api, o)
        assert again["name"] == made["name"]
        clash = await api.post("/v1/sources", json=_source_body(o), headers=h)
        assert clash.status_code == 409


async def test_a_source_edit_over_a_version_someone_changed_is_refused(o: Org) -> None:
    """OCC, not last-write-wins: two people edit one source from the same read; the second gets
    412 and nothing of theirs is written."""
    async with client(o) as api:
        h = o.headers("admin")
        made = await _create_source(api, o)
        url = f"/v1/sources/{made['id']}"
        read = (await api.get(url, headers=h)).headers["etag"]
        first = await api.patch(url, json={"query_timeout_s": 90}, headers={**h, "If-Match": read})
        assert first.status_code == 200
        second = await api.patch(url, json={"query_timeout_s": 30}, headers={**h, "If-Match": read})
        assert second.status_code == 412
        assert (await api.get(url, headers=h)).json()["query_timeout_s"] == 90


async def test_connection_test_is_202_through_the_connector_worker(o: Org) -> None:
    async with client(o) as api:
        made = await _create_source(api, o)
        h = o.headers("admin")
        tested = await api.post(f"/v1/sources/{made['id']}:test", headers=h)
        assert tested.status_code == 202, tested.text
        body = tested.json()
        assert body["id"] == made["id"] and body["status"] == "testing"
        assert body["poll_after_ms"] > 0
        assert tested.headers["Location"]
        assert o.one("SELECT status FROM catalog.source WHERE id = %s", made["id"]) == "testing"
        event = dict(o.events(made["id"]))["source.test_requested"]
        assert event["source_id"] == made["id"] and event["previous_status"] == "draft"
        assert event["requested_by"] == str(o.users["admin"])
        # The worker reads the account at secret_ref; the event never carries it.
        assert "secret" not in str(event)

        # A source in use stays usable while it is re-checked.
        active = _source_row(o, last_checked_at="2026-10-01T00:00:00Z")
        retest = await api.post(f"/v1/sources/{active}:test", headers=h)
        assert retest.status_code == 202 and retest.json()["status"] == "active"

        archived = _source_row(o, status="archived")
        refused = await api.post(f"/v1/sources/{archived}:test", headers=h)
        assert refused.status_code == 409 and refused.json()["code"] == "invalid_state"
        assert o.events(archived) == []


@pytest.mark.req("AC-04-05-03")
async def test_a_last_scan_longer_than_the_window_warns_and_suggests_table_groups(o: Org) -> None:
    source = _source_row(o)
    for n, rows in enumerate((9_000_000, 8_000_000, 500_000, 400_000)):
        o.seed.row(
            "catalog.dataset",
            org_id=o.org,
            data_space_id=o.space,
            source_id=source,
            origin="source",
            schema_name="core",
            table_name=f"t{n}",
            row_estimate=rows,
        )
    # Someone else's own table on the same source is never named to this caller (BR-111).
    o.seed.row(
        "catalog.dataset",
        org_id=o.org,
        data_space_id=o.space,
        source_id=source,
        origin="source",
        schema_name="core",
        table_name="rieng_cua_nguoi_khac",
        row_estimate=1,
        scope="personal",
        created_by=uuid.uuid4(),
    )
    # The last schema scan took nine hours.
    o.seed.row(
        "catalog.scan_run",
        org_id=o.org,
        source_id=source,
        kind="schema",
        trigger="schedule",
        status="succeeded",
        started_at="2026-12-10T13:00:00Z",
        finished_at="2026-12-10T22:00:00Z",
    )
    async with client(o) as api:
        h = o.headers("admin")
        url = f"/v1/sources/{source}/scan-schedule"
        # Seven hours a night, 22:00 to 05:00.
        put = await api.put(
            url,
            json={"scan_cron": "0 22 * * *", "scan_window": {"start": "22:00", "end": "05:00"}},
            headers=h,
        )
        assert put.status_code == 200, put.text
        view = put.json()
        [warning] = view["warnings"]
        assert "9 giờ" in warning and "7 giờ" in warning and "2 nhóm" in warning
        # Two groups, the two largest tables apart.
        groups = view["split_suggestion"]
        assert len(groups) == 2 and sorted(t for g in groups for t in g) == [
            "core.t0",
            "core.t1",
            "core.t2",
            "core.t3",
        ]
        assert not any({"core.t0", "core.t1"} <= set(g) for g in groups)
        # A window long enough: no warning.
        wide = await api.put(
            url,
            json={"scan_window": {"mon": ["20:00", "08:00"], "tue": ["20:00", "08:00"]}},
            headers=h,
        )
        assert wide.status_code == 200 and wide.json()["warnings"] == []
        bad = await api.put(
            url, json={"scan_window": {"start": "25:00", "end": "05:00"}}, headers=h
        )
        assert bad.status_code == 422


# AC-04-05-01
@pytest.mark.req("AC-04-05-01")
async def test_scan_schedule_returns_the_next_five_runs_on_working_days(o: Org) -> None:
    calendar = o.seed.row(
        "org.work_calendar", org_id=o.org, code="VN", name="Lịch VN", weekend_days=[6, 7]
    )
    source = _source_row(o)
    async with client(o) as api:
        h = o.headers("admin")
        body = {
            "scan_cron": "0 1 * * *",
            "profile_cron": "@weekly",
            "scan_window": {"mon": ["22:00", "05:00"]},
            "work_calendar_id": str(calendar),
        }
        put = await api.put(f"/v1/sources/{source}/scan-schedule", json=body, headers=h)
        assert put.status_code == 200, put.text
        view = put.json()
        _no_secret(view)
        assert view["scan_cron"] == "0 1 * * *" and view["profile_cron"] == "@weekly"
        assert view["work_calendar_id"] == str(calendar)
        assert len(view["next_scans"]) == 5
        # Weekend days of the calendar are skipped (UC-04-05 step 2).
        days = [datetime.datetime.fromisoformat(t) for t in view["next_scans"]]
        assert all(d.isoweekday() not in (6, 7) for d in days)
        assert all(d.hour == 1 and d.minute == 0 for d in days)
        assert days == sorted(days)
        assert o.one("SELECT scan_cron FROM catalog.source WHERE id = %s", source) == "0 1 * * *"
        event = dict(o.events(source))["source.scan_schedule_changed"]
        assert event["scan_cron"] == "0 1 * * *"
        assert event["work_calendar_id"] == str(calendar)

        bad = await api.put(
            f"/v1/sources/{source}/scan-schedule", json={"scan_cron": "61 * * * *"}, headers=h
        )
        assert bad.status_code == 422 and bad.json()["code"] == "validation_failed"
        # Another organisation's calendar is not ours.
        foreign_calendar = o.seed.row(
            "org.work_calendar", org_id=o.foreign_org, code="VN", name="Lịch"
        )
        foreign = await api.put(
            f"/v1/sources/{source}/scan-schedule",
            json={"work_calendar_id": str(foreign_calendar)},
            headers=h,
        )
        assert foreign.status_code == 422
        cleared = await api.put(f"/v1/sources/{source}/scan-schedule", json={}, headers=h)
        assert cleared.status_code == 200
        assert cleared.json()["scan_cron"] is None and cleared.json()["next_scans"] == []

        archived = _source_row(o, status="archived")
        refused = await api.put(
            f"/v1/sources/{archived}/scan-schedule", json={"scan_cron": "@daily"}, headers=h
        )
        assert refused.status_code == 409


# AC-04-05-04
@pytest.mark.req("AC-04-05-04")
async def test_scan_now_is_202_and_one_running_scan_per_kind(o: Org) -> None:
    source = _source_row(o)
    async with client(o) as api:
        h = o.headers("admin")
        started = await api.post(
            f"/v1/sources/{source}/scans", json={"tables": ["credit.loan"]}, headers=h
        )
        assert started.status_code == 202, started.text
        run = started.json()["id"]
        assert started.json()["status"] == "running"
        assert started.headers["Location"] == f"/v1/scan-runs/{run}"
        assert o.one("SELECT trigger FROM catalog.scan_run WHERE id = %s", run) == "manual"
        event = dict(o.events(run))["scan_run.created"]
        assert event["source_id"] == str(source) and event["tables"] == ["credit.loan"]
        assert event["kind"] == "schema"

        # BR-103: never two running scans of the same kind on one source.
        second = await api.post(f"/v1/sources/{source}/scans", json={}, headers=h)
        assert second.status_code == 409, second.text
        assert second.json()["code"] == "conflict"
        profile = await api.post(f"/v1/sources/{source}/scans", json={"kind": "profile"}, headers=h)
        assert profile.status_code == 202
        no_body = await api.post(f"/v1/sources/{_source_row(o)}/scans", headers=h)
        assert no_body.status_code == 202, no_body.text

        fetched = await api.get(f"/v1/scan-runs/{run}", headers=h)
        assert fetched.status_code == 200
        assert fetched.json()["source_id"] == str(source)
        assert fetched.json()["status"] == "running" and fetched.json()["tables_scanned"] == 0

        # UC-04-02 precondition: a source that has not passed its test is not scanned.
        for status in ("draft", "testing", "paused", "archived"):
            not_ready = _source_row(o, status=status)
            refused = await api.post(f"/v1/sources/{not_ready}/scans", json={}, headers=h)
            assert refused.status_code == 409, (status, refused.text)
            assert refused.json()["code"] == "invalid_state"

        # A run of another Data Space or organisation is not found.
        there = _source_row(o, o.other)
        other_run = o.seed.row(
            "catalog.scan_run", org_id=o.org, source_id=there, kind="schema", trigger="manual"
        )
        foreign_run = o.seed.row(
            "catalog.scan_run",
            org_id=o.foreign_org,
            source_id=o.foreign_source,
            kind="schema",
            trigger="manual",
        )
        for hidden in (other_run, foreign_run, uuid.uuid4()):
            missing = await api.get(f"/v1/scan-runs/{hidden}", headers=h)
            assert missing.status_code == 404


# --- datasets -----------------------------------------------------------------------------------


def _dataset(
    o: Org, source: uuid.UUID | None, space: uuid.UUID | None = None, **v: Any
) -> uuid.UUID:
    v.setdefault("schema_name", "credit")
    v.setdefault("table_name", f"t_{uuid.uuid4().hex[:6]}")
    if source is None:
        v.setdefault("origin", "derived")
    return o.seed.row(
        "catalog.dataset", org_id=o.org, data_space_id=space or o.space, source_id=source, **v
    )


def _column(o: Org, dataset: uuid.UUID, name: str, ordinal: int, **v: Any) -> uuid.UUID:
    v.setdefault("data_type", "varchar")
    v.setdefault("normalized_type", "string")
    return o.seed.row(
        "catalog.column_meta",
        org_id=o.org,
        dataset_id=dataset,
        dataset_version=1,
        name=name,
        ordinal=ordinal,
        **v,
    )


@pytest.mark.req("DF-10")
async def test_a_number_column_shows_its_histogram_and_median_and_a_personal_one_hides_them(
    o: Org,
) -> None:
    source = _source_row(o)
    dataset = _dataset(o, source, table_name="don_hang_df10")
    run = o.seed.row(
        "catalog.scan_run",
        org_id=o.org,
        source_id=source,
        kind="profile",
        trigger="manual",
        status="succeeded",
    )
    amount = _column(o, dataset, "so_tien", 1, data_type="numeric", normalized_type="decimal")
    birth = _column(
        o, dataset, "ngay_sinh", 2, data_type="date", normalized_type="date", pii_label="other"
    )
    quantiles = {"p05": 5.95, "p25": 25.75, "p50": 50.5, "p75": 75.25, "p95": 95.05}
    for column in (amount, birth):
        o.seed.row(
            "catalog.column_profile",
            org_id=o.org,
            column_id=column,
            scan_run_id=run,
            sample_rows=100,
            null_ratio=0,
            top_values=Json([]),
            quantiles=Json(quantiles),
            histogram=Json({"lo": 1, "hi": 100, "bins": [5] * 19 + [10]}),
            value_patterns=Json([{"pattern": r"\d{2}", "share": 0.9}]),
        )
    async with client(o) as api:
        stats = await api.get(
            f"/v1/datasets/{dataset}/columns/so_tien", headers=o.headers("analyst")
        )
        got = await api.get(f"/v1/datasets/{dataset}", headers=o.headers("analyst"))
    assert stats.status_code == 200, stats.text
    body = stats.json()
    assert body["median"] == "50.5"
    assert len(body["histogram"]) == 20
    assert body["histogram"][0]["height"] == 0.5 and body["histogram"][-1]["height"] == 1.0
    assert body["buckets_text"] == "20 khoảng đều từ 1 đến 100 (quét 100 dòng)"
    columns = {c["name"]: c["profile"] for c in got.json()["columns"]}
    assert columns["so_tien"]["quantiles"] == quantiles
    # A personal column's distribution says where its values lie: it is not shown.
    assert columns["ngay_sinh"]["quantiles"] is None
    assert columns["ngay_sinh"]["histogram"] is None
    assert columns["ngay_sinh"]["value_patterns"] is None
    assert columns["so_tien"]["value_patterns"] == [{"pattern": r"\d{2}", "share": 0.9}]


# AC-04-02-02
@pytest.mark.req("AC-04-02-02")
async def test_dataset_detail_masks_the_values_of_personal_columns(o: Org) -> None:
    source = _source_row(o)
    dataset = _dataset(o, source, table_name="khach_hang", description="Khách hàng cá nhân")
    run = o.seed.row(
        "catalog.scan_run",
        org_id=o.org,
        source_id=source,
        kind="profile",
        trigger="manual",
        status="succeeded",
    )
    cccd = _column(o, dataset, "so_cccd", 1, pii_label="national_id")
    city = _column(o, dataset, "tinh", 2)
    _column(o, dataset, "cu", 3, removed_in_version=2)
    for column, top, more in ((cccd, "001203004567", []), (city, "Hà Nội", [("Huế", 14)])):
        o.seed.row(
            "catalog.column_profile",
            org_id=o.org,
            column_id=column,
            scan_run_id=run,
            sample_rows=1000,
            null_ratio=0.1,
            min_value=top,
            max_value=top,
            top_values=Json([{"value": v, "count": n} for v, n in [(top, 28), *more]]),
        )
    async with client(o) as api:
        got = await api.get(f"/v1/datasets/{dataset}", headers=o.headers("analyst"))
        stats = await api.get(f"/v1/datasets/{dataset}/columns/tinh", headers=o.headers("analyst"))
        masked = await api.get(
            f"/v1/datasets/{dataset}/columns/so_cccd", headers=o.headers("analyst")
        )
    assert got.status_code == 200, got.text
    columns = {c["name"]: c for c in got.json()["columns"]}
    # The removed column is not current.
    assert list(columns) == ["so_cccd", "tinh"]
    assert stats.status_code == 200, stats.text
    assert stats.json()["name"] == "tinh"
    assert stats.json()["distinct"] == 0
    # The bars are the scan's top values, as counted; the median is not computed by the scan.
    assert stats.json()["histogram"] == [
        {"height": 1.0, "flagged": False},
        {"height": 0.5, "flagged": False},
    ]
    assert stats.json()["buckets_text"] == "Giá trị phổ biến: Hà Nội · Huế"
    assert stats.json()["median"] == "chưa tính"
    assert masked.status_code == 403
    masked = columns["so_cccd"]["profile"]
    assert masked["top_values"] == [{"value": "***", "count": 28}]
    assert masked["min_value"] is None and masked["max_value"] is None
    assert "001203004567" not in got.text
    assert columns["tinh"]["profile"]["top_values"] == [
        {"value": "Hà Nội", "count": 28},
        {"value": "Huế", "count": 14},
    ]


async def test_dataset_list_filters_and_isolation(o: Org) -> None:
    source = _source_row(o)
    loan = _dataset(o, source, table_name="khoan_vay", enabled=True)
    _dataset(o, source, table_name="tai_khoan", display_name="Tài khoản")
    derived = _dataset(o, None, table_name="du_no_tong_hop")
    mine = _dataset(
        o,
        None,
        table_name="tai_tay",
        origin="upload",
        scope="personal",
        created_by=o.users["analyst"],
        expires_at="2027-01-01T00:00:00Z",
    )
    theirs = _dataset(
        o,
        None,
        table_name="cua_nguoi_khac",
        origin="upload",
        scope="personal",
        created_by=o.users["admin"],
        expires_at="2027-01-01T00:00:00Z",
    )
    elsewhere = _dataset(o, None, o.other, table_name="khac")
    deleted = _dataset(o, source, table_name="da_xoa", deleted_at="2026-10-01T00:00:00Z")
    async with client(o) as api:
        h = o.headers("analyst")

        async def ids(query: str = "") -> set[str]:
            r = await api.get(f"/v1/datasets{query}", headers=h)
            assert r.status_code == 200, r.text
            return {d["id"] for d in r.json()["items"]}

        everything = await ids()
        # BR-111: a personal table is its owner's only.
        assert str(mine) in everything and str(theirs) not in everything
        assert str(elsewhere) not in everything and str(deleted) not in everything
        assert len(everything) == 4
        assert await ids("?enabled=true") == {str(loan)}
        assert await ids(f"?source_id={source}") == {str(loan), *(await ids("?q=tai_khoan"))}
        assert await ids("?origin=derived") == {str(derived)}
        assert len(await ids("?q=Tài khoản")) == 1
        # LIKE wildcards in q are literal.
        assert await ids("?q=%25") == set()
        paged = await api.get("/v1/datasets?page_size=2", headers=h)
        assert len(paged.json()["items"]) == 2 and paged.json()["next_page_token"]
        rest = await api.get(
            f"/v1/datasets?page_size=2&page_token={paged.json()['next_page_token']}", headers=h
        )
        assert {d["id"] for d in paged.json()["items"] + rest.json()["items"]} == everything

        for hidden in (theirs, elsewhere, deleted):
            assert (await api.get(f"/v1/datasets/{hidden}", headers=h)).status_code == 404
            assert (await api.get(f"/v1/datasets/{hidden}/versions", headers=h)).status_code == 404
        assert (await api.get(f"/v1/datasets/{mine}", headers=h)).status_code == 200
        # A user without ask reads no catalogue.
        no_ask = o.headers("adminonly")
        for path in ("/v1/datasets", f"/v1/datasets/{loan}", f"/v1/datasets/{loan}/versions"):
            assert (await api.get(path, headers=no_ask)).status_code == 403


# AC-04-04-01
@pytest.mark.req("AC-04-04-01")
async def test_enabling_a_table_needs_its_personal_columns_confirmed(o: Org) -> None:
    source = _source_row(o)
    dataset = _dataset(o, source, table_name="khach_hang")
    cccd = _column(o, dataset, "so_cccd", 1, pii_label="national_id")
    phone = _column(o, dataset, "dien_thoai", 2, pii_label="phone")
    day = _column(o, dataset, "ngay", 3, normalized_type="date", data_type="date")
    async with client(o) as api:
        h = o.headers("admin")
        url = f"/v1/datasets/{dataset}"
        refused = await api.patch(
            url, json={"enabled": True, "steward_id": str(o.users["steward"])}, headers=h
        )
        assert refused.status_code == 422, refused.text
        assert refused.json()["code"] == "business_rule_violated"
        assert o.one("SELECT enabled FROM catalog.dataset WHERE id = %s", dataset) is False
        assert o.events(dataset) == []

        enabled = await api.patch(
            url,
            json={
                "enabled": True,
                "steward_id": str(o.users["steward"]),
                "description": "Danh sách khách hàng",
                "business_date_col": "ngay",
                "columns": [
                    {"id": str(cccd), "pii_confirmed": True},
                    {"id": str(phone), "pii_confirmed": True, "description": "Số điện thoại"},
                ],
            },
            headers=h,
        )
        assert enabled.status_code == 200, enabled.text
        view = enabled.json()
        assert view["enabled"] is True and view["steward_id"] == str(o.users["steward"])
        assert view["business_date_col"] == "ngay"
        assert all(c["pii_confirmed"] for c in view["columns"] if c["pii_label"])
        event = dict(o.events(dataset))["dataset.updated"]
        assert event["enabled"] is True and event["dataset_id"] == str(dataset)
        assert "columns" in event["fields"] and "enabled" in event["fields"]

        # A new label on an enabled table is unconfirmed, so the change is refused.
        relabel = await api.patch(
            url, json={"columns": [{"id": str(day), "pii_label": "other"}]}, headers=h
        )
        assert relabel.status_code == 422
        assert o.one("SELECT pii_label FROM catalog.column_meta WHERE id = %s", day) is None
        # Editing the description of an enabled table stays possible.
        described = await api.patch(url, json={"display_name": "Khách hàng"}, headers=h)
        assert described.status_code == 200

        unknown_col = await api.patch(url, json={"business_date_col": "khong_co"}, headers=h)
        assert unknown_col.status_code == 422
        unknown_id = await api.patch(url, json={"columns": [{"id": str(uuid.uuid4())}]}, headers=h)
        assert unknown_id.status_code == 422
        stranger = await api.patch(url, json={"steward_id": str(o.users["foreign"])}, headers=h)
        assert stranger.status_code == 422
        nulled = await api.patch(url, json={"enabled": None}, headers=h)
        assert nulled.status_code == 422

        # The analyst only reads; another Data Space does not see the table.
        assert (
            await api.patch(url, json={"enabled": False}, headers=o.headers("analyst"))
        ).status_code == 403
        hidden = await api.patch(url, json={"enabled": False}, headers=o.headers("admin", o.other))
        assert hidden.status_code == 404
        foreign = await api.patch(
            url, json={"enabled": False}, headers=o.headers("foreign", o.foreign_space)
        )
        assert foreign.status_code == 404
        assert o.one("SELECT enabled FROM catalog.dataset WHERE id = %s", dataset) is True


async def test_dataset_derive_registers_worker_request(o: Org) -> None:
    source = _source_row(o)
    dataset = _dataset(o, source, table_name="khoan_vay")
    async with client(o) as api:
        response = await api.post(
            f"/v1/datasets/{dataset}:derive",
            headers=o.headers("analyst"),
            json={
                "filters": [{"column": "status", "op": "eq", "value": "open"}],
                "drop_duplicates": True,
            },
        )
    assert response.status_code == 201, response.text
    body = response.json()
    # Named as the catalogue shows it; its rows are unknown until worker-agent has built it.
    assert body["id"] and body["name"] == "khoan_vay · dẫn xuất" and body["row_count"] is None
    event = o.events(body["id"])
    assert event and event[-1][0] == "dataset.derive_requested"
    assert event[-1][1]["source_dataset_id"] == str(dataset)
    assert event[-1][1]["drop_duplicates"] is True


async def test_sql_derived_table_registers_worker_request(o: Org) -> None:
    async with client(o) as api:
        response = await api.post(
            "/v1/derived-tables",
            headers=o.headers("analyst"),
            json={
                "name": "prep.open_loans",
                "data_space_id": str(o.space),
                "write_mode": "replace",
                "refresh": "manual",
                "access": "inherit",
                "sql": "select * from raw.loans where status = 'open'",
            },
        )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["name"] == "prep.open_loans" and body["version"] == 1
    event = o.events(body["id"])
    assert event and event[-1][0] == "dataset.sql_derived_requested"
    assert event[-1][1]["refresh"] == "manual"


async def test_a_derived_table_may_not_name_a_schema_the_platform_keeps(o: Org) -> None:
    """Security review of 137c9dde: a dataset registered in the shared schema (or a Data Space's)
    would read the table of that name standing there, another organisation's included."""
    async with client(o) as api:
        for name in (
            "workspace.upload_luong_0a1b2c3d",
            "WORKSPACE.x",
            f"ws_{o.space.hex}.ingest_rates",
        ):
            refused = await api.post(
                "/v1/derived-tables",
                headers=o.headers("analyst"),
                json={
                    "name": name,
                    "data_space_id": str(o.space),
                    "write_mode": "replace",
                    "refresh": "manual",
                    "access": "inherit",
                    "sql": "select 1",
                },
            )
            assert refused.status_code == 422, (name, refused.text)


async def test_dataset_versions_newest_first(o: Org) -> None:
    source = _source_row(o)
    dataset = _dataset(o, source)
    for version in (1, 2, 3):
        o.seed.row(
            "catalog.dataset_version",
            org_id=o.org,
            dataset_id=dataset,
            version=version,
            schema_hash=f"h{version}",
            change_kind="initial" if version == 1 else "additive",
            valid_from=f"2026-0{version}-01T00:00:00Z",
        )
    async with client(o) as api:
        h = o.headers("analyst")
        first = await api.get(f"/v1/datasets/{dataset}/versions?page_size=2", headers=h)
        assert first.status_code == 200, first.text
        assert [v["version"] for v in first.json()["items"]] == [3, 2]
        token = first.json()["next_page_token"]
        rest = await api.get(f"/v1/datasets/{dataset}/versions?page_token={token}", headers=h)
        assert [v["version"] for v in rest.json()["items"]] == [1]
        assert not rest.json()["next_page_token"]


# --- certification (BR-156) ---------------------------------------------------------------------


def _consolidated_version(o: Org, space: uuid.UUID | None = None) -> uuid.UUID:
    dataset = _dataset(o, None, space, origin="consolidated", table_name="lai_suat_huy_dong")
    return o.seed.row(
        "catalog.dataset_version",
        org_id=o.org,
        dataset_id=dataset,
        version=1,
        schema_hash="h1",
        valid_from="2026-10-01T00:00:00Z",
        created_by=o.users["editor"],
    )


# AC-14-05-05, AC-14-05-08
@pytest.mark.req("AC-14-05-05", "AC-14-05-08")
async def test_the_steward_certifies_revokes_and_recertifies(o: Org) -> None:
    version = _consolidated_version(o)
    async with client(o) as api:
        h = o.headers("steward")
        certified = await api.post(
            f"/v1/dataset-versions/{version}:certify", json={"note": "Đã đối chiếu"}, headers=h
        )
        assert certified.status_code == 200, certified.text
        view = certified.json()
        assert view["certified_by"] == str(o.users["steward"]) and view["certified_at"]
        assert view["certification"]["action"] == "certify"
        assert view["certification"]["note"] == "Đã đối chiếu"
        events = o.events(version)
        assert [e for e, _ in events] == ["catalog.dataset_version.certified"]
        assert events[0][1]["dataset_version_id"] == str(version)

        twice = await api.post(f"/v1/dataset-versions/{version}:certify", headers=h)
        assert twice.status_code == 409 and twice.json()["code"] == "invalid_state"

        revoked = await api.post(
            f"/v1/dataset-versions/{version}:revoke-certification",
            json={"reason": "ngân hàng nguồn sửa số tuần 41"},
            headers=h,
        )
        assert revoked.status_code == 200, revoked.text
        assert revoked.json()["certified_at"] is None and revoked.json()["certified_by"] is None
        assert revoked.json()["certification"]["reason"] == "ngân hàng nguồn sửa số tuần 41"
        again = await api.post(
            f"/v1/dataset-versions/{version}:revoke-certification",
            json={"reason": "lần hai"},
            headers=h,
        )
        assert again.status_code == 409 and again.json()["code"] == "invalid_state"

        recertified = await api.post(f"/v1/dataset-versions/{version}:certify", headers=h)
        assert recertified.status_code == 200
    assert [e for e, _ in o.events(version)] == [
        "catalog.dataset_version.certified",
        "catalog.dataset_version.certification_revoked",
        "catalog.dataset_version.certified",
    ]
    # The history keeps all three (append only).
    assert (
        o.one(
            "SELECT count(*) FROM catalog.dataset_version_certification"
            " WHERE dataset_version_id = %s",
            version,
        )
        == 3
    )


# AC-14-05-07
@pytest.mark.req("AC-14-05-07")
async def test_certification_refusals(o: Org) -> None:
    version = _consolidated_version(o)
    async with client(o) as api:
        url = f"/v1/dataset-versions/{version}"
        # The spec's last editor is the backup steward here, and still cannot certify.
        creator = await api.post(f"{url}:certify", headers=o.headers("editor"))
        assert creator.status_code == 403 and creator.json()["code"] == "policy_denied"
        # The steward capability alone is not the Data Space's steward.
        not_steward = await api.post(f"{url}:certify", headers=o.headers("steward2"))
        assert not_steward.status_code == 403 and not_steward.json()["code"] == "policy_denied"
        no_capability = await api.post(f"{url}:certify", headers=o.headers("admin"))
        assert no_capability.status_code == 403
        assert (
            o.one("SELECT certified_at FROM catalog.dataset_version WHERE id = %s", version) is None
        )

        h = o.headers("steward")
        assert (await api.post(f"{url}:certify", headers=h)).status_code == 200
        for reason in ("", "   "):
            blank = await api.post(
                f"{url}:revoke-certification", json={"reason": reason}, headers=h
            )
            assert blank.status_code == 422 and blank.json()["code"] == "validation_failed"
        missing = await api.post(f"{url}:revoke-certification", json={}, headers=h)
        assert missing.status_code == 422
        stranger = await api.post(
            f"{url}:revoke-certification", json={"reason": "x"}, headers=o.headers("steward2")
        )
        assert stranger.status_code == 403 and stranger.json()["code"] == "policy_denied"
        assert o.one(
            "SELECT certified_by FROM catalog.dataset_version WHERE id = %s", version
        ) == str(o.users["steward"])

        # Only a consolidated dataset's versions are certified.
        plain = o.seed.row(
            "catalog.dataset_version",
            org_id=o.org,
            dataset_id=_dataset(o, _source_row(o)),
            version=1,
            schema_hash="h",
            valid_from="2026-10-01T00:00:00Z",
        )
        not_consolidated = await api.post(f"/v1/dataset-versions/{plain}:certify", headers=h)
        assert not_consolidated.status_code == 422
        assert not_consolidated.json()["code"] == "business_rule_violated"

        # A version of another Data Space is not found from this one.
        elsewhere = _consolidated_version(o, o.other)
        hidden = await api.post(f"/v1/dataset-versions/{elsewhere}:certify", headers=h)
        assert hidden.status_code == 404
        unknown = await api.post(f"/v1/dataset-versions/{uuid.uuid4()}:certify", headers=h)
        assert unknown.status_code == 404
    assert o.events(elsewhere) == []


@pytest.mark.req("AC-14-05-07")
async def test_dataset_version_certify_self_approved_when_the_org_allows_it(
    o: Org, self_approvals: Any
) -> None:
    o.seed.allow_self_approval(o.org)
    version = _consolidated_version(o)
    async with client(o) as api:
        # The spec's last editor is the backup steward: with the switch on, they certify too.
        certified = await api.post(
            f"/v1/dataset-versions/{version}:certify", headers=o.headers("editor")
        )
    assert certified.status_code == 200, certified.text
    assert certified.json()["certified_by"] == str(o.users["editor"])
    assert self_approvals(o.org) == ["dataset_version.certify"]


async def test_one_source_is_read_and_names_its_writeback_tables(o: Org) -> None:
    # 12/10/2026: GET /v1/sources/{id} is where :test's Location points; writeback_tables lists
    # the tables a writeback may write (UC-06-04).
    source = _source_row(o, writeback_secret_ref=f"secret/tenants/{o.org}/wb")
    elsewhere = _source_row(o, o.other)
    async with client(o) as api:
        h = o.headers("admin")
        got = await api.get(f"/v1/sources/{source}", headers=h)
        assert got.status_code == 200, got.text
        _no_secret(got.json())
        assert got.json()["has_writeback_credentials"] is True
        assert got.json()["writeback_tables"] == []
        patched = await api.patch(
            f"/v1/sources/{source}",
            json={"writeback_tables": ["core.du_no", "core.du_no", "core.tai_khoan"]},
            headers=h,
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["writeback_tables"] == ["core.du_no", "core.tai_khoan"]
        bad = await api.patch(
            f"/v1/sources/{source}", json={"writeback_tables": ["du_no; drop"]}, headers=h
        )
        assert bad.status_code == 422
        tested = await api.post(f"/v1/sources/{source}:test", headers=h)
        assert tested.headers["Location"] == f"/v1/sources/{source}"
        hidden = await api.get(f"/v1/sources/{elsewhere}", headers=h)
        assert hidden.status_code == 404
        no_admin = await api.get(f"/v1/sources/{source}", headers=o.headers("steward"))
        assert no_admin.status_code == 403


@pytest.mark.req("AE-17")
async def test_a_postgresql_source_maps_users_and_groups_to_roles(o: Org) -> None:
    source = _source_row(o)
    mysql = _source_row(o, kind="mysql", name="MySQL")
    group = o.seed.row("org.user_group", org_id=o.org, external_id="g-dw", name="Kho")
    mapping = {
        "users": {str(o.users["analyst"]): "dw_branch_reader"},
        "groups": {str(group): "dw_reader_all"},
    }
    async with client(o) as api:
        h = o.headers("admin")
        patched = await api.patch(
            f"/v1/sources/{source}", json={"role_mapping": mapping}, headers=h
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["role_mapping"] == mapping
        assert (await api.get(f"/v1/sources/{source}", headers=h)).json()["role_mapping"] == mapping
        refused = [
            # Only PostgreSQL sets a role per transaction.
            (mysql, mapping),
            # Someone of another organisation, or a group that is not there.
            (source, {"users": {str(uuid.uuid4()): "dw_branch_reader"}}),
            (source, {"groups": {str(uuid.uuid4()): "dw_branch_reader"}}),
            # A role name that is not a plain identifier.
            (source, {"users": {str(o.users["analyst"]): "x; drop role y"}}),
        ]
        for target, body in refused:
            bad = await api.patch(f"/v1/sources/{target}", json={"role_mapping": body}, headers=h)
            assert bad.status_code == 422, (body, bad.text)
        cleared = await api.patch(f"/v1/sources/{source}", json={"role_mapping": {}}, headers=h)
        assert cleared.json()["role_mapping"] == {}


async def test_activation_assigns_tables_only_where_the_caller_administers_data(o: Org) -> None:
    source = _source_row(o)
    plain = _dataset(o, source, table_name="du_no")
    shared = _dataset(o, source, table_name="ty_gia")
    personal = _dataset(o, source, table_name="khach_hang")
    _column(o, personal, "so_cccd", 1, pii_label="national_id")
    url = f"/v1/sources/{source}:activate"

    def table(name: str, **extra: Any) -> dict[str, Any]:
        row = {"name": f"credit.{name}", "data_space_id": str(o.space)}
        row["owner_id"] = str(o.users["steward"])
        row.update(extra)
        return row

    async with client(o) as api:
        h = o.headers("admin")
        # Another organisation's Data Space, or one where the caller does not administer the data.
        foreign = await api.post(
            url, json={"tables": [table("du_no", data_space_id=str(o.foreign_space))]}, headers=h
        )
        assert foreign.status_code == 403, foreign.text
        not_theirs = await api.post(
            url,
            json={"tables": [table("du_no", data_space_id=str(o.other))]},
            headers=o.headers("adminonly"),
        )
        assert not_theirs.status_code == 403, not_theirs.text
        stranger = await api.post(
            url, json={"tables": [table("du_no", owner_id=str(o.users["foreign"]))]}, headers=h
        )
        assert stranger.status_code == 422, stranger.text
        # UC-04-04 step 3 holds here as on PATCH /v1/datasets/{id}.
        unmasked = await api.post(
            url, json={"tables": [table("du_no"), table("khach_hang")]}, headers=h
        )
        assert unmasked.status_code == 422, unmasked.text
        assert unmasked.json()["code"] == "business_rule_violated"
        assert "so_cccd" in unmasked.json()["detail"]
        assert o.one("SELECT enabled FROM catalog.dataset WHERE id = %s", plain) is False

        # UC-04-04 E1: a table may go to another Data Space the caller also administers.
        done = await api.post(
            url,
            json={
                "tables": [
                    table("du_no"),
                    # One table, two Data Spaces in one save.
                    table("du_no", data_space_id=str(o.other)),
                    table("ty_gia", data_space_id=str(o.other)),
                ]
            },
            headers=h,
        )
        assert done.status_code == 200, done.text
        assert o.one("SELECT enabled FROM catalog.dataset WHERE id = %s", plain) is True
        assert (
            o.one(
                "SELECT enabled FROM catalog.dataset WHERE data_space_id = %s AND table_name = 'du_no'",
                o.other,
            )
            is True
        )
        assert o.one("SELECT enabled FROM catalog.dataset WHERE id = %s", personal) is False
        assert o.one("SELECT data_space_id FROM catalog.dataset WHERE id = %s", plain) == str(
            o.space
        )
        # AC-04-04-03: the other Data Space gets a dataset of its own for the table; the source's
        # own stays where it is, as it was.
        assert o.one("SELECT data_space_id FROM catalog.dataset WHERE id = %s", shared) == str(
            o.space
        )
        theirs = o.one(
            "SELECT id FROM catalog.dataset WHERE data_space_id = %s AND table_name = 'ty_gia'",
            o.other,
        )
        assert theirs is not None and theirs != str(shared)
        assert o.one("SELECT enabled FROM catalog.dataset WHERE id = %s", theirs) is True
        denied = await api.post(url, json={"tables": []}, headers=o.headers("analyst"))
        assert denied.status_code == 403


async def test_activating_again_keeps_the_loaded_copy_and_the_masking_rule_elsewhere(
    o: Org,
) -> None:
    source = _source_row(o, mode="ingest")
    _dataset(o, source, table_name="du_no")
    copy = _dataset(
        o, source, schema_name=f"ws_{o.space.hex}", table_name="ingest_du_no", enabled=True
    )
    theirs = _dataset(o, source, o.other, table_name="du_no")
    _column(o, theirs, "so_cccd", 1, pii_label="national_id")
    here, there = (
        {
            "name": "credit.du_no",
            "data_space_id": str(space),
            "owner_id": str(o.users["steward"]),
        }
        for space in (o.space, o.other)
    )
    url = f"/v1/sources/{source}:activate"
    async with client(o) as api:
        h = o.headers("admin")
        done = await api.post(url, json={"tables": [here]}, headers=h)
        assert done.status_code == 200, done.text
        assert o.one("SELECT enabled FROM catalog.dataset WHERE id = %s", copy) is True
        unmasked = await api.post(url, json={"tables": [here, there]}, headers=h)
        assert unmasked.status_code == 422, unmasked.text
        assert "so_cccd" in unmasked.json()["detail"]
    assert o.one("SELECT enabled FROM catalog.dataset WHERE id = %s", theirs) is False


async def test_activation_stores_the_screens_schedules_as_crons(o: Org) -> None:
    """The scheduler reads only a cron: a schedule kept by its screen name never ran."""
    source = _source_row(o)
    url = f"/v1/sources/{source}:activate"
    async with client(o) as api:
        h = o.headers("admin")
        bad = await api.post(url, json={"tables": [], "schema_scan": "sometimes"}, headers=h)
        assert bad.status_code == 422, bad.text
        done = await api.post(
            url,
            json={"tables": [], "schema_scan": "hourly", "profiling": "monthly_1_0300"},
            headers=h,
        )
        assert done.status_code == 200, done.text
    assert o.one("SELECT scan_cron FROM catalog.source WHERE id = %s", source) == "0 * * * *"
    assert o.one("SELECT profile_cron FROM catalog.source WHERE id = %s", source) == "0 3 1 * *"


@pytest.mark.req("AC-04-04-03")
async def test_one_source_table_enabled_and_masked_in_one_data_space_is_unchanged_in_another(
    o: Org,
) -> None:
    source = _source_row(o)
    loans = _dataset(o, source, table_name="khoan_vay")
    _column(o, loans, "ma_kh", 1, pii_label="account_no", pii_confirmed=True)
    url = f"/v1/sources/{source}:activate"
    tables = [
        {
            "name": "credit.khoan_vay",
            "data_space_id": str(o.other),
            "owner_id": str(o.users["steward"]),
        }
    ]
    async with client(o) as api:
        h = o.headers("admin")
        # The market Data Space (o.other) takes the table: a dataset of its own, its column
        # labelled as the source's is.
        done = await api.post(url, json={"tables": tables}, headers=h)
        assert done.status_code == 200, done.text
    market = o.one(
        "SELECT id FROM catalog.dataset WHERE data_space_id = %s AND table_name = 'khoan_vay'",
        o.other,
    )
    assert (
        o.one(
            "SELECT pii_label FROM catalog.column_meta WHERE dataset_id = %s AND name = 'ma_kh'",
            market,
        )
        == "account_no"
    )
    # The credit Data Space (o.space) enables its own and masks the column there.
    with o.seed.conn.cursor() as cur:
        cur.execute("UPDATE catalog.dataset SET enabled = true WHERE id = %s", (str(loans),))
    o.seed.row(
        "governance.access_policy",
        org_id=o.org,
        data_space_id=o.space,
        dataset_id=loans,
        name="Che mã khách hàng",
        kind="mask",
        columns=["ma_kh"],
        mask_method="last4",
        status="active",
        simulated_at="2026-12-01T00:00:00Z",
    )
    # The market's table and its masking are as they were: enabled, no policy of credit's.
    assert o.one("SELECT enabled FROM catalog.dataset WHERE id = %s", market) is True
    assert o.one("SELECT count(*) FROM governance.access_policy WHERE dataset_id = %s", market) == 0
    assert o.one("SELECT data_space_id FROM catalog.dataset WHERE id = %s", loans) == str(o.space)


async def test_activate_tables_puts_a_seeded_sources_tables_in_through_the_route(o: Org) -> None:
    """The CLI that enables a seeded Data Space's scanned tables (DS-TLC): every table, through
    activate_source as the named user, with no schedule invented for the source."""
    import argparse

    from services.api.modules.catalog import activate_tables

    source = _source_row(o)
    trips = _dataset(o, source, table_name="yellow_trip")
    zones = _dataset(o, source, table_name="taxi_zone")
    args = argparse.Namespace(
        org=str(o.org),
        space="DS-TD",
        username=f"admin-{o.org.hex[:6]}",
        owner=f"steward-{o.org.hex[:6]}",
        tables=[],
    )
    out = await activate_tables.run(args)
    assert out["enabled"] == ["credit.taxi_zone", "credit.yellow_trip"]
    for dataset in (trips, zones):
        assert o.one("SELECT enabled FROM catalog.dataset WHERE id = %s", dataset) is True
        assert o.one("SELECT steward_id FROM catalog.dataset WHERE id = %s", dataset) == str(
            o.users["steward"]
        )
    assert o.one("SELECT scan_cron FROM catalog.source WHERE id = %s", source) is None
    assert o.one("SELECT profile_cron FROM catalog.source WHERE id = %s", source) is None
    assert [e for e, _ in o.events(source)][-1] == "source.activated"
    # One table named: the other goes out of the context, as on the screen.
    await activate_tables.run(argparse.Namespace(**{**vars(args), "tables": ["credit.taxi_zone"]}))
    assert o.one("SELECT enabled FROM catalog.dataset WHERE id = %s", trips) is False
    with pytest.raises(SystemExit):
        await activate_tables.run(argparse.Namespace(**{**vars(args), "tables": ["credit.nope"]}))
    # Someone who does not administer the data cannot do it from here either.
    with pytest.raises(PermissionError):
        await activate_tables.run(
            argparse.Namespace(**{**vars(args), "username": f"analyst-{o.org.hex[:6]}"})
        )


class FakeSnapshotLinks:
    def __init__(self) -> None:
        self.signed: list[str] = []

    async def sign(self, key: str) -> str | None:
        self.signed.append(key)
        return f"https://store.example/{key}?signature=x"


@pytest.mark.req("DF-05")
async def test_a_version_lists_its_snapshot_and_hands_out_its_file(o: Org) -> None:
    dataset = _dataset(o, None, schema_name="workspace", table_name="p_doanh_thu")
    for version, valid_to in ((1, "2026-11-02T00:00:00Z"), (2, None)):
        o.seed.row(
            "catalog.dataset_version",
            org_id=o.org,
            dataset_id=dataset,
            version=version,
            schema_hash="h",
            change_kind="initial" if version == 1 else "reload",
            valid_from=f"2026-11-0{version}T00:00:00Z",
            valid_to=valid_to,
            physical_table=f"p_doanh_thu__v{version}",
        )
    key = f"{o.org}/{dataset}/v1/abcdef012345.parquet"
    o.seed.row(
        "catalog.dataset_snapshot",
        org_id=o.org,
        dataset_id=dataset,
        version=1,
        status="ok",
        object_key=key,
        sha256="a" * 64,
        row_count=7,
        byte_size=1234,
        columns=Json([]),
        available_at="2026-11-01T00:00:00Z",
        created_by_kind="pipeline_run",
    )
    o.seed.row(
        "catalog.dataset_snapshot",
        org_id=o.org,
        dataset_id=dataset,
        version=2,
        status="skipped",
        row_count=30_000_000,
        columns=Json([]),
        available_at="2026-11-02T00:00:00Z",
        created_by_kind="pipeline_run",
    )
    links = FakeSnapshotLinks()
    app = create_app(Settings(), token_verifier=Tokens(o))
    app.state.snapshot_links = links
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://api"
    ) as api:
        h = o.headers("analyst")
        listed = await api.get(f"/v1/datasets/{dataset}/versions", headers=h)
        assert listed.status_code == 200, listed.text
        two, one = listed.json()["items"]
        assert one["physical_table"] == "p_doanh_thu__v1"
        assert one["snapshot"]["status"] == "ok" and one["snapshot"]["row_count"] == 7
        assert two["snapshot"]["status"] == "skipped" and two["snapshot"]["sha256"] is None

        # The file is the version as written, unmasked: a reader of the catalogue does not get it.
        refused = await api.get(f"/v1/datasets/{dataset}/versions/1/snapshot", headers=h)
        assert refused.status_code == 403
        admin = o.headers("admin")
        got = await api.get(f"/v1/datasets/{dataset}/versions/1/snapshot", headers=admin)
        assert got.status_code == 302, got.text
        assert got.headers["location"] == f"https://store.example/{key}?signature=x"
        assert links.signed == [key]
        with o.seed.conn.cursor() as cur:
            cur.execute(
                "SELECT payload->>'action' FROM catalog.outbox"
                " WHERE aggregate_id = %s AND event_type = 'audit.requested'",
                (str(dataset),),
            )
            assert cur.fetchall() == [("dataset.snapshot_downloaded",)]
        # Skipped, or not taken yet: no file to hand out.
        for version in (2, 3):
            missing = await api.get(
                f"/v1/datasets/{dataset}/versions/{version}/snapshot", headers=admin
            )
            assert missing.status_code == 404, missing.text
        # A dataset its reader cannot see has no snapshot either.
        elsewhere = _dataset(o, None, o.other, table_name="khac")
        hidden = await api.get(f"/v1/datasets/{elsewhere}/versions/1/snapshot", headers=h)
        assert hidden.status_code in (403, 404)

        # An access policy, even a draft, or a personal column: the file would show what the
        # query path hides, so it is not handed out (security review of c75d5f67).
        o.seed.row(
            "catalog.column_meta",
            org_id=o.org,
            dataset_id=dataset,
            dataset_version=1,
            name="so_dien_thoai",
            ordinal=9,
            data_type="text",
            normalized_type="string",
            pii_label="phone",
        )
        personal = await api.get(f"/v1/datasets/{dataset}/versions/1/snapshot", headers=admin)
        assert personal.status_code == 403 and "personal" in personal.text
        with o.seed.conn.cursor() as cur:
            cur.execute(
                "UPDATE catalog.column_meta SET pii_label = NULL WHERE dataset_id = %s",
                (str(dataset),),
            )
        o.seed.row(
            "governance.access_policy",
            org_id=o.org,
            data_space_id=o.space,
            dataset_id=dataset,
            name="Chi nhánh của mình",
            kind="row",
            condition_expr="branch = :branch",
        )
        governed = await api.get(f"/v1/datasets/{dataset}/versions/1/snapshot", headers=admin)
        assert governed.status_code == 403
        assert links.signed == [key]


@pytest.mark.req("DF-09")
async def test_contract_put_requires_if_match(o: Org) -> None:
    dataset = _dataset(o, None, schema_name="workspace", table_name="doanh_thu")
    path = f"/v1/datasets/{dataset}/contract"
    body = {
        "status": "draft",
        "freshness_sla": {"kind": "max_age", "value": "26h"},
        "required_rules": [
            {"expectation": "expect_column_values_to_not_be_null", "column": "ngay"},
            {
                "expectation": "expect_compound_columns_to_be_unique",
                "columns": ["ma_don", "dong"],
                "severity": "high",
            },
        ],
    }
    async with client(o) as api:
        maker, checker = o.headers("steward"), o.headers("steward2")
        none = await api.get(path, headers=o.headers("analyst"))
        assert none.status_code == 200, none.text
        assert none.json()["status"] == "none" and none.json()["version"] == 0
        assert none.headers["etag"] == 'W/"contract-0"'

        # No If-Match: 428; a reader of the catalogue does not write one.
        assert (await api.put(path, json=body, headers=maker)).status_code == 428
        denied = await api.put(
            path, json=body, headers={**o.headers("analyst"), "If-Match": 'W/"contract-0"'}
        )
        assert denied.status_code == 403
        bad = await api.put(
            path,
            json={**body, "required_rules": [{"expectation": "expect_magic", "column": "x"}]},
            headers={**maker, "If-Match": 'W/"contract-0"'},
        )
        assert bad.status_code == 422

        made = await api.put(path, json=body, headers={**maker, "If-Match": 'W/"contract-0"'})
        assert made.status_code == 200, made.text
        assert made.json()["version"] == 1 and made.json()["status"] == "draft"
        assert made.headers["etag"] == 'W/"contract-1"'
        # The version read is gone: 412, nothing written.
        stale = await api.put(
            path,
            json={**body, "status": "active"},
            headers={**checker, "If-Match": 'W/"contract-0"'},
        )
        assert stale.status_code == 412

        # Four eyes: its writer does not activate it; another steward does.
        own = await api.put(
            path, json={**body, "status": "active"}, headers={**maker, "If-Match": 'W/"contract-1"'}
        )
        assert own.status_code == 403 and own.json()["code"] == "policy_denied"
        active = await api.put(
            path,
            json={**body, "status": "active"},
            headers={**checker, "If-Match": 'W/"contract-1"'},
        )
        assert active.status_code == 200, active.text
        assert active.json()["status"] == "active" and active.json()["version"] == 2
        read = (await api.get(path, headers=o.headers("analyst"))).json()
        assert read["required_rules"][1]["columns"] == ["ma_don", "dong"]
        assert read["freshness_sla"] == {"kind": "max_age", "value": "26h"}
        with o.seed.conn.cursor() as cur:
            cur.execute(
                "SELECT payload->>'status' FROM catalog.outbox WHERE aggregate_id = %s"
                " AND event_type = 'dataset.contract_changed' ORDER BY created_at",
                (str(dataset),),
            )
            assert [r[0] for r in cur.fetchall()] == ["draft", "active"]


async def test_the_dataset_list_says_certified_and_counts_columns(o: Org) -> None:
    """The list screens (Phân tích's certified shelf, a source's tables) read these from the
    list: certification of the version in use (BR-156) and the columns still present."""
    dataset = _dataset(o, None, origin="consolidated", table_name="lai_suat_niem_yet")
    version = o.seed.row(
        "catalog.dataset_version",
        org_id=o.org,
        dataset_id=dataset,
        version=1,
        schema_hash="h1",
        valid_from="2026-10-01T00:00:00Z",
        created_by=o.users["editor"],
    )
    _column(o, dataset, "ky_han", 1)
    _column(o, dataset, "lai_suat", 2, removed_in_version=1)
    plain = _dataset(o, None)
    async with client(o) as api:
        h = o.headers("analyst")

        async def listed() -> dict[str, Any]:
            got = await api.get("/v1/datasets?page_size=500", headers=h)
            assert got.status_code == 200, got.text
            return {d["id"]: d for d in got.json()["items"]}

        rows = await listed()
        assert rows[str(dataset)]["certified"] is False
        assert rows[str(dataset)]["column_count"] == 1
        assert rows[str(plain)]["column_count"] == 0
        certified = await api.post(
            f"/v1/dataset-versions/{version}:certify", headers=o.headers("steward")
        )
        assert certified.status_code == 200, certified.text
        assert (await listed())[str(dataset)]["certified"] is True
        revoked = await api.post(
            f"/v1/dataset-versions/{version}:revoke-certification",
            json={"reason": "nguồn sửa số"},
            headers=o.headers("steward"),
        )
        assert revoked.status_code == 200, revoked.text
        assert (await listed())[str(dataset)]["certified"] is False


async def test_a_shared_table_names_the_one_it_reads_so_its_policies_follow(o: Org) -> None:
    source = _source_row(o)
    root = _dataset(o, source, table_name="du_no")
    table = {
        "name": "credit.du_no",
        "data_space_id": str(o.other),
        "owner_id": str(o.users["steward"]),
    }
    async with client(o) as api:
        done = await api.post(
            f"/v1/sources/{source}:activate", json={"tables": [table]}, headers=o.headers("admin")
        )
        assert done.status_code == 200, done.text
    assert o.one(
        "SELECT origin_dataset_id FROM catalog.dataset WHERE data_space_id = %s"
        " AND table_name = 'du_no'",
        o.other,
    ) == str(root)
    assert o.one("SELECT origin_dataset_id FROM catalog.dataset WHERE id = %s", root) is None
