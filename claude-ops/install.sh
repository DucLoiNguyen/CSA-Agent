#!/usr/bin/env bash
# Cài lớp 2 (Claude Code thường trực, chat qua Telegram) trên VM. Mỗi bước chạy lại nhiều lần được.
#   ./claude-ops/install.sh preflight   kiểm tra điều kiện (không đổi gì)
#   ./claude-ops/install.sh service     cài + bật unit --user csa-claude (tmux) và timer làm mới phiên 4h sáng
#   ./claude-ops/install.sh status      phiên có chạy không, 20 dòng cuối màn hình (đã che token)
#   ./claude-ops/install.sh uninstall   gỡ unit (giữ cấu hình Telegram ở ~/.claude/channels/telegram)
# Các bước tương tác (đăng nhập Claude, cài plugin, nhập token, ghép đôi) làm tay theo claude-ops/README.md.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
UNIT_DIR="$HOME/.config/systemd/user"
TG_DIR="${TELEGRAM_STATE_DIR:-$HOME/.claude/channels/telegram}"
UNITS=(csa-claude.service csa-claude-refresh.service csa-claude-refresh.timer)
export PATH="$HOME/.local/bin:$HOME/.bun/bin:$PATH"

# access.json chỉ chứa chính sách + ID người dùng Telegram (không có token)
access_ok() {
  python3 - "$TG_DIR/access.json" <<'EOF'
import json, sys
a = json.load(open(sys.argv[1]))
sys.exit(0 if a.get("dmPolicy") == "allowlist" and len(a.get("allowFrom") or []) >= 1 else 1)
EOF
}

preflight() {
  local rc=0
  chk() { if eval "$2" >/dev/null 2>&1; then echo "OK    $1"; else echo "THIẾU $1  -> $3"; rc=1; fi; }
  chk "Claude Code" "command -v claude" "curl -fsSL https://claude.ai/install.sh | bash"
  chk "Bun (plugin Telegram cần)" "command -v bun" "curl -fsSL https://bun.sh/install | bash"
  chk "tmux" "command -v tmux" "sudo apt install tmux"
  chk "linger (unit --user chạy khi chưa đăng nhập)" "loginctl show-user $USER -p Linger | grep -q yes" "sudo loginctl enable-linger $USER"
  chk "plugin telegram đã cài" "grep -qs telegram@claude-plugins-official $HOME/.claude/plugins/installed_plugins.json $HOME/.claude/settings.json" "README bước 3"
  chk "đã nhập token bot (chỉ kiểm tra file có tồn tại)" "test -s $TG_DIR/.env" "README bước 3: /telegram:configure <token>"
  chk "chỉ tài khoản của bạn nhắn được (allowlist, ≥ 1 người)" "access_ok" "README bước 4: pair rồi /telegram:access policy allowlist"
  chk "sudoers của lớp 1 (để restart được khi bạn duyệt)" "sudo -n -l $(command -v systemctl) restart 9router" "./health/install.sh sudoers"
  chk "lớp 1 đang chạy (báo Teams vẫn có khi lớp 2 chết)" "systemctl --user is-active csa-health.timer" "./health/install.sh timer"
  if grep -v "^[[:space:]]*#" "$REPO/claude-ops/run-claude.sh" | grep -q -- "dangerously-skip-permissions"; then echo "LỖI  run-claude.sh có --dangerously-skip-permissions"; rc=1; fi
  return $rc
}

service() {
  mkdir -p "$UNIT_DIR"
  for u in "${UNITS[@]}"; do sed "s#@DIR@#$REPO#g" "$REPO/claude-ops/systemd/$u" > "$UNIT_DIR/$u"; done
  systemctl --user daemon-reload
  systemctl --user enable --now csa-claude.service csa-claude-refresh.timer
  sleep 5
  status
  echo "Nhắn thử bot Claude trên Telegram: \"kiểm tra server\"."
}

status() {
  systemctl --user --no-pager status csa-claude.service | head -5 || true
  echo "--- màn hình phiên (20 dòng cuối):"
  tmux -L csa-claude capture-pane -p -t csa-claude 2>/dev/null | grep -v '^\s*$' | tail -20 \
    | sed -E 's#[0-9]{6,}:[A-Za-z0-9_-]{20,}#***token***#g' || echo "(không có phiên tmux)"
}

uninstall() {
  systemctl --user disable --now csa-claude.service csa-claude-refresh.timer 2>/dev/null || true
  for u in "${UNITS[@]}"; do rm -f "$UNIT_DIR/$u"; done
  systemctl --user daemon-reload
  echo "Đã gỡ. Cấu hình Telegram còn ở $TG_DIR (xoá tay nếu muốn, và thu hồi token ở @BotFather: /revoke)."
}

case "${1:-}" in
  preflight) preflight ;;
  service) service ;;
  status) status ;;
  uninstall) uninstall ;;
  *) sed -n '2,7p' "$0"; exit 2 ;;
esac
