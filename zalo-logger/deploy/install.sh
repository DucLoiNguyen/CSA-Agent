#!/usr/bin/env bash
# Khối 3: cài logger Zalo trên Ubuntu (chạy bằng user thường; phần systemd tự gọi sudo).
# KHÔNG đăng nhập, KHÔNG bật service: làm tay theo README.md (đăng nhập Zalo sẽ đá listener Windows nếu còn chạy).
set -euo pipefail
[ "$(id -u)" -ne 0 ] || { echo "Đừng chạy bằng root."; exit 1; }
DIR="$(cd "$(dirname "$0")/.." && pwd)"
[ -s "$HOME/.nvm/nvm.sh" ] || { echo "Chưa có nvm/Node: chạy 9router/install.sh trước."; exit 1; }
# shellcheck disable=SC1091
source "$HOME/.nvm/nvm.sh"
cd "$DIR"
npm install --omit=dev --no-audit --no-fund
if [ ! -f config/config.json ]; then
  cp config/config.example.json config/config.json
  echo "Đã tạo config/config.json từ mẫu: sửa danh sách nhóm trước khi chạy."
fi
npm run selftest
for unit in zalo-logger.service zalo-export.service zalo-export.timer; do
  sed -e "s#@USER@#$USER#g" -e "s#@HOME@#$HOME#g" -e "s#@DIR@#$DIR#g" "$DIR/deploy/$unit" | sudo tee "/etc/systemd/system/$unit" >/dev/null
done
sudo systemctl daemon-reload
echo "Đã cài logger (CHƯA bật). Bước tiếp: README.md, mục 2."
