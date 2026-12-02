#!/usr/bin/env bash
# Dựng profile Hermes `ticket` và cron quét tin (TẠO Ở TRẠNG THÁI TẠM DỪNG). Chạy bằng user thường trên Ubuntu:
#   ./deploy/install-profile.sh [--history-dir DIR]
# Chạy lại nhiều lần được (idempotent): profile/cron đã có thì bỏ qua.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
HISTORY_DIR="$REPO/ticket-triage/tests/fixtures"     # mặc định: dữ liệu giả; đổi khi đã có logger thật
while [ $# -gt 0 ]; do
  case "$1" in
    --history-dir) HISTORY_DIR="$2"; shift 2;;
    *) echo "Tham số lạ: $1"; exit 1;;
  esac
done
command -v hermes >/dev/null || { echo "Không thấy lệnh hermes (cài Hermes trước)."; exit 1; }
PROFILE=ticket
PROFILE_DIR="$HOME/.hermes/profiles/$PROFILE"
STATE_DIR="$PROFILE_DIR/zalo-tickets"
JOB=ticket-scan

# 1. profile: --clone mang theo provider/khoá 9router của profile mặc định (cùng máy)
if [ -d "$PROFILE_DIR" ]; then
  echo "Profile $PROFILE đã có, bỏ qua bước tạo."
else
  hermes profile create "$PROFILE" --clone --description "Đọc log Zalo CS và tạo ticket thô"
fi
[ -d "$PROFILE_DIR" ] || { echo "Không thấy $PROFILE_DIR sau khi tạo profile."; exit 1; }

# 2. cấu hình + script cho cron (script phải nằm trong scripts/ của profile)
mkdir -p "$HOME/.config" "$STATE_DIR" "$PROFILE_DIR/scripts"
if [ ! -f "$HOME/.config/ticket-triage.env" ]; then      # file đã có thì GIỮ NGUYÊN (trong đó có khoá API của bạn)
cat > "$HOME/.config/ticket-triage.env" <<ENVEOF
TICKET_TRIAGE_REPO=$REPO
ZALO_HISTORY_DIR=$HISTORY_DIR
TICKET_STATE_DIR=$STATE_DIR
ENVEOF
else
  echo "Giữ nguyên ~/.config/ticket-triage.env đã có."
fi
chmod 600 "$HOME/.config/ticket-triage.env"
for s in ticket-scan.sh ticket-run.sh ticket-jira.sh; do install -m 755 "$REPO/ticket-triage/scripts/$s" "$PROFILE_DIR/scripts/$s"; done

# 3. cron TẠM DỪNG (lịch giờ Việt Nam, 7-19 giờ thứ Hai-Sáu, mỗi 15 phút)
# lưu kết quả vào biến rồi mới grep: `grep -q` thoát sớm làm hermes dính SIGPIPE, mà `pipefail` coi đó là lỗi
# (từng làm script tạo trùng job mỗi lần chạy lại)
EXISTING_JOBS="$(hermes -p "$PROFILE" cron list 2>/dev/null || true)"
if grep -q "Name: *$JOB" <<<"$EXISTING_JOBS"; then
  echo "Cron $JOB đã có, bỏ qua."
else
  hermes -p "$PROFILE" cron create "2,17,32,47 7-19 * * 1-5" \
    --name "$JOB" --script ticket-scan.sh --no-agent --deliver local \
    --timezone Asia/Ho_Chi_Minh --paused --paused-reason "Bước 2: chờ cắt chuyển, chưa bật"
fi
echo "Xong. Kiểm tra: hermes -p $PROFILE cron list"
