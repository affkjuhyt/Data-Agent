"""The plan node and its guards: each sees the plan and may replan once, keeping the
first plan when the second is no better."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable

from pydantic import ValidationError

from libs.contracts.v1.errors import ErrorCode, Refusal
from services.worker_agent import (
    clarify_policy,
    turn_trace,
)
from services.worker_agent.agentic import edited as edits
from services.worker_agent.agentic import glossary as space_glossary
from services.worker_agent.agentic import (
    narrate,
    prompts,
    stream_contract,
)
from services.worker_agent.agentic import plan as p
from services.worker_agent.agentic.tools import TOOLS
from services.worker_agent.agentic.turn.planner import (
    _ask_plan,
    _planner_system,
    _prepared,
    _situation,
)
from services.worker_agent.agentic.turn.prepare import _bind_clarify
from services.worker_agent.agentic.turn.state import (
    MODEL_DOWN,
    ArgsCheck,
    ScopeCheck,
    State,
    _vocab,
)
from services.worker_agent.llm import ModelUnavailable
from services.worker_agent.progress import publish
from services.worker_agent.understand import analyst, resolver
from services.worker_agent.understand.packs import PACKS
from services.worker_agent.understand.resolver import names_metric
from services.worker_agent.understand.text import norm

logger = logging.getLogger(__name__)


async def _check_args(s: State) -> None:
    """Each pending query_metric step's arguments looked at again by the model, alone with the
    question and a checklist, before the step runs. In the planner's 14k-token prompt a 14B model
    cut one-number questions by month and by the filtered cut, and left a ranking's "thấp nhất"
    descending (DS-AW, 02/12/2026); asked about the arguments only, it sees them. The model
    decides the arguments, as it does in the plan; the code only keeps what validates (the user's
    decision of 25/11: nothing in code binds or rewrites them). An edited plan is the person's."""
    _declare(s)
    if s.plan is None or s.ctx is None or s.edited is not None or s.plan.mode != "analyze":
        return
    tool = TOOLS.get(edits.QUERY_TOOL)
    if tool is None:
        return
    for st in s.plan.steps:
        if st.status != "pending" or st.tool != edits.QUERY_TOOL or not st.args:
            continue
        # The plan's other reads: alone, a step that reads one of two periods compared (Q1/2013 in
        # one step, Q4/2012 in another) was given compare_to for "so với quý trước", each of them,
        # and the comparison then read the change column as the value (DS-AW, 03/12/2026).
        others = "\n".join(
            f"{o.id}: {o.instruction} {json.dumps(o.args, ensure_ascii=False)}"
            for o in s.plan.steps
            if o is not st and o.tool == edits.QUERY_TOOL and o.status in ("pending", "done")
        )
        user = (
            f"{_situation(s)}\n\n<metric>\n{_cuts_of(s, str(st.args.get('metric') or ''))}\n"
            f"</metric>\n\n"
            + (f"<other_reads>\n{others}\n</other_reads>\n\n" if others else "")
            + f"<step id={st.id}>\n{st.instruction}\nTham số: "
            f"{json.dumps(st.args, ensure_ascii=False)}\n</step>"
        )
        try:
            reply = await s.model.json_chat(
                "planner", prompts.CHECK_ARGS, user, ArgsCheck, max_tokens=800
            )
            checked = tool.Args.model_validate(reply.content.args)
        except (ModelUnavailable, ValidationError, ValueError) as exc:
            logger.info("question %s: arguments of %s not checked (%s)", s.question_id, st.id, exc)
            continue
        fixed = checked.model_dump(mode="json")
        before = tool.Args.model_validate(st.args).model_dump(mode="json")
        added = fixed.get("filters") or {}
        fixed["filters"] = _known_filters(s, before.get("filters") or {}, added)
        if fixed != before:
            await turn_trace.record_step(
                "check_args",
                target=st.instruction[:160],
                detail={"before": st.args, "after": fixed},
            )
            st.args = fixed


_STEP_REFERENCE = re.compile(r"^s\d+\.")


