"""The planner's prompt and the call that returns a plan."""

from __future__ import annotations

import json
import logging
import re

from services.worker_agent.agentic import (
    corpus,
    deep_skill,
    memory,
    prompts,
    specialists,
)
from services.worker_agent.agentic import data_elements as space_data_elements
from services.worker_agent.agentic import glossary as space_glossary
from services.worker_agent.agentic import notes as space_notes
from services.worker_agent.agentic import plan as p
from services.worker_agent.agentic.tools import TOOLS, ToolContext
from services.worker_agent.agentic.turn.prepare import _validated
from services.worker_agent.agentic.turn.state import State
from services.worker_agent.data_scope import DataScope
from services.worker_agent.model_profile import grown
from services.worker_agent.understand import analyst
from services.worker_agent.understand.text import norm
from services.worker_agent.understand.value_retrieval import sem_value_retrieval

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------- plan


def _catalog(s: State) -> str:
    """Each metric with what a planner needs to read it right (AGC-09): unit, how it adds up over
    time, what it may be cut by, and the steward's description, which holds rules the code does
    not ("chỉ có nghĩa khi tách theo tài khoản")."""
    assert s.ctx is not None
    layer = s.ctx.layer
    drafts = getattr(s.ctx, "uncertified", {})
    # A draft query_metric admitted earlier in the turn is in the layer now: listed once, below.
    visible = {k: v for k, v in analyst._visible(layer).items() if k not in drafts}
    names = {d.dimension_id: d.code for d in layer.vocabulary.dimensions if not d.is_time}
    lines = []
    for code, m in list(visible.items())[:60]:
        version = layer.versions[m.metric_id]
        row = layer.version_rows.get(m.metric_id)
        about = " ".join(str(getattr(row, "description", "") or "").split())[
            : grown(CATALOG_ABOUT, up_to=2_000)
        ]
        cuts = sorted(names[i] for i in version.allowed_dimension_ids if i in names)
        parts = [f"{code}: {m.name}"]
        if version.unit:
            parts.append(f"đơn vị {version.unit}")
        parts.append(_PERIOD_WORDS.get(version.period_semantics, version.period_semantics))
        if cuts:
            parts.append("chia theo " + ", ".join(cuts))
        if about:
            parts.append(about)
        lines.append(" | ".join(parts))
    for code, f in list(drafts.items())[:40]:
        # Drafts and bare measures (S1): read by query_metric on the layer's definition, and
        # labelled exploratory, never as a certified figure.
        draft = f.version
        cuts = sorted(names[i] for i in draft.allowed_dimension_ids if i in names)
        kind = "chỉ số nháp" if f.kind == "draft" else "measure"
        parts = [f"{code}: {f.entry.name} (chưa chứng nhận, {kind})"]
        if draft.unit:
            parts.append(f"đơn vị {draft.unit}")
        parts.append(_PERIOD_WORDS.get(draft.period_semantics, draft.period_semantics))
        if cuts:
            parts.append("chia theo " + ", ".join(cuts))
        lines.append(" | ".join(parts))
    dims = [
        f"{d.code}: {d.name}{' (thời gian)' if d.is_time else ''}"
        for d in s.ctx.layer.vocabulary.dimensions[:60]
    ]
    return "Chỉ số:\n" + ("\n".join(lines) or "(không có)") + "\nChiều:\n" + "\n".join(dims)


# A period label in a coverage text: '2013', '2013-Q4', '2013-11', '2013-07-01'.
_PERIOD_LABEL = re.compile(r"\b\d{4}(?:-Q[1-4]|-\d{2}(?:-\d{2})?)?\b")
# How long a metric's description may be in the planner's catalogue.
CATALOG_ABOUT = 200
_PERIOD_WORDS = {
    "sum_over_period": "cộng dồn trong kỳ",
    "end_of_period": "số cuối kỳ, không cộng các kỳ",
    "average_over_period": "trung bình trong kỳ",
}


def tool_cards(scope: DataScope | None) -> str:
    """The tools the turn may use, as the planner and the reviewer read them."""
    return "\n".join(t.card() for t in TOOLS.values() if scope is None or scope.admits_tool(t.name))


def _planner_corpus(s: State) -> corpus.CorpusBrief:
    """The brief on the context, or an empty one when prepare did not store one."""
    brief = None if s.ctx is None else s.ctx.corpus
    if brief is None:
        return corpus.CorpusBrief(
            tables=(),
            joins=(),
            metrics=(),
            dimensions=(),
            documents=(),
            pages=(),
        )
    return brief


