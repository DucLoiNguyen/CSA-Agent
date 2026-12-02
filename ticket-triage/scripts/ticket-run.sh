#!/usr/bin/env bash
# Job cron --no-agent của Hermes (profile ticket): xử lý các nhóm còn tin = model đề xuất -> ghi sổ -> dời cursor.
# Cần thêm trong ~/.config/ticket-triage.env: TICKET_LLM_API_KEY (và tuỳ chọn TICKET_LLM_MODEL, TICKET_LLM_BASE_URL).
# Dùng thử tay: ticket-run.sh --dry-run   (gọi model nhưng không ghi sổ, không dời cursor)
set -uo pipefail
ENV_FILE="${TICKET_TRIAGE_ENV:-$HOME/.config/ticket-triage.env}"
[ -f "$ENV_FILE" ] || { echo "LỖI: thiếu $ENV_FILE (chạy deploy/install-profile.sh)"; exit 1; }
set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a
: "${TICKET_TRIAGE_REPO:?}" "${ZALO_HISTORY_DIR:?}" "${TICKET_STATE_DIR:?}"
mkdir -p "$TICKET_STATE_DIR/cursors"

exec 9>"$TICKET_STATE_DIR/.run.lock"
flock -n 9 || { echo "[$(date '+%F %T')] Lượt trước còn chạy, bỏ lượt này."; exit 0; }

export PYTHONPATH="$TICKET_TRIAGE_REPO/ticket-triage/src"
export PYTHONDONTWRITEBYTECODE=1
timeout "${TICKET_MAX_RUN_SECONDS:-1500}" python3 -m ticket_triage.cli \
  --history-dir "$ZALO_HISTORY_DIR" --cursor-dir "$TICKET_STATE_DIR/cursors" \
  --ledger "$TICKET_STATE_DIR/ledger.jsonl" run "$@"
rc=$?
if [ "$rc" -ne 0 ]; then python3 "$TICKET_TRIAGE_REPO/notify/teams_notify.py" --title "CSA: ticket-run lỗi (mã $rc)" --text "Cron ticket-run thoát mã $rc lúc $(date '+%F %T'). Xem: hermes -p ticket cron list" --key "ticket-run-fail" --cooldown 3600 || true; fi
exit "$rc"
