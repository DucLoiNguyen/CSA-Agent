#!/usr/bin/env bash
# Backup lên OneDrive/SharePoint bằng rclone: CSV ticket + (tuỳ chọn) báo cáo/exports.
# Cần: rclone đã cấu hình (rclone config) một remote tên $RCLONE_REMOTE (mặc định "sharepoint"), thư mục đích $RCLONE_DEST.
#   RCLONE_REMOTE=sharepoint RCLONE_DEST="CSA/zalo" ./backup/backup-rclone.sh
set -euo pipefail
ENV_FILE="${TICKET_TRIAGE_ENV:-$HOME/.config/ticket-triage.env}"
[ -f "$ENV_FILE" ] && { set -a; source "$ENV_FILE"; set +a; }
: "${TICKET_STATE_DIR:?}" "${TICKET_TRIAGE_REPO:?}"
command -v rclone >/dev/null || { echo "Chưa cài rclone (sudo apt install rclone)"; exit 1; }
REMOTE="${RCLONE_REMOTE:-sharepoint}"; DEST="${RCLONE_DEST:?Đặt RCLONE_DEST, vd CSA/zalo}"
DAY="$(date +%F)"
OUT="$TICKET_STATE_DIR/out"; mkdir -p "$OUT"
export PYTHONPATH="$TICKET_TRIAGE_REPO/ticket-triage/src" PYTHONDONTWRITEBYTECODE=1
python3 -m ticket_triage.cli --ledger "$TICKET_STATE_DIR/ledger.jsonl" tickets --csv "$OUT/tickets.csv"
cp "$TICKET_STATE_DIR/ledger.jsonl" "$OUT/ledger-$DAY.jsonl"
rclone copy "$OUT" "$REMOTE:$DEST/tickets" --include "tickets.csv" --include "ledger-$DAY.jsonl"
if [ -d "${ZALO_EXPORT_DIR:-}" ]; then rclone copy "$ZALO_EXPORT_DIR" "$REMOTE:$DEST/exports" --max-age 2d; fi
echo "Đã backup lên $REMOTE:$DEST"
