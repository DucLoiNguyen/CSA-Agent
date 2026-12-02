#!/usr/bin/env bash
# Khối 4: kiểm tra sức khoẻ, in 1 dòng mỗi mục (OK/CẢNH BÁO). Thoát mã 1 nếu có cảnh báo.
# Chạy tay: ./health/health.sh   |   timer: sudo systemctl enable --now csa-health.timer (xem health/README.md)
set -uo pipefail
ENV_FILE="${TICKET_TRIAGE_ENV:-$HOME/.config/ticket-triage.env}"
# shellcheck disable=SC1090
[ -f "$ENV_FILE" ] && { set -a; source "$ENV_FILE"; set +a; }
HISTORY_DIR="${ZALO_HISTORY_DIR:-$HOME/CSA-Agent/zalo-logger/data/hermes-history}"
STATE_DIR="${TICKET_STATE_DIR:-$HOME/.local/state/ticket-triage}"
MAX_QUIET_HOURS="${HEALTH_MAX_QUIET_HOURS:-6}"
bad=0
warn() { echo "CẢNH BÁO: $*"; bad=1; }
ok() { echo "OK: $*"; }

for unit in 9router zalo-logger; do
  systemctl is-active --quiet "$unit" && ok "service $unit chạy" || warn "service $unit KHÔNG chạy"
done
systemctl is-active --quiet zalo-export.timer && ok "timer zalo-export chạy" || warn "timer zalo-export KHÔNG chạy"

code=$(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1:20128/v1/models || true)
[ "$code" = "200" ] && ok "9router /v1/models 200" || warn "9router /v1/models trả $code"

# tin mới nhất trong lịch sử không quá cũ (giờ làm việc 7-19 giờ, thứ Hai-Sáu mới kiểm)
if [ "$(date +%u)" -le 5 ] && [ "$(date +%H)" -ge 8 ] && [ "$(date +%H)" -lt 19 ]; then
  newest=$(find "$HISTORY_DIR" -name '*.jsonl' -printf '%T@\n' 2>/dev/null | sort -n | tail -1)
  if [ -z "$newest" ]; then warn "chưa có file lịch sử nào trong $HISTORY_DIR"
  else
    age_h=$(( ($(date +%s) - ${newest%.*}) / 3600 ))
    [ "$age_h" -lt "$MAX_QUIET_HOURS" ] && ok "tin mới nhất cách đây ${age_h}h" || warn "không có tin mới ${age_h}h (logger mất kết nối?)"
  fi
fi

# lượt triage gần nhất (file sổ được ghi hoặc khoá chạy)
if [ -f "$STATE_DIR/.run.lock" ]; then
  age_m=$(( ($(date +%s) - $(stat -c %Y "$STATE_DIR/.run.lock")) / 60 ))
  [ "$age_m" -lt 90 ] && ok "triage chạy lần cuối ${age_m} phút trước" || warn "triage chưa chạy ${age_m} phút (cron tạm dừng hoặc gateway chưa chạy?)"
fi

used=$(df --output=pcent / | tail -1 | tr -dc '0-9')
[ "$used" -lt 90 ] && ok "đĩa dùng ${used}%" || warn "đĩa dùng ${used}%"
exit $bad
