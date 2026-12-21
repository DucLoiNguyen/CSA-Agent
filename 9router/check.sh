#!/usr/bin/env bash
# Kiểm tra 9router: service, cổng chỉ nghe localhost, /v1/models trả 200,
# và nếu có Tailscale: 9router chỉ ra tailnet (không Funnel), bắt buộc API key.
ok=0
PORT="${TS_HTTPS_PORT:-8443}"
systemctl is-active --quiet 9router && echo "OK   service đang chạy" || { echo "LỖI service không chạy"; ok=1; }
code=$(curl -s -o /dev/null -m 5 -w '%{http_code}' http://localhost:20128/v1/models || true)
[ "$code" = "200" ] && echo "OK   /v1/models = 200" || { echo "LỖI /v1/models = $code (401 = đăng nhập Claude hết hạn, vào dashboard đăng nhập lại)"; ok=1; }
# Mọi địa chỉ nghe cổng 20128 phải là loopback (bắt cả 0.0.0.0, [::], IP LAN, IP tailnet 100.x).
bad=$(ss -ltnH 2>/dev/null | awk '{print $4}' | grep -E ':20128$' | grep -vE '^(127\.0\.0\.1|\[::1\]):20128$' | tr '\n' ' ')
if [ -n "$bad" ]; then echo "LỖI cổng 20128 đang nghe ngoài localhost: $bad(phải là 127.0.0.1)"; ok=1; else echo "OK   cổng 20128 chỉ nghe localhost"; fi

if command -v tailscale >/dev/null && tailscale status >/dev/null 2>&1; then
  json=$(tailscale serve status --json 2>/dev/null || echo '{}')
  # In: "funnel <host:port>" nếu cổng nào trỏ tới 20128 mà bật Funnel; "serve <host:port>" nếu chỉ tailnet.
  res=$(printf '%s' "$json" | python3 -c '
import json, sys
try: d = json.load(sys.stdin) or {}
except Exception: d = {}
allow = d.get("AllowFunnel") or {}
for hp, web in (d.get("Web") or {}).items():
    for h in (web.get("Handlers") or {}).values():
        if ":20128" in str(h.get("Proxy", "")):
            print(("funnel " if allow.get(hp) else "serve ") + hp)
' 2>/dev/null)
  if printf '%s\n' "$res" | grep -q '^funnel '; then
    echo "LỖI 9router đang mở ra Internet qua Funnel: $(printf '%s\n' "$res" | grep '^funnel ' | cut -d' ' -f2 | tr '\n' ' ')(tắt: sudo tailscale funnel --https=$PORT off)"; ok=1
  elif [ -n "$res" ]; then
    echo "OK   9router chỉ ra tailnet (không Funnel): $(printf '%s\n' "$res" | cut -d' ' -f2 | tr '\n' ' ')"
    # Ra tailnet thì gọi model không có khoá phải bị từ chối.
    nokey=$(curl -s -o /dev/null -m 10 -w '%{http_code}' -H 'Content-Type: application/json' \
      -d '{"model":"check-no-key","messages":[{"role":"user","content":"ping"}],"max_tokens":1}' \
      http://127.0.0.1:20128/v1/chat/completions || true)
    case "$nokey" in
      401|403) echo "OK   gọi model không có API key bị từ chối ($nokey)";;
      *) echo "LỖI gọi model không có API key ra $nokey (phải 401): bật yêu cầu API key trong dashboard 9router"; ok=1;;
    esac
  else
    echo "OK   Tailscale có nhưng không serve 9router (chỉ dùng trong VM)"
  fi
fi
exit $ok