def _declare(s: State) -> None:
    """The filters of the plan's first metric read, kept as the members the read contract holds
    the answer to; a value that names another step's result ("s4.result") is no member yet."""
    if s.declared is not None or s.plan is None:
        return
    for st in s.plan.steps:
        if st.tool != edits.QUERY_TOOL or not st.args:
            continue
        filters = st.args.get("filters") or {}
        declared = {
            str(dim): [str(v) for v in values if not _STEP_REFERENCE.match(str(v))]
            for dim, values in (filters.items() if isinstance(filters, dict) else [])
            if isinstance(values, list)
        }
        if any(not v for v in declared.values()):
            return
        s.declared = declared
        return


def _known_filters(
    s: State, before: dict[str, list[str]], after: dict[str, list[str]]
) -> dict[str, list[str]]:
    """The checker's filters, a value it added kept only when it is a member of that cut (its code
    or label): reading "taxi xanh" in "Doanh thu taxi xanh tháng 2/2024", it filtered Kiểu gọi xe
    on "taxi_xanh", no row held it, and the turn answered "Không có số liệu" (re7, 11/12/2026).
    The plan's own filters stay as they were."""
    vocab = getattr(getattr(s.ctx, "layer", None), "vocabulary", None)
    members: dict[str, set[str]] = {}
    for v in getattr(vocab, "values", None) or []:
        members.setdefault(v.dimension_code, set()).update(
            {str(v.value_code).casefold(), str(v.label).casefold()}
        )
    out: dict[str, list[str]] = {}
    for dim, values in after.items():
        if not members.get(dim):
            # A cut with no indexed member (computed from a date, as DS-AW's fiscal year since
            # de3284a0, or not scanned yet) cannot be checked: its value is kept.
            out[dim] = list(values)
            continue
        kept = [
            v
            for v in values
            if v in (before.get(dim) or []) or str(v).casefold() in members.get(dim, set())
        ]
        if kept:
            out[dim] = kept
    return out


def _named_unread(s: State) -> list[str]:
    """The certified metrics the question calls by name (resolver.names_metric, the longest name
    wins) that the plan does not read, when it reads none it calls by name."""
    if s.plan is None or s.ctx is None or s.plan.mode != "analyze":
        return []
    reads = {
        str(st.args.get("metric"))
        for st in s.plan.steps
        if st.tool == edits.QUERY_TOOL and st.args.get("metric")
    }
    if not reads:
        return []
    layer = s.ctx.layer
    visible = analyst._visible(layer)
    question = s.ctx.question
    if any(c in visible and names_metric(question, visible[c], layer.vocabulary) for c in reads):
        return []
    return [
        c
        for c, m in visible.items()
        if c not in reads and names_metric(question, m, layer.vocabulary)
    ]


async def _replan_once(
    s: State, kind: str, target: str, note: str, wrong: Callable[[State], bool]
) -> None:
    """The plan made again once, the planner told what the first one missed (`note`); the second
    is kept only if `wrong` no longer holds of it. The model plans both times: a guard names what
    it sees, it does not write the plan (the user's decision of 25/11)."""
    await turn_trace.record_step(kind, target=target[:160], detail={"note": note})
    try:
        again = await _ask_plan(s, _planner_system(s), f"{_situation(s)}\n\n{note}")
    except (ModelUnavailable, p.PlanInvalid) as exc:
        logger.info("question %s: %s not replanned (%s)", s.question_id, kind, exc)
        return
    before = s.plan
    s.plan = _bind_clarify(s, again)
    if wrong(s):
        s.plan = before


def _unnamed_reads(s: State) -> list[str]:
    """The metrics the plan reads beside one the question calls by name, that the question names
    nowhere: "Tồn kho cuối tháng 12/2013" read the stock's value too, "Sự cố trên 100 cuộc gọi"
    read the number of calls and recomputed the ratio (re6, 10/12/2026). A measure outside the
    catalogue counts as unnamed."""
    if s.plan is None or s.ctx is None or s.plan.mode != "analyze":
        return []
    reads = list(
        dict.fromkeys(
            str(st.args.get("metric"))
            for st in s.plan.steps
            if st.tool == edits.QUERY_TOOL and st.status == "pending" and st.args.get("metric")
        )
    )
    layer, question = s.ctx.layer, s.ctx.question
    visible = analyst._visible(layer)

    def named(code: str) -> bool:
        return code in visible and names_metric(question, visible[code], layer.vocabulary)

    if not any(named(c) for c in reads):
        return []
    return [c for c in reads if not named(c)]


