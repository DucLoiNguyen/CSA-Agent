"""Biến cửa sổ tin nhắn thành đề xuất ticket bằng LLM (chưa ghi sổ, chưa dời cursor)."""
from __future__ import annotations

import json
import re
from importlib import resources
from typing import Any

from .errors import LlmError
from .llm import ChatClient
from .models import REQUEST_TYPES, TicketDraft
from .rules import standard_title


def load_system_prompt() -> str:
    return resources.files("ticket_triage").joinpath("prompts/triage_system.md").read_text(encoding="utf-8")


def build_user_prompt(window: list[tuple[int, dict[str, Any]]]) -> str:
    """Mỗi tin một dòng: [mã] người gửi (loại): nội dung. Mã là message_id để model trích dẫn lại."""
    lines = ["Cửa sổ tin nhắn (cũ -> mới):"]
    for _, msg in window:
        text = str(msg.get("text", "")).replace("\n", " ")
        lines.append(f"[{msg.get('message_id', '?')}] {msg.get('from_name', '?')} ({msg.get('type', '')}): {text}")
    return "\n".join(lines)


def _extract_json(text: str) -> Any:
    """Chấp nhận JSON trần hoặc bọc trong ```json ... ```; lấy cặp {} ngoài cùng."""
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise LlmError("Model không trả về JSON")
    try:
        return json.loads(cleaned[start : end + 1])
    except ValueError as exc:
        raise LlmError("JSON của model bị hỏng") from exc


def parse_tickets(text: str, valid_ids: set[str]) -> tuple[list[TicketDraft], list[str]]:
    """Kiểm tra từng ticket; trả (ticket hợp lệ, danh sách cảnh báo cho ticket bị bỏ).

    Không tin model: mã tin neo phải có trong cửa sổ, mã nguồn lạ bị lọc, loại lạ thành "other".
    """
    data = _extract_json(text)
    items = data.get("tickets") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise LlmError('Thiếu khoá "tickets" (danh sách)')
    drafts: list[TicketDraft] = []
    warnings: list[str] = []
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            warnings.append(f"ticket #{i}: không phải đối tượng")
            continue
        anchor = str(item.get("anchor_message_id", "")).strip()  # model hay trả số nguyên: ép về chuỗi
        if anchor not in valid_ids:
            warnings.append(f"ticket #{i}: mã tin neo {anchor!r} không có trong cửa sổ, bỏ")
            continue
        title = str(item.get("title", "")).strip()
        if not title:
            warnings.append(f"ticket #{i}: thiếu tiêu đề, bỏ")
            continue
        sources = [str(m).strip() for m in item.get("source_message_ids") or []]
        sources = [m for m in dict.fromkeys(sources) if m in valid_ids]
        if anchor not in sources:
            sources.insert(0, anchor)
        rtype = str(item.get("request_type", "other")).strip()
        rtype = rtype if rtype in REQUEST_TYPES else "other"
        unit = str(item.get("unit", "")).strip()
        platform = {"clex": "Clex", "misa": "Misa"}.get(str(item.get("platform", "")).strip().lower(), "")
        try:
            confidence = min(1.0, max(0.0, float(item.get("confidence", 0.5))))
        except (TypeError, ValueError):
            confidence = 0.5
        drafts.append(
            TicketDraft(
                title=standard_title(title, unit, rtype),
                request_type=rtype,
                anchor_message_id=anchor,
                source_message_ids=tuple(sources),
                customer_name=str(item.get("customer_name", "")).strip(),
                unit=unit,
                platform=platform,
                summary=str(item.get("summary", "")).strip(),
                confidence=confidence,
            )
        )
    return drafts, warnings


def propose_tickets(window: list[tuple[int, dict[str, Any]]], client: ChatClient) -> tuple[list[TicketDraft], list[str]]:
    """Một lần gọi model cho cả cửa sổ. Cửa sổ rỗng thì không gọi model."""
    if not window:
        return [], []
    valid_ids = {str(msg.get("message_id", "")) for _, msg in window}
    reply = client.complete(load_system_prompt(), build_user_prompt(window))
    return parse_tickets(reply, valid_ids)
