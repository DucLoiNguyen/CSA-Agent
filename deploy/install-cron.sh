#!/usr/bin/env bash
# Cài các cron còn thiếu của profile `ticket` (TẠM DỪNG) và bổ sung biến môi trường. Chạy lại nhiều lần được.
#   ./deploy/install-cron.sh
# Không bật gì cả. Bật theo hướng dẫn in ra cuối script (cần cài gateway Hermes trước).
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
command -v hermes >/dev/null || { echo "Không thấy lệnh hermes."; exit 1; }
PROFILE=ticket
PROFILE_DIR="$HOME/.hermes/profiles/$PROFILE"
ENV_FILE="$HOME/.config/ticket-triage.env"
[ -f "$ENV_FILE" ] || { echo "Thiếu $ENV_FILE: chạy deploy/install-profile.sh trước."; exit 1; }

# 1. script vào thư mục scripts của profile (bản mới nhất từ repo)
for s in ticket-scan.sh ticket-run.sh ticket-jira.sh; do install -m 755 "$REPO/ticket-triage/scripts/$s" "$PROFILE_DIR/scripts/$s"; done

# 2. biến môi trường: chỉ thêm khi chưa có dòng đó (không đụng khoá API)
add_env() { grep -q "^$1=" "$ENV_FILE" || { echo "$1=$2" >> "$ENV_FILE"; echo "Đã thêm $1"; }; }
add_env TICKET_INTERNAL_GROUPS 5216811275487163293
add_env TICKET_QUIET_SECONDS 120
add_env JIRA_ENABLED 0
chmod 600 "$ENV_FILE"

# 3. cron (tạm dừng). Lưu kết quả vào biến rồi mới grep (tránh SIGPIPE + pipefail, xem install-profile.sh)
EXISTING_JOBS="$(hermes -p "$PROFILE" cron list 2>/dev/null || true)"
make_job() {  # tên, lịch, script
  if grep -q "Name: *$1" <<<"$EXISTING_JOBS"; then echo "Cron $1 đã có, bỏ qua."; return; fi
  hermes -p "$PROFILE" cron create "$2" --name "$1" --script "$3" --no-agent --deliver local \
    --timezone Asia/Ho_Chi_Minh --paused --paused-reason "Chờ bật sau khi test"
}
make_job ticket-run "2,17,32,47 7-19 * * 1-5" ticket-run.sh
make_job ticket-jira "7,37 7-19 * * 1-5" ticket-jira.sh

cat <<MSG

Xong (các cron đang TẠM DỪNG). Để chạy tự động:
  1. Cài gateway của host (mỗi máy chỉ 1 gateway, từ profile MẶC ĐỊNH, nó phục vụ cả profile $PROFILE):  hermes gateway install
  2. Test tay trước:  $PROFILE_DIR/scripts/ticket-run.sh --dry-run
  3. Bật:  hermes -p $PROFILE cron resume <id>   (xem id bằng: hermes -p $PROFILE cron list)
  Jira: chỉ khi sẵn sàng, đặt JIRA_ENABLED=1 và các biến JIRA_* trong $ENV_FILE rồi resume cron ticket-jira.
MSG