def _planner_system(s: State) -> str:
    base = (
        prompts.PLANNER.replace("{tools}", tool_cards(getattr(s.ctx, "scope", None)))
        .replace("{specialists}", specialists.planner_cards(getattr(s.ctx, "scope", None)))
        .replace("{catalog}", _catalog(s))
    )
    block = f"\n<space>\n{_space(s)}\n</space>"
    if s.verified:
        listed = "\n".join(f"{i}: {q}" for i, q in s.verified)
        block += f"\n<verified_queries>\n{listed}\n</verified_queries>"
    block += (
        f"\n<corpus>\n{corpus.render_corpus(_planner_corpus(s), with_catalog=False)}\n</corpus>"
    )
    base = base.replace("</catalog>", "</catalog>" + block, 1)
    return deep_skill.inject(base, active=s.deep)


# How much of the space's description the planner reads.
SPACE_ABOUT = 600


def _space(s: State) -> str:
    """The Data Space as its owner describes it: every question is planned knowing what it is."""
    name = s.space_name or "(không tên)"
    about = s.space_about[: grown(SPACE_ABOUT, up_to=6_000)] or "(chưa có mô tả)"
    return f"Tên: {name}\nMô tả: {about}"


def _situation(s: State) -> str:
    assert s.ctx is not None
    parts = [f"Hôm nay: {s.ctx.today.isoformat()}"]
    if s.history:
        parts.append(f"<conversation>\n{s.history}\n</conversation>")
    if s.slots:
        # AE-11: what the conversation settled, so "đó", "con số này" and a bare period resolve.
        parts.append(f"<slots>\n{s.slots}\n</slots>")
    if s.memories:
        parts.append(memory.render(s.memories))
    if s.business_notes:
        parts.append(space_notes.render(s.business_notes))
    if s.glossary:
        parts.append(space_glossary.render(s.ctx.question, s.glossary))
    if s.data_elements:
        parts.append(space_data_elements.render(s.ctx.question, s.data_elements))
    parts.append(f"<question>\n{s.ctx.question}\n</question>")
    knowing = _knowledge_mode(s.ctx)
    if knowing:
        parts.append(knowing)
    hint = _members_hint(s)
    if hint:
        parts.append(hint)
    if s.edited is not None:
        parts.append(f"<edited_plan>\n{s.edited.instruction()}\n</edited_plan>")
    if s.coverage:
        parts.append(f"<coverage>\n{s.coverage}\n</coverage>")
    if s.ctx.period is not None:
        p_ = s.ctx.period
        parts.append(
            f"Gợi ý: câu hỏi có vẻ nêu kỳ {p_.label} = period "
            f'"{p_.start.isoformat()}/{p_.end.isoformat()}" của query_metric (kiểm lại với câu'
            " hỏi và hội thoại). Kỳ không phải giá trị để search_values."
        )
    return "\n\n".join(parts)


def _knowledge_mode(ctx: ToolContext) -> str:
    """How the question reads the data, when not as it is now, and the tools that cannot read it so
    (C4): they are refused when run, so the plan is told before it names them."""
    mode = getattr(ctx, "knowledge_mode", "latest") or "latest"
    if mode == "latest":
        return ""
    refused = ", ".join(sorted(n for n, t in TOOLS.items() if mode not in t.knowledge_modes))
    if mode == "period_close":
        said = (
            "Câu hỏi hỏi theo số đã nộp của kỳ chốt: query_metric đọc số đã nộp (chỉ số, period là"
            " kỳ đã chốt, các chiều đã nộp; không lọc, không grain, không so kỳ). Kỳ chưa chốt"
            " hoặc chỉ số chưa nộp thì nói như vậy, không thay bằng số trên dữ liệu hiện tại."
        )
    else:
        at = ctx.knowledge_at.isoformat() if ctx.knowledge_at else "mốc đã chọn"
        said = (
            f"Câu hỏi hỏi theo dữ liệu như đã biết tại {at}: chỉ đọc các dòng ghi nhận trước mốc"
            " đó."
        )
    return f"<knowledge_mode>\n{said} Không dùng được: {refused}.\n</knowledge_mode>"


