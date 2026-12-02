"""An edited plan (UC-01-03, PATCH /v1/questions/{id}/plan): the person corrected the chips and the
question is answered again by the agent, from those chips.

The chips are the planner's binding instruction: the metric, the cuts, the filters, the period, the
comparison, the grain and the analysis as the person set them. The planner is told them, and the
code holds the turn to them: a plan with no query_metric step is invalid (plan check), and a
query_metric whose arguments differ from the chips fails as wrong arguments, so the executor
writes them again (the tool's own argument checks then apply as for any question). A chip the Data
Space cannot read (a metric or a cut it does not have, a period not ISO, a kind the agent does not
apply) refuses the edit with what it names, rather than answering a reading nobody asked for.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from services.worker_agent.semantic.loader import SpaceLayer
from services.worker_agent.understand.packs.base import iso_answer

QUERY_TOOL = "query_metric"
COMPARE_TO = frozenset({"previous_period", "same_period_last_year"})
GRAINS = frozenset({"day", "week", "month", "quarter", "year"})
ANALYSES = frozenset({"share_of_total", "running_total"})


@dataclass(frozen=True)
class EditedPlan:
    plan_id: uuid.UUID
    chips: list[dict[str, Any]]
    metric: str
    group_by: tuple[str, ...] = ()
    filters: dict[str, tuple[str, ...]] = field(default_factory=dict)
    period: tuple[Any, Any] | None = None
    period_text: str | None = None
    compare_to: str | None = None
    grain: str | None = None
    analysis: str | None = None

    def instruction(self) -> str:
        """What the planner is told: the arguments its query_metric step must carry."""
        args: dict[str, Any] = {"metric": self.metric, "group_by": list(self.group_by)}
        if self.filters:
            args["filters"] = {k: list(v) for k, v in self.filters.items()}
        if self.period_text:
            args["period"] = self.period_text
        for key in ("compare_to", "grain", "analysis"):
            if getattr(self, key):
                args[key] = getattr(self, key)
        said = ", ".join(f"{k}={v}" for k, v in args.items())
        return (
            "Người hỏi đã sửa kế hoạch: trả lời đúng theo các chip này, không hỏi lại, không đổi"
            f" chỉ số, chiều, bộ lọc hay kỳ. Kế hoạch phải có bước query_metric với: {said}."
        )

    def holds(self, args: Any) -> str | None:
        """Why a query_metric step's arguments break the edit; None when they keep to it."""
        wrong = []
        if args.metric != self.metric:
            wrong.append(f"metric phải là {self.metric}")
        if set(args.group_by) != set(self.group_by):
            wrong.append(f"group_by phải là {list(self.group_by)}")
        filters = {k: set(v) for k, v in (args.filters or {}).items() if v}
        if filters != {k: set(v) for k, v in self.filters.items()}:
            wrong.append(f"filters phải là { {k: list(v) for k, v in self.filters.items()} }")
        read = iso_answer(args.period) if args.period else None
        if (None if read is None else (read.start, read.end)) != self.period:
            wrong.append(f"period phải là {self.period_text}")
        for key in ("compare_to", "grain", "analysis"):
            if getattr(args, key) != getattr(self, key):
                wrong.append(f"{key} phải là {getattr(self, key)}")
        if not wrong:
            return None
        return "người hỏi đã sửa kế hoạch: " + "; ".join(wrong)


class Unreadable(ValueError):
    """A chip the Data Space cannot read, said as the refusal."""


def read(plan_id: uuid.UUID, chips: list[dict[str, Any]], layer: SpaceLayer) -> EditedPlan:
    """The chips as the arguments of the one reading they ask for. Raises Unreadable."""
    metrics = {m.code for m in layer.vocabulary.metrics}
    dims = {d.code for d in layer.vocabulary.dimensions}
    metric: str | None = None
    group_by: list[str] = []
    filters: dict[str, list[str]] = {}
    period = period_text = compare_to = grain = analysis = None
    for chip in chips:
        kind, value = str(chip.get("kind", "")), str(chip.get("value", ""))
        if kind == "metric":
            if value not in metrics or metric is not None:
                raise Unreadable(f"chỉ số {value}")
            metric = value
        elif kind == "dimension":
            if value not in dims:
                raise Unreadable(f"chiều {value}")
            group_by.append(value)
        elif kind == "filter":
            dim, _, member = value.partition("=")
            if dim not in dims or not member:
                raise Unreadable(f"bộ lọc {value}")
            filters.setdefault(dim, []).append(member)
        elif kind == "period":
            found = iso_answer(value)
            if found is None:
                raise Unreadable(f"kỳ {value}")
            period, period_text = (found.start, found.end), value
        elif kind == "compare" and value in COMPARE_TO:
            compare_to = value
        elif kind == "grain" and value in GRAINS:
            grain = value
        elif kind == "analysis" and value in ANALYSES:
            analysis = value
        else:
            raise Unreadable(str(chip.get("label") or f"{kind} {value}"))
    if metric is None:
        raise Unreadable("kế hoạch không nêu chỉ số nào")
    return EditedPlan(
        plan_id=plan_id,
        chips=chips,
        metric=metric,
        group_by=tuple(group_by),
        filters={k: tuple(v) for k, v in filters.items()},
        period=period,
        period_text=period_text,
        compare_to=compare_to,
        grain=grain,
        analysis=analysis,
    )