async def _check_named(s: State) -> None:
    """A plan that computes what a certified metric the question names already measures:
    "Sự cố trên 100 cuộc gọi tháng 5/2014" was planned as the incidents over the calls in Python,
    read off an uncertified measure, while SU_CO_TREN_CUOC_GOI is the metric of that name (re5,
    10/12/2026)."""
    if s.ctx is None:
        return
    named = _named_unread(s)
    if named:
        visible = analyst._visible(s.ctx.layer)
        said = ", ".join(f"{visible[c].name} ({c})" for c in named)
        await _replan_once(
            s,
            "check_named",
            said,
            f"Câu hỏi gọi đúng tên chỉ số chuẩn {said}, mà kế hoạch trước không đọc nó. Đọc chỉ số "
            "đó bằng query_metric, không tự tính lại từ các số khác.",
            lambda st: bool(_named_unread(st)),
        )
    extra = _unnamed_reads(s)
    if not extra:
        return
    visible = analyst._visible(s.ctx.layer)
    said = ", ".join(f"{visible[c].name} ({c})" if c in visible else c for c in extra)
    await _replan_once(
        s,
        "check_named",
        said,
        f"Kế hoạch trước đọc thêm {said}, mà câu hỏi không nhắc tới, bên cạnh chỉ số câu hỏi gọi "
        "đúng tên (quy tắc 3a, 3c). Chỉ đọc chỉ số câu hỏi gọi tên; không đọc thêm chỉ số khác "
        "để tính lại nó.",
        lambda st: bool(_unnamed_reads(st)),
    )


def _unplaced_cut(s: State) -> str | None:
    """A cut the question asks for that the Data Space has no dimension of ("theo ngày giao
    hàng" where only the order date is kept), as the resolver finds it, while the plan reads."""
    if s.plan is None or s.ctx is None or s.plan.mode != "analyze":
        return None
    vocab = getattr(s.ctx.layer, "vocabulary", None)
    if vocab is None:
        return None
    try:
        cut = resolver.understand(s.ctx.question, vocab, today=s.ctx.today).unplaced_cut
    except Exception:
        logger.exception("question %s: cuts not read", s.question_id)
        return None
    words = _cut_words(cut)
    # A grain is no dimension: "theo quý năm 2013" left "quy" unplaced, the planner was told the
    # metric has no such cut, and it asked "quý tài chính hay dương lịch?" or read the source by
    # fiscal quarter; "theo từng quý không", "quý từ 2010" too (re7, 11/12/2026). A grain with
    # words of a role ("ngày giao hàng") still is a cut.
    if not words:
        return None
    # A cut the plan reads by a dimension whose code or name holds the cut's words: "theo cách
    # gọi xe" is cach_goi_xe ("Kiểu gọi xe"), which the resolver's names did not place (re7).
    for code in _plan_cuts(s):
        named = set(norm(code.replace("_", " ")).split())
        named |= {w for d in vocab.dimensions if d.code == code for w in norm(d.name).split()}
        if words <= named:
            return None
    return cut


# Words of a cut that name nothing: a question's own ("theo từng quý không?", "từ 2010").
_CUT_FILLER = frozenset({"khong", "tu", "den", "nao", "ra", "sao"})


def _cut_words(cut: str | None) -> set[str]:
    """The words of an unplaced cut that could name a dimension: no grain unit, filler or number."""
    return {
        w
        for w in norm(cut or "").split()
        if not any(ch.isdigit() for ch in w)
        and w not in _CUT_FILLER
        and not any(w in pack.grain_units or w in pack.filler for pack in PACKS)
    }


def _plan_cuts(s: State) -> list[str]:
    """The dimension codes the plan's pending reads cut by."""
    return [
        str(c)
        for st in (s.plan.steps if s.plan else [])
        if st.tool == edits.QUERY_TOOL and st.status == "pending"
        for c in (st.args.get("group_by") or [])
    ]


