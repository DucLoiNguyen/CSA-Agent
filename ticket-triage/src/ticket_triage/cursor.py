"""Cursor = số dòng đã xử lý trong file lịch sử JSONL.

Dùng SỐ DÒNG chứ không dùng message_id: lịch sử chỉ được nối thêm cuối file nên số dòng là
vị trí duy nhất, đo được và kiểm tra được; message_id là chuỗi bất kỳ, nhầm giá trị thì không phát hiện ra.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .errors import CursorError


class CursorStore:
    """Lưu cursor vào một file JSON dạng {"line": N}."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)

    def get(self) -> int:
        """Trả cursor hiện tại; chưa có file thì là 0."""
        if not self.path.exists():
            return 0
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            line = data["line"]
        except (ValueError, KeyError, TypeError) as exc:
            raise CursorError(f"File cursor hỏng: {self.path}") from exc
        if not isinstance(line, int) or isinstance(line, bool) or line < 0:
            raise CursorError(f"Giá trị cursor không hợp lệ trong {self.path}: {line!r}")
        return line

    def advance(self, to_line: int, total_lines: int) -> None:
        """Dời cursor tới `to_line`. Chỉ nhận cursor <= to_line <= total_lines.

        Chốt chặn: từ chối giá trị lùi lại hoặc vượt quá số dòng thật, rồi mới ghi.
        Ghi bằng file tạm + đổi tên (nguyên tử) nên máy tắt giữa chừng không để lại file cursor dở dang.
        """
        current = self.get()
        if to_line < current:
            raise CursorError(f"Không được lùi cursor: hiện {current}, yêu cầu {to_line}")
        if to_line > total_lines:
            raise CursorError(f"Cursor vượt quá số dòng thật: yêu cầu {to_line}, tổng {total_lines}")
        self._write(to_line)

    def _write(self, line: int) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=self.path.name, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"line": line}, fh)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)  # nguyên tử trên cùng một ổ đĩa
        except BaseException:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass
            raise
