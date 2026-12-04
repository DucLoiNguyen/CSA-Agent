#!/usr/bin/env bash
# Test health/health.sh bằng systemctl/journalctl/curl/ss giả: không cần systemd, không đụng dịch vụ thật, không gửi tin.
#   bash health/test/test_health.sh
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
AGENT="$HERE/../health.sh"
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
cat > "$T/bin/curl" <<'EOF'
#!/usr/bin/env bash
echo "$*" >> "$FAKE/curl-calls"
case "$*" in
  *20128*) cat "$FAKE/http" 2>/dev/null || echo 200 ;;
  *hc-ping*) exit 0 ;;
  *) cat "$FAKE/net" 2>/dev/null || echo 200 ;;
esac
EOF
printf '#!/usr/bin/env bash\ncat "$FAKE/ss" 2>/dev/null || true\n' > "$T/bin/ss"
printf '#!/usr/bin/env bash\necho "$*" >> "$FAKE/notified"\n' > "$T/bin/notify"
chmod +x "$T/bin/"*

reset_env() {
  rm -rf "$T/fake" "$T/state" "$T/hist"; mkdir -p "$T/fake" "$T/state" "$T/hist"
  for u in 9router zalo-logger zalo-export.timer hermes-gateway; do
    printf 'LoadState=loaded\nActiveState=active\nSubState=running\nResult=success\nUnitFileState=enabled\nNRestarts=0\nExecMainStatus=0\n' > "$T/fake/$u.props"
  done
  printf 'LoadState=loaded\nActiveState=inactive\nResult=success\nUnitFileState=static\nExecMainStatus=0\n' > "$T/fake/zalo-export.service.props"
  echo "Environment=NODE_OPTIONS=--dns-result-order=ipv4first" > "$T/fake/zalo-logger.env"
}
setp() { sed -i "s/^$2=.*/$2=$3/" "$T/fake/$1.props"; }
run() {  # thời điểm, lệnh...
  local now=$1; shift
  env -u TEAMS_WEBHOOK_URL -u CSA_TG_ALERT_TOKEN FAKE="$T/fake" CSA_NOW="$now" CSA_AGENT_STATE="$T/state" CSA_SYSTEMCTL="$T/bin/systemctl" \
    CSA_JOURNALCTL="$T/bin/journalctl" CSA_CURL="$T/bin/curl" CSA_SS="$T/bin/ss" CSA_SUDO="${SUDO_OVERRIDE-}" CSA_DISK_PCT="${DISK:-40}" \
    CSA_NOTIFY_CMD="$T/bin/notify" CSA_HEARTBEAT_URL="${HB-}" TICKET_TRIAGE_ENV=/nonexistent CSA_AGENT_ENV=/nonexistent \
    ZALO_HISTORY_DIR="$T/hist" TICKET_STATE_DIR="$T/none" bash "$AGENT" "$@" > "$T/out" 2>&1
}
calls() { cat "$T/fake/calls" 2>/dev/null; }
notified() { cat "$T/fake/notified" 2>/dev/null; }
# 1700000000 = thứ Tư 15/11/2023 05:13 giờ VN (ngoài giờ làm việc); WORK = 10:00 cùng ngày
N=1700000000
WORK=$((N + 17220))

# 1. Mọi thứ ổn: không làm gì, không sự cố, không báo
reset_env; run $N check
ok "khoẻ: không lệnh" '[ -z "$(calls)" ]'
ok "khoẻ: 0 sự cố, không báo" 'grep -q "0 sự cố" "$T/out" && [ -z "$(notified)" ]'
reset_env; run $N
ok "không tham số = check" 'grep -q "0 sự cố" "$T/out"'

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
ok "quá 3 lần: ngừng, hỏi người (khẩn)" '[ "$(calls | wc -l)" = 3 ] && [ -f "$T/state/incidents/9router-exhausted" ] && notified | grep -q "CẦN BẠN.*--urgent"'
run $((N + 99000)) check
ok "đã ngừng thì không tự sửa nữa" '[ "$(calls | wc -l)" = 3 ]'
setp 9router ActiveState active; setp 9router Result success
run $((N + 99100)) check
ok "phục hồi: xoá bộ đếm và sự cố, báo phục hồi" '[ ! -e "$T/state/restarts/9router.stop" ] && [ ! -e "$T/state/incidents/9router-exhausted" ] && grep -q "Đã hết" "$T/out" && notified | grep -q "đã phục hồi"'

# 3. Bị dừng tay (inactive, Result=success): không tự bật, chỉ hỏi
reset_env; setp zalo-logger ActiveState inactive
run $N check
ok "dừng tay: không lệnh" '[ -z "$(calls)" ] && [ -f "$T/state/incidents/svc-zalo-logger-stopped" ]'

# 4. Unit không bật tự chạy: bỏ qua
reset_env; setp zalo-export.timer UnitFileState disabled; setp zalo-export.timer ActiveState inactive
run $N check
ok "timer disabled: bỏ qua" '[ -z "$(calls)" ] && grep -q "Bỏ qua zalo-export.timer" "$T/out"'

