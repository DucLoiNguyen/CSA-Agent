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
exec timeout 300 python3 -m ticket_triage.cli --ledger "$TICKET_STATE_DIR/ledger.jsonl" jira-push
