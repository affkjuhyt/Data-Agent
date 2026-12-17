"""Certifying a knowledge page version (UC-07-10, BR-164) against PostgreSQL.

The certifier is a third person, neither the author nor the reviewer, unless the organisation
allows self-approval (org.organization.allow_self_approval).
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
import pytest

from services.api.app import create_app
from services.api.config import Settings

from .conftest import Seed

pytestmark = [pytest.mark.integration, pytest.mark.contract]


@dataclass
class Wiki:
    org: uuid.UUID
    space: uuid.UUID
    users: dict[str, uuid.UUID]
    seed: Seed

    def headers(self, who: str) -> dict[str, str]:
        return {"Authorization": f"Bearer kc-{who}", "X-Data-Space": str(self.space)}

    def reviewed_version(
        self,
        author: str,
        reviewer: str,
        *,
        expired_claim: bool = False,
        source_space: uuid.UUID | None = None,
    ) -> uuid.UUID:
        """A reviewed version of a new topic page, written by `author`, reviewed by `reviewer`."""
        page = self.seed.row(
            "context.knowledge_page",
            org_id=self.org,
            data_space_id=self.space,
            kind="topic",
            subject_kind="topic",
            slug=f"trang-{uuid.uuid4().hex[:8]}",
            title="Trang thử",
            owner_id=self.users[author],
        )
        version = self.seed.row(
            "context.knowledge_page_version",
            org_id=self.org,
            page_id=page,
            origin="manual",
            body="Giá xăng điều hành theo kỳ.",
            created_by=self.users[author],
        )
        # Sending a version for review needs a claim with a source (BR-161).
        source = self.seed.row(
            "context.knowledge_source_link",
            org_id=self.org,
            page_version_id=version,
            source_kind="glossary_term",
            source_ref=uuid.uuid4(),
            source_label="Nguồn",
            content_sha256="0" * 64,
            data_space_id=source_space or self.space,
        )
        self.seed.row(
            "context.knowledge_claim",
            org_id=self.org,
            page_version_id=version,
            anchor="c1",
            statement="Giá xăng điều hành theo kỳ.",
            source_link_id=source,
            valid_from="2026-10-01",
        )
        if expired_claim:
            self.seed.row(
                "context.knowledge_claim",
                org_id=self.org,
                page_version_id=version,
                anchor="c2",
                statement="Giá cũ.",
                source_link_id=source,
                valid_from="2026-01-01",
                valid_to="2026-02-01",
            )
        # The guard trigger takes a version only in order: draft, pending_review, reviewed.
        with self.seed.conn.cursor() as cur:
            cur.execute(
                "UPDATE context.knowledge_page_version SET status = 'pending_review' WHERE id = %s",
                (str(version),),
            )
            cur.execute(
                "UPDATE context.knowledge_page_version SET status = 'reviewed', reviewed_by = %s,"
                " reviewed_at = now() WHERE id = %s",
                (str(self.users[reviewer]), str(version)),
            )
        return version

    def status(self, version: uuid.UUID) -> tuple[str, str]:
        with self.seed.conn.cursor() as cur:
            cur.execute(
                "SELECT status, certified_by FROM context.knowledge_page_version WHERE id = %s",
                (str(version),),
            )
            status, certified_by = cur.fetchone()
            return status, str(certified_by)


@pytest.fixture
def wiki(seed: Seed) -> Wiki:
    org = seed.org()
    role = seed.row(
        "org.role", org_id=org, code="STEWARD", name="Steward", capabilities=["ask", "steward"]
    )
    keeper = seed.row(
        "org.app_user",
        org_id=org,
        external_id=f"kc-keeper-{org.hex[:6]}",
        username="keeper",
        display_name="Keeper",
    )
    space = seed.row("org.data_space", org_id=org, code="DS-KB", name="KB", steward_id=keeper)
    users: dict[str, uuid.UUID] = {}
    for name in ("author", "reviewer", "certifier"):
        user = seed.row(
            "org.app_user",
            org_id=org,
            external_id=f"kc-{name}",
            username=name,
            display_name=name,
            status="active",
        )
        seed.row("org.user_role", org_id=org, user_id=user, role_id=role, source="manual")
        seed.row(
            "org.data_space_member",
            org_id=org,
            data_space_id=space,
            principal_type="user",
            principal_id=user,
            role_id=role,
        )
        users[name] = user
    return Wiki(org, space, users, seed)


class Tokens:
    def __init__(self, wiki: Wiki) -> None:
        self.wiki = wiki

    def claims(self, token: str) -> dict[str, Any]:
        return {"sub": token, "org_id": str(self.wiki.org)}


def client(wiki: Wiki) -> httpx.AsyncClient:
    app = create_app(Settings(), token_verifier=Tokens(wiki))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api")


@pytest.mark.req("AC-07-10-09")
async def test_the_author_and_the_reviewer_cannot_certify(wiki: Wiki) -> None:
    version = wiki.reviewed_version("author", "reviewer")
    async with client(wiki) as api:
        for who in ("author", "reviewer"):
            r = await api.post(
                f"/v1/knowledge-page-versions/{version}:certify", headers=wiki.headers(who)
            )
            assert r.status_code == 403, r.text
            assert r.json()["code"] == "policy_denied"
        third = await api.post(
            f"/v1/knowledge-page-versions/{version}:certify", headers=wiki.headers("certifier")
        )
    assert third.status_code == 200, third.text


async def test_knowledge_page_certify_self_approved_when_the_org_allows_it(
    wiki: Wiki, self_approvals: Any
) -> None:
    wiki.seed.allow_self_approval(wiki.org)
    # The same person wrote, reviewed and now certifies.
    version = wiki.reviewed_version("author", "author")
    async with client(wiki) as api:
        r = await api.post(
            f"/v1/knowledge-page-versions/{version}:certify", headers=wiki.headers("author")
        )
    assert r.status_code == 200, r.text
    assert wiki.status(version) == ("certified", str(wiki.users["author"]))
    assert self_approvals(wiki.org) == ["knowledge_page.certify"]


async def test_a_steward_sees_the_expired_claims_of_the_page_they_keep(wiki: Wiki) -> None:
    version = wiki.reviewed_version("author", "reviewer", expired_claim=True)
    with wiki.seed.conn.cursor() as cur:
        cur.execute(
            "SELECT page_id FROM context.knowledge_page_version WHERE id = %s", (str(version),)
        )
        (page,) = cur.fetchone()
        cur.execute(
            "UPDATE context.knowledge_page SET current_version_id = %s WHERE id = %s",
            (str(version), str(page)),
        )
    async with client(wiki) as api:
        got = await api.get(f"/v1/knowledge-pages/{page}", headers=wiki.headers("author"))
    assert got.status_code == 200, got.text
    # The keeper sees the expired claim too (the page marks it "Hết hạn"); BR-161 is for readers.
    assert {c["anchor"] for c in got.json()["claims"]} == {"c1", "c2"}


async def test_a_knowledge_run_is_queued_for_the_worker_and_a_second_one_waits(wiki: Wiki) -> None:
    async with client(wiki) as api:
        wrong = await api.post(
            "/v1/knowledge-runs",
            json={"kind": "lint", "data_space_id": str(uuid.uuid4())},
            headers=wiki.headers("author"),
        )
        assert wrong.status_code == 422
        # An ingest names the source it reads.
        sourceless = await api.post(
            "/v1/knowledge-runs",
            json={"kind": "ingest", "data_space_id": str(wiki.space)},
            headers=wiki.headers("author"),
        )
        assert sourceless.status_code == 422
        run = await api.post(
            "/v1/knowledge-runs",
            json={"kind": "lint", "data_space_id": str(wiki.space)},
            headers=wiki.headers("author"),
        )
        assert run.status_code == 202, run.text
        run_id = run.json()["id"]
        assert run.headers["Location"] == f"/v1/knowledge-runs/{run_id}"
        # One lint of a Data Space at a time.
        again = await api.post(
            "/v1/knowledge-runs",
            json={"kind": "lint", "data_space_id": str(wiki.space)},
            headers=wiki.headers("reviewer"),
        )
        assert again.status_code == 409, again.text
    assert _one(wiki, "SELECT status FROM context.knowledge_run WHERE id = %s", run_id) == "queued"
    assert (
        _one(
            wiki,
            "SELECT payload->>'kind' FROM context.outbox WHERE aggregate_id = %s"
            " AND event_type = 'knowledge_run.requested'",
            run_id,
        )
        == "lint"
    )


def _one(wiki: Wiki, sql: str, *params: object) -> Any:
    with wiki.seed.conn.cursor() as cur:
        cur.execute(sql, [str(p) if isinstance(p, uuid.UUID) else p for p in params])
        row = cur.fetchone()
        return row[0] if row else None


def _reader(wiki: Wiki, name: str, *spaces: uuid.UUID) -> None:
    """A user who may only ask, member of `spaces`."""
    role = wiki.seed.row(
        "org.role", org_id=wiki.org, code=f"ASK-{name}", name="Hỏi", capabilities=["ask"]
    )
    user = wiki.seed.row(
        "org.app_user",
        org_id=wiki.org,
        external_id=f"kc-{name}",
        username=name,
        display_name=name,
        status="active",
    )
    wiki.seed.row("org.user_role", org_id=wiki.org, user_id=user, role_id=role, source="manual")
    for space in spaces:
        wiki.seed.row(
            "org.data_space_member",
            org_id=wiki.org,
            data_space_id=space,
            principal_type="user",
            principal_id=user,
            role_id=role,
        )
    wiki.users[name] = user


@pytest.mark.req("AC-07-10-08")
async def test_a_page_whose_source_is_in_a_data_space_the_reader_lacks_is_not_found(
    wiki: Wiki,
) -> None:
    keeper = _one(wiki, "SELECT steward_id FROM org.data_space WHERE id = %s", wiki.space)
    market = wiki.seed.row(
        "org.data_space", org_id=wiki.org, code="DS-TT", name="Thị trường", steward_id=keeper
    )
    version = wiki.reviewed_version("author", "reviewer", source_space=market)
    _reader(wiki, "ac01", wiki.space)
    _reader(wiki, "both", wiki.space, market)
    async with client(wiki) as api:
        certified = await api.post(
            f"/v1/knowledge-page-versions/{version}:certify", headers=wiki.headers("certifier")
        )
        assert certified.status_code == 200, certified.text
        page = _one(
            wiki, "SELECT page_id FROM context.knowledge_page_version WHERE id = %s", version
        )
        # A reader of both Data Spaces sees the page and its line in the index.
        seen = await api.get(f"/v1/knowledge-pages/{page}", headers=wiki.headers("both"))
        assert seen.status_code == 200, seen.text
        listed = await api.get("/v1/knowledge/index", headers=wiki.headers("both"))
        assert listed.status_code == 200, listed.text
        assert str(page) in listed.text
        # AC01 lacks Thị trường, where the page's source is: not found, and not in the index.
        hidden = await api.get(f"/v1/knowledge-pages/{page}", headers=wiki.headers("ac01"))
        assert hidden.status_code == 404, hidden.text
        index = await api.get("/v1/knowledge/index", headers=wiki.headers("ac01"))
        assert index.status_code == 200, index.text
        assert str(page) not in index.text


@pytest.mark.req("AC-07-11-07")
async def test_a_finding_is_dismissed_only_with_a_reason_and_keeps_the_action_it_was_handled_with(
    wiki: Wiki,
) -> None:
    run = wiki.seed.row(
        "context.knowledge_run",
        org_id=wiki.org,
        data_space_id=wiki.space,
        kind="lint",
        trigger="schedule",
        status="completed",
        finished_at="2026-12-13T01:40:00Z",
    )
    finding = wiki.seed.row(
        "context.knowledge_lint_finding",
        org_id=wiki.org,
        run_id=run,
        data_space_id=wiki.space,
        kind="undefined_term",
        severity="medium",
        fingerprint=f"undefined_term:{uuid.uuid4().hex}",
        detail='{"term": "CASA"}',
    )
    url = f"/v1/knowledge-findings/{finding}:resolve"
    async with client(wiki) as api:
        no_reason = await api.post(url, json={"action": "dismiss"}, headers=wiki.headers("author"))
        assert no_reason.status_code == 422, no_reason.text
        assert no_reason.json()["code"] == "validation_failed"
        dismissed = await api.post(
            url,
            json={"action": "dismiss", "reason": "CASA là thuật ngữ quen thuộc"},
            headers=wiki.headers("author"),
        )
        assert dismissed.status_code == 200, dismissed.text
        # Hidden for 90 days: not in the open list.
        listed = await api.get("/v1/knowledge-findings", headers=wiki.headers("author"))
        assert listed.status_code == 200, listed.text
        assert str(finding) not in listed.text
        # A handled finding keeps the action it was handled with.
        again = await api.post(url, json={"action": "mark_stale"}, headers=wiki.headers("author"))
        assert again.status_code == 409, again.text
        assert again.json()["code"] == "conflict"
    hidden_days = _one(
        wiki,
        "SELECT extract(day FROM suppressed_until - resolved_at) FROM"
        " context.knowledge_lint_finding WHERE id = %s",
        finding,
    )
    assert int(hidden_days) == 90


def _finding(wiki: Wiki, page: uuid.UUID, kind: str, detail: dict[str, Any]) -> uuid.UUID:
    run = wiki.seed.row(
        "context.knowledge_run",
        org_id=wiki.org,
        data_space_id=wiki.space,
        kind="lint",
        trigger="schedule",
        status="completed",
        finished_at="2026-12-13T01:40:00Z",
    )
    return wiki.seed.row(
        "context.knowledge_lint_finding",
        org_id=wiki.org,
        run_id=run,
        data_space_id=wiki.space,
        page_id=page,
        kind=kind,
        severity="medium",
        fingerprint=f"{kind}:{uuid.uuid4().hex}",
        detail=json.dumps(detail),
    )


@pytest.mark.req("AC-07-11-03")
async def test_mark_stale_takes_a_page_out_of_answers_and_propose_edit_waits_for_review(
    wiki: Wiki,
) -> None:
    served = wiki.reviewed_version("author", "reviewer", expired_claim=True)
    page = _one(wiki, "SELECT page_id FROM context.knowledge_page_version WHERE id = %s", served)
    expired = _finding(wiki, page, "expired_claim", {"anchor": "c2", "valid_to": "2026-02-01"})
    async with client(wiki) as api:
        edit = await api.post(
            f"/v1/knowledge-findings/{expired}:resolve",
            json={"action": "propose_edit"},
            headers=wiki.headers("reviewer"),
        )
        assert edit.status_code == 200, edit.text
        draft = edit.json()["page_version_id"]
        assert edit.json()["status"] == "actioned"
        # Sent for review at once, without the expired claim; the served version is unchanged.
        status, origin, parent = (
            _one(wiki, "SELECT status FROM context.knowledge_page_version WHERE id = %s", draft),
            _one(wiki, "SELECT origin FROM context.knowledge_page_version WHERE id = %s", draft),
            _one(
                wiki,
                "SELECT parent_version_id FROM context.knowledge_page_version WHERE id = %s",
                draft,
            ),
        )
        assert (status, origin, str(parent)) == ("pending_review", "lint_fix", str(served))
        with wiki.seed.conn.cursor() as cur:
            cur.execute(
                "SELECT anchor FROM context.knowledge_claim WHERE page_version_id = %s", (draft,)
            )
            assert cur.fetchall() == [("c1",)]
        assert (
            _one(wiki, "SELECT current_version_id FROM context.knowledge_page WHERE id = %s", page)
            == served
        )
        # The page owner gets the knowledge_page proposal.
        assert _one(
            wiki,
            "SELECT payload->>'assignee_id' FROM context.outbox WHERE aggregate_id = %s"
            " AND event_type = 'knowledge_page_version.submitted'",
            draft,
        ) == str(wiki.users["author"])

        stale = _finding(wiki, page, "stale_condition", {"anchor": "c1"})
        marked = await api.post(
            f"/v1/knowledge-findings/{stale}:resolve",
            json={"action": "mark_stale"},
            headers=wiki.headers("reviewer"),
        )
        assert marked.status_code == 200, marked.text
        shown = await api.get(f"/v1/knowledge-pages/{page}", headers=wiki.headers("author"))
        assert shown.status_code == 200, shown.text
        # "Cần xem lại": the label on the page, and the page is no longer active, the only
        # status the agent reads pages of (agentic/corpus.py).
        assert "stale" in shown.json()["labels"]
        assert shown.json()["page"]["status"] == "stale"


@pytest.mark.req("AC-07-10-05")
async def test_a_raw_crawl_source_and_a_placeholder_on_a_retired_metric_are_refused(
    wiki: Wiki,
) -> None:
    async with client(wiki) as api:
        raw = await api.post(
            "/v1/knowledge-runs",
            json={
                "kind": "ingest",
                "data_space_id": str(wiki.space),
                "source_kind": "extracted_record",
                "source_ref": str(uuid.uuid4()),
            },
            headers=wiki.headers("author"),
        )
        assert raw.status_code == 422, raw.text
        assert raw.json()["code"] == "business_rule_violated"
        assert "BR-154" in raw.json()["detail"]
    assert _one(wiki, "SELECT count(*) FROM context.knowledge_run WHERE org_id = %s", wiki.org) == 0

    wiki.seed.row(
        "context.metric",
        org_id=wiki.org,
        data_space_id=wiki.space,
        code="LS_12T",
        owner_id=wiki.users["author"],
        status="retired",
    )
    page = wiki.seed.row(
        "context.knowledge_page",
        org_id=wiki.org,
        data_space_id=wiki.space,
        kind="topic",
        subject_kind="topic",
        slug=f"lai-suat-{uuid.uuid4().hex[:8]}",
        title="Lãi suất",
        owner_id=wiki.users["author"],
    )
    token = "{{metric:ls_12t|period=latest}}"
    draft = wiki.seed.row(
        "context.knowledge_page_version",
        org_id=wiki.org,
        page_id=page,
        origin="manual",
        body="{{claim:c1}} " + token,
        created_by=wiki.users["author"],
    )
    source = wiki.seed.row(
        "context.knowledge_source_link",
        org_id=wiki.org,
        page_version_id=draft,
        source_kind="metric_version",
        source_ref=uuid.uuid4(),
        source_label="Lãi suất kỳ hạn",
        content_sha256="0" * 64,
        data_space_id=wiki.space,
    )
    wiki.seed.row(
        "context.knowledge_claim",
        org_id=wiki.org,
        page_version_id=draft,
        anchor="c1",
        statement="Lãi suất kỳ hạn dài cao hơn kỳ hạn ngắn.",
        source_link_id=source,
        valid_from="2026-10-01",
    )
    wiki.seed.row(
        "context.knowledge_figure",
        org_id=wiki.org,
        page_version_id=draft,
        token=token,
        binding_kind="metric",
        metric_code="LS_12T",
        params='{"period": "latest"}',
        source_link_id=source,
    )
    async with client(wiki) as api:
        refused = await api.post(
            f"/v1/knowledge-page-versions/{draft}:submit", headers=wiki.headers("author")
        )
        assert refused.status_code == 422, refused.text
        assert refused.json()["code"] == "business_rule_violated"
        assert "LS_12T" in refused.json()["detail"]
        # Twice: one finding, not two.
        again = await api.post(
            f"/v1/knowledge-page-versions/{draft}:submit", headers=wiki.headers("author")
        )
        assert again.status_code == 422
    assert _one(wiki, "SELECT status FROM context.knowledge_page_version WHERE id = %s", draft) == (
        "draft"
    )
    # The lint has a finding about it (UC-07-11).
    with wiki.seed.conn.cursor() as cur:
        cur.execute(
            "SELECT kind, severity, status, detail->'metrics' FROM context.knowledge_lint_finding"
            " WHERE page_id = %s",
            (str(page),),
        )
        assert cur.fetchall() == [("retired_metric", "high", "open", ["LS_12T"])]


def _answer(
    wiki: Wiki,
    text: str,
    figures: list[dict[str, Any]],
    *,
    asker: str = "author",
    **stored: Any,
) -> uuid.UUID:
    """An answer of the wiki's Data Space to `asker`, its figures read from LS_12T."""
    conversation = wiki.seed.row(
        "qa.conversation",
        org_id=wiki.org,
        data_space_id=wiki.space,
        user_id=wiki.users[asker],
    )
    question = wiki.seed.row(
        "qa.question",
        org_id=wiki.org,
        conversation_id=conversation,
        seq=1,
        text="So sánh lãi suất huy động của NH B với bình quân thị trường tuần 41",
    )
    plan = wiki.seed.row("qa.plan", org_id=wiki.org, question_id=question, version=1, chips="[]")
    return wiki.seed.row(
        "qa.answer",
        org_id=wiki.org,
        question_id=question,
        plan_id=plan,
        text=text,
        figures=json.dumps(figures),
        **stored,
    )


