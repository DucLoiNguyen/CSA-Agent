#!/usr/bin/env bash
# zalo-mcp: cài thư viện, chạy test, tạo file env (có token ngẫu nhiên) nếu chưa có, chép unit systemd (CHƯA bật).
# Không đụng zalo-logger hay Zalo.
set -euo pipefail
[ "$(id -u)" -ne 0 ] || { echo "Đừng chạy bằng root."; exit 1; }
DIR="$(cd "$(dirname "$0")/.." && pwd)"
[ -s "$HOME/.nvm/nvm.sh" ] || { echo "Chưa có nvm/Node: chạy 9router/install.sh trước."; exit 1; }
# shellcheck disable=SC1091
source "$HOME/.nvm/nvm.sh"
cd "$DIR"
npm install --no-audit --no-fund
npm test
ENV_FILE="$HOME/.config/zalo-mcp.env"
if [ ! -f "$ENV_FILE" ]; then
  mkdir -p "$HOME/.config"
  (umask 077; sed "s#^MCP_TOKEN=.*#MCP_TOKEN=$(openssl rand -hex 32)#" deploy/zalo-mcp.env.example > "$ENV_FILE")
  echo "Đã tạo $ENV_FILE với token ngẫu nhiên (xem: grep MCP_TOKEN $ENV_FILE)."
fi
sed -e "s#@USER@#$USER#g" -e "s#@HOME@#$HOME#g" -e "s#@DIR@#$DIR#g" deploy/zalo-mcp.service \
  | sudo tee /etc/systemd/system/zalo-mcp.service >/dev/null
sudo systemctl daemon-reload
echo "Đã cài (CHƯA bật). Bật: sudo systemctl enable --now zalo-mcp; xem README.md mục 2."
