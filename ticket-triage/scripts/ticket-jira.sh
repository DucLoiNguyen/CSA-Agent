#!/usr/bin/env bash
# Job cron --no-agent: đồng bộ sổ ticket lên Jira. Mặc định không làm gì cho đến khi JIRA_ENABLED=1 trong env.
set -uo pipefail
ENV_FILE="${TICKET_TRIAGE_ENV:-$HOME/.config/ticket-triage.env}"
[ -f "$ENV_FILE" ] || { echo "LỖI: thiếu $ENV_FILE"; exit 1; }
set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a
: "${TICKET_TRIAGE_REPO:?}" "${TICKET_STATE_DIR:?}"
exec 9>"$TICKET_STATE_DIR/.jira.lock"
flock -n 9 || { echo "Lượt Jira trước còn chạy, bỏ lượt này."; exit 0; }
export PYTHONPATH="$TICKET_TRIAGE_REPO/ticket-triage/src" PYTHONDONTWRITEBYTECODE=1
timeout 300 python3 -m ticket_triage.cli --ledger "$TICKET_STATE_DIR/ledger.jsonl" jira-push
rc=$?
if [ "$rc" -ne 0 ]; then python3 "$TICKET_TRIAGE_REPO/notify/teams_notify.py" --title "CSA: ticket-jira lỗi (mã $rc)" --text "Cron ticket-jira thoát mã $rc lúc $(date '+%F %T'). Xem: hermes -p ticket cron list" --key "ticket-jira-fail" --cooldown 3600 || true; fi
exit "$rc"