# 5. Timer bật mà chết: start
reset_env; setp zalo-export.timer ActiveState failed; setp zalo-export.timer Result exit-code
run $N check
ok "timer chết -> start" '[ "$(calls)" = "start zalo-export.timer" ]'

# 6. Phiên hết hạn với unit MỚI: thoát mã 3, systemd không chạy lại; agent không restart, hỏi người
reset_env; setp zalo-logger ActiveState failed; setp zalo-logger Result exit-code; setp zalo-logger ExecMainStatus 3
run $N check
ok "mã 3: không restart, hỏi quét QR" '[ -z "$(calls)" ] && [ -f "$T/state/incidents/zalo-session" ] && [ ! -f "$T/state/incidents/svc-zalo-logger-down" ]'

# 7. Phiên hết hạn với unit CŨ (systemd cứ chạy lại): dồn dập -> dừng logger; giữ sự cố đến khi chạy lại
reset_env; setp zalo-logger ActiveState activating
echo "Đăng nhập bằng phiên đã lưu thất bại (x). Có thể phiên hết hạn" > "$T/fake/journal-zalo-logger"
run $N check
ok "phiên hết hạn lượt đầu: chưa dừng" '[ -z "$(calls)" ] && [ -f "$T/state/incidents/zalo-session" ]'
setp zalo-logger NRestarts 5
run $((N + 300)) check
ok "phiên hết hạn + chạy lại liên tục -> stop" '[ "$(calls)" = "stop zalo-logger" ]'
setp zalo-logger ActiveState inactive; setp zalo-logger Result success; rm "$T/fake/journal-zalo-logger"
run $((N + 3000)) check
ok "logger đã bị agent dừng: vẫn giữ sự cố phiên, không báo dừng tay" '[ -f "$T/state/incidents/zalo-session" ] && [ ! -f "$T/state/incidents/svc-zalo-logger-stopped" ] && [ "$(calls | wc -l)" = 1 ]'
setp zalo-logger ActiveState active
run $((N + 4000)) check
ok "đăng nhập lại xong: hết sự cố" '[ ! -f "$T/state/incidents/zalo-session" ] && [ ! -f "$T/state/zalo.stopped-by-agent" ]'

# 8. Lỗi mạng khi đăng nhập KHÔNG bị coi là hết phiên
reset_env; echo "Lỗi mạng khi đăng nhập Zalo (fetch failed), sẽ thử lại." > "$T/fake/journal-zalo-logger"
run $N check
ok "lỗi mạng lúc đăng nhập: không phải phiên" '[ ! -f "$T/state/incidents/zalo-session" ] && [ -f "$T/state/incidents/zalo-network" ]'

# 9. Có phiên Zalo Web khác: không restart
reset_env; setp zalo-logger ActiveState failed; setp zalo-logger Result exit-code
echo "⚠ Có phiên Zalo Web khác đang đăng nhập cùng tài khoản." > "$T/fake/journal-zalo-logger"
run $N check
ok "trùng phiên: không restart, hỏi" '[ -z "$(calls)" ] && [ -f "$T/state/incidents/zalo-duplicate" ]'

# 10. Lỗi mạng mà unit thiếu ipv4first -> hỏi
reset_env; echo "ConnectTimeoutError: Connect Timeout" > "$T/fake/journal-zalo-logger"; : > "$T/fake/zalo-logger.env"
run $N check
ok "thiếu ipv4first -> hỏi" '[ -f "$T/state/incidents/zalo-ipv6" ]'

# 11. Khởi động lại dồn dập (ca 1141 lần/24h): >= 10 lần trong 30 phút -> báo khẩn kèm trạng thái mạng
reset_env; echo "ConnectTimeoutError: Connect Timeout" > "$T/fake/journal-zalo-logger"
run $N check
setp zalo-logger NRestarts 6;  run $((N + 600)) check
ok "6 lần/10 phút: chưa báo dồn dập" '[ ! -f "$T/state/incidents/zalo-logger-storm" ]'
setp zalo-logger NRestarts 12; run $((N + 1200)) check
ok "12 lần/20 phút: báo dồn dập, có trạng thái mạng" '[ -f "$T/state/incidents/zalo-logger-storm" ] && grep -q "Mạng ra ngoài: OK" "$T/state/incidents/zalo-logger-storm" && notified | grep -q urgent'
run $((N + 1200 + 3600)) check
ok "hết dồn dập (không tăng trong 30 phút): hết sự cố" '[ ! -f "$T/state/incidents/zalo-logger-storm" ]'
reset_env; setp zalo-logger NRestarts 50; run $N check
setp zalo-logger NRestarts 2; run $((N + 300)) check
ok "NRestarts giảm (nạp lại unit): không báo nhầm" '[ ! -f "$T/state/incidents/zalo-logger-storm" ]'

# 12. Mạng ra ngoài: lỗi 2 lượt liền -> hỏi
reset_env; echo 000 > "$T/fake/net"
run $N check
ok "mạng lỗi 1 lượt: chờ" '[ ! -f "$T/state/incidents/net-down" ]'
run $((N + 300)) check
ok "mạng lỗi 2 lượt: hỏi" '[ -f "$T/state/incidents/net-down" ]'
ok "kiểm tra mạng dùng IPv4" 'grep -q -- "-4 " "$T/fake/curl-calls"'

