"""Quét thư mục lịch sử: mỗi nhóm Zalo = một file <group_id>.jsonl và một cursor <group_id>.json."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .cursor import CursorStore
from .history import HistoryReader


@dataclass(frozen=True)
class GroupStatus:
    group_id: str
    total_lines: int
    cursor: int

    @property
    def pending(self) -> int:
        """Số dòng chưa xử lý. Không âm: cursor vượt tổng dòng (file bị cắt) coi như 0 chờ."""
        return max(0, self.total_lines - self.cursor)


def scan_inbox(history_dir: str | os.PathLike[str], cursor_dir: str | os.PathLike[str]) -> list[GroupStatus]:
    """Trả trạng thái từng nhóm, sắp xếp theo group_id. Chỉ đọc, không ghi gì."""
    history_dir, cursor_dir = Path(history_dir), Path(cursor_dir)
    if not history_dir.is_dir():
        return []
    statuses = []
    for file in sorted(history_dir.glob("*.jsonl")):
        group_id = file.stem
        statuses.append(
            GroupStatus(
                group_id=group_id,
                total_lines=HistoryReader(file).total_lines(),
                cursor=CursorStore(cursor_dir / f"{group_id}.json").get(),
            )
        )
    return statuses
