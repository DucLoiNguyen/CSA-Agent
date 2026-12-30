#!/usr/bin/env bash
# Nạp cấu hình rồi chạy duty_reminder.py (timer csa-duty gọi mỗi 15 phút; chạy tay cũng dùng file này).
#   ./duty-reminder/duty-reminder.sh login | check | test --to TÊN [--when today|tomorrow]
#   ./duty-reminder/duty-reminder.sh on | off [TÊN, TÊN] | status   bật, tắt (mọi người hoặc từng người), xem trạng thái
#   ./duty-reminder/duty-reminder.sh remind [--dry-run [--at 11:45]]
set -euo pipefail
ENV_FILE="${TICKET_TRIAGE_ENV:-$HOME/.config/ticket-triage.env}"
[ -f "$ENV_FILE" ] || { echo "LỖI: thiếu $ENV_FILE"; exit 1; }
set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a
export PYTHONDONTWRITEBYTECODE=1
exec python3 "$(cd "$(dirname "$0")" && pwd)/duty_reminder.py" "$@"
