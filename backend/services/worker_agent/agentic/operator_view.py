"""Operator observability for one Ask turn (OP-8).

Steward/analyst L3 view: plan DAG, which steps failed, whether we replanned,
trust labels on datasets used — without raw row PII. Stored on qa.plan.steps["operator"] so
GET /v1/questions/{id} (plan) answers "bước nào fail, vì sao, đã replan chưa" without pod logs.
"""

from __future__ import annotations

from typing import Any

from services.worker_agent.agentic import plan as p


def build(
    *,
    plan: p.Plan | None,
    replans: int = 0,
    gate_retries: int = 0,
    clarify: bool = False,
    cancelled: bool = False,
    dataset_trusts: dict[str, str] | None = None,
    audience: str = "analyst",
    stopped: str | None = None,
) -> dict[str, Any]:
    steps = p.view(plan) if plan else []
    failed = [s for s in steps if s.get("status") == "failed"]
    skipped = [s for s in steps if s.get("status") == "skipped"]
    trusts = sorted({t for t in (dataset_trusts or {}).values() if t})
    why = _why(
        failed=failed,
        replans=replans,
        clarify=clarify,
        cancelled=cancelled,
        stopped=stopped,
    )
    return {
        "goal": plan.goal if plan else "",
        "mode": plan.mode if plan else None,
        "dag": steps,
        "failed_step_ids": [s["id"] for s in failed],
        "skipped_step_ids": [s["id"] for s in skipped],
        "replans": replans,
        "gate_retries": gate_retries,
        "clarify": clarify,
        "cancelled": cancelled,
        "trusts": trusts,
        "audience": audience,
        # AE-02: the budget the turn ran out of (budget_tokens, budget_duration, budget_steps).
        "stopped": stopped,
        "why": why,
    }


def _why(
    *,
    failed: list[dict[str, Any]],
    replans: int,
    clarify: bool,
    cancelled: bool,
    stopped: str | None = None,
) -> str:
    if cancelled:
        return "Người hỏi đã dừng lượt."
    if stopped is not None:
        spent = {
            "budget_tokens": "số token",
            "budget_duration": "thời gian",
            "budget_steps": "số bước",
        }.get(stopped, stopped)
        return f"Dừng sớm vì hết ngân sách {spent} của lượt; trả lời từ những gì đã có."
    if clarify:
        return "Đang chờ làm rõ từ người hỏi."
    if failed:
        ids = ", ".join(s["id"] for s in failed)
        extra = f"; đã replan {replans} lần" if replans else ""
        return f"Có bước lỗi ({ids}){extra}."
    if replans:
        return f"Hoàn tất sau {replans} lần điều chỉnh kế hoạch."
    return "Hoàn tất theo kế hoạch."
