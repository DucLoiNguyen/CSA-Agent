#!/usr/bin/env bash
# Kiểm tra 9router: service, cổng chỉ nghe localhost, /v1/models trả 200.
ok=0
systemctl is-active --quiet 9router && echo "OK   service đang chạy" || { echo "LỖI service không chạy"; ok=1; }
code=$(curl -s -o /dev/null -m 5 -w '%{http_code}' http://localhost:20128/v1/models || true)
[ "$code" = "200" ] && echo "OK   /v1/models = 200" || { echo "LỖI /v1/models = $code (401 = đăng nhập Claude hết hạn, vào dashboard đăng nhập lại)"; ok=1; }
if ss -ltn 2>/dev/null | grep -q '0.0.0.0:20128\|\[::\]:20128\|\*:20128'; then echo "LỖI cổng 20128 đang mở ra LAN (phải là 127.0.0.1)"; ok=1; else echo "OK   cổng 20128 không mở ra LAN"; fi
exit $ok
