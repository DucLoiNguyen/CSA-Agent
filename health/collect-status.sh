#!/usr/bin/env bash
# Thu thập trạng thái + log lỗi vào MỘT file để gửi người hỗ trợ. Đã lọc: khoá/token/URL webhook, nội dung tin nhắn khách.
#   ./health/collect-status.sh [--since "24 hours ago"]   -> ~/csa-status-<ngày giờ>.txt
set -uo pipefail
SINCE="24 hours ago"; [ "${1:-}" = "--since" ] && SINCE="${2:-$SINCE}"
ENV_FILE="${TICKET_TRIAGE_ENV:-$HOME/.config/ticket-triage.env}"
[ -f "$ENV_FILE" ] && { set -a; source "$ENV_FILE"; set +a; }
REPO="${TICKET_TRIAGE_REPO:-$HOME/CSA-Agent}"
OUT="$HOME/csa-status-$(date +%Y%m%d-%H%M).txt"
redact() { sed -E 's#(API_KEY|TOKEN|SECRET|PASSWORD|MONGODB_URI|WEBHOOK_URL)=[^ ]*#\1=***#g; s#(sig|key|token)=[A-Za-z0-9._%~-]+#\1=***#g; s#mongodb(\+srv)?://[^ ]+#mongodb://***#g; s#https://[A-Za-z0-9.-]*(powerplatform|logic\.azure)[^ ]*#https://***webhook***#g'; }
sec() { printf '\n===== %s =====\n' "$1"; }
{
  echo "Báo cáo trạng thái lúc $(date '+%F %T %Z') (từ: $SINCE)"; uname -srm; uptime -p
  sec "Dịch vụ (systemd)"
  for u in 9router zalo-logger zalo-export.timer; do printf '%-22s %s\n' "$u" "$(systemctl is-active "$u" 2>&1) / $(systemctl is-enabled "$u" 2>&1)"; done
  for u in hermes-gateway csa-health.timer; do printf '%-22s %s\n' "$u" "$(systemctl --user is-active "$u" 2>&1) (--user)"; done
  printf '%-22s %s\n' "zalo-logger NRestarts" "$(systemctl show zalo-logger -p NRestarts --value 2>&1)"
  sec "Số lần khởi động lại logger trong khoảng"
  journalctl -u zalo-logger --since "$SINCE" --no-pager 2>/dev/null | grep -c "Started zalo-logger" || true
  sec "Logger: dòng lỗi/cảnh báo (không gồm nội dung tin)"
  journalctl -u zalo-logger --since "$SINCE" --no-pager 2>/dev/null | grep -E "Lỗi|⚠|Error|error|Kết nối đóng|Dừng bù|Không bù" | grep -v " | " | tail -40 | redact
  sec "Logger: kết nối gần nhất"
  journalctl -u zalo-logger --since "$SINCE" --no-pager 2>/dev/null | grep -E "Đã kết nối|Đã bù|bù tin|Đang dừng" | tail -8 | redact
  sec "9router (lỗi)"
  journalctl -u 9router --since "$SINCE" --no-pager 2>/dev/null | grep -iE "error|fail|503|429|lỗi" | tail -20 | redact
  sec "9router /v1/models"
  curl -s -o /dev/null -m 5 -w 'HTTP %{http_code}\n' http://127.0.0.1:20128/v1/models
  sec "Gateway Hermes (lỗi)"
  journalctl --user -u hermes-gateway --since "$SINCE" --no-pager 2>/dev/null | grep -iE "error|fail|stalled|lỗi" | tail -20 | redact
  sec "Cron Hermes"
  hermes -p ticket cron list 2>&1 | redact | head -60
  sec "Health"
  "$REPO/health/health.sh" check --dry-run 2>&1 | redact   # chỉ in, không tự sửa, không báo
  "$REPO/health/health.sh" status 2>&1 | redact
  sec "Health (log timer)"
  journalctl --user -u csa-health --since "$SINCE" --no-pager 2>/dev/null | grep -E "\[(ask|warn|fixing|action|resolved)\]" | grep -v " | " | tail -20 | redact
  sec "Ticket"
  S="${TICKET_STATE_DIR:-}"; if [ -n "$S" ] && [ -f "$S/ledger.jsonl" ]; then
    PYTHONPATH="$REPO/ticket-triage/src" python3 -m ticket_triage.cli --ledger "$S/ledger.jsonl" tickets 2>&1 | cut -c1-160 | tail -30
    echo "[Cần xem] còn mở:"; PYTHONPATH="$REPO/ticket-triage/src" python3 -m ticket_triage.cli --ledger "$S/ledger.jsonl" tickets --review 2>&1 | cut -c1-160 | tail -15
  else echo "(chưa có sổ ticket)"; fi
  sec "Dữ liệu lịch sử (kích thước/thời điểm ghi, không nội dung)"
  ls -l --time-style=+%F\ %T "${ZALO_HISTORY_DIR:-$HOME/CSA-Agent/zalo-logger/data/hermes-history}" 2>&1 | head -20
  sec "Đĩa"; df -h / | tail -1
  sec "Biến cấu hình có đặt (chỉ tên)"; cut -d= -f1 "$ENV_FILE" 2>/dev/null | grep -v '^$' | sort | tr '\n' ' '; echo
} > "$OUT" 2>&1
echo "Đã ghi: $OUT"
