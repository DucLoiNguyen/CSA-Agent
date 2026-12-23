#!/usr/bin/env bash
# Nạp cấu hình rồi chạy duty_reminder.py (timer csa-duty@today / csa-duty@tomorrow gọi; chạy tay cũng dùng file này).
#   ./duty-reminder/duty-reminder.sh login | check | test --to EMAIL
#   ./duty-reminder/duty-reminder.sh remind --when today|tomorrow [--dry-run]
set -euo pipefail
ENV_FILE="${TICKET_TRIAGE_ENV:-$HOME/.config/ticket-triage.env}"
[ -f "$ENV_FILE" ] || { echo "LỖI: thiếu $ENV_FILE"; exit 1; }
set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a
export PYTHONDONTWRITEBYTECODE=1
exec python3 "$(cd "$(dirname "$0")" && pwd)/duty_reminder.py" "$@"
