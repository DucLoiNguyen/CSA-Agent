"""Xuất sổ ticket ra CSV (UTF-8 có BOM để Excel mở đúng tiếng Việt)."""
from __future__ import annotations

import csv
import os
from pathlib import Path
from typing import Any

COLUMNS = ("key", "status", "created_at", "group_id", "unit", "request_type", "title", "customer_name", "assignee_name", "summary", "anchor_message_id", "confidence")


def export_csv(tickets: list[dict[str, Any]], path: str | os.PathLike[str]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(tickets)
    os.replace(tmp, target)  # ghi nguyên tử: người đang mở file không thấy bản dở
