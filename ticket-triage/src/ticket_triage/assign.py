"""Giao việc cho ticket mới. Cấu hình tùy chọn trong roster.json; không cấu hình thì không giao ai.

"assignees": [{"id": "<ID Zalo>", "name": "...", "jira_account_id": "...", "days": [1,2,3,4,5]}]   (days: 1=thứ Hai ... 7=Chủ nhật)
"assign_order": ["first_replier", "schedule", "round_robin"]   (mặc định như vậy; chạy lần lượt, người đầu tiên chọn được thì dừng)
- first_replier: nhân viên (nằm trong assignees) trả lời đầu tiên sau tin gốc trong cửa sổ.
- schedule: người có "days" chứa hôm nay; nhiều người thì chọn người đang ít ticket mở nhất.
- round_robin: người đang ít ticket mở nhất (mọi lúc).
(@tag chưa hỗ trợ: log chưa có thông tin mention.)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

DEFAULT_ORDER = ("first_replier", "schedule", "round_robin")


@dataclass(frozen=True)
class Assignee:
    id: str
    name: str = ""
    jira_account_id: str = ""
    days: tuple[int, ...] = ()


@dataclass(frozen=True)
class Assigner:
    assignees: tuple[Assignee, ...] = ()
    order: tuple[str, ...] = DEFAULT_ORDER

    @classmethod
    def from_config(cls, data: dict[str, Any]) -> "Assigner":
        people = tuple(
            Assignee(str(a["id"]), str(a.get("name", "")), str(a.get("jira_account_id", "")), tuple(int(d) for d in a.get("days", [])))
            for a in data.get("assignees", []) if a.get("id")
        )
        order = tuple(o for o in data.get("assign_order", DEFAULT_ORDER) if o in DEFAULT_ORDER) or DEFAULT_ORDER
        return cls(people, order)

    def choose(self, anchor_id: str, window: list[tuple[int, dict[str, Any]]], open_counts: dict[str, int], today: datetime) -> Assignee | None:
        if not self.assignees:
            return None
        by_id = {a.id: a for a in self.assignees}
        least = lambda people: min(people, key=lambda a: (open_counts.get(a.id, 0), a.id)) if people else None  # noqa: E731
        for strategy in self.order:
            if strategy == "first_replier":
                seen_anchor = False
                for _, msg in window:
                    if str(msg.get("message_id", "")) == anchor_id:
                        seen_anchor = True
                    elif seen_anchor and str(msg.get("from_id", "")) in by_id:
                        return by_id[str(msg["from_id"])]
            elif strategy == "schedule":
                pick = least([a for a in self.assignees if today.isoweekday() in a.days])
                if pick:
                    return pick
            elif strategy == "round_robin":
                return least(list(self.assignees))
        return None


def open_counts_of(tickets: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for t in tickets:
        if t.get("status") == "open" and t.get("assignee_id"):
            counts[t["assignee_id"]] = counts.get(t["assignee_id"], 0) + 1
    return counts