def _rate_metric(wiki: Wiki) -> uuid.UUID:
    metric = wiki.seed.row(
        "context.metric",
        org_id=wiki.org,
        data_space_id=wiki.space,
        code="LS_12T",
        owner_id=wiki.users["author"],
        status="active",
    )
    return wiki.seed.row(
        "context.metric_version",
        org_id=wiki.org,
        metric_id=metric,
        version=1,
        display_name="Lãi suất huy động kỳ hạn một năm",
        expression="avg_rate",
        period_semantics="average_over_period",
    )


def _rate(version: uuid.UUID, value: str, **dimensions: str) -> dict[str, Any]:
    return {
        "key": "F1",
        "label": "Lãi suất",
        "value": value,
        "decimals": 2,
        "dimensions": {"tuan": "2026-W41", **dimensions},
        "query_run_id": str(uuid.uuid4()),
        "metric_version_id": str(version),
        "display_state": "shown",
    }


@pytest.mark.req("AC-07-12-01")
async def test_a_saved_answer_is_a_version_for_review_whose_numbers_are_placeholders(
    wiki: Wiki,
) -> None:
    version = _rate_metric(wiki)
    answer = _answer(
        wiki,
        "Tuần 41/2026, lãi suất của NH B là 4,85%, cao hơn bình quân thị trường 4,62%.",
        [_rate(version, "4.85", ngan_hang="NHB"), _rate(version, "4.62")],
    )
    async with client(wiki) as api:
        saved = await api.post(
            "/v1/knowledge-pages:from-answer",
            json={"answer_id": str(answer), "mode": "new_page", "title": "Lãi suất NH B"},
            headers=wiki.headers("author"),
        )
    assert saved.status_code == 202, saved.text
    out = saved.json()
    assert out["new_page"] is True and out["readers_losing_access"] == 0
    assert saved.headers["Location"] == f"/v1/knowledge-runs/{out['id']}"
    assert (
        _one(
            wiki,
            "SELECT trigger || ':' || status FROM context.knowledge_run WHERE id = %s",
            out["id"],
        )
        == "saveback:completed"
    )
    with wiki.seed.conn.cursor() as cur:
        cur.execute(
            "SELECT status, origin, source_answer_id FROM context.knowledge_page_version"
            " WHERE id = %s",
            (out["version_id"],),
        )
        assert cur.fetchone() == ("pending_review", "saveback", answer)
        # Every number a placeholder of the metric, its dimensions and its period.
        cur.execute(
            "SELECT metric_code, params FROM context.knowledge_figure WHERE page_version_id = %s"
            " ORDER BY token",
            (out["version_id"],),
        )
        assert sorted(cur.fetchall(), key=lambda row: len(row[1])) == [
            ("LS_12T", {"period": "2026-W41"}),
            ("LS_12T", {"period": "2026-W41", "ngan_hang": "NHB"}),
        ]
        cur.execute(
            "SELECT statement FROM context.knowledge_claim WHERE page_version_id = %s",
            (out["version_id"],),
        )
        [(statement,)] = cur.fetchall()
        assert "4,85" not in statement and "{{metric:ls_12t|period=2026-W41|ngan_hang=NHB}}" in (
            statement
        )
        # The answer is the source.
        cur.execute(
            "SELECT source_kind, source_ref FROM context.knowledge_source_link"
            " WHERE page_version_id = %s",
            (out["version_id"],),
        )
        assert cur.fetchall() == [("answer", answer)]
    # The page's keeper is the Data Space's steward, not the person who saved it (BR-164).
    assert _one(
        wiki,
        "SELECT payload->>'assignee_id' FROM context.outbox WHERE aggregate_id = %s"
        " AND event_type = 'knowledge_page_version.submitted'",
        out["version_id"],
    ) == str(_one(wiki, "SELECT steward_id FROM org.data_space WHERE id = %s", wiki.space))


