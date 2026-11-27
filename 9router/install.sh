#!/usr/bin/env bash
# Khối 1: cài 9router trên Ubuntu. Chạy bằng user thường (không sudo); đoạn cài service sẽ tự gọi sudo.
#   ./install.sh --version <phiên bản 9router đang dùng trong WSL> [--node 22]
# Phiên bản xem trong WSL: source ~/.nvm/nvm.sh; npm ls -g --depth=0
# Script KHÔNG enable/start service: làm tay theo README.md sau khi đã chép dữ liệu.
set -euo pipefail
VERSION=""; NODE_MAJOR="22"
while [ $# -gt 0 ]; do
  case "$1" in
    --version) VERSION="$2"; shift 2;;
    --node) NODE_MAJOR="$2"; shift 2;;
    *) echo "Tham số lạ: $1"; exit 1;;
  esac
done
[ -n "$VERSION" ] || { echo "Thiếu --version (xem README.md, mục 1)."; exit 1; }
[ "$(id -u)" -ne 0 ] || { echo "Đừng chạy bằng root: 9router cài theo user."; exit 1; }
if [ ! -s "$HOME/.nvm/nvm.sh" ]; then
  curl -fsSL https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.1/install.sh | bash
fi
# shellcheck disable=SC1091
source "$HOME/.nvm/nvm.sh"
nvm install "$NODE_MAJOR"
npm install -g "9router@$VERSION"
command -v 9router >/dev/null || { echo "Cài xong nhưng không thấy lệnh 9router."; exit 1; }
SRC="$(cd "$(dirname "$0")" && pwd)"
sed -e "s#@USER@#$USER#g" -e "s#@HOME@#$HOME#g" "$SRC/9router.service" | sudo tee /etc/systemd/system/9router.service >/dev/null
sudo systemctl daemon-reload
echo "Đã cài 9router $VERSION và service (CHƯA bật). Bước tiếp: README.md, mục 3."
