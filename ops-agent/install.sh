#!/usr/bin/env bash
# Cài agent giám sát trên VM. Chạy từng bước, mỗi bước chạy lại nhiều lần được.
#   ./ops-agent/install.sh preflight   kiểm tra điều kiện (không đổi gì)
#   ./ops-agent/install.sh sudoers     cho phép agent restart/stop/start ĐÚNG các dịch vụ CSA không cần mật khẩu (cần sudo)
#   ./ops-agent/install.sh timer       cài timer người dùng: kiểm tra mỗi 5 phút + báo cáo 8h sáng
#   ./ops-agent/install.sh uninstall   gỡ timer và sudoers (giữ lịch sử ở ~/.local/state/csa-agent)
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
UNIT_DIR="$HOME/.config/systemd/user"
SUDOERS=/etc/sudoers.d/csa-agent

preflight() {
  local okc=0
  chk() { if eval "$2" >/dev/null 2>&1; then echo "OK   $1"; else echo "THIẾU $1  -> $3"; okc=1; fi; }
  chk "python3" "command -v python3" "sudo apt install python3"
  chk "flock" "command -v flock" "sudo apt install util-linux"
  chk "đọc được journal hệ thống không cần sudo" "journalctl -u zalo-logger -n 1 --no-pager | grep -qv 'No journal files'" "sudo usermod -aG systemd-journal $USER (đăng xuất rồi vào lại)"
  chk "linger (dịch vụ --user chạy khi chưa đăng nhập)" "loginctl show-user $USER -p Linger | grep -q yes" "sudo loginctl enable-linger $USER"
  chk "systemctl --user" "systemctl --user is-system-running" "đăng nhập bằng SSH/terminal thật, không qua su"
  chk "sudoers của agent" "sudo -n -l $(command -v systemctl) restart 9router" "./ops-agent/install.sh sudoers"
  chk "Claude Code (tuỳ chọn)" "command -v claude" "curl -fsSL https://claude.ai/install.sh | bash"
  return $okc
}

sudoers() {
  local sc; sc=$(command -v systemctl)
  local tmp; tmp=$(mktemp)
  cat > "$tmp" <<EOF
# csa-agent: chỉ cho phép khởi động lại/dừng/bật đúng các dịch vụ CSA, không mật khẩu. Gỡ: sudo rm $SUDOERS
$USER ALL=(root) NOPASSWD: $sc restart 9router, $sc restart zalo-logger, $sc stop zalo-logger, $sc start zalo-export.timer, $sc start csa-health.timer
EOF
  echo "Sẽ ghi $SUDOERS:"; cat "$tmp"
  sudo visudo -cf "$tmp" >/dev/null || { echo "File sudoers sai cú pháp, không cài."; rm -f "$tmp"; exit 1; }
  sudo install -m 440 -o root -g root "$tmp" "$SUDOERS"; rm -f "$tmp"
  echo "Đã cài. Thử: sudo -n -l $sc restart 9router"
}

timer() {
  mkdir -p "$UNIT_DIR"
  for u in csa-agent.service csa-agent.timer csa-agent-report.service csa-agent-report.timer; do
    sed "s#@DIR@#$REPO#g" "$REPO/ops-agent/systemd/$u" > "$UNIT_DIR/$u"
  done
  [ -f "$HOME/.config/csa-agent.env" ] || install -m 644 "$REPO/ops-agent/csa-agent.env.example" "$HOME/.config/csa-agent.env"
  systemctl --user daemon-reload
  systemctl --user enable --now csa-agent.timer csa-agent-report.timer
  systemctl --user list-timers 'csa-agent*' --no-pager
  echo "Xem kết quả: journalctl --user -u csa-agent -n 40 --no-pager   |   $REPO/ops-agent/csa-agent.sh status"
}

uninstall() {
  systemctl --user disable --now csa-agent.timer csa-agent-report.timer 2>/dev/null || true
  rm -f "$UNIT_DIR"/csa-agent*.service "$UNIT_DIR"/csa-agent*.timer
  systemctl --user daemon-reload
  [ -f "$SUDOERS" ] && sudo rm -f "$SUDOERS"
  echo "Đã gỡ. Lịch sử còn ở ~/.local/state/csa-agent"
}

case "${1:-}" in
  preflight) preflight ;;
  sudoers) sudoers ;;
  timer) timer ;;
  uninstall) uninstall ;;
  *) sed -n '2,6p' "$0"; exit 2 ;;
esac