@pytest.mark.req("AC-07-12-04")
async def test_an_answer_with_an_untraced_number_personal_data_or_a_forecast_is_refused(
    wiki: Wiki,
) -> None:
    version = _rate_metric(wiki)
    dropped = _answer(
        wiki,
        "Lãi suất của NH B là 4,85%.",
        [_rate(version, "4.85")],
        number_check=json.dumps({"sentences_dropped": 1, "untraceable_final": 0}),
    )
    personal = _answer(
        wiki, "Khách hàng 079088000456 gửi với lãi suất 4,85%.", [_rate(version, "4.85")]
    )
    forecast = _answer(
        wiki,
        "Lãi suất dự báo là 4,85%.",
        [{**_rate(version, "4.85"), "flags": ["forecast"], "model_version_id": str(uuid.uuid4())}],
    )
    async with client(wiki) as api:
        for answer, reason in (
            (dropped, "dropped"),
            (personal, "dữ liệu cá nhân"),
            (forecast, "BR-158"),
        ):
            r = await api.post(
                "/v1/knowledge-pages:from-answer",
                json={"answer_id": str(answer), "mode": "new_page"},
                headers=wiki.headers("author"),
            )
            assert r.status_code == 422, r.text
            assert r.json()["code"] == "business_rule_violated"
            assert reason in r.json()["detail"]
    # Nothing written.
    assert (
        _one(wiki, "SELECT count(*) FROM context.knowledge_page WHERE org_id = %s", wiki.org) == 0
    )


