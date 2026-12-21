"""Reviews applied in another module (UC-07-13 data products, UC-07-05 source authority, UC-05-05
document validity): the module's event opens a proposal, a person's decision applies it."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import OutboxTableSource
from services.worker_agent import eval_runs, hitl, proposals, resolutions, reviews
from services.worker_agent.eval_jobs import followups as eval_followups
from services.worker_agent.main import run_once

from .conftest import Seed
from .test_answers import (  # noqa: F401  (fixture)
    BANK_PLANS,
    Agent,
    Bank,
    build,
    script,
    step,
    warehouse,
)

pytestmark = [pytest.mark.integration]


@pytest.fixture(autouse=True)
def planner(monkeypatch: pytest.MonkeyPatch) -> None:
    """A product's sample question is asked of the agent (eval_jobs/)."""
    plans = {
        **BANK_PLANS,
        "Dư nợ tháng 9/2026": step("query_metric", metric="DU_NO", period="2026-09"),
    }
    script(monkeypatch, Agent(plans))


async def drain_all() -> None:
    # A closed eval run opens its proposal: the sources are drained until none has work left.
    handled = True
    while handled:
        handled = False
        for schema, handlers in (
            ("eval", {**eval_runs.HANDLERS, **eval_followups.HANDLERS}),
            ("context", {reviews.PRODUCT: reviews.product_submitted}),
            ("conflict", {reviews.AUTHORITY: reviews.authority_drafted}),
            ("document", {reviews.VALIDITY: reviews.validity_proposed}),
            ("inbox", {proposals.DECIDED: proposals.decided}),
        ):
            source = OutboxTableSource(schema=schema, event_types=frozenset(handlers))
            while await run_once(source, handlers, batch=50):
                handled = True


def decide(seed: Seed, org: uuid.UUID, proposal: Any, status: str, reviewer: uuid.UUID) -> None:
    with seed.conn.cursor() as cur:
        cur.execute("UPDATE inbox.proposal SET status = %s WHERE id = %s", (status, str(proposal)))
    seed.row(
        "inbox.outbox",
        org_id=org,
        aggregate_type="proposal",
        aggregate_id=proposal,
        event_type="proposal.decided",
        payload=json.dumps(
            {"proposal_id": str(proposal), "status": status, "reviewer_id": str(reviewer)}
        ),
    )


def person(seed: Seed, org: uuid.UUID, name: str) -> uuid.UUID:
    return seed.row(
        "org.app_user", org_id=org, external_id=f"kc-{name}", username=name, display_name=name
    )


def product(bank: Bank, expected: int) -> uuid.UUID:
    seed = bank.seed
    owner, steward = person(seed, bank.org, "po"), person(seed, bank.org, "ps")
    row = seed.row(
        "context.data_product",
        org_id=bank.org,
        data_space_id=bank.space,
        code="du_no_td",
        name="Dư nợ tín dụng",
        description="Dư nợ",
        period_grain="month",
        period_from="2024-01-01",
        owner_id=owner,
        steward_id=steward,
        freshness_statement="Hằng ngày",
        scope_entities=json.dumps([]),
        sample_questions=json.dumps(
            [{"text": "Dư nợ tháng 9/2026", "expected": expected} for _ in range(10)]
        ),
        status="draft",
        created_by=bank.user,
        updated_by=bank.user,
    )
    du_no = seed.one(
        "SELECT id FROM context.metric WHERE code = 'DU_NO' AND data_space_id = %s", bank.space
    )
    seed.row(
        "context.data_product_member",
        org_id=bank.org,
        data_product_id=row,
        member_kind="metric",
        member_ref=du_no,
    )
    seed.row(
        "context.data_product_member",
        org_id=bank.org,
        data_product_id=row,
        member_kind="dataset",
        member_ref=bank.loans,
        role="primary",
        sla_kind="max_age",
        sla_max_age="P1D",
        freshness_state="fresh",
    )
    # DF-09: an active product's datasets are under an active contract.
    if not seed.one(
        "SELECT count(*) FROM catalog.dataset_contract WHERE dataset_id = %s", bank.loans
    ):
        seed.row(
            "catalog.dataset_contract",
            org_id=bank.org,
            dataset_id=bank.loans,
            status="active",
        )
    seed.row(
        "context.outbox",
        org_id=bank.org,
        aggregate_type="data_product",
        aggregate_id=row,
        event_type="data_product.submitted",
        payload=json.dumps(
            {
                "data_product_id": str(row),
                "data_space_id": str(bank.space),
                "min_pass_rate": 0.95,
                "min_items": 10,
                "assignee_id": str(owner),
            }
        ),
    )
    return row


