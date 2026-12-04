#!/usr/bin/env bash
# Agent giám sát CSA trên VM: kiểm tra, tự sửa AN TOÀN (có backoff), báo cáo, chẩn đoán bằng Claude (tuỳ chọn).
#   csa-agent.sh check [--dry-run]       kiểm tra + tự sửa (timer gọi mỗi 5 phút); --dry-run chỉ in, không làm, không ghi trạng thái
#   csa-agent.sh status                  agent có tạm dừng không, sự cố đang mở, bộ đếm khởi động lại (mã 1 nếu có sự cố cần người)
#   csa-agent.sh report [--since "24 hours ago"] [--notify]   tóm tắt sự kiện; --notify gửi Teams
#   csa-agent.sh diagnose                gom trạng thái (đã che bí mật) và nhờ Claude phân tích, KHÔNG cho Claude dùng tool nào
#   csa-agent.sh pause [lý do] | resume  tạm dừng/bật lại phần TỰ SỬA (vẫn kiểm tra và báo)
#   csa-agent.sh reset [khoá]            xoá bộ đếm backoff (sau khi đã xử lý tay); không khoá = xoá hết
# Danh sách việc được tự làm / phải hỏi: ops-agent/README.md. Agent KHÔNG đọc .env, data/, config.json, cookie.
set -uo pipefail

REPO="${CSA_AGENT_REPO:-$(cd "$(dirname "$0")/.." && pwd)}"
ENV_FILE="${TICKET_TRIAGE_ENV:-$HOME/.config/ticket-triage.env}"
# shellcheck disable=SC1090
[ -f "$ENV_FILE" ] && { set -a; source "$ENV_FILE"; set +a; }          # chỉ để lấy TEAMS_WEBHOOK_URL, ZALO_HISTORY_DIR; không in ra
AGENT_ENV="${CSA_AGENT_ENV:-$HOME/.config/csa-agent.env}"                # cấu hình riêng của agent (không bí mật)
# shellcheck disable=SC1090
[ -f "$AGENT_ENV" ] && { set -a; source "$AGENT_ENV"; set +a; }

STATE="${CSA_AGENT_STATE:-$HOME/.local/state/csa-agent}"
SYSTEMCTL="${CSA_SYSTEMCTL:-systemctl}"
JOURNALCTL="${CSA_JOURNALCTL:-journalctl}"
CURL="${CSA_CURL:-curl}"
SS="${CSA_SS:-ss}"
SUDO="${CSA_SUDO-sudo -n}"                       # -n: không hỏi mật khẩu; thiếu quyền thì lỗi ngay (xem install.sh sudoers)
ROUTER_URL="${CSA_ROUTER_URL:-http://127.0.0.1:20128/v1/models}"
HISTORY_DIR="${ZALO_HISTORY_DIR:-$REPO/zalo-logger/data/hermes-history}"
MAX_RESTARTS="${CSA_AGENT_MAX_RESTARTS:-3}"      # tối đa số lần tự sửa cho một khoá trước khi dừng và hỏi người
BACKOFF=(0 10 30)                                # phút phải chờ trước lần sửa thứ 1, 2, 3
STOP_ON_SESSION="${CSA_AGENT_STOP_ON_SESSION:-1}"  # phiên Zalo hết hạn + vòng lặp khởi động lại => dừng logger cho khỏi gõ cửa Zalo
AI="${CSA_AGENT_AI:-0}"                          # 1 = tự chẩn đoán bằng Claude khi có sự cố cần người
NOW="${CSA_NOW:-$(date +%s)}"
DRY=0

mkdir -p "$STATE/incidents" "$STATE/restarts" "$STATE/reports"
EVENTS="$STATE/events.log"
CUR_INC=" "

say() { echo "$*"; }
log_event() {  # mức, khoá, nội dung
  say "[$1] $2: $3"
  [ "$DRY" = 1 ] && return
  printf '%s\t%s\t%s\t%s\n' "$(date -d "@$NOW" '+%F %T')" "$1" "$2" "$3" >> "$EVENTS"
}
notify() {  # tiêu đề, nội dung, [khoá chống lặp], [giây]
  if [ "$DRY" = 1 ]; then say "[dry-run] Teams: $1 | $2"; return; fi
  local a=(--title "$1" --text "$2")
  [ -n "${3:-}" ] && a+=(--key "$3" --cooldown "${4:-10800}")
  python3 "$REPO/notify/teams_notify.py" "${a[@]}" >/dev/null 2>&1 || true
}

