"""Chốt chặn không sót ticket: tin trông như yêu cầu mà model không phủ thì tạo ticket "[Cần xem]".

Nguyên tắc: không tin model. Model trả rỗng/bỏ sót thì code vẫn giữ lại dấu vết để người xem lại.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

from .models import TicketDraft

REVIEW_PREFIX = "[Cần xem]"
FILE_TYPES = ("share.file", "chat.file", "file")

# Từ khoá yêu cầu (đã bỏ dấu, chữ thường) - cố ý rộng; thà dư ticket "cần xem" còn hơn sót.
_KEYWORDS = (
    "tao tai khoan", "cap tai khoan", "mo tai khoan", "dang ky tai khoan", "them tai khoan",
    "quen mat khau", "doi mat khau", "reset mat khau", "cap lai mat khau", "mat khau",
    "khoa tai khoan", "mo khoa", "dong tai khoan", "xoa tai khoan", "doi thong tin", "cap nhat tai khoan",
    "khong dang nhap", "dang nhap khong", "loi dang nhap", "khong vao duoc",
)


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return re.sub(r"[̀-ͯ]", "", text)


# Câu báo ĐÃ làm xong (thường là nhân viên trả lời): không phải yêu cầu mới dù nhắc "tài khoản"/"mật khẩu"
DONE_HINTS = ("da tao", "da cap", "da gui", "da reset", "da mo khoa", "da khoa", "da xu ly", "da cap nhat", "da doi", "da hoan thanh")


def looks_like_request(msg: dict[str, Any]) -> bool:
    if str(msg.get("type", "")) in FILE_TYPES:
        return True
    folded = _fold(str(msg.get("text", "")))
    if any(h in folded for h in DONE_HINTS):
        return False
    return any(k in folded for k in _KEYWORDS)


def review_drafts(
    window: list[tuple[int, dict[str, Any]]],
    covered_ids: set[str],
    staff_ids: frozenset[str] = frozenset(),
) -> list[TicketDraft]:
    """Mỗi tin giống yêu cầu (không phải của nhân viên) chưa được ticket nào phủ -> một bản nháp "[Cần xem]"."""
    drafts = []
    for _, msg in window:
        mid = str(msg.get("message_id", ""))
        if not mid or mid in covered_ids or str(msg.get("from_id", "")) in staff_ids:
            continue
        if not looks_like_request(msg):
            continue
        who = str(msg.get("from_name", "")).strip() or "?"
        preview = " ".join(str(msg.get("text", "")).split())[:80]
        drafts.append(
            TicketDraft(
                title=f"{REVIEW_PREFIX} {who}: {preview}".strip(),
                request_type="other",
                anchor_message_id=mid,
                source_message_ids=(mid,),
                customer_name=who,
                summary="Tin trông giống yêu cầu nhưng model không tạo ticket; cần người xem lại.",
                confidence=0.0,
            )
        )
    return drafts
