"""What a message outside the app says (email, Teams): a short title and a link into the app.

BR-67: a decision is never taken in a message that cannot prove who answers, so a card offers no
option, only the way into the inbox (buttons on Teams need a registered bot, not a webhook). BR-68:
a card carries no personal data: the request's title, its kind and risk, never its context.
"""

from __future__ import annotations

import html
from dataclasses import dataclass

RISK_TEXT = {"low": "thấp", "medium": "trung bình", "high": "cao"}


@dataclass(frozen=True)
class Message:
    subject: str
    title: str
    text: str
    link: str

    @property
    def html(self) -> str:
        lines = "".join(f"<p>{html.escape(line)}</p>" for line in self.text.splitlines() if line)
        return f'<html><body>{lines}<p><a href="{html.escape(self.link)}">Mở ứng dụng</a></p></body></html>'


def hitl_card(*, title: str, kind: str, risk: str, app_url: str) -> Message:
    link = f"{app_url.rstrip('/')}/home?inbox=open"
    text = (
        f"{title}\n"
        f"Mức rủi ro: {RISK_TEXT.get(risk, risk)}.\n"
        "Việc này cần bạn duyệt hoặc trả lời trong mục Chờ bạn của chuông thông báo.\n"
        f"{link}"
    )
    return Message(f"[Chờ bạn] {title}", title, text, link)


def alert_card(*, title: str, link: str) -> Message:
    """A monitor's alert outside the app: what fired and where to open it. Never its figures nor
    who they are about (BR-68): those are read in the app, under the reader's rights."""
    text = f"{title}\nMở cảnh báo trong ứng dụng để xem số và lý do.\n{link}"
    return Message(f"[Cảnh báo] {title}", title, text, link)


def verification_card(code: str, *, app_url: str) -> Message:
    link = app_url.rstrip("/")
    text = (
        f"Mã xác nhận liên kết kênh của bạn: {code}\n"
        "Nhập mã này trong ứng dụng trong vòng 15 phút. Nếu bạn không yêu cầu, hãy bỏ qua tin này."
    )
    return Message("Mã xác nhận liên kết kênh", "Xác nhận liên kết kênh", text, link)


def probe_card(*, app_url: str) -> Message:
    link = app_url.rstrip("/")
    text = "Đây là thông báo thử từ Data Agent: kênh này nhận được thông báo của bạn."
    return Message("Thông báo thử", "Thông báo thử", text, link)


def report_card(*, title: str, as_of: str, link: str) -> Message:
    """A scheduled report is ready (report_runs.py): its title, its date and the way in. No figure
    and no file goes out by mail: each reader opens their own rendering in the app (BR-34, BR-35)."""
    text = (
        f"{title}\n"
        f"Báo cáo số liệu đến ngày {as_of} đã sẵn sàng.\n"
        "Mở ứng dụng để xem bản của bạn.\n"
        f"{link}"
    )
    return Message(f"[Báo cáo] {title}", title, text, link)