def _progress(s: State) -> str:
    """The plan as walked so far and every dataset, for the replanner, reviewer and executor."""
    assert s.ctx is not None and s.plan is not None
    steps = [
        {
            "id": st.id,
            "tool": st.tool,
            "instruction": st.instruction,
            "status": st.status,
            "datasets": st.datasets,
            "observation": st.observation[:1200],
        }
        for st in s.plan.steps
    ]
    return (
        f"<plan goal={json.dumps(s.plan.goal, ensure_ascii=False)}>\n"
        f"{json.dumps(steps, ensure_ascii=False)}\n</plan>\n\n"
        f"<datasets>\n{s.ctx.ws.summary()}\n</datasets>"
    )


async def _ask_plan(s: State, system: str, user: str) -> p.Plan:
    error = ""
    last = p.PlanInvalid("kế hoạch không hợp lệ")
    for _ in range(2):
        reply = await s.model.json_chat(
            "planner",
            system,
            user + (f"\n\nKế hoạch trước bị từ chối: {error}" if error else ""),
            p.Plan,
            max_tokens=1600,
        )
        try:
            return _validated(s, reply.content)
        except p.PlanInvalid as exc:
            # Logged: a replan refused twice keeps the old plan, and only its why tells a model's
            # slip from a rule that refuses every right plan.
            logger.info("question %s: plan refused (%s)", s.question_id, exc)
            last = exc
            error = str(exc)
    raise last


def _prepared(s: State) -> p.Plan | None:
    """The investigation's plan (AL-11), checked as a planner's is; None, and the planner plans,
    when it no longer fits the registry or the turn's budget."""
    if s.prepared is None:
        return None
    try:
        return _validated(s, s.prepared)
    except p.PlanInvalid as exc:
        logger.info("question %s: prepared plan refused (%s)", s.question_id, exc)
        return None


def _named_members(s: State, shortest: int = 3) -> list[tuple[str, str, str]]:
    """The dimension members the question names, by label or approved synonym, as (dimension,
    code, label). Uses value retrieval (exact then near match) over value_index and, when that is
    empty, the column-profile supplements the loader added (RES-03). `shortest`: the fewest
    characters a label or synonym is read by (the guard reads three, the planner's hint two)."""
    assert s.ctx is not None
    text = f" {norm(s.ctx.question)} "
    vocab = s.ctx.layer.vocabulary
    # A member whose name a metric's name or synonym holds is that metric: "units" of "Top 3
    # products by units sold" and "revenue" of "Internet revenue by product category" are accounts
    # of the finance cut too, and the turn replanned three times to filter on them, then was
    # refused as "Chưa lọc theo Units" (DS-AW eval, 02/12/2026).
    metric_phrases = {f" {norm(m.name)} " for m in getattr(vocab, "metrics", ())} | {
        f" {phrase} " for phrase, target in vocab.synonyms.items() if target[0] == "metric"
    }
    found: dict[tuple[str, str], str] = {}
    for hit in sem_value_retrieval(s.ctx.question, vocab.values):
        label = norm(hit.label)
        if len(label) < shortest or label.replace(" ", "").isdigit():
            continue
        if any(f" {label} " in phrase for phrase in metric_phrases):
            continue
        found[(hit.dimension_code, hit.value_code)] = hit.label
    for phrase, target in vocab.synonyms.items():
        if target[0] == "value" and len(phrase) >= shortest and f" {phrase} " in text:
            found.setdefault((target[1], target[2]), phrase)
    return [(dim, code, label) for (dim, code), label in found.items()]


def _members_hint(s: State) -> str:
    """The members the question seems to name, offered to the planner and the executor as data:
    a 14B planner left "Trade Sales", "Components", "Europe" out of its filters and the turn was
    refused as "Chưa lọc theo …" (DS-AW wave 1, 02/12/2026). A hint only: the model decides
    whether the question limits to it, and nothing here binds or rewrites its arguments."""
    layer = getattr(s.ctx, "layer", None)
    if layer is None:
        return ""
    names = {d.code: d.name for d in layer.vocabulary.dimensions}
    lines = [
        f'"{label}" → chiều {dim} ({names.get(dim, dim)}), mã giá trị "{code}":'
        f' filters {{"{dim}": ["{code}"]}}'
        for dim, code, label in _named_members(s, shortest=2)
    ]
    if not lines:
        return ""
    return (
        "<members>\n"
        + "\n".join(lines)
        + "\n</members>\nGợi ý: các giá trị trên là của chỉ mục giá trị khớp với chữ trong câu"
        " hỏi; câu hỏi giới hạn theo giá trị nào thì đưa nó vào filters của query_metric (không cần"
        " search_values), chữ chỉ trùng tình cờ thì bỏ qua."
    )
