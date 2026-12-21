"""The persist node: the answer, its figures and receipt stored."""

from __future__ import annotations

import datetime
import logging
from typing import Any

from sqlalchemy import func

from libs.contracts.v1 import trust as answer_trust
from libs.contracts.v1.errors import NEXT_ACTION, ErrorCode, Refusal
from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import qa
from services.worker_agent import (
    product_scope,
    receipts,
    turn_trace,
)
from services.worker_agent.agentic import glossary as space_glossary
from services.worker_agent.agentic import (
    operator_view,
    stream_contract,
)
from services.worker_agent.agentic import plan as p
from services.worker_agent.agentic.turn.figures import (
    _consensus,
    _figures,
    _record_conflict,
    _scope_noted,
    _text,
)
from services.worker_agent.agentic.turn.grounding import _grounded, _read_nothing
from services.worker_agent.agentic.turn.state import (
    AGENT_NAME,
    MODEL_DOWN,
    ROLE,
    State,
    _open,
    _plan_row,
)
from services.worker_agent.answer.verification import verify as verify_answer
from services.worker_agent.progress import publish

logger = logging.getLogger(__name__)


async def persist(s: State) -> None:
    assert s.ctx is not None
    ctx = s.ctx
    datasets = {
        ds.id: {
            "title": ds.title,
            "tool": ds.tool,
            "trust": ds.trust,
            "query_run_ids": ds.query_run_ids,
            "metric": (ds.reading or {}).get("metric"),
            # How it was read, for the next question of the conversation (F4: "Còn năm 2012?").
            "reading": {
                k: (ds.reading or {}).get(k)
                for k in ("metric", "metric_name", "period", "group_by", "filters")
            }
            if ds.reading
            else None,
        }
        for ds in ctx.ws.datasets.values()
    }
    plan_steps = {
        "engine": "agentic",
        "path": "agentic" if not s.deep else "agentic_deep",
        "goal": s.plan.goal if s.plan else "",
        "thought": s.plan.thought if s.plan else "",
        "steps": p.view(s.plan) if s.plan else [],
        "datasets": datasets,
        # OP-8: steward/analyst view without raw rows.
        "operator": operator_view.build(
            plan=s.plan,
            replans=s.replans,
            gate_retries=s.gate_retries,
            clarify=s.clarify is not None,
            cancelled=s.cancelled,
            dataset_trusts={ds.id: ds.trust for ds in ctx.ws.datasets.values() if ds.trust},
            audience=s.audience,
            stopped=s.budget.stopped if s.budget is not None else None,
        ),
    }
    refusal: dict[str, str] | None = None
    if s.cancelled:
        turn_trace.cancelled()
        await publish(str(s.question_id), "cancelled", {"question_id": str(s.question_id)})
        kind, status, text = "refusal", "failed", "Đã dừng lượt phân tích theo yêu cầu của bạn."
        refusal = {"code": "CANCELLED", "next_action": "retry"}
        s.composition = []
    elif s.clarify is not None:
        kind, status = "clarification", "clarifying"
        text = s.clarify.question
        s.composition = [
            {"type": "markdown", "id": "b1", "composed": True, "content": s.clarify.question},
            *(
                [{"type": "follow_ups", "id": "b2", "composed": True, "items": s.clarify.options}]
                if s.clarify.options
                else []
            ),
        ]
        await turn_trace.record_step(
            "ask_user", target=text[:160], detail={"question": text, "options": s.clarify.options}
        )
    elif s.refused is not None and not s.composition:
        kind, text = "refusal", s.refused
        status = "failed" if s.failed_turn else "refused"
        refused_as = s.refusal_code or ErrorCode.NO_DATA_FOR_PERIOD
        refusal = {"code": refused_as.value, "next_action": NEXT_ACTION[refused_as].value}
    elif _read_nothing(s):
        # Every reading came back empty and the answer holds no figure: it says there is no data
        # ("… năm 2013 không khả dụng"), which is a refusal with its reason, not a data answer
        # (the budget scenario ends in 2011; 18/11).
        kind, status, text = "refusal", "refused", _text(s) or "Không có dữ liệu cho câu hỏi này."
        refusal = {"code": "NO_DATA_FOR_PERIOD", "next_action": "rephrase"}
    elif not _grounded(s):
        # An answer with no figure, no cited passage and no read of the space itself stands on
        # nothing (the model went away mid-turn and the replan with it): a refusal, never an
        # "answered" turn of words alone.
        ungrounded = ErrorCode.TOOL_UNAVAILABLE if s.model_lost else ErrorCode.INSUFFICIENT_EVIDENCE
        kind, status = "refusal", "failed" if s.model_lost else "refused"
        text = MODEL_DOWN if s.model_lost else Refusal.of(ungrounded).message
        refusal = {"code": ungrounded.value, "next_action": NEXT_ACTION[ungrounded].value}
        s.composition = []
        await turn_trace.record_step(
            "refuse", target=text[:160], detail={"ungrounded": True, "code": ungrounded.value}
        )
    else:
        kind = "data" if ctx.ws.datasets else ("document" if ctx.ws.citations else "data")
        status, text = "answered", _text(s)
    figures = _figures(s)
    follow_ups: list[str] = next(
        (blk["items"] for blk in s.composition if blk["type"] == "follow_ups"), []
    )
    chart = next((blk["spec"] for blk in s.composition if blk["type"] == "chart"), None)
    answer_id = uuid7()
    # AE-05: an answer with figures is sealed in a receipt, each figure from its query run.
    runs = (
        await receipts.runs_of(ctx.org_id, ctx.user_id, figures)
        if kind in ("data", "mixed") and figures
        else {}
    )
    # BR-175 (UC-07-13): in or out of a data product of the Data Space; an answer whose figures
    # cannot be sealed cannot be in scope, its receipt being what the product commits to.
    scope = (
        await product_scope.classify(ctx.org_id, ctx.space_id, figures)
        if kind in ("data", "mixed") and figures
        else product_scope.Scope()
    )
    if scope.scope == "in_scope" and len(receipts.query_figures(figures, runs)) < len(
        {str(f.get("key")) for f in figures if f.get("value") is not None}
    ):
        # A figure the receipt cannot replay is not committed to: out of the product.
        scope = product_scope.Scope("out_of_scope", note=product_scope.OUTSIDE)
    if scope.note:
        _scope_noted(s, figures, scope.note)
    async with scoped_session(ROLE, ctx.org_id, ctx.user_id) as session:
        question = await session.get(qa.Question, s.question_id, with_for_update=True)
        if not _open(question, s.edited_plan_id):
            return
        assert question is not None
        plan_id = await _plan_row(
            session,
            org_id=ctx.org_id,
            question_id=s.question_id,
            edited_plan_id=s.edited_plan_id,
            steps=plan_steps,
            chips=space_glossary.readings(s.ctx.question, s.glossary),
        )
        await session.flush()
        number_check: dict[str, Any] = {
            "numbers_total": s.numbers + len(figures),
            "traced": s.numbers + len(figures),
            "untraceable_draft": s.dropped_sentences,
            "regenerated": 0,
            "sentences_dropped": s.dropped_sentences,
            "causes_dropped": s.dropped_causes,
            "claims_dropped": s.unbacked,
            "untraceable_final": 0,
        }
        if refusal is not None:
            number_check = {"refusal": refusal}
        code, envelope = answer_trust.trust(
            "agentic",
            kind,
            figures=figures,
            blocks=[blk for blk in s.composition if isinstance(blk, dict)],
            cited=bool(ctx.ws.citations),
            stopped=s.budget.stopped if s.budget is not None else None,
            ceiling=answer_trust.TrustCode.EXPLORATORY if s.signals.quality_warned else None,
            why=s.signals.quality_warned,
            reconciliation=s.reconciliation.note() if s.reconciliation is not None else None,
        )
        session.add(
            qa.Answer(
                id=answer_id,
                org_id=ctx.org_id,
                question_id=s.question_id,
                plan_id=plan_id,
                kind=kind,
                text=text,
                figures=figures,
                chart_spec=chart,
                citations=ctx.ws.citations,
                follow_ups=follow_ups,
                blocks=s.composition,
                trust_code=code.value,
                envelope=envelope,
                number_check=verify_answer(
                    kind,
                    number_check,
                    figures=figures,
                    citations=ctx.ws.citations,
                    consensus=_consensus(s),
                )
                if kind not in ("refusal",)
                else number_check,
                agent_name=AGENT_NAME,
                latency_ms=int(
                    (datetime.datetime.now(datetime.UTC) - s.started).total_seconds() * 1000
                ),
                product_scope=scope.scope,
                data_product_id=scope.product.id if scope.product else None,
            )
        )
        sealed = receipts.query_figures(figures, runs)
        if sealed:
            await session.flush()
            await receipts.seal(
                session,
                receipts.Receipt(
                    org_id=ctx.org_id,
                    answer_id=answer_id,
                    question_id=s.question_id,
                    plan_id=plan_id,
                    engine="agentic",
                    trust_code=code.value,
                    compiler_version=receipts.NO_COMPILER,
                    runtime_version=receipts.RUNTIME_VERSION,
                    knowledge_mode=question.knowledge_mode,
                    knowledge_at=question.knowledge_at,
                    models=turn_trace.models_called(),
                    product=scope.product,
                    business_condition_version_ids=sorted(ctx.ws.business_condition_version_ids),
                ),
                sealed,
            )
        question.status = status
        if status == "answered":
            question.answered_at = func.now()
    await _record_conflict(s, ctx, answer_id)
    s.answered = status == "answered"
    trusts = sorted(
        {
            str(blk.get("trust_label") or blk.get("trust") or "")
            for blk in s.composition
            if isinstance(blk, dict)
        }
        - {""}
    )
    payload = stream_contract.final_payload(
        question_id=str(s.question_id),
        answer_id=str(answer_id),
        kind=kind,
        status=status,
        headline=s.headline,
        text=text,
        blocks=list(s.composition),
        trust_summary=" · ".join(trusts) if trusts else None,
    )
    payload["trust_code"] = code.value
    event = {"clarification": "clarification", "refusal": "answer"}.get(kind, "answer")
    await publish(str(s.question_id), event, payload)
    await publish(str(s.question_id), "done", {**payload, "status": status})
