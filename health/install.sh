#!/usr/bin/env bash
# Cài lớp 1 (health/health.sh) trên VM. Chạy từng bước, mỗi bước chạy lại nhiều lần được.
#   ./health/install.sh preflight   kiểm tra điều kiện (không đổi gì)
#   ./health/install.sh sudoers     cho phép restart/stop/start ĐÚNG 4 lệnh systemctl không cần mật khẩu (cần sudo)
#   ./health/install.sh timer       cài timer người dùng: kiểm tra mỗi 5 phút + báo cáo 8h sáng thứ Hai-Sáu
#   ./health/install.sh uninstall   gỡ timer và sudoers (giữ lịch sử ở ~/.local/state/csa-health)
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
UNIT_DIR="$HOME/.config/systemd/user"
SUDOERS=/etc/sudoers.d/csa-health
UNITS=(csa-health.service csa-health.timer csa-health-report.service csa-health-report.timer)

preflight() {
  local rc=0
  chk() { if eval "$2" >/dev/null 2>&1; then echo "OK    $1"; else echo "THIẾU $1  -> $3"; rc=1; fi; }
  chk "python3" "command -v python3" "sudo apt install python3"
  chk "flock" "command -v flock" "sudo apt install util-linux"
  chk "đọc journal hệ thống không cần sudo" "journalctl -u zalo-logger -n 1 --no-pager | grep -qv 'No journal files'" "sudo usermod -aG systemd-journal $USER (đăng xuất rồi vào lại)"
  chk "linger (dịch vụ --user chạy khi chưa đăng nhập)" "loginctl show-user $USER -p Linger | grep -q yes" "sudo loginctl enable-linger $USER"
  chk "systemctl --user" "systemctl --user show-environment" "đăng nhập bằng SSH/terminal thật, không qua su"
  chk "sudoers của lớp 1" "sudo -n -l $(command -v systemctl) restart 9router" "./health/install.sh sudoers"
  chk "kênh báo (Telegram hoặc Teams) trong ~/.config/ticket-triage.env" \
      "grep -qE '^(CSA_TG_ALERT_TOKEN|TEAMS_WEBHOOK_URL)=.+' $HOME/.config/ticket-triage.env" "xem health/README.md mục Kênh báo"
  chk "unit zalo-logger mới (không chạy lại khi phiên hết hạn)" "systemctl cat zalo-logger | grep -q RestartPreventExitStatus=3" \
      "cd $REPO/zalo-logger && ./deploy/install.sh && sudo systemctl restart zalo-logger"
  return $rc
}

sudoers() {
  local sc; sc=$(command -v systemctl)
  local tmp; tmp=$(mktemp)
  cat > "$tmp" <<EOF
# csa-health (lớp 1): chỉ cho phép đúng các lệnh dưới, không mật khẩu. Gỡ: sudo rm $SUDOERS
$USER ALL=(root) NOPASSWD: $sc restart 9router, $sc restart zalo-logger, $sc stop zalo-logger, $sc start zalo-export.timer
EOF
  echo "Sẽ ghi $SUDOERS:"; cat "$tmp"
  sudo visudo -cf "$tmp" >/dev/null || { echo "File sudoers sai cú pháp, không cài."; rm -f "$tmp"; exit 1; }
  sudo install -m 440 -o root -g root "$tmp" "$SUDOERS"; rm -f "$tmp"
  echo "Đã cài. Thử: sudo -n -l $sc restart 9router"
}

timer() {
  mkdir -p "$UNIT_DIR"
  for u in "${UNITS[@]}"; do sed "s#@DIR@#$REPO#g" "$REPO/health/systemd/$u" > "$UNIT_DIR/$u"; done
  [ -f "$HOME/.config/csa-health.env" ] || install -m 644 "$REPO/health/health.env.example" "$HOME/.config/csa-health.env"
  # timer hệ thống kiểu cũ (health.sh chỉ báo) không còn dùng
  if systemctl list-unit-files csa-health.timer --no-legend 2>/dev/null | grep -q csa-health; then
    echo "Có timer HỆ THỐNG csa-health cũ: gỡ bằng"
    echo "  sudo systemctl disable --now csa-health.timer && sudo rm /etc/systemd/system/csa-health.{service,timer} && sudo systemctl daemon-reload"
  fi
  systemctl --user daemon-reload
  systemctl --user enable --now csa-health.timer csa-health-report.timer
  systemctl --user list-timers 'csa-health*' --no-pager
  echo "Xem kết quả: journalctl --user -u csa-health -n 40 --no-pager   |   $REPO/health/health.sh status"
}

uninstall() {
  systemctl --user disable --now csa-health.timer csa-health-report.timer 2>/dev/null || true
  for u in "${UNITS[@]}"; do rm -f "$UNIT_DIR/$u"; done
  systemctl --user daemon-reload
  [ -f "$SUDOERS" ] && sudo rm -f "$SUDOERS"
  echo "Đã gỡ. Lịch sử còn ở ~/.local/state/csa-health"
}

case "${1:-}" in
  preflight) preflight ;;
  sudoers) sudoers ;;
  timer) timer ;;
  uninstall) uninstall ;;
  *) sed -n '2,6p' "$0"; exit 2 ;;
esac
