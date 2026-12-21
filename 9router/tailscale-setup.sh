#!/usr/bin/env bash
# Truy cập 9router từ xa qua Tailscale (chỉ trong tailnet, KHÔNG Funnel, KHÔNG mở cổng ra LAN/Internet).
#   ./tailscale-setup.sh            # cài Tailscale (nếu thiếu), đăng nhập, bật HTTPS cổng 8443 -> 127.0.0.1:20128
#   ./tailscale-setup.sh --status   # xem cấu hình serve hiện tại
#   ./tailscale-setup.sh --off      # gỡ đường vào 9router (không đụng cấu hình serve/funnel khác, ví dụ zalo-mcp)
# Chạy bằng user thường; script tự gọi sudo khi cần. Không nhận, không in khoá/token nào.
# Cổng 8443 (không phải 443) để không đụng Funnel 443 của zalo-mcp. Đổi bằng TS_HTTPS_PORT=<cổng>.
set -euo pipefail
PORT="${TS_HTTPS_PORT:-8443}"
TARGET="http://127.0.0.1:20128"

need_ts() { command -v tailscale >/dev/null || { echo "Chưa cài Tailscale. Chạy ./tailscale-setup.sh trước."; exit 1; }; }

case "${1:-}" in
  --status) need_ts; tailscale serve status; exit 0;;
  --off)
    need_ts
    sudo tailscale serve --https="$PORT" off
    echo "Đã gỡ https cổng $PORT. 9router chỉ còn truy cập từ trong VM."
    exit 0;;
  "") ;;
  *) echo "Tham số lạ: $1 (dùng --status hoặc --off)"; exit 1;;
esac

[ "$(id -u)" -ne 0 ] || { echo "Đừng chạy bằng root (script tự gọi sudo)."; exit 1; }

# 9router phải chỉ nghe localhost, nếu không thì Tailscale chẳng còn ý nghĩa.
if ss -ltnH 2>/dev/null | awk '{print $4}' | grep -E ':20128$' | grep -vqE '^(127\.0\.0\.1|\[::1\]):20128$'; then
  echo "DỪNG: 9router đang nghe ngoài 127.0.0.1 (xem: ss -ltn | grep 20128). Sửa service về -H 127.0.0.1 trước."
  exit 1
fi

if ! command -v tailscale >/dev/null; then
  echo "Cài Tailscale từ gói chính thức (tailscale.com/install.sh)..."
  curl -fsSL https://tailscale.com/install.sh | sh
fi
sudo systemctl enable --now tailscaled

if ! tailscale status >/dev/null 2>&1; then
  echo "Đăng nhập Tailscale: mở link in ra bên dưới bằng trình duyệt, dùng tài khoản của bạn."
  # Giới hạn ai vào được máy này bằng ACL Tailscale (README.md), không dựa vào cờ ở đây.
  sudo tailscale up
fi

# Chắc chắn cổng này không ở chế độ Funnel (Internet công khai) từ trước.
sudo tailscale funnel --https="$PORT" off >/dev/null 2>&1 || true
# Lần đầu, Tailscale có thể in link để bật HTTPS cho tailnet: mở link, bấm bật rồi chạy lại script.
sudo tailscale serve --bg --https="$PORT" "$TARGET"

echo
tailscale serve status
DNS=$(tailscale status --json 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))' 2>/dev/null || true)
echo
echo "Xong. Từ thiết bị đã vào cùng tailnet: https://${DNS:-<tên-máy>.<tailnet>.ts.net}:$PORT/v1"
echo "Bắt buộc: bật yêu cầu API key trong dashboard 9router và giới hạn ACL Tailscale (README.md, mục Truy cập từ xa)."
echo "Kiểm tra: ./check.sh"
