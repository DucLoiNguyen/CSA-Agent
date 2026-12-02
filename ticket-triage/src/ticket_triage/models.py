"""Kiểu dữ liệu dùng chung."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

# Loại yêu cầu hợp lệ; LLM trả giá trị khác thì chuyển về "other".
REQUEST_TYPES = ("create_account", "reset_password", "update_account", "lock_account", "other")


@dataclass(frozen=True)
class TicketDraft:
    """Ticket do LLM đề xuất (chưa vào sổ)."""

    title: str
    request_type: str
    anchor_message_id: str          # tin gốc của yêu cầu (dùng để chống trùng ở bước sau)
    source_message_ids: tuple[str, ...]
    customer_name: str = ""
    unit: str = ""                  # đơn vị/trường của khách; rỗng nếu chưa rõ
    summary: str = ""
    confidence: float = 0.5
    platform: str = ""              # nền tảng khách dùng: Clex | Misa | rỗng nếu chưa rõ

    def to_dict(self) -> dict:
        data = asdict(self)
        data["source_message_ids"] = list(self.source_message_ids)
        return data