@pytest.mark.req("AC-07-12-05")
async def test_a_target_page_the_caller_may_not_write_becomes_a_new_page_of_their_data_space(
    wiki: Wiki,
) -> None:
    version = _rate_metric(wiki)
    answer = _answer(wiki, "Lãi suất của NH B là 4,85%.", [_rate(version, "4.85")])
    # A page of another Data Space, which the author is not a member of.
    market = wiki.seed.row(
        "org.data_space",
        org_id=wiki.org,
        code="DS-TT",
        name="Thị trường",
        steward_id=wiki.users["certifier"],
    )
    elsewhere = wiki.seed.row(
        "context.knowledge_page",
        org_id=wiki.org,
        data_space_id=market,
        kind="topic",
        subject_kind="topic",
        slug="thi-truong",
        title="Thị trường",
        owner_id=wiki.users["certifier"],
    )
    async with client(wiki) as api:
        saved = await api.post(
            "/v1/knowledge-pages:from-answer",
            json={"answer_id": str(answer), "mode": "append", "target_page_id": str(elsewhere)},
            headers=wiki.headers("author"),
        )
    assert saved.status_code == 202, saved.text
    out = saved.json()
    assert out["target_refused"] is True and out["new_page"] is True
    assert out["page_id"] != str(elsewhere)
    assert (
        _one(wiki, "SELECT data_space_id FROM context.knowledge_page WHERE id = %s", out["page_id"])
        == wiki.space
    )
    # The other Data Space's page is untouched.
    assert (
        _one(wiki, "SELECT latest_version_no FROM context.knowledge_page WHERE id = %s", elsewhere)
        == 0
    )