async def _check_cut(s: State) -> None:
    """A plan that cuts by another dimension than the one asked: "Doanh thu theo ngày giao hàng
    tháng 12/2013" was cut by the order date and answered as if by the ship date, which DS-AW does
    not keep (re5, 10/12/2026); planner rule 9b says so and the 14B planner still did it."""
    cut = _unplaced_cut(s)
    if not cut or not _cuts_by_metric(s):
        return
    await _replan_once(
        s,
        "check_cut",
        cut,
        f'Câu hỏi chia "{cut}" mà chỉ số không có chiều đó (quy tắc 9b): không thay bằng một '
        'chiều khác của chỉ số. Đọc bằng SQL thăm dò nếu bảng có cột ấy ("Doanh thu theo khu '
        'trả khách": cột điểm trả khách), hoặc hỏi lại (mode ask) với các chiều có thật làm lựa '
        "chọn, hoặc trả lời rằng dữ liệu không có chiều này.",
        lambda st: _unplaced_cut(st) is not None and _cuts_by_metric(st),
    )


def _cuts_by_metric(s: State) -> bool:
    """Whether the plan cuts a certified reading (a group_by or a grain of query_metric): what an
    unplaced cut is read as when a dimension of the metric stands in for it."""
    return s.plan is not None and any(
        st.tool == edits.QUERY_TOOL
        and st.status == "pending"
        and bool(st.args.get("group_by") or st.args.get("grain"))
        for st in s.plan.steps
    )


def _combined_unread(s: State) -> str | None:
    """A certified metric that is the sum of the metrics the plan reads and adds in analyze:
    "Tổng số chuyến taxi (vàng và xanh) tháng 2/2024" read yellow and green and added them in
    Python, where SO_CHUYEN is so_chuyen_vang + so_chuyen_xanh (re7, 11/12/2026)."""
    if s.plan is None or s.ctx is None or s.plan.mode != "analyze":
        return None
    if not any(st.tool == "analyze" for st in s.plan.steps):
        return None
    reads = {
        str(st.args.get("metric"))
        for st in s.plan.steps
        if st.tool == edits.QUERY_TOOL and st.args.get("metric")
    }
    if len(reads) < 2:
        return None
    layer = s.ctx.layer
    visible = analyst._visible(layer)
    versions = getattr(layer, "versions", {}) or {}

    def terms(code: str) -> frozenset[str] | None:
        """A metric's expression as the measures it adds: "a + b" → {a, b}; None otherwise."""
        entry = visible.get(code)
        version = versions.get(entry.metric_id) if entry is not None else None
        text = getattr(version, "expression", None)
        if not isinstance(text, str):
            return None
        parts = [t.strip() for t in text.split("+")]
        return frozenset(parts) if all(re.fullmatch(r"\w+", t) for t in parts) else None

    read_terms: set[str] = set()
    for code in reads:
        found = terms(code)
        if found is None or len(found) != 1:
            return None
        read_terms |= found
    for code in visible:
        if code in reads:
            continue
        found = terms(code)
        if found is not None and len(found) >= 2 and found == read_terms:
            return code
    return None


async def _check_combined(s: State) -> None:
    combined = _combined_unread(s)
    if combined is None or s.ctx is None:
        return
    name = analyst._visible(s.ctx.layer)[combined].name
    await _replan_once(
        s,
        "check_combined",
        name,
        f"Chỉ số chuẩn {name} ({combined}) đã là tổng của các chỉ số kế hoạch trước đọc rồi cộng "
        "(quy tắc 3a): đọc nó bằng một query_metric, không cộng từng phạm vi bằng analyze.",
        lambda st: _combined_unread(st) is not None,
    )


def _open_terms(s: State) -> list[space_glossary.Term]:
    """The glossary terms the question uses that hold several meanings, none chosen by the asker
    nor set as the default, while the plan reads."""
    if s.plan is None or s.ctx is None or s.plan.mode != "analyze":
        return []
    return [
        t
        for t in space_glossary.named(s.ctx.question, s.glossary)
        if len(t.meanings) >= 2 and t.chosen is None and t.default is None
    ]