# 13. 9router 401: không restart; 000 hai lượt liền: restart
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

# 14. Cổng 9router mở ra ngoài
reset_env; echo "LISTEN 0 511 0.0.0.0:20128 0.0.0.0:*" > "$T/fake/ss"
run $N check
ok "cổng mở ra ngoài -> hỏi" '[ -f "$T/state/incidents/router-exposed" ]'

# 15. Tạm dừng: không sửa; bật lại: sửa
reset_env; setp 9router ActiveState failed; setp 9router Result exit-code
run $N pause bảo trì
run $N check
ok "pause: không restart" '[ -z "$(calls)" ] && grep -q "TẠM DỪNG" "$T/out"'
run $N resume; run $N check
ok "resume: restart" '[ "$(calls)" = "restart 9router" ]'

# 16. Dry-run: không lệnh, không ghi trạng thái, không báo
reset_env; setp 9router ActiveState failed; setp 9router Result exit-code
run $N check --dry-run
ok "dry-run: không lệnh" '[ -z "$(calls)" ] && grep -q "\[dry-run\] sẽ khởi động lại 9router" "$T/out"'
ok "dry-run: không ghi trạng thái, không báo" '[ -z "$(ls "$T/state/incidents")" ] && [ ! -f "$T/state/events.log" ] && [ -z "$(notified)" ]'

# 17. export-hermes mã 2: hỏi, không tự reset
reset_env; printf 'LoadState=loaded\nActiveState=failed\nResult=exit-code\nExecMainStatus=2\n' > "$T/fake/zalo-export.service.props"
run $N check
ok "export mã 2 -> hỏi" '[ -f "$T/state/incidents/export-failed" ] && grep -q "checkpoint" "$T/state/incidents/export-failed" && [ -z "$(calls)" ]'

# 18. Lệnh sửa lỗi (thiếu sudo) -> hỏi
reset_env; setp 9router ActiveState failed; setp 9router Result exit-code
SUDO_OVERRIDE=false run $N check
ok "thiếu quyền -> sự cố cmdfail" '[ -f "$T/state/incidents/9router-cmdfail" ]'

# 19. Đĩa: 85% cảnh báo (không khẩn), 95% cần người
reset_env; DISK=88 run $N check
ok "đĩa 88%: cảnh báo thường" '[ "$(cut -f2 "$T/state/incidents/disk")" = warn ] && ! notified | grep -q urgent'
DISK=96 run $((N + 300)) check
ok "đĩa 96%: cần người" '[ "$(cut -f2 "$T/state/incidents/disk")" = ask ]'

# 20. Không có tin mới quá 60 phút trong giờ làm việc
reset_env; touch -d "@$((WORK - 7200))" "$T/hist/g1.jsonl"
run $WORK check
ok "2 giờ không có tin trong giờ làm việc: báo" '[ -f "$T/state/incidents/data-quiet" ]'
reset_env; touch -d "@$((N - 7200))" "$T/hist/g1.jsonl"
run $N check
ok "ngoài giờ làm việc: không báo" '[ ! -f "$T/state/incidents/data-quiet" ]'

# 21. Heartbeat ra ngoài: ping mỗi lượt khi có URL, không ping khi dry-run
reset_env; HB=https://hc-ping.com/x run $N check
ok "heartbeat: có ping" 'grep -q hc-ping "$T/fake/curl-calls"'
reset_env; HB=https://hc-ping.com/x run $N check --dry-run
ok "heartbeat: dry-run không ping" '! grep -q hc-ping "$T/fake/curl-calls"'

# 22. Sự cố cần người còn mở: lượt sau vẫn gọi báo (notify.py tự chống lặp 3 giờ)
reset_env; echo 401 > "$T/fake/http"; run $N check; run $((N + 300)) check
ok "nhắc lại sự cố cần người" 'notified | grep -q "VẪN CẦN BẠN"'

# 22b. Lớp 2 (csa-claude) chết: lớp 1 khởi động lại; chưa cài thì bỏ qua
reset_env; run $N check
ok "csa-claude chưa cài: bỏ qua" 'grep -q "Bỏ qua csa-claude: chưa cài" "$T/out" && [ -z "$(calls)" ]'
printf 'LoadState=loaded\nActiveState=failed\nResult=exit-code\nUnitFileState=enabled\nNRestarts=0\n' > "$T/fake/csa-claude.props"
run $N check
ok "csa-claude failed -> restart --user" '[ "$(calls)" = "restart csa-claude" ]'

# 23. status / report chạy được
reset_env; setp 9router ActiveState failed; setp 9router Result exit-code; SUDO_OVERRIDE=false run $N check
run $N status; ok "status in sự cố, mã 1" 'grep -q "9router-cmdfail" "$T/out"'
run $N report; ok "report chạy" 'grep -q "Sự cố đang mở" "$T/out" && grep -q "zalo-logger: 0" "$T/out"'

echo "health: $pass đạt, $fail lỗi"
[ "$fail" = 0 ]
