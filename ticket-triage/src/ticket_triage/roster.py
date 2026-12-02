"""Danh sách người: nhân viên CMC (lấy từ nhóm nội bộ CSA), nhân viên Misa (đối thủ, chỉ để lọc).

Nhân viên CMC = người đã nhắn trong nhóm nội bộ (log của logger). Có thể bổ sung tay bằng file roster.json:
{"staff_ids": ["..."], "misa_ids": ["..."], "misa_names": ["..."]}
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .guards import _fold
from .assign import Assigner
from .history import HistoryReader


@dataclass(frozen=True)
class Roster:
    staff_ids: frozenset[str] = frozenset()
    misa_ids: frozenset[str] = frozenset()
    misa_names: tuple[str, ...] = ()      # đã bỏ dấu, chữ thường
    internal_groups: frozenset[str] = frozenset()
    assigner: Assigner = Assigner()
    staff_names: tuple[str, ...] = ()      # nhân viên CMC nhận diện theo tên (đã bỏ dấu, chữ thường)

    def is_staff_name(self, msg: dict) -> bool:
        name = _fold(str(msg.get("from_name", "")))
        return any(n in name for n in self.staff_names)

    def is_misa(self, msg: dict) -> bool:
        if str(msg.get("from_id", "")) in self.misa_ids:
            return True
        name = _fold(str(msg.get("from_name", "")))
        return any(re.search(rf"\b{re.escape(n)}\b", name) for n in self.misa_names)


def senders_of(history_file: Path) -> set[str]:
    reader = HistoryReader(history_file)
    return {str(m.get("from_id", "")) for _, m in reader.read_from(0, 10**9) if m.get("from_id") and m.get("type") not in ("recall",)}


def load_roster(history_dir: str | Path, internal_groups: set[str], roster_file: str | Path | None = None) -> Roster:
    staff: set[str] = set()
    for gid in internal_groups:
        staff |= senders_of(Path(history_dir) / f"{gid}.jsonl")
    misa_ids: set[str] = set()
    misa_names: list[str] = []
    assigner = Assigner()
    staff_names: list[str] = []
    if roster_file and Path(roster_file).exists():
        data = json.loads(Path(roster_file).read_text(encoding="utf-8"))
        staff |= {str(x) for x in data.get("staff_ids", [])}
        misa_ids = {str(x) for x in data.get("misa_ids", [])}
        misa_names = [_fold(str(n)).strip() for n in data.get("misa_names", []) if str(n).strip()]
        assigner = Assigner.from_config(data)
        staff_names = [_fold(str(n)).strip() for n in data.get("staff_names", []) if str(n).strip()]
        staff |= {a.id for a in assigner.assignees}
    # Người vừa là Misa vừa trong danh sách nhân viên: coi là Misa (không được tạo/đóng ticket thay CMC)
    staff -= misa_ids
    return Roster(frozenset(staff), frozenset(misa_ids), tuple(misa_names), frozenset(internal_groups), assigner, tuple(staff_names))
