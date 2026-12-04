#!/usr/bin/env python3
"""Gửi cảnh báo CSA tới mọi kênh đã cấu hình: Teams (webhook) và/hoặc Telegram (bot chỉ gửi, tuỳ chọn).

  notify.py --title "Tiêu đề" --text "Nội dung" [--key KHOÁ --cooldown GIÂY] [--urgent]

Cấu hình trong ~/.config/ticket-triage.env (bí mật, không commit, không in ra log):
  CSA_TG_ALERT_TOKEN=<token bot cảnh báo>   CSA_TG_CHAT_ID=<chat id của bạn>
  TEAMS_WEBHOOK_URL=<url>                    (tuỳ chọn, giữ như cũ)
  CSA_QUIET_HOURS=22-7                       tuỳ chọn, giờ yên lặng: chỉ gửi tin --urgent (mặc định trống = báo 24/7)
Bot cảnh báo KHÁC bot của Claude Code (lớp 2): bot này chỉ gọi sendMessage, không đọc tin.
--key + --cooldown: cùng khoá thì chỉ gửi lại sau `cooldown` giây.
Chưa cấu hình kênh nào: im lặng thoát mã 0. Lỗi gửi chỉ in ra stderr, luôn thoát mã 0.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import teams_notify  # noqa: E402

TG_MAX = 4000


def in_quiet_hours(spec: str, hour: int) -> bool:
    """spec "22-7": từ 22h đến trước 7h. Rỗng hoặc sai cú pháp = không có giờ yên lặng."""
    try:
        start, end = (int(x) for x in spec.split("-"))
    except ValueError:
        return False
    if start == end:
        return False
    return start <= hour < end if start < end else hour >= start or hour < end


def tg_text(title: str, text: str) -> str:
    return f"{title}\nMáy: {socket.gethostname()}\n\n{text}"[:TG_MAX]


def send_telegram(token: str, chat_id: str, title: str, text: str, timeout: float = 15) -> bool:
    base = os.environ.get("CSA_TG_API", "https://api.telegram.org").rstrip("/")
    data = json.dumps({"chat_id": chat_id, "text": tg_text(title, text), "disable_web_page_preview": True}).encode()
    req = urllib.request.Request(f"{base}/bot{token}/sendMessage", data=data,
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except urllib.error.HTTPError as exc:  # không in URL: URL chứa token
        print(f"Không gửi được Telegram: HTTP {exc.code}", file=sys.stderr)
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
        print(f"Không gửi được Telegram: {type(exc).__name__}", file=sys.stderr)
    return False


def main(argv: list[str] | None = None, now: float | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", required=True)
    ap.add_argument("--text", default="")
    ap.add_argument("--key", default="")
    ap.add_argument("--cooldown", type=float, default=0)
    ap.add_argument("--urgent", action="store_true", help="vẫn gửi trong giờ yên lặng")
    args = ap.parse_args(argv)
    env = os.environ
    token, chat = env.get("CSA_TG_ALERT_TOKEN", "").strip(), env.get("CSA_TG_CHAT_ID", "").strip()
    teams = env.get("TEAMS_WEBHOOK_URL", "").strip()
    if not ((token and chat) or teams):
        return 0
    now = time.time() if now is None else now
    hour = datetime.fromtimestamp(now, ZoneInfo(env.get("CSA_TZ", "Asia/Ho_Chi_Minh"))).hour
    if not args.urgent and in_quiet_hours(env.get("CSA_QUIET_HOURS", ""), hour):
        print(f"Giờ yên lặng, không gửi: {args.title}", file=sys.stderr)
        return 0
    state = Path(env.get("CSA_NOTIFY_STATE", str(Path.home() / ".local/state/csa-notify")))
    if teams_notify.throttled(args.key, args.cooldown, state, now):
        return 0
    if token and chat:
        send_telegram(token, chat, args.title, args.text)
    if teams:
        teams_notify.send(teams, args.title, args.text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