async def _check_glossary(s: State) -> None:
    """A question using a term of several meanings that nobody chose: "Doanh thu ròng của taxi
    vàng tháng 1/2024" was read as the total amount, where the glossary gives two meanings and no
    default (re5, 10/12/2026); the planner's <glossary> paragraph says to ask."""
    terms = _open_terms(s)
    if not terms:
        return
    said = "; ".join(
        f'"{t.term}": ' + " | ".join(f"{i}) {m}" for i, m in enumerate(t.meanings, 1))
        for t in terms
    )
    await _replan_once(
        s,
        "check_glossary",
        ", ".join(t.term for t in terms),
        f"Câu hỏi dùng thuật ngữ nhiều nghĩa mà người hỏi chưa chọn và không có nghĩa mặc định "
        f"({said}). Hỏi lại (mode ask), mỗi nghĩa một lựa chọn; không tự chọn một nghĩa.",
        lambda st: bool(_open_terms(st)),
    )


def _open_family(s: State) -> list[str]:
    """Two or more metrics whose names the question holds only in part, the same part ("Số tài
    chính" of "Số tài chính thực tế" and "Số tài chính ngân sách"), none named whole, when the
    plan reads some but not all of them and nothing earlier in the conversation chose."""
    if s.plan is None or s.ctx is None or s.plan.mode != "analyze" or s.history:
        return []
    layer = s.ctx.layer
    visible = analyst._visible(layer)
    question = s.ctx.question
    if any(names_metric(question, m, layer.vocabulary) for m in visible.values()):
        return []
    words = set(norm(question).split())
    families: dict[frozenset[str], list[str]] = {}
    for code, m in visible.items():
        name = set(norm(m.name).split())
        shared = frozenset(name & words)
        if len(shared) >= 2 and 2 * len(shared) >= len(name) and name - words:
            families.setdefault(shared, []).append(code)
    reads = {
        str(st.args.get("metric"))
        for st in s.plan.steps
        if st.tool == edits.QUERY_TOOL and st.args.get("metric")
    }
    for shared in sorted(families, key=len, reverse=True):
        family = families[shared]
        if len(family) >= 2 and reads & set(family) and not set(family) <= reads:
            return family
    return []


async def _check_family(s: State) -> None:
    """A question that names a quantity kept as several metrics and reads one of them: "Số tài
    chính năm 2013" read the actuals only, where the budget is a metric too (re5, 10/12/2026), and
    the scope check's model said the scope was given."""
    family = _open_family(s)
    if not family or s.ctx is None:
        return
    visible = analyst._visible(s.ctx.layer)
    names = ", ".join(visible[c].name for c in family)
    await _replan_once(
        s,
        "check_family",
        names,
        f"Câu hỏi không nói đọc chỉ số nào trong: {names}. Hỏi lại (mode ask), mỗi chỉ số một "
        "lựa chọn, hoặc đọc tất cả và nói rõ từng số là của chỉ số nào.",
        lambda st: bool(_open_family(st)),
    )


