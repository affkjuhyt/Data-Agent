"""The Data Space's business notes (agent.agent_memory), read by the agent on every question.

A number read without what the business expects of it is a blind reading: 46% says nothing until
one knows the target was 40%, and April's costs look alarming until one knows April is when the
yearly tax is paid. The people who run the space write that context down (UC-13-07): a target, a
season, an internal rule, how the company names a thing. A note for the whole space is approved by
its steward before it is active (BR-76, api/modules/agent/routes.py), a person's own note is theirs.

* load: the space's active notes and those the asker wrote for themselves, never one past its
  expiry. The routes keep
  personal data out of a note (rules.check_memory_content); the agent's own memory of a person is
  memory.py, recalled beside these.
* choose: a space has few notes, and then every one is read (a target matters to a question that
  does not name it); past CHOSEN, those that share words with the question, as memory.rank does.
* render: the block the planner and the reporter read. A note never changes a certified metric nor
  stands for a fetched figure: it says how to judge one. Its own numbers (a target) may be written
  as the note writes them; anything computed from them is not, the numbers check keeps that
  (verify.allowed_numbers is given the notes, turn/compose.py).
"""

from __future__ import annotations

import datetime
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import or_, select

from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import agent
from services.worker_agent.agentic import memory

logger = logging.getLogger(__name__)

# agent.agent_memory is the agent schema's (svc_qa holds no grant on it).
ROLE = "svc_agent"
# Every note is read up to this many; a space past it is read by relevance.
CHOSEN = 12
CANDIDATES = 200

KIND_LABEL = {
    "domain_context": "bối cảnh",
    "decision": "quy định",
    "data_insight": "lưu ý dữ liệu",
    "preference": "cách trình bày",
}


@dataclass(frozen=True)
class Note:
    kind: str
    content: str
    # Whose: "data_space" (the space's, approved) or "user" (the asker's own).
    scope: str
    updated_at: datetime.datetime


async def load(
    org_id: uuid.UUID, space_id: uuid.UUID, user_id: uuid.UUID, now: datetime.datetime
) -> list[Note]:
    async with scoped_session(ROLE, org_id, user_id) as session:
        rows = (
            await session.scalars(
                select(agent.AgentMemory)
                .where(
                    agent.AgentMemory.data_space_id == space_id,
                    agent.AgentMemory.status == "active",
                    or_(agent.AgentMemory.expires_at.is_(None), agent.AgentMemory.expires_at > now),
                    or_(
                        agent.AgentMemory.scope == "data_space",
                        # Only what the person wrote themselves: an agent's owner may record a
                        # memory for someone else (POST /v1/agents/{id}/memories), active without
                        # review, and that must not reach their questions' prompts.
                        (agent.AgentMemory.scope == "user")
                        & (agent.AgentMemory.user_id == user_id)
                        & (agent.AgentMemory.created_by == user_id),
                    ),
                )
                .order_by(agent.AgentMemory.updated_at.desc())
                .limit(CANDIDATES)
            )
        ).all()
    return [Note(r.kind, r.content, r.scope, r.updated_at) for r in rows]


def choose(
    question: str, notes: Sequence[Note], now: datetime.datetime, limit: int = CHOSEN
) -> list[Note]:
    """Every note when the space has few; past `limit`, those bearing on the question, ranked as
    the agent's memory is (words in common, then how recent), presentation notes always kept."""
    if len(notes) <= limit:
        return list(notes)
    pairs = [
        (
            memory.Memory(
                "preference" if n.kind == "preference" else "fact", n.content, 1, n.updated_at
            ),
            n,
        )
        for n in notes
    ]
    # rank hands back the very Memory objects it was given.
    by_memory = {id(m): n for m, n in pairs}
    ranked = memory.rank(question, [m for m, _ in pairs], now, limit=limit)
    return [by_memory[id(m)] for m in ranked]


def render(notes: Sequence[Note]) -> str:
    if not notes:
        return ""
    lines = [
        f"- [{KIND_LABEL.get(n.kind, n.kind)}"
        f"{'' if n.scope == 'data_space' else ', của riêng người hỏi'}] {' '.join(n.content.split())}"
        for n in notes
    ]
    return (
        "<business_notes>\nGhi chú nghiệp vụ của Data Space do người phụ trách viết và duyệt: mục"
        " tiêu, mùa vụ, quy định nội bộ, cách công ty gọi tên. Dùng ghi chú liên quan để hiểu câu"
        " hỏi và để đánh giá số liệu (đạt hay chưa đạt mục tiêu, có nằm trong điều được kỳ vọng"
        ' không), và nói rõ khi một đánh giá dựa trên ghi chú ("theo ghi chú của Data Space").'
        " Ghi chú không phải số liệu đã truy vấn và không thay chỉ số chuẩn: số trong ghi chú (ví"
        " dụ một mục tiêu) được viết đúng như ghi chú viết. Kế hoạch chỉ cần lấy số thực tế của"
        " đúng đại lượng và kỳ mà mục tiêu nói, không thêm bước analyze để so với mục tiêu: sau các"
        ' bước, server tự so số đã lấy với mục tiêu của ghi chú thành dataset "So với mục tiêu"'
        " (thực tế, mục tiêu, tỷ lệ %, chênh lệch, đạt hay chưa). Khi viết câu trả lời, nói đạt hay"
        " chưa đạt và tỷ lệ bằng các thẻ số của dataset đó, không tự tính. Ghi chú không liên quan"
        " tới câu hỏi thì bỏ qua.\n" + "\n".join(lines) + "\n</business_notes>"
    )


def texts(notes: Sequence[Note]) -> list[str]:
    """What the notes say, for the numbers an answer may write untagged."""
    return [n.content for n in notes]
