"""A workspace's question tile (UC-02-02): one metric, read through the semantic layer.

The single-metric answer path: the rules place the metric (the model only when they place none),
the compiler writes its SQL and the executor runs it with the asker's rights, recorded as a tile
run. The figures go back to tiles.py, which keeps their query runs and no value.
"""

from __future__ import annotations

import datetime
import uuid
from typing import Any

from libs import clock
from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import catalog
from libs.sql_guard import SqlRejected, dialect_of
from services.worker_agent.answer.narrate import figures_of, text_of
from services.worker_agent.llm import ModelUnavailable
from services.worker_agent.query.executor import CallerKind, run_query
from services.worker_agent.questions import QUERYABLE, gateway, secrets
from services.worker_agent.semantic import compiler as c
from services.worker_agent.semantic.loader import load
from services.worker_agent.understand import llm_reader
from services.worker_agent.understand.packs.base import iso_answer
from services.worker_agent.understand.resolver import understand


async def answer(
    question: dict[str, Any],
    *,
    caller_kind: CallerKind,
    caller_id: uuid.UUID,
) -> tuple[str, dict[str, Any]]:
    """("answer", {text, figures, metric_version_id, dataset_ids}) or ("error", {code, message})."""
    if not question.get("data_space_id"):
        return "error", {
            "code": "data_space_required",
            "message": "Câu hỏi cần chọn Data Space để biết chỉ số nào được dùng.",
        }
    org_id = uuid.UUID(str(question["org_id"]))
    owner_id = uuid.UUID(str(question["owner_id"]))
    space_id = uuid.UUID(str(question["data_space_id"]))
    text = str(question.get("text") or "")

    async with scoped_session("svc_qa", org_id, owner_id) as session:
        today = (
            datetime.date.fromisoformat(str(question["as_of"]))
            if question.get("as_of")
            else clock.today(await clock.space_zone(session, space_id))
        )
        layer = await load(session, space_id)
        u = understand(text, layer.vocabulary, today=today)
        model = gateway()
        if u.decision == "unknown" and model is not None:
            try:
                read = await llm_reader.read(text, layer.vocabulary, model, today=today)
            except ModelUnavailable:
                return "error", {"code": "model_unavailable", "message": "Mô hình nội bộ đang bận."}
            if read is not None:
                u = read[0]
        if u.decision == "clarify":
            names = "; ".join(m.name for m in u.options)
            return "answer", {
                "text": f"Câu hỏi khớp với nhiều chỉ số: {names}. Hãy hỏi lại với tên chỉ số.",
                "figures": [],
            }
        if u.decision != "proceed" or u.metric is None:
            return "error", {
                "code": "UNRESOLVED_ENTITY",
                "message": "Chưa nhận ra chỉ số nào trong câu hỏi.",
            }
        version = layer.versions[u.metric.metric_id]
        # A workspace's period parameter (UC-02-01 step 4) takes the place of the question's own.
        period = (
            iso_answer(str(question["period"])) if question.get("period") else None
        ) or u.period
        try:
            compiled = c.compile_metric(
                c.Request(
                    version,
                    group_by=u.group_by,
                    filters=u.filters,
                    period=c.Period(period.start, period.end) if period else None,
                ),
                layer.layer,
                dialect=dialect_of("postgresql"),
            )
        except (c.CompileError, SqlRejected) as exc:
            return "error", {"code": getattr(exc, "code", "CONTRACT_MISMATCH"), "message": str(exc)}
        dataset = layer.datasets[compiled.dataset_ids[0]]
        source = await session.get(catalog.Source, dataset.source_id)
        dimension_names = {d.code: d.name for d in layer.vocabulary.dimensions}
    if (
        source is None
        or source.mode != "federated"
        or source.status not in QUERYABLE
        or source.kind != "postgresql"
    ):
        return "error", {
            "code": "TOOL_UNAVAILABLE",
            "message": "Bảng của chỉ số này chưa được phép truy vấn tại chỗ.",
        }

    outcome = await run_query(
        org_id=org_id,
        data_space_id=space_id,
        principal_id=owner_id,
        caller_kind=caller_kind,
        caller_id=caller_id,
        source=source,
        sql=compiled.sql,
        secrets=secrets(),
        metric_version_ids=[compiled.metric_version_id],
    )
    if not outcome.ok:
        return "error", {
            "code": "TOOL_UNAVAILABLE",
            "message": f"Chưa truy vấn được nguồn {source.name}.",
        }
    if not outcome.rows:
        return "error", {"code": "NO_DATA_FOR_PERIOD", "message": "Không có số liệu cho kỳ này."}
    figures = figures_of(
        [col["name"] for col in outcome.columns],
        outcome.rows,
        metric_name=u.metric.name,
        unit=version.unit,
        decimals=version.decimals,
        dimension_names=dimension_names,
        period_label=period.label if period else None,
    )
    body = text_of(
        figures,
        metric_name=u.metric.name,
        group_by_names=[dimension_names.get(g, g) for g in u.group_by],
        period_label=period.label if period else None,
        filters_label=", ".join(ch.label for ch in u.chips if ch.kind == "filter") or None,
        latest_note=None if period else "Không nêu kỳ: số liệu là dữ liệu mới nhất có trong nguồn.",
        truncated=outcome.truncated,
    )
    return "answer", {
        "text": body,
        "figures": [
            {
                "key": f.key,
                "label": f.label,
                "value": format(f.value, "f") if f.value is not None else None,
                "unit": f.unit,
                "query_run_id": str(outcome.query_run_id),
            }
            for f in figures
        ],
        # What the figures were read on, by id only (a workspace tile records them, UC-02-02).
        "metric_version_id": str(version.id),
        "dataset_ids": [str(d) for d in compiled.dataset_ids],
    }
