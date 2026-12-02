"""Xử lý một nhóm: cửa sổ tin -> model đề xuất -> ghi sổ -> dời cursor.

Thứ tự quan trọng: cursor chỉ dời SAU khi sổ đã ghi xong. Máy tắt giữa chừng thì lần sau xử lý
lại cùng cửa sổ, và chống trùng của sổ ngăn tạo ticket lặp (thà xử lý lại còn hơn mất yêu cầu).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .cursor import CursorStore
from .history import MAX_WINDOW_LINES, HistoryReader
from .errors import LlmError
from .guards import review_drafts
from .assign import open_counts_of
from .ledger import STATUS_OPEN, STATUS_RESOLVED, TicketLedger
from .llm import ChatClient
from .roster import Roster
from .rules import classify_followup, file_ticket_drafts
from .triage import propose_tickets


@dataclass
class GroupResult:
    group_id: str
    created: list[str] = field(default_factory=list)          # key ticket mới
    duplicates: list[str] = field(default_factory=list)       # "tin neo -> key ticket cũ"
    warnings: list[str] = field(default_factory=list)
    skipped: str = ""                                          # lý do bỏ lượt (cursor giữ nguyên)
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
    roster: Roster | None = None,
    quiet_seconds: float = 0,
    now_ts: float | None = None,
    max_wait_seconds: float = 900,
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
    if roster:
        staff_ids = staff_ids | roster.staff_ids
        if roster.staff_names:   # nhân viên khai báo theo tên: lấy ID của họ từ chính cửa sổ tin này
            staff_ids = staff_ids | {str(m.get("from_id", "")) for _, m in window if roster.is_staff_name(m)}
        if group_id in roster.internal_groups:   # nhóm nội bộ chỉ dùng để lấy danh sách nhân viên, không tạo ticket
            result.skipped = "nhóm nội bộ"
            if not dry_run:
                cursor.advance(end_line, history.total_lines())
                result.advanced_to = end_line
            return result
        window = [(n, m) for n, m in window if not roster.is_misa(m)]   # tin của Misa: bỏ qua hẳn
    if quiet_seconds and end_line >= history.total_lines() and window:
        last = window[-1][1]
        ts = float(last.get("timestamp") or 0)
        now_s = now_ts if now_ts is not None else time.time()
        oldest = float(window[0][1].get("timestamp") or now_s)
        # chờ khách nhắn xong, nhưng nhóm đông chat liên tục không được chờ mãi: tin chờ quá max_wait thì xử lý luôn
        if str(last.get("from_id", "")) not in staff_ids and ts and now_s - ts < quiet_seconds and now_s - oldest < max_wait_seconds:
            result.skipped = f"khách còn đang nhắn (<{int(quiet_seconds)}s)"
            return result
    rule_drafts = file_ticket_drafts(window, staff_ids)          # việc rõ ràng: code làm, khỏi hỏi model
    ruled = {d.anchor_message_id for d in rule_drafts}
    rest = [(n, m) for n, m in window if str(m.get("message_id", "")) not in ruled]
    try:
        drafts, result.warnings = propose_tickets(rest, client)
    except LlmError as exc:  # trả lời hỏng (không phải lỗi mạng): thử lại 1 lần rồi mới bỏ cuộc
        result.warnings.append(f"model lần 1 lỗi ({exc}), thử lại")
        drafts, more = propose_tickets(rest, client)
        result.warnings += more
    drafts = rule_drafts + drafts
    covered = {m for d in drafts for m in d.source_message_ids}
    extra = review_drafts(rest, covered, staff_ids)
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
            if roster and roster.assigner.assignees:
                who = roster.assigner.choose(draft.anchor_message_id, window, open_counts_of(ledger.tickets()), now or datetime.now())
                if who:
                    ledger._append({"key": added.ticket["key"], "assignee_id": who.id, "assignee_name": who.name, "assignee_jira": who.jira_account_id})
        else:
            result.duplicates.append(f"{draft.anchor_message_id} -> {added.duplicate_of}")
    _apply_followups(window, ledger, group_id, staff_ids, result, now)
    cursor.advance(end_line, history.total_lines())
    result.advanced_to = end_line
    return result


def _apply_followups(window, ledger, group_id, staff_ids, result, now) -> None:
    """Khách chốt "xong rồi" -> đóng ticket mới nhất của nhóm; khách báo "vẫn lỗi" -> mở lại."""
    for _, msg in window:
        if str(msg.get("from_id", "")) in staff_ids:
            continue
        kind = classify_followup(msg)
        latest = ledger.latest_for_group(group_id) if kind else None
        if not latest:
            continue
        if kind == "close" and latest.get("status") == STATUS_OPEN and latest.get("anchor_message_id") != msg.get("message_id"):
            ledger.set_status(latest["key"], STATUS_RESOLVED, now)
            result.warnings.append(f"đóng {latest['key']} theo tin {msg.get('message_id')}")
        elif kind == "reopen" and latest.get("status") == STATUS_RESOLVED:
            ledger.set_status(latest["key"], STATUS_OPEN, now)
            result.warnings.append(f"mở lại {latest['key']} theo tin {msg.get('message_id')}")