async def test_a_saved_answer_over_personal_data_is_confidential_and_a_personal_title_refused(
    wiki: Wiki,
) -> None:
    version = _rate_metric(wiki)
    # The metric's measure reads a table with a citizen ID column.
    dataset = wiki.seed.row(
        "catalog.dataset",
        org_id=wiki.org,
        data_space_id=wiki.space,
        origin="derived",
        schema_name="ws",
        table_name="tien_gui",
        enabled=True,
    )
    wiki.seed.row(
        "catalog.column_meta",
        org_id=wiki.org,
        dataset_id=dataset,
        dataset_version=1,
        name="so_cccd",
        ordinal=1,
        data_type="text",
        normalized_type="string",
        pii_label="national_id",
    )
    entity = wiki.seed.row(
        "context.semantic_entity",
        org_id=wiki.org,
        data_space_id=wiki.space,
        code="tien_gui",
        name="Tiền gửi",
        primary_dataset_id=dataset,
        key_columns=["so_cccd"],
    )
    wiki.seed.row(
        "context.semantic_measure",
        org_id=wiki.org,
        data_space_id=wiki.space,
        entity_id=entity,
        code="avg_rate",
        name="avg_rate",
        expression="AVG(rate)",
        aggregation="avg",
        additivity="none",
    )
    answer = _answer(wiki, "Lãi suất của NH B là 4,85%.", [_rate(version, "4.85")])
    async with client(wiki) as api:
        personal = await api.post(
            "/v1/knowledge-pages:from-answer",
            json={"answer_id": str(answer), "mode": "new_page", "title": "KH 079088000456"},
            headers=wiki.headers("author"),
        )
        assert personal.status_code == 422, personal.text
        assert "dữ liệu cá nhân" in personal.json()["detail"]
        saved = await api.post(
            "/v1/knowledge-pages:from-answer",
            json={"answer_id": str(answer), "mode": "new_page"},
            headers=wiki.headers("author"),
        )
    assert saved.status_code == 202, saved.text
    with wiki.seed.conn.cursor() as cur:
        cur.execute(
            "SELECT classification, pii_column_refs FROM context.knowledge_source_link"
            " WHERE page_version_id = %s",
            (saved.json()["version_id"],),
        )
        assert cur.fetchone() == ("confidential", ["ws.tien_gui.so_cccd"])
    # The editor carries these columns into the next version, so the reader returns them.
    async with client(wiki) as api:
        read = await api.get(
            f"/v1/knowledge-page-versions/{saved.json()['version_id']}",
            headers=wiki.headers("author"),
        )
    assert read.status_code == 200, read.text
    assert read.json()["sources"][0]["pii_column_refs"] == ["ws.tien_gui.so_cccd"]


