"""Luật do code xử lý trước khi hỏi model: việc rõ ràng thì code làm, model chỉ lo phần còn lại.

- Tin đính kèm danh sách (xlsx/csv/...) của khách -> ticket tạo tài khoản, đơn vị lấy từ tên file.
- Câu chốt "xong rồi/cảm ơn" -> đóng ticket mở gần nhất; câu "vẫn lỗi/chưa được" -> mở lại.
"""
from __future__ import annotations

import re
from typing import Any

from .guards import FILE_TYPES, _fold
from .models import TicketDraft

TYPE_LABELS = {
    "create_account": "Tạo tài khoản",
    "reset_password": "Đặt lại mật khẩu",
    "update_account": "Cập nhật tài khoản",
    "lock_account": "Khoá tài khoản",
    "other": "Hỗ trợ",
}
UNKNOWN_UNIT = "Chưa rõ đơn vị"
_FILE_RE = re.compile(r"^(?P<stem>.+)\.(xlsx|xls|csv|docx|doc)$", re.IGNORECASE)
_CLOSE = ("da xong", "xong roi", "da duoc", "duoc roi", "vao duoc roi", "da vao duoc", "cam on", "da nhan duoc", "ok roi", "da tao", "da cap", "da gui thong tin", "da reset", "da mo khoa", "da xu ly")
_REOPEN = ("van loi", "van chua", "van khong", "chua duoc", "chua vao duoc", "van bi", "khong duoc")


def make_title(unit: str, request_type: str, detail: str = "") -> str:
    """Tiêu đề chuẩn: `[Đơn vị] Loại: chi tiết` (bỏ phần nào chưa có)."""
    head = f"[{unit or UNKNOWN_UNIT}] "
    tail = f": {detail}" if detail else ""
    return f"{head}{TYPE_LABELS.get(request_type, TYPE_LABELS['other'])}{tail}"


def standard_title(title: str, unit: str, request_type: str) -> str:
    """Đưa tiêu đề model về mẫu `[Đơn vị] Loại: nội dung` (tiêu đề đã có `[...]` thì giữ nguyên)."""
    title = title.strip()
    if title.startswith("["):
        return title
    label = TYPE_LABELS.get(request_type, TYPE_LABELS["other"])
    detail = title
    if _fold(detail).startswith(_fold(label)):      # model đã tự ghi loại ở đầu: bỏ để khỏi lặp
        detail = detail[len(label):].lstrip(" :-–—")
    return make_title(unit, request_type, detail)


_NOISE_PHRASES = {
    "danh sach", "giao vien", "tao tai khoan", "cap tai khoan", "tai khoan", "tao", "ds", "dstk", "tk", "gv", "file",
}


def unit_from_filename(name: str) -> str:
    """'Danh sách GV THPT Hướng Hóa.xlsx' -> 'THPT Hướng Hóa': bỏ cụm nhiễu (so khớp không dấu), giữ phần còn lại."""
    match = _FILE_RE.match(name.strip())
    if not match:
        return ""
    words = match.group("stem").replace("_", " ").split()
    out, i = [], 0
    while i < len(words):
        for size in (3, 2, 1):  # thử cụm dài nhất trước
            if _fold(" ".join(words[i : i + size])) in _NOISE_PHRASES and i + size <= len(words):
                i += size
                break
        else:
            out.append(words[i])
            i += 1
    return " ".join(out).strip()


def file_ticket_drafts(window: list[tuple[int, dict[str, Any]]], staff_ids: frozenset[str]) -> list[TicketDraft]:
    drafts = []
    for _, msg in window:
        name = str(msg.get("text", "")).strip()
        mid = str(msg.get("message_id", ""))
        if not mid or str(msg.get("type", "")) not in FILE_TYPES or not _FILE_RE.match(name):
            continue
        if str(msg.get("from_id", "")) in staff_ids:
            continue
        unit = unit_from_filename(name)
        who = str(msg.get("from_name", "")).strip()
        drafts.append(
            TicketDraft(
                title=make_title(unit, "create_account", name),
                request_type="create_account",
                anchor_message_id=mid,
                source_message_ids=(mid,),
                customer_name=who,
                unit=unit,
                summary=f"Khách gửi file danh sách {name}.",
                confidence=0.8,
            )
        )
    return drafts


def classify_followup(msg: dict[str, Any]) -> str | None:
    """'close' / 'reopen' / None cho tin chat thường (tin có cả hai kiểu: ưu tiên reopen)."""
    if str(msg.get("type", "")) in FILE_TYPES:
        return None
    folded = _fold(str(msg.get("text", "")))
    if any(k in folded for k in _REOPEN):
        return "reopen"
    if any(k in folded for k in _CLOSE):
        return "close"
    return None
