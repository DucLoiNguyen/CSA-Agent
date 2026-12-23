#!/usr/bin/env python3
"""PreToolUse: chặn Claude đọc bí mật / dữ liệu khách và chạy lệnh cấm trên VM. Thoát mã 2 = chặn, lý do in ra stderr.
Lớp bảo vệ thứ hai sau permissions.deny trong .claude/settings.json; không thay được việc người dùng xem lệnh trước khi duyệt."""
import json
import re
import sys

SECRET_PATHS = [
    r"(^|[/\s'\"=])\.env(?![.\w-]*example)\b",          # .env (cho phép .env.example)
    r"ticket-triage\.env", r"zalo-logger/data\b", r"(^|[\s/'\"])data/(credentials|hermes-history|start\.log|.*\.db)",
    r"credentials\.json", r"zalo-logger/config/config\.json", r"\.9router\b", r"\.ssh\b", r"\.hermes/.*\.env",
    r"/proc/\d+/environ", r"/proc/self/environ", r"cs_config\.json", r"\.sqlite\b", r"\.db\b",
    r"\.claude/channels\b", r"\.claude/\.credentials", r"\.config/csa-claude", r"rclone\.conf\b", r"csa-duty-(token|webhooks)\b", r"\.bash_history\b",
]
FORBIDDEN_CMDS = [
    (r"\bnpm\s+(start|run\s+(dev|start|login))\b|node\s+src/(start|login)\.js",
     "Không chạy logger/login tay khi service đang chạy (Zalo chỉ cho 1 listener). Dùng systemctl; login phải do người làm."),
    (r"\b(printenv|env)\s*($|\|)|\bset\s*($|\|)|\bdeclare\s+-x?p\b|\bexport\s+-p\b", "Không in biến môi trường (có token)."),
    (r"\bsource\s+(?!\S*nvm\.sh)|(^|[;&|]\s*)\.\s+(?!\S*nvm\.sh)\S", "Không source file env trong phiên Claude (chỉ được ~/.nvm/nvm.sh); script tự source."),
    (r"\bgit\s+push\b", "Không push từ VM; người dùng tự push."),
    (r"\brm\s+-[a-zA-Z]*r|\bshred\b|\btruncate\b|\bmkfs\b|\bdd\s+if=", "Lệnh xoá/ghi đè: phải hỏi người dùng và để họ tự chạy."),
    (r"systemctl\s+(--user\s+)?(disable|mask|edit)\b|\bkill\s+-9\b|\bpkill\b|\breboot\b|\bshutdown\b",
     "Thao tác khó hoàn tác: hỏi người dùng trước."),
    (r"journalctl\b[^|]*zalo-logger(?![^\n]*grep\s+-v\s+['\"] \| ['\"])",
     "Log zalo-logger có nội dung tin khách: thêm  | grep -v ' | '  vào lệnh để bỏ dòng tin nhắn."),
    (r"\bhermes\b.*\b(config|env|auth)\b.*\b(show|get|print|cat)\b", "Không in cấu hình/khoá Hermes."),
    (r"\b(stop|restart|kill)\b.*\bcsa-claude\b|\bcsa-claude\b.*\b(stop|restart|kill)\b|tmux\b.*\bkill", "Đây là chính phiên Claude đang nói chuyện với bạn qua Telegram: tự tắt sẽ mất kênh. Người dùng tự làm."),
    (r"\brclone\s+config\s+(show|dump)\b", "Không in cấu hình rclone (có token Microsoft)."),
    (r"api\.telegram\.org|hc-ping\.com|webhook\.office|logic\.azure|powerplatform", "Không tự gửi tin ra ngoài; trả lời qua kênh Telegram của phiên này."),
]


def block(msg: str) -> None:
    print(f"Bị chặn bởi .claude/hooks/guard.py: {msg}", file=sys.stderr)
    sys.exit(2)


def main() -> None:
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return
    tool = data.get("tool_name", "")
    ti = data.get("tool_input") or {}
    if tool == "Bash":
        cmd = ti.get("command", "")
        for pat, why in FORBIDDEN_CMDS:
            if re.search(pat, cmd, re.M):
                block(why)
        targets = [cmd]
    else:
        targets = [str(ti.get(k, "")) for k in ("file_path", "path", "pattern", "notebook_path")]
    for t in targets:
        for pat in SECRET_PATHS:
            if re.search(pat, t):
                block(f"đụng tới bí mật/dữ liệu khách ({pat}). Dùng health/collect-status.sh (đã che) hoặc hỏi người dùng.")


if __name__ == "__main__":
    main()
