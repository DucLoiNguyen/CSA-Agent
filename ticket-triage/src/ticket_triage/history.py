"""Đọc file lịch sử tin nhắn JSONL (mỗi dòng một tin, UTF-8)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

MAX_WINDOW_LINES = 40


class HistoryReader:
    """Đọc lịch sử của một nhóm. Chỉ đọc, không bao giờ ghi vào file lịch sử."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)

    def _lines(self) -> list[str]:
        if not self.path.exists():
            return []
        return self.path.read_text(encoding="utf-8").splitlines()

    def total_lines(self) -> int:
        """Số dòng hiện có trong file (dòng trống vẫn tính, để khớp số dòng của cursor)."""
        return len(self._lines())

    def read_from(self, line: int, limit: int = MAX_WINDOW_LINES) -> list[tuple[int, dict[str, Any]]]:
        """Trả tối đa `limit` tin kể từ sau dòng `line`, dạng [(số_dòng_1_based, tin)].

        `line` là cursor (số dòng đã xử lý), nên tin đầu tiên trả về nằm ở dòng line + 1.
        Dòng trống hoặc JSON hỏng bị bỏ qua (số dòng vẫn được tính).
        """
        out: list[tuple[int, dict[str, Any]]] = []
        for number, raw in enumerate(self._lines(), start=1):
            if number <= line:
                continue
            if len(out) >= limit:
                break
            raw = raw.strip()
            if not raw:
                continue
            try:
                message = json.loads(raw)
            except ValueError:
                continue
            if isinstance(message, dict):
                out.append((number, message))
        return out
