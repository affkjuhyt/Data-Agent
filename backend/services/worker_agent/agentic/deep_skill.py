"""Deep analysis skill: methodology loaded before heavy tools — not a longer chat.

Activated when the asker chose Kỹ (qa.question.answer_depth = careful), on every run of the
question. Product stays query-in-place + trust labels; no web search outside the Data Space.
"""

from __future__ import annotations

from libs.dataagent_db.models import qa

# Clean-room methodology (Perplexity load_skill / Anthropic research launch ideas, our wording).
METHODOLOGY = """# Kỹ năng: phân tích sâu (deep)
whenToUse: báo cáo nhiều phần; "vì sao" cần nhiều chiều; so sánh nhiều kỳ và nhóm; người hỏi chọn Kỹ.
Cách làm (nạp trước khi gọi tool nặng):
1. Tách mục tiêu thành các nhánh độc lập (số / tài liệu / đóng góp) và chạy song song khi không phụ thuộc.
2. Mỗi khẳng định số phải có observation từ công cụ trước; ghi giới hạn dữ liệu (kỳ cắt, thiếu chiều).
3. Ưu tiên chỉ số đã chứng nhận khi khớp; không khớp thì explore_sql trên các bảng trong <corpus>, kết quả exploratory.
4. Kết thúc bằng bố cục báo cáo tái lập (headline, số neo, bảng/chart, caveats) — không chat dài thêm.
CẤM: tìm web thay semantic/SQL trong Data Space; bỏ VERIFY/PRESENT gate; hỏi làm rõ lịch sự."""


def requested(question: qa.Question) -> bool:
    """True when the asker chose Kỹ for this question."""
    return question.answer_depth == "careful"


def inject(system: str, *, active: bool) -> str:
    if not active:
        return system
    return f"{system}\n\n{METHODOLOGY}"
