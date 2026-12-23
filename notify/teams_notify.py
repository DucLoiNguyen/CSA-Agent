#!/usr/bin/env python3
"""Gửi cảnh báo vào kênh Microsoft Teams qua webhook (Workflows "Post to a channel when a webhook request is received").

  TEAMS_WEBHOOK_URL=<url>   trong ~/.config/ticket-triage.env (bí mật: ai có URL là đăng được vào kênh; không commit)
  teams_notify.py --title "Tiêu đề" --text "Nội dung" [--key KHOÁ --cooldown GIÂY]
--key + --cooldown: cùng khoá thì chỉ gửi lại sau `cooldown` giây (chống spam khi lỗi kéo dài).
Chưa có TEAMS_WEBHOOK_URL: im lặng thoát mã 0 (chưa cấu hình thì hệ thống vẫn chạy bình thường).
Không bao giờ làm hỏng tiến trình gọi nó: lỗi gửi chỉ in ra stderr và thoát mã 0.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

MAX_TEXT = 1500


def build_payload(title: str, text: str) -> dict:
    body = [
        {"type": "TextBlock", "text": title[:200], "weight": "Bolder", "size": "Medium", "wrap": True},
        {"type": "TextBlock", "text": f"Máy: {socket.gethostname()}", "isSubtle": True, "wrap": True},
        {"type": "TextBlock", "text": text[:MAX_TEXT], "wrap": True},
    ]
    card = {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard", "version": "1.4", "body": body}
    return {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": card}]}


def throttled(key: str, cooldown: float, state_dir: Path, now: float) -> bool:
    """True nếu khoá này vừa gửi trong `cooldown` giây (nên bỏ qua). Ghi mốc gửi khi không bị chặn."""
    if not key or cooldown <= 0:
        return False
    state_dir.mkdir(parents=True, exist_ok=True)
    marker = state_dir / hashlib.sha1(key.encode()).hexdigest()
    try:
        if now - float(marker.read_text()) < cooldown:
            return True
    except (OSError, ValueError):
        pass
    marker.write_text(str(now))
    return False


def send(url: str, title: str, text: str, timeout: float = 15) -> bool:
    return post(url, build_payload(title, text), timeout)


def post(url: str, payload: dict, timeout: float = 15) -> bool:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        print(f"Không gửi được Teams: {exc}", file=sys.stderr)
        return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", required=True)
    ap.add_argument("--text", default="")
    ap.add_argument("--key", default="")
    ap.add_argument("--cooldown", type=float, default=0)
    args = ap.parse_args(argv)
    url = os.environ.get("TEAMS_WEBHOOK_URL", "").strip()
    if not url:
        return 0
    state = Path(os.environ.get("CSA_NOTIFY_STATE", str(Path.home() / ".local/state/csa-notify")))
    if throttled(args.key, args.cooldown, state, time.time()):
        return 0
    send(url, args.title, args.text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
