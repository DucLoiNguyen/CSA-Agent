"""Xử lý một nhóm: cửa sổ tin -> model đề xuất -> ghi sổ -> dời cursor.

Thứ tự quan trọng: cursor chỉ dời SAU khi sổ đã ghi xong. Máy tắt giữa chừng thì lần sau xử lý
lại cùng cửa sổ, và chống trùng của sổ ngăn tạo ticket lặp (thà xử lý lại còn hơn mất yêu cầu).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .cursor import CursorStore
from .history import MAX_WINDOW_LINES, HistoryReader
from .errors import LlmError
from .guards import review_drafts
from .ledger import TicketLedger
from .llm import ChatClient
from .triage import propose_tickets


@dataclass
class GroupResult:
    group_id: str
    created: list[str] = field(default_factory=list)          # key ticket mới
    duplicates: list[str] = field(default_factory=list)       # "tin neo -> key ticket cũ"
    warnings: list[str] = field(default_factory=list)
    advanced_to: int | None = None                            # None = không dời (dry-run hoặc không có tin)


def process_group(
    group_id: str,
    history_file: Path,
    cursor_file: Path,
    ledger: TicketLedger,
    client: ChatClient,
    limit: int = MAX_WINDOW_LINES,
    dry_run: bool = False,
    now: datetime | None = None,
    staff_ids: frozenset[str] = frozenset(),
) -> GroupResult:
    """Xử lý tối đa `limit` dòng mới của một nhóm. Lỗi model (LlmError) lan lên, cursor không đổi."""
    history, cursor = HistoryReader(history_file), CursorStore(cursor_file)
    result = GroupResult(group_id)
    start = cursor.get()
    window = history.read_from(start, limit)
    # dòng cuối của cửa sổ tính cả dòng trống/hỏng bị bỏ qua, để cursor đi qua hết các dòng đã xét
    end_line = min(history.total_lines(), start + limit)
    if end_line <= start:
        return result
    try:
        drafts, result.warnings = propose_tickets(window, client)
    except LlmError as exc:  # trả lời hỏng (không phải lỗi mạng): thử lại 1 lần rồi mới bỏ cuộc
        result.warnings.append(f"model lần 1 lỗi ({exc}), thử lại")
        drafts, more = propose_tickets(window, client)
        result.warnings += more
    covered = {m for d in drafts for m in d.source_message_ids}
    extra = review_drafts(window, covered, staff_ids)
    if extra:
        result.warnings.append(f"{len(extra)} tin giống yêu cầu mà model bỏ sót, tạo ticket [Cần xem]")
    drafts = drafts + extra
    if dry_run:
        result.created = [f"(thử) {d.title}" for d in drafts]
        return result
    for draft in drafts:
        added = ledger.add(group_id, draft, now)
        if added.ticket:
            result.created.append(added.ticket["key"])
        else:
            result.duplicates.append(f"{draft.anchor_message_id} -> {added.duplicate_of}")
    cursor.advance(end_line, history.total_lines())
    result.advanced_to = end_line
    return result