async def test_an_ingest_run_reads_only_the_latest_version_of_a_dataset_of_its_data_space(
    wiki: Wiki,
) -> None:
    def dataset(space: uuid.UUID) -> uuid.UUID:
        return wiki.seed.row(
            "catalog.dataset",
            org_id=wiki.org,
            data_space_id=space,
            origin="derived",
            schema_name="ws",
            table_name=f"t_{uuid.uuid4().hex[:6]}",
            enabled=True,
        )

    def version(of: uuid.UUID, number: int) -> uuid.UUID:
        return wiki.seed.row(
            "catalog.dataset_version",
            org_id=wiki.org,
            dataset_id=of,
            version=number,
            schema_hash="a" * 64,
            valid_from=f"2026-10-0{number}T00:00:00Z",
        )

    own = dataset(wiki.space)
    old, latest = version(own, 1), version(own, 2)
    other_space = wiki.seed.row(
        "org.data_space",
        org_id=wiki.org,
        code="DS-KH",
        name="Khách hàng",
        steward_id=wiki.users["certifier"],
    )
    theirs = version(dataset(other_space), 1)

    async def run(source: uuid.UUID) -> Any:
        async with client(wiki) as api:
            return await api.post(
                "/v1/knowledge-runs",
                json={
                    "kind": "ingest",
                    "data_space_id": str(wiki.space),
                    "source_kind": "dataset_version",
                    "source_ref": str(source),
                },
                headers=wiki.headers("author"),
            )

    # Not this Data Space's, and no page of it cites the dataset; or no such version.
    assert (await run(theirs)).status_code == 404
    assert (await run(uuid.uuid4())).status_code == 404
    # An older version of its own dataset.
    stale = await run(old)
    assert stale.status_code == 422 and stale.json()["code"] == "business_rule_violated"
    assert (await run(latest)).status_code == 202