async def _check_scope(s: State) -> None:
    """Before any query, whether the question says which metric it means: which scope of a metric
    kept per scope (a channel, a unit), or which quantity of a topic. In the planner's long prompt
    a 14B model read "Lãi gộp quý 2/2013" as Internet only, or read every channel; asked back
    first, the person picks, and nothing is read for a reading they did not ask (DS-AW eval,
    03/12/2026). Asked "should we ask back?", the same model said no to "Lãi gộp tháng 4/2011"
    and "Số tài chính năm 2013"; asked what it reads (the metrics of the quantity asked, whether
    a scope is said), it answers, and the ask follows from that: two or more such metrics, none
    called by its name, no scope said. The facts are the model's; the clarify budget still holds
    (_bind_clarify)."""
    if s.plan is None or s.ctx is None or s.edited is not None or s.plan.mode != "analyze":
        return
    reads = list(
        dict.fromkeys(
            str(st.args.get("metric"))
            for st in s.plan.steps
            if st.status == "pending" and st.tool == edits.QUERY_TOOL and st.args.get("metric")
        )
    )
    if not reads:
        return
    layer = s.ctx.layer
    visible = analyst._visible(layer)
    # A question that calls every metric the plan reads by its name or an approved synonym (the
    # steward's words, resolver.names_metric) left nothing open: asked anyway, a 14B model asked
    # "khu vực cụ thể nào?" of "Doanh thu Internet theo khu vực" and "tổng hay Internet?" of
    # "Doanh thu tháng 6/2013", some thirty questions of DS-AW's sets (03/12/2026).
    filtered = {
        str(st.args.get("metric")): bool(st.args.get("filters"))
        for st in s.plan.steps
        if st.tool == edits.QUERY_TOOL
    }
    if all(
        c in visible
        and names_metric(
            s.ctx.question, visible[c], layer.vocabulary, member_named=filtered.get(c, False)
        )
        for c in reads
    ):
        return
    # A follow-up reads what the conversation named: "Chỉ tính chuyến thanh toán bằng thẻ" after
    # "Doanh thu taxi vàng tháng 2/2024" was asked "Bạn muốn xem chỉ số nào?" over eight metrics
    # (re7, 11/12/2026).
    if s.history and all(
        c in visible and names_metric(s.history, visible[c], layer.vocabulary) for c in reads
    ):
        return
    synonyms: dict[str, list[str]] = {}
    for phrase, target in layer.vocabulary.synonyms.items():
        if target[0] == "metric":
            synonyms.setdefault(str(target[1]), []).append(phrase)
    catalog = "\n".join(
        f"{code}: {m.name}"
        + (
            f" (còn gọi: {', '.join(synonyms[str(m.metric_id)])})"
            if synonyms.get(str(m.metric_id))
            else ""
        )
        for code, m in visible.items()
    )
    named = "\n".join(f"{c}: {visible[c].name if c in visible else c}" for c in reads)
    user = (
        f"{_situation(s)}\n\n<catalog>\n{catalog}\n</catalog>\n\n"
        f"<plan_reads>\n{named}\n</plan_reads>"
    )
    try:
        reply = await s.model.json_chat(
            "planner", prompts.CHECK_SCOPE, user, ScopeCheck, max_tokens=400
        )
    except (ModelUnavailable, ValidationError, ValueError) as exc:
        logger.info("question %s: scope not checked (%s)", s.question_id, exc)
        return
    checked = reply.content
    measures = [c for c in dict.fromkeys(checked.measures) if c in visible]
    open_scope = (
        len(measures) >= 2
        and not checked.scope_said
        and not any(names_metric(s.ctx.question, visible[c], layer.vocabulary) for c in measures)
    )
    if not open_scope:
        await _drop_extra(s, [c for c in checked.extra if c in reads and c not in measures])
        return
    options = [o for o in checked.options if o.strip()] or [visible[c].name for c in measures]
    clarification = (checked.clarification or "").strip() or "Bạn muốn xem chỉ số nào?"
    await turn_trace.record_step(
        "check_scope",
        target=clarification[:160],
        detail={"reads": reads, "measures": measures, "options": options},
    )
    # The steps stay: past the clarify budget the ask becomes the planner's reading again.
    s.plan = _bind_clarify(
        s,
        s.plan.model_copy(
            update={
                "mode": "ask",
                "clarification": clarification,
                "options": options,
                "thought": clarify_policy.join_thought(
                    s.plan.thought, "Hỏi lại trước khi truy vấn: câu hỏi chưa nói đọc chỉ số nào."
                ),
            }
        ),
    )


async def _drop_extra(s: State, extra: list[str]) -> None:
    """The plan's reads of a metric the model judged the question does not ask, taken out before
    they run: "Tồn kho cuối tháng 7/2012" read the stock's value too, "Tỷ lệ sự cố trên 100 cuộc
    gọi" the number of calls, and each answered a figure nobody asked (DS-AW eval, 03/12/2026),
    with planner rule 3c in the prompt. Only a pending query no step depends on goes, and only
    while another query stays."""
    if not extra or s.plan is None:
        return

    def query(st: p.PlanStep) -> bool:
        return st.status == "pending" and st.tool == edits.QUERY_TOOL

    needed = {d for st in s.plan.steps for d in st.depends_on}
    gone = [
        st
        for st in s.plan.steps
        if query(st) and st.args.get("metric") in extra and st.id not in needed
    ]
    if not gone or not any(query(st) and st not in gone for st in s.plan.steps):
        return
    await turn_trace.record_step(
        "check_scope",
        target="Bỏ chỉ số câu hỏi không hỏi",
        detail={"dropped": [st.args.get("metric") for st in gone]},
    )
    s.plan = s.plan.model_copy(update={"steps": [st for st in s.plan.steps if st not in gone]})


