#!/usr/bin/env bash
# Cài khối nhắc lịch trực trên VM. Chạy lại nhiều lần được.
#   ./duty-reminder/install.sh preflight   kiểm tra điều kiện (không đổi gì)
#   ./duty-reminder/install.sh timer       cài timer người dùng: 17:00 nhắc ngày mai, 6:30 nhắc hôm nay
#   ./duty-reminder/install.sh uninstall   gỡ timer (giữ ~/.local/state/csa-duty)
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
UNIT_DIR="$HOME/.config/systemd/user"
UNITS=(csa-duty@.service csa-duty-today.timer csa-duty-tomorrow.timer)
TIMERS=(csa-duty-today.timer csa-duty-tomorrow.timer)

preflight() {
  local rc=0 env="$HOME/.config/ticket-triage.env"
  chk() { if eval "$2" >/dev/null 2>&1; then echo "OK    $1"; else echo "THIẾU $1  -> $3"; rc=1; fi; }
  chk "python3-openpyxl" "python3 -c 'import openpyxl'" "sudo apt install python3-openpyxl"
  chk "linger (timer --user chạy khi chưa đăng nhập)" "loginctl show-user $USER -p Linger | grep -q yes" "sudo loginctl enable-linger $USER"
  for v in DUTY_CLIENT_ID DUTY_TENANT_ID; do
    chk "$v" "grep -qE '^$v=.+' $env" "xem duty-reminder/README.md bước 3"
  done
  chk "DUTY_ONEDRIVE_PATH hoặc DUTY_FILE_URL" "grep -qE '^DUTY_(ONEDRIVE_PATH|FILE_URL)=.+' $env" "xem duty-reminder/README.md bước 3"
  chk "đã đăng nhập Microsoft" "test -s $HOME/.config/csa-duty-token.json" "./duty-reminder/duty-reminder.sh login"
  chk "file webhook, chỉ mình bạn đọc được (600)" "test \"\$(stat -c %a $HOME/.config/csa-duty-webhooks.json)\" = 600" "xem duty-reminder/README.md bước 4"
  return $rc
}

timer() {
  mkdir -p "$UNIT_DIR"
  for u in "${UNITS[@]}"; do sed "s#@DIR@#$REPO#g" "$REPO/duty-reminder/systemd/$u" > "$UNIT_DIR/$u"; done
  systemctl --user daemon-reload
  systemctl --user enable --now "${TIMERS[@]}"
  systemctl --user list-timers 'csa-duty*' --no-pager
}

uninstall() {
  systemctl --user disable --now "${TIMERS[@]}" 2>/dev/null || true
  for u in "${UNITS[@]}"; do rm -f "${UNIT_DIR:?}/${u:?}"; done
  systemctl --user daemon-reload
  echo "Đã gỡ. Bản lưu lịch còn ở ~/.local/state/csa-duty"
}

case "${1:-}" in
  preflight) preflight ;;
  timer) timer ;;
  uninstall) uninstall ;;
  *) sed -n '2,5p' "$0"; exit 2 ;;
esac