async def test_a_source_is_kept_at_least_as_classified_as_what_it_cites(wiki: Wiki) -> None:
    def cited_document(policy: str) -> uuid.UUID:
        collection = wiki.seed.row(
            "document.collection",
            org_id=wiki.org,
            data_space_id=wiki.space,
            code=f"col-{policy.replace('_', '-')}",
            name=policy,
            purpose="tra cứu",
            pii_policy=policy,
            qdrant_collection=f"doc_{uuid.uuid4().hex}",
            embed_model="bge-m3",
        )
        sha = uuid.uuid4().hex * 2
        return wiki.seed.row(
            "document.document",
            org_id=wiki.org,
            collection_id=collection,
            object_key=f"{wiki.org}/{sha}",
            size_bytes=1000,
            status="ready",
            media="pdf",
            sha256=sha,
            file_name=f"{policy}.pdf",
            title=policy,
        )

    unmasked, masked = cited_document("keep_for_authorized"), cited_document("mask")
    page = wiki.seed.row(
        "context.knowledge_page",
        org_id=wiki.org,
        data_space_id=wiki.space,
        kind="topic",
        subject_kind="topic",
        slug=f"ho-so-{uuid.uuid4().hex[:8]}",
        title="Hồ sơ khách hàng",
        owner_id=wiki.users["author"],
    )
    sources = [
        {
            "source_key": str(ref),
            "source_kind": "document_version",
            "source_ref": str(ref),
            "source_label": label,
            "classification": "public",
        }
        for ref, label in ((unmasked, "giữ"), (masked, "che"))
    ]
    async with client(wiki) as api:
        written = await api.post(
            f"/v1/knowledge-pages/{page}/versions",
            json={"body": "Hồ sơ.", "sources": sources, "claims": []},
            headers=wiki.headers("author"),
        )
    assert written.status_code == 201, written.text
    with wiki.seed.conn.cursor() as cur:
        cur.execute(
            "SELECT source_ref, classification FROM context.knowledge_source_link"
            " WHERE page_version_id = %s",
            (written.json()["id"],),
        )
        # A client's lower label does not stand: personal data kept unmasked is confidential.
        assert dict(cur.fetchall()) == {unmasked: "confidential", masked: "internal"}


async def test_a_cited_document_or_page_that_does_not_exist_is_refused(wiki: Wiki) -> None:
    page = wiki.seed.row(
        "context.knowledge_page",
        org_id=wiki.org,
        data_space_id=wiki.space,
        kind="topic",
        subject_kind="topic",
        slug=f"ma-{uuid.uuid4().hex[:8]}",
        title="Trang",
        owner_id=wiki.users["author"],
    )
    sources = [
        {
            "source_key": kind,
            "source_kind": kind,
            "source_ref": str(uuid.uuid4()),
            "source_label": "Không có",
        }
        for kind in ("document_version", "knowledge_page")
    ]
    async with client(wiki) as api:
        refused = await api.post(
            f"/v1/knowledge-pages/{page}/versions",
            json={"body": "Trang.", "sources": sources, "claims": []},
            headers=wiki.headers("author"),
        )
    assert refused.status_code == 422, refused.text
    assert "document_version, knowledge_page" in refused.text
    assert (
        _one(wiki, "SELECT count(*) FROM context.knowledge_page_version WHERE page_id = %s", page)
        == 0
    )
