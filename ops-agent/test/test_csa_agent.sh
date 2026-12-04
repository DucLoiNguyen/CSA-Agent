#!/usr/bin/env bash
# Test csa-agent.sh bằng systemctl/journalctl/curl/ss giả, không cần systemd, không đụng dịch vụ thật.
#   bash ops-agent/test/test_csa_agent.sh
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
AGENT="$HERE/../csa-agent.sh"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
pass=0; fail=0
ok() { if eval "$2"; then pass=$((pass + 1)); else fail=$((fail + 1)); echo "FAIL: $1"; echo "--- output:"; cat "$T/out"; fi; }

mkdir -p "$T/bin"
cat > "$T/bin/systemctl" <<'EOF'
#!/usr/bin/env bash
a=("$@"); [ "${a[0]}" = --user ] && a=("${a[@]:1}")
case "${a[0]}" in
  show) if [ "${a[2]:-}" = "-p" ] && [ "${a[3]}" = Environment ]; then cat "$FAKE/${a[1]}.env" 2>/dev/null; else cat "$FAKE/${a[1]}.props" 2>/dev/null || echo LoadState=not-found; fi ;;
  *) echo "${a[*]}" >> "$FAKE/calls" ;;
esac
EOF
cat > "$T/bin/journalctl" <<'EOF'
#!/usr/bin/env bash
while [ $# -gt 0 ]; do [ "$1" = -u ] && u=$2; shift; done
cat "$FAKE/journal-$u" 2>/dev/null || true
EOF
printf '#!/usr/bin/env bash\ncat "$FAKE/http" 2>/dev/null || echo 200\n' > "$T/bin/curl"
printf '#!/usr/bin/env bash\ncat "$FAKE/ss" 2>/dev/null || true\n' > "$T/bin/ss"
chmod +x "$T/bin/"*

reset_env() {
  rm -rf "$T/fake" "$T/state"; mkdir -p "$T/fake" "$T/state"
  for u in 9router zalo-logger zalo-export.timer csa-health.timer hermes-gateway; do
    printf 'LoadState=loaded\nActiveState=active\nSubState=running\nResult=success\nUnitFileState=enabled\nNRestarts=0\n' > "$T/fake/$u.props"
  done
  printf 'LoadState=loaded\nActiveState=inactive\nResult=success\nUnitFileState=static\nExecMainStatus=0\n' > "$T/fake/zalo-export.service.props"
  echo "Environment=NODE_OPTIONS=--dns-result-order=ipv4first" > "$T/fake/zalo-logger.env"
}
setp() { sed -i "s/^$2=.*/$2=$3/" "$T/fake/$1.props"; }
run() {  # [thời điểm] [lệnh...]
  local now=$1; shift
  env -u TEAMS_WEBHOOK_URL FAKE="$T/fake" CSA_NOW="$now" CSA_AGENT_STATE="$T/state" CSA_SYSTEMCTL="$T/bin/systemctl" \
    CSA_JOURNALCTL="$T/bin/journalctl" CSA_CURL="$T/bin/curl" CSA_SS="$T/bin/ss" CSA_SUDO="" CSA_DISK_PCT=40 \
    TICKET_TRIAGE_ENV=/nonexistent CSA_AGENT_ENV=/nonexistent ZALO_HISTORY_DIR="$T/none" CSA_AGENT_AI=0 \
    bash "$AGENT" "$@" > "$T/out" 2>&1
}
calls() { cat "$T/fake/calls" 2>/dev/null; }
N=1700000000

# 1. Mọi thứ ổn: không làm gì, không sự cố
reset_env; run $N check
ok "khoẻ: không lệnh" '[ -z "$(calls)" ]'
ok "khoẻ: 0 sự cố" 'grep -q "0 sự cố" "$T/out"'

# 2. 9router failed: khởi động lại, backoff 10 phút, 30 phút, rồi ngừng hẳn
reset_env; setp 9router ActiveState failed; setp 9router Result exit-code
run $N check
ok "9router failed -> restart" '[ "$(calls)" = "restart 9router" ]'
run $((N + 60)) check
ok "backoff: chưa đủ 10 phút thì không restart" '[ "$(calls | wc -l)" = 1 ] && grep -q "Chờ backoff" "$T/out"'
run $((N + 601)) check
ok "sau 10 phút restart lần 2" '[ "$(calls | wc -l)" = 2 ]'
run $((N + 601 + 1200)) check
ok "chưa đủ 30 phút" '[ "$(calls | wc -l)" = 2 ]'
run $((N + 601 + 1801)) check
ok "sau 30 phút restart lần 3" '[ "$(calls | wc -l)" = 3 ]'
run $((N + 9000)) check
ok "quá 3 lần: ngừng, hỏi người" '[ "$(calls | wc -l)" = 3 ] && [ -f "$T/state/incidents/9router-exhausted" ]'
run $((N + 99000)) check
ok "đã ngừng thì không tự sửa nữa" '[ "$(calls | wc -l)" = 3 ]'
setp 9router ActiveState active; setp 9router Result success
run $((N + 99100)) check
ok "phục hồi: xoá bộ đếm và sự cố" '[ ! -e "$T/state/restarts/9router.stop" ] && [ ! -e "$T/state/incidents/9router-exhausted" ] && grep -q "Đã hết" "$T/out"'

# 3. Bị dừng tay (inactive, Result=success): không tự bật, chỉ hỏi
reset_env; setp zalo-logger ActiveState inactive
run $N check
ok "dừng tay: không lệnh" '[ -z "$(calls)" ] && [ -f "$T/state/incidents/svc-zalo-logger-stopped" ]'

# 4. Unit không bật tự chạy: bỏ qua
reset_env; setp csa-health.timer UnitFileState disabled; setp csa-health.timer ActiveState inactive
run $N check
ok "timer disabled: bỏ qua" '[ -z "$(calls)" ] && grep -q "Bỏ qua csa-health.timer" "$T/out"'

# 5. Timer bật mà chết: start
reset_env; setp zalo-export.timer ActiveState failed; setp zalo-export.timer Result exit-code
run $N check
ok "timer chết -> start" '[ "$(calls)" = "start zalo-export.timer" ]'

# 6. Phiên Zalo hết hạn: không restart; vòng lặp -> dừng logger; giữ sự cố đến khi chạy lại
reset_env; setp zalo-logger ActiveState failed; setp zalo-logger Result exit-code
echo "Đăng nhập bằng phiên đã lưu thất bại (x). Có thể phiên hết hạn" > "$T/fake/journal-zalo-logger"
run $N check
ok "phiên hết hạn: không restart" '[ -z "$(calls)" ] && [ -f "$T/state/incidents/zalo-session" ]'
setp zalo-logger ActiveState activating; setp zalo-logger NRestarts 5
run $((N + 300)) check
ok "phiên hết hạn + vòng lặp -> stop" '[ "$(calls)" = "stop zalo-logger" ]'
setp zalo-logger ActiveState inactive; setp zalo-logger Result success; rm "$T/fake/journal-zalo-logger"
run $((N + 3000)) check
ok "logger đã bị agent dừng: vẫn giữ sự cố phiên, không báo dừng tay" '[ -f "$T/state/incidents/zalo-session" ] && [ ! -f "$T/state/incidents/svc-zalo-logger-stopped" ] && [ "$(calls | wc -l)" = 1 ]'
setp zalo-logger ActiveState active
run $((N + 4000)) check
ok "đăng nhập lại xong: hết sự cố" '[ ! -f "$T/state/incidents/zalo-session" ] && [ ! -f "$T/state/zalo.stopped-by-agent" ]'

# 7. Có phiên Zalo Web khác: không restart
reset_env; setp zalo-logger ActiveState failed; setp zalo-logger Result exit-code
echo "⚠ Có phiên Zalo Web khác đang đăng nhập cùng tài khoản." > "$T/fake/journal-zalo-logger"
run $N check
ok "trùng phiên: không restart, hỏi" '[ -z "$(calls)" ] && [ -f "$T/state/incidents/zalo-duplicate" ]'

# 8. Lỗi mạng mà unit thiếu ipv4first -> hỏi
reset_env; echo "ConnectTimeoutError: Connect Timeout" > "$T/fake/journal-zalo-logger"; : > "$T/fake/zalo-logger.env"
run $N check
ok "thiếu ipv4first -> hỏi" '[ -f "$T/state/incidents/zalo-ipv6" ]'

# 9. 9router 401: không restart; 000 hai lượt liền: restart
reset_env; echo 401 > "$T/fake/http"
run $N check
ok "401: hỏi, không restart" '[ -z "$(calls)" ] && [ -f "$T/state/incidents/router-auth" ]'
reset_env; echo 000 > "$T/fake/http"
run $N check
ok "000 lần 1: chờ" '[ -z "$(calls)" ]'
run $((N + 300)) check
ok "000 lần 2: restart" '[ "$(calls)" = "restart 9router" ]'
echo 200 > "$T/fake/http"
run $((N + 600)) check
ok "200: hết sự cố" '[ ! -f "$T/state/incidents/router-http" ] && [ ! -f "$T/state/restarts/9router" ]'

# 10. Cổng 9router mở ra ngoài
reset_env; echo "LISTEN 0 511 0.0.0.0:20128 0.0.0.0:*" > "$T/fake/ss"
run $N check
ok "cổng mở ra ngoài -> hỏi" '[ -f "$T/state/incidents/router-exposed" ]'

# 11. Tạm dừng: không sửa; bật lại: sửa
reset_env; setp 9router ActiveState failed; setp 9router Result exit-code
run $N pause bảo trì
run $N check
ok "pause: không restart" '[ -z "$(calls)" ] && grep -q "TẠM DỪNG" "$T/out"'
run $N resume; run $N check
ok "resume: restart" '[ "$(calls)" = "restart 9router" ]'

# 12. Dry-run: không lệnh, không ghi trạng thái
reset_env; setp 9router ActiveState failed; setp 9router Result exit-code
run $N check --dry-run
ok "dry-run: không lệnh" '[ -z "$(calls)" ] && grep -q "\[dry-run\] sẽ khởi động lại 9router" "$T/out"'
ok "dry-run: không ghi trạng thái" '[ -z "$(ls "$T/state/incidents")" ] && [ ! -f "$T/state/events.log" ]'

# 13. export-hermes mã 2: hỏi, không tự reset
reset_env; printf 'LoadState=loaded\nActiveState=failed\nResult=exit-code\nExecMainStatus=2\n' > "$T/fake/zalo-export.service.props"
run $N check
ok "export mã 2 -> hỏi" '[ -f "$T/state/incidents/export-failed" ] && grep -q "checkpoint" "$T/state/incidents/export-failed" && [ -z "$(calls)" ]'

# 14. Lệnh sửa lỗi (thiếu sudo) -> hỏi
reset_env; setp 9router ActiveState failed; setp 9router Result exit-code
env -u TEAMS_WEBHOOK_URL FAKE="$T/fake" CSA_NOW=$N CSA_AGENT_STATE="$T/state" CSA_SYSTEMCTL="$T/bin/systemctl" \
  CSA_JOURNALCTL="$T/bin/journalctl" CSA_CURL="$T/bin/curl" CSA_SS="$T/bin/ss" CSA_SUDO="false" CSA_DISK_PCT=40 \
  TICKET_TRIAGE_ENV=/nonexistent CSA_AGENT_ENV=/nonexistent ZALO_HISTORY_DIR="$T/none" bash "$AGENT" check > "$T/out" 2>&1
ok "thiếu quyền -> sự cố cmdfail" '[ -f "$T/state/incidents/9router-cmdfail" ]'

# 15. status / report chạy được
run $N status; ok "status in sự cố" 'grep -q "9router-cmdfail" "$T/out"'
run $N report; ok "report chạy" 'grep -q "Sự cố đang mở" "$T/out"'

echo "csa-agent: $pass đạt, $fail lỗi"
[ "$fail" = 0 ]
