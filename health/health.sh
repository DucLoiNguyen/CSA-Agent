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
WARNS=()
warn() { echo "CẢNH BÁO: $*"; bad=1; WARNS+=("$*"); }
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

# lỗi trong log logger 10 phút gần đây (dòng có "Lỗi"/"⚠"; bỏ qua cảnh báo Atlas tạm thời vẫn được tính vì đáng chú ý)
errs=$(journalctl -u zalo-logger --since "10 min ago" --no-pager 2>/dev/null | grep -cE "Lỗi|⚠|Error" || true)
[ "${errs:-0}" -eq 0 ] && ok "log logger 10 phút qua không có lỗi" || warn "log logger có ${errs} dòng lỗi/cảnh báo trong 10 phút (xem: journalctl -u zalo-logger --since '10 min ago')"

# Báo Teams: chỉ khi tập cảnh báo THAY ĐỔI (hoặc sau 3 giờ vẫn còn), và báo phục hồi khi hết
NOTIFY="$(dirname "$0")/../notify/teams_notify.py"
NSTATE="${CSA_NOTIFY_STATE:-$HOME/.local/state/csa-notify}"; mkdir -p "$NSTATE"
if [ "$bad" -eq 1 ]; then
  msg=$(printf '%s\n' "${WARNS[@]}")
  python3 "$NOTIFY" --title "CSA: có cảnh báo hệ thống" --text "$msg" --key "health:$(printf '%s' "$msg" | sha1sum | cut -c1-12)" --cooldown 10800
  touch "$NSTATE/health.bad"
elif [ -f "$NSTATE/health.bad" ]; then
  python3 "$NOTIFY" --title "CSA: hệ thống đã phục hồi" --text "Mọi kiểm tra đều OK."
  rm -f "$NSTATE/health.bad"
fi
exit $bad