# Sự cố: info (chỉ ghi), fixing (agent đang tự sửa), ask (cần người). Báo Teams khi MỚI xuất hiện và khi hết.
incident() {
  local id=$1 sev=$2 msg=$3 f="$STATE/incidents/$1"
  CUR_INC+="$id "
  if [ -f "$f" ]; then
    local old; old=$(cut -f2 "$f")
    [ "$old" = "$sev" ] && return
    [ "$DRY" = 1 ] || printf '%s\t%s\t%s\n' "$(cut -f1 "$f")" "$sev" "$msg" > "$f"
  else
    [ "$DRY" = 1 ] || printf '%s\t%s\t%s\n' "$NOW" "$sev" "$msg" > "$f"
  fi
  log_event "$sev" "$id" "$msg"
  case $sev in
    ask) notify "CSA agent: CẦN BẠN XỬ LÝ" "$msg" "inc:$id" 10800; maybe_diagnose "$id" ;;
    fixing) notify "CSA agent: phát hiện lỗi, đang tự xử lý" "$msg" "inc:$id" 10800 ;;
  esac
}
resolve_gone() {
  local f id
  for f in "$STATE"/incidents/*; do
    [ -f "$f" ] || continue
    id=$(basename "$f")
    case "$CUR_INC" in *" $id "*) continue ;; esac
    log_event resolved "$id" "Đã hết: $(cut -f3 "$f")"
    [ "$(cut -f2 "$f")" != info ] && notify "CSA agent: đã phục hồi" "$id: $(cut -f3 "$f")"
    [ "$DRY" = 1 ] || rm -f "$f" "$STATE/incidents/.diag-$id"
  done
}

# Tự sửa có backoff: lần 1 làm ngay, lần 2 sau 10 phút, lần 3 sau 30 phút; quá MAX_RESTARTS thì DỪNG hẳn và hỏi người
# (đến khi lỗi tự hết hoặc chạy `csa-agent.sh reset <khoá>`).
try_fix() {  # khoá, mô tả, lệnh...
  local key=$1 desc=$2; shift 2
  local rf="$STATE/restarts/$key"
  if [ -f "$STATE/PAUSED" ]; then say "Tự sửa đang tạm dừng ($(cat "$STATE/PAUSED")): không $desc."; return 1; fi
  if [ -f "$rf.stop" ]; then
    incident "$key-exhausted" ask "Đã tự $desc $MAX_RESTARTS lần mà lỗi vẫn còn, agent ngừng tự sửa. Xem log rồi xử lý tay; xong chạy: ops-agent/csa-agent.sh reset $key"
    return 1
  fi
  local -a ts=(); [ -f "$rf" ] && mapfile -t ts < "$rf"
  local n=${#ts[@]}
  if [ "$n" -ge "$MAX_RESTARTS" ]; then
    [ "$DRY" = 1 ] || touch "$rf.stop"
    incident "$key-exhausted" ask "Đã tự $desc $n lần mà lỗi vẫn còn, agent ngừng tự sửa. Xem log rồi xử lý tay; xong chạy: ops-agent/csa-agent.sh reset $key"
    return 1
  fi
  if [ "$n" -gt 0 ]; then
    local wait=$(( ${BACKOFF[$n]:-30} * 60 - (NOW - ${ts[$((n-1))]}) ))
    if [ "$wait" -gt 0 ]; then say "Chờ backoff $((wait / 60 + 1)) phút nữa mới $desc (đã làm $n lần)."; return 1; fi
  fi
  if [ "$DRY" = 1 ]; then say "[dry-run] sẽ $desc: $*"; return 0; fi
  if "$@" >/dev/null 2>"$STATE/.lastcmd.err"; then
    echo "$NOW" >> "$rf"
    log_event action "$key" "Đã $desc (lần $((n + 1))/$MAX_RESTARTS)"
    notify "CSA agent: đã $desc" "Lần $((n + 1))/$MAX_RESTARTS. Lỗi còn thì agent thử lại theo backoff rồi dừng và báo bạn."
    return 0
  fi
  incident "$key-cmdfail" ask "Không $desc được: lệnh '$*' lỗi: $(head -c 300 "$STATE/.lastcmd.err"). Thiếu quyền sudo? Xem ops-agent/README.md mục sudoers."
  return 1
}
healthy() {  # khoá: lỗi đã hết thì xoá bộ đếm backoff
  if [ -f "$STATE/restarts/$1" ] || [ -f "$STATE/restarts/$1.stop" ]; then
    log_event ok "$1" "Hoạt động bình thường trở lại, xoá bộ đếm tự sửa"
    [ "$DRY" = 1 ] || rm -f "$STATE/restarts/$1" "$STATE/restarts/$1.stop"
  fi
}

maybe_diagnose() {  # chẩn đoán AI một lần cho mỗi sự cố cần người
  [ "$AI" = 1 ] && [ "$DRY" != 1 ] || return 0
  [ -f "$STATE/incidents/.diag-$1" ] && return 0
  touch "$STATE/incidents/.diag-$1"
  cmd_diagnose >/dev/null 2>&1 || true
}

declare -A P
load_props() {  # phạm vi ("" hoặc --user), unit
  P=()
  local k v
  while IFS='=' read -r k v; do [ -n "$k" ] && P[$k]=$v; done < <(
    $SYSTEMCTL ${1:+"$1"} show "$2" -p LoadState -p ActiveState -p SubState -p Result -p UnitFileState -p NRestarts -p ExecMainStatus 2>/dev/null)
}
# Trả 0 nếu unit đang chạy (hoặc systemd đang tự khởi động lại), 1 nếu lỗi (đã xử lý), 2 nếu bỏ qua.
check_unit() {  # phạm vi, unit, lệnh sửa...
  local scope=$1 unit=$2; shift 2
  load_props "$scope" "$unit"
  if [ "${P[LoadState]:-not-found}" != loaded ]; then say "Bỏ qua $unit: chưa cài."; return 2; fi
  if [ "${P[UnitFileState]:-}" != enabled ]; then say "Bỏ qua $unit: không bật tự chạy (${P[UnitFileState]:-?}), coi là chủ ý tắt."; return 2; fi
  case "${P[ActiveState]:-}" in
    active) return 0 ;;
    activating|reloading) say "$unit đang khởi động (${P[SubState]:-})."; return 0 ;;
    inactive)
      if [ "${P[Result]:-success}" = success ]; then
        incident "svc-$unit-stopped" ask "$unit đang TẮT dù được bật tự chạy (có người dừng tay?). Agent không tự bật lại. Bật: sudo systemctl start $unit"
        return 1
      fi ;;
  esac
  incident "svc-$unit-down" fixing "$unit lỗi (${P[ActiveState]:-?}, Result=${P[Result]:-?})"
  try_fix "$unit" "khởi động lại $unit" "$@"
  return 1
}

check_zalo() {
  local logs; logs=$($JOURNALCTL -u zalo-logger --since "15 min ago" --no-pager -o cat 2>/dev/null | grep -v ' | ')  # bỏ dòng nội dung tin
  load_props "" zalo-logger
  local nr=${P[NRestarts]:-0} prev=0 loop=0
  [ -f "$STATE/zalo.nrestarts" ] && prev=$(cat "$STATE/zalo.nrestarts")
  [ "$DRY" = 1 ] || echo "$nr" > "$STATE/zalo.nrestarts"
  [ $((nr - prev)) -ge 3 ] && loop=1
  local marker="$STATE/zalo.stopped-by-agent"
  if grep -qE 'phiên đã lưu thất bại|Chưa đăng nhập' <<<"$logs" || { [ -f "$marker" ] && [ "${P[ActiveState]:-}" != active ]; }; then
    incident zalo-session ask "Phiên Zalo hết hạn hoặc chưa đăng nhập: cần quét QR lại (cd ~/CSA-Agent/zalo-logger && sudo systemctl stop zalo-logger && npm run login && sudo systemctl start zalo-logger). Agent không tự đăng nhập.$([ -f "$marker" ] && echo ' Agent đã dừng logger để khỏi gõ cửa Zalo liên tục.')"
    if [ "$loop" = 1 ] && [ "$STOP_ON_SESSION" = 1 ] && [ ! -f "$marker" ]; then
      try_fix zalo-logger-stop "dừng zalo-logger (phiên hết hạn mà systemd cứ khởi động lại, tránh gõ cửa Zalo liên tục)" $SUDO $SYSTEMCTL stop zalo-logger \
        && { [ "$DRY" = 1 ] || touch "$marker"; }
    fi
    return
  fi
  if [ -f "$marker" ]; then log_event ok zalo-logger "Logger chạy lại sau khi đăng nhập"; [ "$DRY" = 1 ] || rm -f "$marker"; fi
  if grep -qE 'phiên Zalo Web khác|DuplicateConnection' <<<"$logs"; then
    incident zalo-duplicate ask "Có phiên Zalo Web/máy khác dùng cùng tài khoản nên logger bị đá. Đóng phiên đó (hoặc tắt logger Windows), logger sẽ tự nối lại."
    return
  fi
  if grep -qE 'ConnectTimeoutError|ETIMEDOUT|ENETUNREACH|EAI_AGAIN|ECONNRESET' <<<"$logs"; then
    if ! $SYSTEMCTL show zalo-logger -p Environment 2>/dev/null | grep -q ipv4first; then
      incident zalo-ipv6 ask "Logger lỗi mạng và unit thiếu NODE_OPTIONS=--dns-result-order=ipv4first. Cài lại unit: cd ~/CSA-Agent/zalo-logger && ./deploy/install.sh rồi sudo systemctl daemon-reload && sudo systemctl restart zalo-logger"
    else
      incident zalo-network info "Logger gặp lỗi mạng trong 15 phút qua (systemd tự khởi động lại)."
    fi
  fi
  if [ "$loop" = 1 ]; then incident zalo-loop fixing "zalo-logger khởi động lại $((nr - prev)) lần từ lượt kiểm tra trước (vòng lặp?)."; fi
  if check_unit "" zalo-logger $SUDO $SYSTEMCTL restart zalo-logger && [ "$loop" = 0 ]; then healthy zalo-logger; healthy zalo-logger-stop; fi
}

check_router() {
  check_unit "" 9router $SUDO $SYSTEMCTL restart 9router || return
  local code; code=$($CURL -s -o /dev/null -m 5 -w '%{http_code}' "$ROUTER_URL" 2>/dev/null); code=${code:-000}
  local cf="$STATE/router.fail" fails=0
  if [ "$code" = 200 ]; then [ "$DRY" = 1 ] || rm -f "$cf"; healthy 9router
  elif [ "$code" = 401 ] || [ "$code" = 403 ]; then
    incident router-auth ask "9router trả $code: đăng nhập Claude/provider trong dashboard 9router hết hạn. Mở http://localhost:20128 TRONG VM và đăng nhập lại. Khởi động lại không giúp được."
  else
    [ -f "$cf" ] && fails=$(cat "$cf"); fails=$((fails + 1))
    [ "$DRY" = 1 ] || echo "$fails" > "$cf"
    if [ "$fails" -ge 2 ]; then
      incident router-http fixing "9router chạy nhưng /v1/models trả $code ($fails lượt liền)."
      try_fix 9router "khởi động lại 9router" $SUDO $SYSTEMCTL restart 9router
    else say "9router /v1/models trả $code, chờ lượt sau xem còn không."; fi
  fi
  if $SS -ltn 2>/dev/null | grep -qE '0\.0\.0\.0:20128|\[::\]:20128|\*:20128'; then
    incident router-exposed ask "Cổng 20128 của 9router mở ra mạng ngoài (phải chỉ 127.0.0.1). Kiểm tra lệnh chạy trong 9router.service."
  fi
}

check_misc() {
  if check_unit --user hermes-gateway $SYSTEMCTL --user restart hermes-gateway; then healthy hermes-gateway; fi
  local t
  for t in zalo-export.timer csa-health.timer; do
    if check_unit "" "$t" $SUDO $SYSTEMCTL start "$t"; then healthy "$t"; fi
  done
  load_props "" zalo-export.service
  if [ "${P[ActiveState]:-}" = failed ]; then
    local hint=""; [ "${P[ExecMainStatus]:-}" = 2 ] && hint=" Mã 2 = checkpoint lớn hơn dữ liệu SQLite: KHÔNG tự reset, cần xem."
    incident export-failed ask "export-hermes lỗi (mã ${P[ExecMainStatus]:-?}).$hint Xem: journalctl -u zalo-export -n 30 --no-pager"
  fi
  local used; used=${CSA_DISK_PCT:-$(df --output=pcent / | tail -1 | tr -dc '0-9')}
  if [ "$used" -ge 95 ]; then incident disk ask "Đĩa / dùng ${used}%. Agent không tự xoá gì; xem: du -xh ~ --max-depth=2 | sort -h | tail"
  elif [ "$used" -ge 90 ]; then incident disk info "Đĩa / dùng ${used}%."; fi
  # tin mới nhất (giờ làm việc thứ Hai-Sáu): chỉ ghi nhận, health.sh đã báo Teams
  if [ "$(date -d "@$NOW" +%u)" -le 5 ] && [ "$(date -d "@$NOW" +%H)" -ge 9 ] && [ "$(date -d "@$NOW" +%H)" -lt 19 ]; then
    local newest; newest=$(find "$HISTORY_DIR" -name '*.jsonl' -printf '%T@\n' 2>/dev/null | sort -n | tail -1)
    if [ -n "$newest" ] && [ $(( (NOW - ${newest%.*}) / 3600 )) -ge "${HEALTH_MAX_QUIET_HOURS:-6}" ]; then
      incident data-quiet info "Không có tin mới $(( (NOW - ${newest%.*}) / 3600 ))h trong giờ làm việc."
    fi
  fi
}

cmd_check() {
  [ "${1:-}" = --dry-run ] && DRY=1
  exec 8>"$STATE/.lock"; flock -n 8 || { say "Lượt kiểm tra khác đang chạy."; return 0; }
  say "== CSA agent kiểm tra lúc $(date -d "@$NOW" '+%F %T')$([ "$DRY" = 1 ] && echo ' (dry-run)')$([ -f "$STATE/PAUSED" ] && echo ' (TỰ SỬA ĐANG TẠM DỪNG)')"
  check_zalo
  check_router
  check_misc
  resolve_gone
  local n; n=$(find "$STATE/incidents" -maxdepth 1 -type f ! -name '.*' 2>/dev/null | wc -l)
  [ "$DRY" = 1 ] && n=$(wc -w <<<"$CUR_INC")
  say "== Xong: $n sự cố đang mở."
}

cmd_status() {
  [ -f "$STATE/PAUSED" ] && say "TỰ SỬA ĐANG TẠM DỪNG: $(cat "$STATE/PAUSED")" || say "Tự sửa: bật"
  local f bad=0
  say "Sự cố đang mở:"
  for f in "$STATE"/incidents/*; do
    [ -f "$f" ] || continue
    printf '  [%s] %s (từ %s): %s\n' "$(cut -f2 "$f")" "$(basename "$f")" "$(date -d "@$(cut -f1 "$f")" '+%F %H:%M')" "$(cut -f3 "$f")"
    [ "$(cut -f2 "$f")" = info ] || bad=1
  done
  say "Bộ đếm tự sửa:"
  for f in "$STATE"/restarts/*; do
    [ -f "$f" ] || continue
    case $f in *.stop) say "  $(basename "$f" .stop): ĐÃ NGỪNG tự sửa (chạy reset sau khi xử lý)"; continue ;; esac
    say "  $(basename "$f"): $(wc -l < "$f") lần, gần nhất $(date -d "@$(tail -1 "$f")" '+%F %H:%M')"
  done
  return $bad
}

cmd_report() {
  local since="24 hours ago" send=0
  while [ $# -gt 0 ]; do case $1 in --since) since=$2; shift ;; --notify) send=1 ;; esac; shift; done
  local cut; cut=$(date -d "$since" '+%F %T')
  local body
  body=$(
    echo "Từ $cut:"
    awk -F'\t' -v c="$cut" '$1>=c {n[$2]++} END {for (k in n) printf "  %s: %d\n", k, n[k]}' "$EVENTS" 2>/dev/null
    echo "Việc agent đã tự làm:"
    awk -F'\t' -v c="$cut" '$1>=c && $2=="action" {printf "  %s %s\n", substr($1,6,11), $4}' "$EVENTS" 2>/dev/null | tail -15
    cmd_status
  )
  say "$body"
  if [ "$send" = 1 ]; then
    [ -z "$(awk -F'\t' -v c="$cut" '$1>=c && $2!="info"' "$EVENTS" 2>/dev/null)" ] && body="Không có sự cố hay việc tự sửa nào. $body"
    notify "CSA agent: báo cáo $(date '+%d/%m')" "$body"
  fi
}

cmd_diagnose() {
  command -v claude >/dev/null || { say "Chưa cài Claude Code (xem ops-agent/README.md)."; return 1; }
  local out; out=$("$REPO/health/collect-status.sh" | sed -n 's/^Đã ghi: //p')
  [ -f "$out" ] || { say "collect-status.sh không tạo được file."; return 1; }
  mv "$out" "$STATE/reports/" && out="$STATE/reports/$(basename "$out")"
  local rep; rep="$STATE/reports/diagnose-$(date +%Y%m%d-%H%M).md"
  mkdir -p "$STATE/ai-empty"
  {
    cat "$REPO/ops-agent/DIAGNOSE_PROMPT.md"
    echo; echo "## Sự cố agent đang mở"; cmd_status
    echo; echo "## 40 sự kiện gần nhất của agent"; tail -40 "$EVENTS" 2>/dev/null
    echo; echo "## Báo cáo trạng thái (đã che bí mật)"; cat "$out"
  } > "$STATE/reports/.diag-input.txt"
  # Thư mục rỗng + không tool nào: Claude chỉ đọc đầu vào ở stdin, không chạy lệnh hay đọc file được.
  ( cd "$STATE/ai-empty" && timeout 300 claude -p "Chẩn đoán theo hướng dẫn ở đầu đầu vào stdin. Trả lời tiếng Việt." \
      --tools "" --disallowedTools "mcp__*" --max-turns 2 --model "${CSA_AGENT_MODEL:-sonnet}" \
      < "$STATE/reports/.diag-input.txt" ) > "$rep" 2>&1
  local rc=$?
  rm -f "$STATE/reports/.diag-input.txt"
  find "$STATE/reports" -type f -mtime +14 -delete 2>/dev/null
  say "Chẩn đoán (mã $rc): $rep"; cat "$rep"
  [ "$rc" = 0 ] && notify "CSA agent: chẩn đoán tự động" "$(head -c 1400 "$rep")" "diag" 3600
  return $rc
}

case "${1:-}" in
  check) shift; cmd_check "$@" ;;
  status) cmd_status ;;
  report) shift; cmd_report "$@" ;;
  diagnose) cmd_diagnose ;;
  pause) shift; echo "${*:-không ghi lý do} (từ $(date '+%F %H:%M'))" > "$STATE/PAUSED"; log_event pause agent "Tạm dừng tự sửa: ${*:-}"; say "Đã tạm dừng tự sửa." ;;
  resume) rm -f "$STATE/PAUSED"; log_event resume agent "Bật lại tự sửa"; say "Đã bật lại tự sửa." ;;
  reset)
    if [ -n "${2:-}" ]; then rm -f "$STATE/restarts/$2" "$STATE/restarts/$2.stop" "$STATE/incidents/$2-exhausted"
    else rm -f "$STATE"/restarts/* "$STATE"/incidents/*-exhausted; fi
    log_event reset "${2:-all}" "Xoá bộ đếm tự sửa"; say "Đã xoá bộ đếm ${2:-(tất cả)}." ;;
  *) sed -n '2,9p' "$0"; exit 2 ;;
esac
