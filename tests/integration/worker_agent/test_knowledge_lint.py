"""The nightly knowledge lint (UC-07-11, worker_agent/knowledge_lint.py) on the bank of
test_answers.py: a claim whose figure condition no longer holds, computed on the bank's own data,
and a claim past its valid_to are findings with a severity, a fingerprint and a suggested action,
no model called; a finding already open is refreshed, not raised again; the inbox gets at most 50
cards, one per page; a run past its 30 minutes ends partial and the next starts where it stopped.

In September 2026 the bank lends 2 000 in Miền Bắc and 1 000 in Miền Nam (test_answers.py)."""

from __future__ import annotations

import datetime
import json
import uuid
from collections.abc import Iterator
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import Event
from services.worker_agent import knowledge_lint

from . import test_answers
from .conftest import Seed
from .test_answers import Bank, build

pytestmark = [pytest.mark.integration]

warehouse = test_answers.warehouse
NORTH = "{{metric:du_no|period=2026-09|vung=Miền Bắc}}"
SOUTH = "{{metric:du_no|period=2026-09|vung=Miền Nam}}"
NOW = datetime.datetime(2026, 12, 14, 1, 30, tzinfo=datetime.UTC)


@pytest.fixture
def bank(
    seed: Seed,
    warehouse: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> Bank:
    return build(seed, warehouse, monkeypatch)


def _reviewer(bank: Bank) -> uuid.UUID:
    return bank.seed.row(
        "org.app_user",
        org_id=bank.org,
        external_id=f"kc-r-{uuid.uuid4().hex[:6]}",
        username=f"r-{uuid.uuid4().hex[:6]}",
        display_name="R",
    )


def served_page(
    bank: Bank,
    reviewer: uuid.UUID,
    *,
    claims: list[dict[str, Any]],
    figures: tuple[str, ...] = (),
    slug: str | None = None,
) -> uuid.UUID:
    """A topic page of the bank owned by its steward, its version reviewed and served."""
    seed = bank.seed
    page = seed.row(
        "context.knowledge_page",
        org_id=bank.org,
        data_space_id=bank.space,
        kind="topic",
        subject_kind="topic",
        slug=slug or f"trang-{uuid.uuid4().hex[:8]}",
        title="Dư nợ theo vùng",
        owner_id=bank.user,
    )
    body = " ".join(f"{{{{claim:{c['anchor']}}}}}" for c in claims)
    version = seed.row(
        "context.knowledge_page_version",
        org_id=bank.org,
        page_id=page,
        origin="manual",
        body=body,
        created_by=bank.user,
    )
    source = seed.row(
        "context.knowledge_source_link",
        org_id=bank.org,
        page_version_id=version,
        source_kind="metric_version",
        source_ref=uuid.uuid4(),
        source_label="Dư nợ",
        content_sha256="0" * 64,
        data_space_id=bank.space,
    )
    # Written in this order: f1 is the first, f2 the second (knowledge_lint.py).
    for token in figures:
        params = dict(part.split("=", 1) for part in token.strip("{}").split("|")[1:])
        seed.row(
            "context.knowledge_figure",
            org_id=bank.org,
            page_version_id=version,
            token=token,
            binding_kind="metric",
            metric_code="DU_NO",
            params=json.dumps(params),
            source_link_id=source,
        )
    for claim in claims:
        seed.row(
            "context.knowledge_claim",
            org_id=bank.org,
            page_version_id=version,
            source_link_id=source,
            valid_from="2026-10-01",
            **{k: json.dumps(v) if k == "figure_condition" else v for k, v in claim.items()},
        )
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE context.knowledge_page_version SET status = 'pending_review' WHERE id = %s",
            (str(version),),
        )
        cur.execute(
            "UPDATE context.knowledge_page_version SET status = 'reviewed', reviewed_by = %s,"
            " reviewed_at = now() WHERE id = %s",
            (str(reviewer), str(version)),
        )
    return page


def findings(bank: Bank, page: uuid.UUID) -> dict[str, tuple[Any, ...]]:
    rows = bank.seed.all(
        "SELECT kind, severity, fingerprint, detail, status, hitl_request_id"
        " FROM context.knowledge_lint_finding WHERE page_id = %s",
        page,
    )
    return {row[0]: row[1:] for row in rows}


