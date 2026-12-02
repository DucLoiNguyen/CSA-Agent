"""Sổ ticket (ledger): file JSONL chỉ nối thêm, mỗi dòng một sự kiện của ticket.

Dòng sau đè dòng trước cùng `key` (giống cách sổ kế toán: không sửa, chỉ ghi thêm). Nhờ vậy
một lần ghi dở dang chỉ làm mất tối đa dòng cuối, không hỏng cả sổ.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .errors import LedgerError
from .models import TicketDraft

STATUS_OPEN = "open"
STATUS_RESOLVED = "resolved"


@dataclass(frozen=True)
class AddResult:
    ticket: dict[str, Any] | None   # ticket mới; None nếu là bản trùng
    duplicate_of: str | None        # key của ticket cũ đã phủ tin này


class TicketLedger:
    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)

    def _events(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        events = []
        for number, raw in enumerate(self.path.read_text(encoding="utf-8").splitlines(), start=1):
            if not raw.strip():
                continue
            try:
                event = json.loads(raw)
            except ValueError as exc:
                raise LedgerError(f"Dòng {number} của sổ {self.path} bị hỏng") from exc
            events.append(event)
        return events

    def tickets(self) -> list[dict[str, Any]]:
        """Trạng thái hiện tại của mọi ticket (dòng sau đè dòng trước), theo thứ tự tạo."""
        latest: dict[str, dict[str, Any]] = {}
        for event in self._events():
            latest[event["key"]] = {**latest.get(event["key"], {}), **event}
        return list(latest.values())

    def find_covering(self, group_id: str, message_ids: set[str]) -> str | None:
        """Trả key ticket cũ cùng nhóm đã có tin neo hoặc tin nguồn trùng với `message_ids`."""
        for ticket in self.tickets():
            if ticket.get("group_id") != group_id:
                continue
            seen = {ticket.get("anchor_message_id", "")} | set(ticket.get("source_message_ids", []))
            if seen & message_ids:
                return ticket["key"]
        return None

    def add(self, group_id: str, draft: TicketDraft, now: datetime | None = None) -> AddResult:
        """Thêm ticket. Nếu tin neo/tin nguồn đã được ticket cũ phủ thì không thêm (chống trùng)."""
        covered_by = self.find_covering(group_id, {draft.anchor_message_id, *draft.source_message_ids})
        if covered_by:
            return AddResult(None, covered_by)
        existing = self.tickets()
        key = f"T-{len(existing) + 1:05d}"
        record = {
            "key": key,
            "group_id": group_id,
            "status": STATUS_OPEN,
            "created_at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
            **draft.to_dict(),
        }
        self._append(record)
        return AddResult(record, None)

    def set_status(self, key: str, status: str, now: datetime | None = None) -> None:
        self._append({"key": key, "status": status, "updated_at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")})

    def latest_for_group(self, group_id: str) -> dict[str, Any] | None:
        """Ticket mới nhất (theo thứ tự tạo) của nhóm; None nếu chưa có."""
        mine = [t for t in self.tickets() if t.get("group_id") == group_id]
        return mine[-1] if mine else None

    def _append(self, record: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, ensure_ascii=False) + "\n"
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())  # ghi xuống đĩa xong mới coi là đã lưu (cursor chỉ dời sau bước này)
