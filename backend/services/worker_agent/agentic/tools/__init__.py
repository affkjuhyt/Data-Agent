"""The agent's tools by name. A new capability is one Tool subclass added to TOOLS."""

from __future__ import annotations

from pydantic import Field

from services.worker_agent.agentic.tools.analyze import Analyze
from services.worker_agent.agentic.tools.analyze import mode as analyze_mode
from services.worker_agent.agentic.tools.base import (
    EVERY_MODE,
    Clarify,
    Tool,
    ToolArgs,
    ToolContext,
    ToolResult,
)
from services.worker_agent.agentic.tools.catalog import DescribeMetric, SearchCatalog, SearchValues
from services.worker_agent.agentic.tools.coverage import DataCoverage
from services.worker_agent.agentic.tools.doc_tables import SumDocumentTables
from services.worker_agent.agentic.tools.documents import DocumentChanges, SearchDocuments
from services.worker_agent.agentic.tools.explain import ExplainChange
from services.worker_agent.agentic.tools.extracted import CountDocuments
from services.worker_agent.agentic.tools.forecast import ForecastMetric
from services.worker_agent.agentic.tools.hierarchy import RollupHierarchy
from services.worker_agent.agentic.tools.insights import Insights
from services.worker_agent.agentic.tools.meaning import (
    FilterByMeaning,
    GroupByMeaning,
    MatchByMeaning,
)
from services.worker_agent.agentic.tools.query import ExploreSql, QueryMetric
from services.worker_agent.agentic.tools.space import DescribeSpace, ListMembers
from services.worker_agent.agentic.tools.specialists import InvestigateDocuments, InvestigateNumbers
from services.worker_agent.agentic.tools.verified import RunVerifiedQuery


class AskUserArgs(ToolArgs):
    question: str = Field(description="câu hỏi lại người dùng")
    options: list[str] = Field(default_factory=list, description="các lựa chọn gợi ý, có thể rỗng")


class AskUser(Tool):
    name = "ask_user"
    title = "Hỏi lại bạn"
    description = (
        "khi thiếu thông tin không thể tự tìm (câu hỏi mơ hồ, nhiều cách hiểu khác số liệu)"
    )
    Args = AskUserArgs
    knowledge_modes = EVERY_MODE

    async def run(self, ctx: ToolContext, args: AskUserArgs) -> ToolResult:  # type: ignore[override]
        return ToolResult(
            True,
            "đã hỏi lại",
            detail={"question": args.question, "options": args.options},
            clarify=Clarify(args.question, args.options[:5]),
        )


def python_enabled() -> bool:
    """`analyze` runs model-written Python. Checked statically and by an audit hook, but both
    live inside Python and four security reviews each found a way round them: it is offered only
    when the code runs in the python-sandbox pod (AGENT_PYTHON_SANDBOX=service, the boundary), or
    in place on a trusted install (local)."""
    return analyze_mode() != "off"


TOOLS: dict[str, Tool] = {
    t.name: t
    for t in (
        # What the Data Space is and what one of its cuts holds (25/11: no longer by rule first).
        DescribeSpace(),
        ListMembers(),
        SearchCatalog(),
        DescribeMetric(),
        SearchValues(),
        DataCoverage(),
        QueryMetric(),
        # R1-08: an approved query, chosen by the planner from <verified_queries>.
        RunVerifiedQuery(),
        ExplainChange(),
        ExploreSql(),
        # AL-02: trend, streak, concentration, outliers by arithmetic, not by model-written pandas.
        Insights(),
        # DA-02: groups no column holds, read from the meaning of names; code sums.
        GroupByMeaning(),
        FilterByMeaning(),
        MatchByMeaning(),
        # DA-11: a metric added up a parent-child tree (accounts, units, managers).
        RollupHierarchy(),
        *([Analyze()] if python_enabled() else []),
        SearchDocuments(),
        DocumentChanges(),
        # DI-17: a count across a whole collection, from its extracted rows, not from passages.
        CountDocuments(),
        # DA-12: add up and compare the figures of the documents' tables, by rule.
        SumDocumentTables(),
        ForecastMetric(),
        InvestigateNumbers(),
        InvestigateDocuments(),
        AskUser(),
    )
}

__all__ = ["TOOLS", "Clarify", "Tool", "ToolContext", "ToolResult"]