def card_subjects(bank: Bank) -> list[tuple[str, str]]:
    return [
        (payload["subject"]["kind"], payload["subject"]["id"])
        for (payload,) in bank.seed.all(
            "SELECT payload FROM context.outbox WHERE org_id = %s AND event_type = 'hitl.requested'"
            " AND payload->>'kind' = 'knowledge_finding'",
            bank.org,
        )
    ]


def cards(bank: Bank) -> list[str]:
    """The knowledge_finding cards the lint asked the inbox for."""
    return [
        payload["context"]["page_id"]
        for (payload,) in bank.seed.all(
            "SELECT payload FROM context.outbox WHERE org_id = %s AND event_type = 'hitl.requested'"
            " AND payload->>'kind' = 'knowledge_finding'",
            bank.org,
        )
    ]


@pytest.fixture
def no_model(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The lint is rules only: any call to the model fails the test."""
    from services.worker_agent import llm

    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the knowledge lint called the model")

    monkeypatch.setattr(llm, "gateway_from_env", refuse)
    monkeypatch.setattr(llm.LiteLLMGateway, "json_chat", refuse)
    yield


@pytest.mark.req("AC-07-11-01")
async def test_a_condition_the_data_no_longer_holds_and_an_expired_claim_are_found_by_rules(
    bank: Bank, no_model: None
) -> None:
    reviewer = _reviewer(bank)
    page = served_page(
        bank,
        reviewer,
        figures=(SOUTH, NORTH),
        claims=[
            # Was true once; in September the north lends twice the south.
            {
                "anchor": "c1",
                "statement": "Miền Nam có dư nợ cao nhất.",
                "figure_condition": {"left": "f1", "op": ">=", "right": "f2"},
            },
            # Still true: no finding.
            {
                "anchor": "c2",
                "statement": "Miền Bắc có dư nợ cao hơn Miền Nam.",
                "figure_condition": {"left": NORTH, "op": ">", "right": SOUTH},
            },
            {
                "anchor": "c3",
                "statement": "Lãi suất ưu đãi áp dụng tới hết tháng.",
                "valid_to": (NOW.date() - datetime.timedelta(days=1)).isoformat(),
            },
        ],
    )
    outcome = await knowledge_lint.run(bank.org, bank.space, now=NOW)
    assert outcome is not None and outcome.status == "completed"
    found = findings(bank, page)
    assert set(found) == {"stale_condition", "expired_claim"}
    severity, fingerprint, detail, status, _ = found["stale_condition"]
    assert (severity, status) == ("high", "open")
    assert fingerprint == knowledge_lint.fingerprint("stale_condition", page, "c1")
    assert detail["anchor"] == "c1" and detail["suggested_action"] == "propose_edit"
    # The figures, not their values: those were read as the page owner (1 000 against 2 000).
    assert detail["left"] == {"figure": SOUTH} and detail["right"] == {"figure": NORTH}
    assert "value" not in json.dumps(detail) and detail["query_run_ids"]
    severity, _, detail, _, _ = found["expired_claim"]
    assert severity == "medium" and detail["anchor"] == "c3"
    run = bank.seed.one(
        "SELECT status, pages_analyzed, findings_count, agent_run_id, cost"
        " FROM context.knowledge_run WHERE id = %s",
        outcome.run_id,
    )
    # No model: no agent run, no model cost.
    assert run == ("completed", 1, 2, None, None)


@pytest.mark.req("AC-07-11-02")
async def test_cards_are_one_per_page_at_most_fifty_and_a_known_finding_is_only_refreshed(
    bank: Bank,
) -> None:
    reviewer = _reviewer(bank)
    yesterday = (NOW.date() - datetime.timedelta(days=1)).isoformat()
    # 60 pages, each with an expired claim (medium).
    pages = [
        served_page(
            bank,
            reviewer,
            claims=[{"anchor": "c1", "statement": "Ưu đãi cũ.", "valid_to": yesterday}],
        )
        for _ in range(60)
    ]
    first = await knowledge_lint.run(bank.org, bank.space, now=NOW)
    assert first is not None and (first.raised, first.cards) == (60, 50)
    carded = cards(bank)
    assert len(carded) == 50 and len(set(carded)) == 50
    assert {id for _, id in card_subjects(bank)} == set(carded)
    assert {kind for kind, _ in card_subjects(bank)} == {"knowledge_page"}
    # Each card is its page's, for the page owner.
    owners = {
        p["assignee_id"]
        for (p,) in bank.seed.all(
            "SELECT payload FROM context.outbox WHERE org_id = %s AND event_type = 'hitl.requested'",
            bank.org,
        )
    }
    assert owners == {str(bank.user)}
    # The next run raises nothing again: the same fingerprints are open, their detail refreshed;
    # the ten pages left without a card get theirs.
    second = await knowledge_lint.run(bank.org, bank.space, now=NOW)
    assert second is not None and (second.raised, second.refreshed, second.cards) == (0, 60, 10)
    assert (
        bank.seed.one(
            "SELECT count(*) FROM context.knowledge_lint_finding WHERE data_space_id = %s",
            bank.space,
        )
        == 60
    )
    assert set(cards(bank)) == {str(p) for p in pages}


@pytest.mark.req("AC-07-11-06")
async def test_a_run_past_its_thirty_minutes_ends_partial_and_the_next_starts_after_it(
    bank: Bank,
) -> None:
    reviewer = _reviewer(bank)
    yesterday = (NOW.date() - datetime.timedelta(days=1)).isoformat()
    pages = sorted(
        served_page(
            bank,
            reviewer,
            claims=[{"anchor": "c1", "statement": "Ưu đãi cũ.", "valid_to": yesterday}],
        )
        for _ in range(5)
    )
    # A clock that moves 7½ minutes a page: the fourth page would start at 30 minutes.
    ticks = iter(range(0, 10_000, 450))
    partial = await knowledge_lint.run(bank.org, bank.space, now=NOW, clock=lambda: next(ticks))
    assert partial is not None
    assert (partial.status, partial.pages, partial.resume_after) == ("partial", 3, pages[2])
    assert (
        bank.seed.one("SELECT status FROM context.knowledge_run WHERE id = %s", partial.run_id)
        == "partial"
    )
    # What it found stays.
    assert all(findings(bank, p) for p in pages[:3]) and not findings(bank, pages[3])
    rest = await knowledge_lint.run(bank.org, bank.space, now=NOW)
    assert rest is not None and (rest.status, rest.pages) == ("completed", 2)
    assert all(findings(bank, p) for p in pages)


async def test_a_card_closes_once_its_findings_are_handled_and_one_lint_runs_at_a_time(
    bank: Bank,
) -> None:
    reviewer = _reviewer(bank)
    yesterday = (NOW.date() - datetime.timedelta(days=1)).isoformat()
    page = served_page(
        bank,
        reviewer,
        claims=[{"anchor": "c1", "statement": "Ưu đãi cũ.", "valid_to": yesterday}],
    )
    with bank.seed.conn.cursor() as cur:
        cur.execute(
            "INSERT INTO context.knowledge_run (id, org_id, data_space_id, kind, trigger, status)"
            " VALUES (gen_random_uuid(), %s, %s, 'lint', 'manual', 'analyzing')",
            (str(bank.org), str(bank.space)),
        )
    # Another lint of the Data Space is running: this one does not start.
    assert await knowledge_lint.run(bank.org, bank.space, now=NOW) is None
    with bank.seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE context.knowledge_run SET status = 'failed', finished_at = now()"
            " WHERE data_space_id = %s",
            (str(bank.space),),
        )
    assert await knowledge_lint.run(bank.org, bank.space, now=NOW) is not None
    _, _, _, _, request = findings(bank, page)["expired_claim"]
    bank.seed.row(
        "inbox.hitl_request",
        id=request,
        org_id=bank.org,
        data_space_id=bank.space,
        kind="knowledge_finding",
        title="1 phát hiện",
        source_service="context",
        assignee_id=bank.user,
    )
    with bank.seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE context.knowledge_lint_finding SET status = 'actioned', action = 'mark_stale'"
            " WHERE hitl_request_id = %s",
            (str(request),),
        )
    await knowledge_lint.finding_handled(
        Event(
            uuid.uuid4(),
            bank.org,
            "context.knowledge_finding.actioned",
            "knowledge_lint_finding",
            uuid.uuid4(),
            {"hitl_request_id": str(request)},
        )
    )
    assert bank.seed.one("SELECT status FROM inbox.hitl_request WHERE id = %s", request) == (
        "answered"
    )
    # mark_stale: the page needs a review and is no longer one the agent answers from.
    assert bank.seed.one("SELECT status FROM context.knowledge_page WHERE id = %s", page) == "stale"