def _cuts_of(s: State, code: str) -> str:
    """The metric the step reads, with the cuts it may be split or filtered by."""
    assert s.ctx is not None
    layer = s.ctx.layer
    entry = analyst._visible(layer).get(code)
    found = getattr(s.ctx, "uncertified", {}).get(code)
    if entry is not None:
        name, version = entry.name, layer.versions.get(entry.metric_id)
    elif found is not None:
        name, version = found.entry.name, found.version
    else:
        return f"{code}: (không có trong danh mục)"
    if version is None:
        return f"{code}: (không có trong danh mục)"
    cuts = [
        f"{d.code} ({d.name})"
        for d in layer.vocabulary.dimensions
        if d.dimension_id in version.allowed_dimension_ids and not d.is_time
    ]
    return f"{code}: {name} | chia theo: {', '.join(cuts) or 'không có chiều nào'}"


async def plan(s: State) -> None:
    async with turn_trace.stepping("plan", title="Lập kế hoạch", target="") as step:
        prepared = _prepared(s)
        try:
            s.plan = prepared or await _ask_plan(s, _planner_system(s), _situation(s))
        except ModelUnavailable as exc:
            # No model, no answer: said as such, with retry (no rule answers in its place).
            step.status, step.summary = "failed", "Mô hình không phản hồi."
            logger.info("question %s: planner unavailable (%s)", s.question_id, exc)
            _fail(s, ErrorCode.TOOL_UNAVAILABLE, MODEL_DOWN)
            return
        except p.PlanInvalid as exc:
            step.status, step.summary = "failed", "Không lập được kế hoạch."
            logger.info("question %s: no valid plan (%s)", s.question_id, exc)
            _fail(s, ErrorCode.PLANNER_ERROR, None)
            return
        if prepared is None:
            s.plan = _bind_clarify(s, s.plan)
            await _check_glossary(s)
            await _check_named(s)
            await _check_combined(s)
            await _check_cut(s)
            await _check_family(s)
            await _check_scope(s)
            await _check_args(s)
        _declined(s)
        step.detail = {
            "goal": s.plan.goal,
            # Shown while the turn runs: the plan's reasoning, its codes said as names.
            "thought": narrate.reader(s.plan.thought, _vocab(s)),
            "mode": s.plan.mode,
            "steps": p.view(s.plan),
            "prepared": prepared is not None,
        }
    await publish(
        str(s.question_id),
        "plan",
        {"question_id": str(s.question_id), "goal": s.plan.goal, "steps": p.view(s.plan)},
    )
    await publish(
        str(s.question_id),
        "progress",
        {
            "question_id": str(s.question_id),
            "phase": "plan",
            "message": stream_contract.progress_message(phase="plan", goal=s.plan.goal),
        },
    )


def _declined(s: State) -> None:
    """The planner, or the replanner, judged the space cannot answer this (no measure, no cut, no
    period of it): its reason is the answer, refused, where a rule used to decide it (25/11). A
    replan's reason was dropped, and what had been read was answered in its place."""
    assert s.plan is not None
    if s.plan.mode == "answer" and s.plan.decline and s.clarify is None:
        s.refused = narrate.plain_words(s.plan.decline.strip(), _vocab(s))
        s.refusal_code = ErrorCode.INSUFFICIENT_EVIDENCE
        s.composition = []


def _fail(s: State, code: ErrorCode, message: str | None) -> None:
    """End the turn as a failed refusal with `code`, stored by persist (the context is there)."""
    s.refused = message or Refusal.of(code).message
    s.refusal_code = code
    s.failed_turn = True
    s.composition = []
