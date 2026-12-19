"""One retrieval sentence for a document search (RG-07).

The specialist may hand the question as the person asked it. A follow-up keeps the previous
turn's pronouns, and a question worded more narrowly than the passage misses the keyword and
the dense hit. One model call writes a single standalone sentence: the thing the conversation
named, in the more general wording a document would use, with the period, names and numbers
kept. The metric and SQL tools do not come through here.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from pydantic import BaseModel, Field

from services.worker_agent.llm import Gateway, ModelUnavailable

log = logging.getLogger(__name__)

_SYSTEM = """\
Viết đúng một câu để tìm đoạn trong tài liệu, cùng ngôn ngữ với câu hỏi (câu tiếng Anh vẫn là tiếng Anh;
tiếng Việt viết không dấu thì viết lại có dấu).
- Câu đã đứng một mình, không đại từ, và đã là cách gọi thông thường của sự vật: trả lại nguyên câu.
- Câu dùng đại từ (đó, này, ấy, trên, vậy, nó) hoặc thiếu chủ đề: gắn chủ đề từ hội thoại và slots.
- Câu nối tiếp ("Còn …", "Thế …", "Vậy …"): giữ điều câu mới hỏi (mức, kỳ, đối tượng mới) thay cho điều tương ứng của lượt trước; không chép lại câu của lượt trước.
- Câu gọi sự vật cụ thể hơn chỗ tài liệu thường ghi: dùng cách gọi khái quát hơn của cùng sự vật, trong chính câu đó.
- Giữ kỳ, tên riêng, số và điều kiện người hỏi nêu. Không bỏ chúng để câu ngắn hơn.
- Chỉ một câu. Không giải thích, không câu thứ hai.
"""


class _Sentence(BaseModel):
    query: str = Field(description="một câu truy hồi")


@dataclass(frozen=True)
class RetrievalQuery:
    query: str
    model: str | None = None
    tokens: int = 0


def _one_sentence(text: str) -> str:
    stripped = text.strip()
    if not stripped:
        return ""
    line = stripped.splitlines()[0].strip().strip("\"'`")
    if not line or len(line) > 500:
        return ""
    return line


async def retrieval_query(
    model: Gateway, *, question: str, history: str = "", slots: str = ""
) -> RetrievalQuery:
    """The sentence `retrieve` should search. The question itself when the model is down or
    answers nothing usable, so a search never fails for the rewrite."""
    question = question.strip()
    if not question:
        return RetrievalQuery(question)
    parts = [f"<question>\n{question}\n</question>"]
    if history.strip():
        parts.append(f"<conversation>\n{history.strip()}\n</conversation>")
    if slots.strip():
        parts.append(f"<slots>\n{slots.strip()}\n</slots>")
    try:
        reply = await model.json_chat(
            "planner", _SYSTEM, "\n".join(parts), _Sentence, max_tokens=120, temperature=0.0
        )
    except ModelUnavailable:
        log.warning("document retrieval query not rewritten", exc_info=True)
        return RetrievalQuery(question)
    sentence = _one_sentence(reply.content.query)
    if not sentence:
        return RetrievalQuery(question)
    return RetrievalQuery(sentence, reply.model, reply.tokens)