@pytest.mark.req("AC-07-13-01")
async def test_a_product_at_the_bar_is_proposed_then_activated_by_its_reviewer(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    pid_product = product(bank, 3000)
    await drain_all()
    status, proposal, eval_set = seed.one(
        "SELECT status, proposal_id, eval_set_id FROM context.data_product WHERE id = %s",
        pid_product,
    )
    assert status == "pending_review" and proposal is not None and eval_set is not None
    assert seed.one("SELECT passed FROM eval.eval_run WHERE trigger_ref = %s", pid_product) == 10
    reviewer = person(seed, bank.org, "rv")
    decide(seed, bank.org, proposal, "accepted", reviewer)
    await drain_all()
    status, activated_by = seed.one(
        "SELECT status, activated_by FROM context.data_product WHERE id = %s", pid_product
    )
    assert (status, activated_by) == ("active", reviewer)


@pytest.mark.parametrize(("switch", "status"), [(False, "pending_review"), (True, "active")])
async def test_a_data_product_its_author_accepted_is_activated_only_when_the_org_allows_it(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    switch: bool,
    status: str,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    pid_product = product(bank, 3000)
    await drain_all()
    proposal = seed.one("SELECT proposal_id FROM context.data_product WHERE id = %s", pid_product)
    seed.conn.cursor().execute(
        "UPDATE org.organization SET allow_self_approval = %s WHERE id = %s",
        (switch, str(bank.org)),
    )
    decide(seed, bank.org, proposal, "accepted", bank.user)  # the author decides
    await drain_all()
    assert seed.one(
        "SELECT status, activated_by FROM context.data_product WHERE id = %s", pid_product
    ) == (status, bank.user if switch else None)


async def test_a_product_below_the_bar_stays_a_draft(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    pid_product = product(bank, 1234)
    await drain_all()
    status, proposal = seed.one(
        "SELECT status, proposal_id FROM context.data_product WHERE id = %s", pid_product
    )
    assert (status, proposal) == ("draft", None)
    assert seed.one("SELECT passed FROM eval.eval_run WHERE trigger_ref = %s", pid_product) == 0


@pytest.mark.req("AC-07-05-01")
async def test_an_approved_authority_ranking_supersedes_the_active_one(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    a, b = uuid.uuid4(), uuid.uuid4()
    old, draft = uuid.uuid4(), uuid.uuid4()
    with seed.conn.cursor() as cur:
        cur.execute(
            "INSERT INTO conflict.source_authority (id, org_id, data_space_id, data_kind, ranking,"
            " status, approved_by, approved_at, created_by) VALUES"
            " (%s, %s, %s, 'balance', %s::uuid[], 'active', %s, now(), %s),"
            " (%s, %s, %s, 'balance', %s::uuid[], 'draft', NULL, NULL, %s)",
            (
                str(old),
                str(bank.org),
                str(bank.space),
                [str(a), str(b)],
                str(bank.user),
                str(bank.user),
                str(draft),
                str(bank.org),
                str(bank.space),
                [str(b), str(a)],
                str(bank.user),
            ),
        )
    seed.row(
        "conflict.outbox",
        org_id=bank.org,
        aggregate_type="source_authority",
        aggregate_id=draft,
        event_type="source_authority.drafted",
        payload=json.dumps(
            {
                "source_authority_id": str(draft),
                "data_space_id": str(bank.space),
                "drafted_by": str(bank.user),
                "active_id": str(old),
            }
        ),
    )
    await drain_all()
    proposal = seed.one("SELECT id FROM inbox.proposal WHERE target_ref = %s", draft)
    decide(seed, bank.org, proposal, "accepted", person(seed, bank.org, "rv"))
    await drain_all()
    assert dict(
        seed.all(
            "SELECT id::text, status FROM conflict.source_authority WHERE data_space_id = %s",
            bank.space,
        )
    ) == {str(old): "superseded", str(draft): "active"}


@pytest.mark.req("AC-05-05-01")
async def test_an_accepted_supersession_ends_the_old_document(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    collection = seed.row(
        "document.collection",
        org_id=bank.org,
        data_space_id=bank.space,
        code="vb",
        name="Văn bản",
        purpose="tra cứu",
        qdrant_collection="doc_x",
        embed_model="bge-m3",
    )

    def doc(no: str, start: str) -> uuid.UUID:
        return seed.row(
            "document.document",
            org_id=bank.org,
            collection_id=collection,
            sha256=uuid.uuid4().hex,
            media="pdf",
            file_name=f"{no}.pdf",
            object_key="k",
            size_bytes=1,
            doc_no=no,
            status="ready",
            effective_from=start,
        )

    old, new = doc("10/QĐ-NH", "2025-01-01"), doc("123/QĐ-NH", "2026-04-01")
    seed.row(
        "document.outbox",
        org_id=bank.org,
        aggregate_type="document",
        aggregate_id=new,
        event_type="document.validity_proposed",
        payload=json.dumps(
            {
                "document_id": str(new),
                "data_space_id": str(bank.space),
                "supersedes_id": str(old),
                "effective_from": "2026-04-01",
                "proposed_by": str(bank.user),
                "detected": True,
                "excerpt": "thay thế Quyết định số 10/QĐ-NH",
            }
        ),
    )
    await drain_all()
    proposal, title, diff = seed.one(
        "SELECT id, title, diff FROM inbox.proposal WHERE target_ref = %s", new
    )
    assert "thay thế" in title and diff["excerpt"]
    decide(seed, bank.org, proposal, "accepted", person(seed, bank.org, "rv"))
    await drain_all()
    assert str(seed.one("SELECT supersedes_id FROM document.document WHERE id = %s", new)) == str(
        old
    )
    assert (
        str(seed.one("SELECT effective_to FROM document.document WHERE id = %s", old))
        == "2026-03-31"
    )


@pytest.mark.req("AC-05-05-03")
async def test_two_documents_replacing_one_open_one_conflict_and_write_nothing_until_answered(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    collection = seed.row(
        "document.collection",
        org_id=bank.org,
        data_space_id=bank.space,
        code="vb",
        name="Văn bản",
        purpose="tra cứu",
        qdrant_collection="doc_x",
        embed_model="bge-m3",
    )

    def doc(no: str, start: str) -> uuid.UUID:
        return seed.row(
            "document.document",
            org_id=bank.org,
            collection_id=collection,
            sha256=uuid.uuid4().hex,
            media="pdf",
            file_name=f"{no}.pdf",
            object_key="k",
            size_bytes=1,
            doc_no=no,
            status="ready",
            effective_from=start,
        )

    def claims(new: uuid.UUID, start: str) -> None:
        seed.row(
            "document.outbox",
            org_id=bank.org,
            aggregate_type="document",
            aggregate_id=new,
            event_type="document.validity_proposed",
            payload=json.dumps(
                {
                    "document_id": str(new),
                    "data_space_id": str(bank.space),
                    "supersedes_id": str(old),
                    "effective_from": start,
                    "proposed_by": str(bank.user),
                    "detected": True,
                    "excerpt": "Quyết định này thay thế Quyết định số 10/QĐ-NH",
                }
            ),
        )

    async def drain() -> None:
        await drain_all()
        for schema, handlers in (
            ("conflict", hitl.HANDLERS),
            ("inbox", resolutions.HANDLERS),
        ):
            source = OutboxTableSource(schema=schema, event_types=frozenset(handlers))
            while await run_once(source, handlers, batch=50):
                pass

    old = doc("10/QĐ-NH", "2025-01-01")
    first, second = doc("123/QĐ-NH", "2026-04-01"), doc("124/QĐ-NH", "2026-05-01")
    claims(first, "2026-04-01")
    await drain()
    assert seed.one("SELECT status FROM inbox.proposal WHERE target_ref = %s", first) == (
        "pending_review"
    )
    # The second claim: no proposal of its own, the first withdrawn, one conflict in the inbox.
    claims(second, "2026-05-01")
    await drain()
    assert seed.one("SELECT status FROM inbox.proposal WHERE target_ref = %s", first) == "withdrawn"
    assert seed.one("SELECT count(*) FROM inbox.proposal WHERE target_ref = %s", second) == 0
    [(conflict_id, request_id)] = seed.all(
        "SELECT id, hitl_request_id FROM conflict.conflict WHERE data_space_id = %s"
        " AND kind = 'validity' AND status = 'open'",
        bank.space,
    )
    kind, options, source = seed.one(  # type: ignore[misc]
        "SELECT kind, options, source_ref FROM inbox.hitl_request WHERE id = %s", request_id
    )
    assert kind == "conflict" and str(source) == str(conflict_id)
    assert [o["id"] for o in options] == [str(second), str(first), "none"]
    assert (
        seed.one("SELECT count(*) FROM conflict.conflict_claim WHERE conflict_id = %s", conflict_id)
        == 2
    )
    # Nothing was written to any document.
    assert (
        seed.all(
            "SELECT id FROM document.document WHERE supersedes_id IS NOT NULL AND collection_id = %s",
            collection,
        )
        == []
    )
    assert seed.one("SELECT effective_to FROM document.document WHERE id = %s", old) is None
    # A third claim while the conflict is open joins it: no proposal of its own (which a person
    # could accept past the conflict), no second conflict, and the request offers it.
    third = doc("125/QĐ-NH", "2026-06-01")
    claims(third, "2026-06-01")
    await drain()
    assert seed.one("SELECT count(*) FROM inbox.proposal WHERE target_ref = %s", third) == 0
    assert (
        seed.one(
            "SELECT count(*) FROM conflict.conflict WHERE data_space_id = %s AND kind = 'validity'",
            bank.space,
        )
        == 1
    )
    assert (
        seed.one("SELECT count(*) FROM conflict.conflict_claim WHERE conflict_id = %s", conflict_id)
        == 3
    )
    options, title = seed.one(  # type: ignore[misc]
        "SELECT options, title FROM inbox.hitl_request WHERE id = %s", request_id
    )
    assert [o["id"] for o in options] == [str(second), str(first), str(third), "none"]
    assert title.startswith("3 văn bản")
    # Delivered again, it is not added twice.
    claims(third, "2026-06-01")
    await drain()
    assert (
        seed.one("SELECT count(*) FROM conflict.conflict_claim WHERE conflict_id = %s", conflict_id)
        == 3
    )
    # The steward picks the second: it alone replaces the old document.
    steward = person(seed, bank.org, "steward")
    seed.row(
        "inbox.outbox",
        org_id=bank.org,
        aggregate_type="hitl_request",
        aggregate_id=request_id,
        event_type="hitl.resolved",
        payload=json.dumps(
            {
                "hitl_request_id": str(request_id),
                "kind": "conflict",
                "status": "answered",
                "decision": "answer",
                "option": str(second),
                "source_service": "document",
                "source_ref": str(conflict_id),
                "resolved_by": str(steward),
            }
        ),
    )
    await drain()
    assert str(seed.one("SELECT supersedes_id FROM document.document WHERE id = %s", second)) == (
        str(old)
    )
    assert seed.one("SELECT supersedes_id FROM document.document WHERE id = %s", first) is None
    assert seed.one("SELECT supersedes_id FROM document.document WHERE id = %s", third) is None
    assert str(seed.one("SELECT effective_to FROM document.document WHERE id = %s", old)) == (
        "2026-04-30"
    )
    status, outcome, chosen = seed.one(  # type: ignore[misc]
        "SELECT c.status, c.outcome, cl.source_ref FROM conflict.conflict c"
        " JOIN conflict.claim cl ON cl.id = c.chosen_claim_id WHERE c.id = %s",
        conflict_id,
    )
    assert (status, outcome, str(chosen)) == ("resolved", "resolved_by_human", str(second))


@pytest.mark.req("DF-09")
async def test_a_product_whose_dataset_has_no_active_contract_stays_pending(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    pid_product = product(bank, 3000)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE catalog.dataset_contract SET status = 'draft' WHERE dataset_id = %s",
            (str(bank.loans),),
        )
    await drain_all()
    proposal = seed.one("SELECT proposal_id FROM context.data_product WHERE id = %s", pid_product)
    decide(seed, bank.org, proposal, "accepted", person(seed, bank.org, "rv"))
    await drain_all()
    assert (
        seed.one("SELECT status FROM context.data_product WHERE id = %s", pid_product)
        == "pending_review"
    )


@pytest.mark.req("AC-07-05-03")
async def test_a_ranking_over_a_source_a_filed_report_read_waits_for_the_controller(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    source = seed.one(
        "SELECT id FROM catalog.source WHERE data_space_id = %s AND name = 'Kho tín dụng'",
        bank.space,
    )
    # September 2026 was filed, its figures read from that source.
    close = seed.row(
        "period.period_close",
        org_id=bank.org,
        data_space_id=bank.space,
        period_label="2026-09",
        business_date="2026-09-30",
        status="filed",
        snapshot_hash="ab" * 32,
        closed_at="2026-10-05T00:00:00Z",
    )
    seed.row(
        "query.query_run",
        org_id=bank.org,
        data_space_id=bank.space,
        caller_kind="period",
        caller_id=close,
        principal_id=bank.user,
        source_id=source,
        period_close_id=close,
        route="live",
        sql_generated="SELECT 1",
        sql_executed="SELECT 1",
        status="succeeded",
    )

    def drafted(ranking: list[uuid.UUID], kind: str) -> uuid.UUID:
        draft = seed.row(
            "conflict.source_authority",
            org_id=bank.org,
            data_space_id=bank.space,
            data_kind=kind,
            ranking=ranking,
            status="draft",
            created_by=bank.user,
        )
        seed.row(
            "conflict.outbox",
            org_id=bank.org,
            aggregate_type="source_authority",
            aggregate_id=draft,
            event_type="source_authority.drafted",
            payload=json.dumps(
                {
                    "source_authority_id": str(draft),
                    "data_space_id": str(bank.space),
                    "drafted_by": str(bank.user),
                }
            ),
        )
        return draft

    filed = drafted([source, uuid.uuid4()], "balance")
    other = drafted([uuid.uuid4(), uuid.uuid4()], "số khách")
    await drain_all()
    needs, second, used = seed.one(  # type: ignore[misc]
        "SELECT requires_compliance, evidence->0->>'second_step', diff->>'used_in_filed_report'"
        " FROM inbox.proposal WHERE target_ref = %s",
        filed,
    )
    assert (needs, second, used) == (True, "compliance", "true")
    # A ranking over sources no filed figure came from needs one reviewer as before.
    assert (
        seed.one("SELECT requires_compliance FROM inbox.proposal WHERE target_ref = %s", other)
        is False
    )
    # Until the inbox's chain ends (the controller's acceptance), the ranking is not in force.
    assert seed.one("SELECT status FROM conflict.source_authority WHERE id = %s", filed) == (
        "draft"
    )
    # A ranking that drops that source, replacing one that had it, waits for the controller too.
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE conflict.source_authority SET status = 'active', approved_by = %s,"
            " approved_at = now() WHERE id = %s",
            (str(bank.user), str(filed)),
        )
    dropped = drafted([uuid.uuid4()], "balance")
    await drain_all()
    assert (
        seed.one("SELECT requires_compliance FROM inbox.proposal WHERE target_ref = %s", dropped)
        is True
    )
