#!/usr/bin/env bash
# Job cron --no-agent của Hermes (profile ticket): quét các nhóm còn tin chưa xử lý.
# Bước 2 chỉ ĐỌC và in danh sách nhóm có tin chờ (không dời cursor, không gọi LLM). stdout rỗng = im lặng.
# Cấu hình đọc từ ~/.config/ticket-triage.env (do deploy/install-profile.sh tạo):
#   TICKET_TRIAGE_REPO   thư mục repo CSA-Agent
#   ZALO_HISTORY_DIR     thư mục <nhóm>.jsonl do logger ghi
#   TICKET_STATE_DIR     nơi lưu cursor/ledger của profile
set -uo pipefail
ENV_FILE="${TICKET_TRIAGE_ENV:-$HOME/.config/ticket-triage.env}"
[ -f "$ENV_FILE" ] || { echo "LỖI: thiếu $ENV_FILE (chạy deploy/install-profile.sh)"; exit 1; }
# shellcheck disable=SC1090
source "$ENV_FILE"
: "${TICKET_TRIAGE_REPO:?}" "${ZALO_HISTORY_DIR:?}" "${TICKET_STATE_DIR:?}"
mkdir -p "$TICKET_STATE_DIR/cursors"

# chống chạy chồng: lượt trước chưa xong thì bỏ lượt này (thoát mã 0, im lặng)
exec 9>"$TICKET_STATE_DIR/.scan.lock"
flock -n 9 || exit 0

export PYTHONPATH="$TICKET_TRIAGE_REPO/ticket-triage/src"
export PYTHONDONTWRITEBYTECODE=1
exec python3 -m ticket_triage.cli --history-dir "$ZALO_HISTORY_DIR" --cursor-dir "$TICKET_STATE_DIR/cursors" status
