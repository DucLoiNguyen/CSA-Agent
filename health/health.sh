#!/usr/bin/env bash
# Lớp 1 của agent giám sát CSA (không AI): kiểm tra, tự sửa AN TOÀN có backoff, báo Teams (24/7), báo cáo ngày.
#   health.sh [check] [--dry-run]       kiểm tra + tự sửa (timer gọi mỗi 5 phút); --dry-run chỉ in, không làm, không ghi trạng thái
#   health.sh status                    tự sửa có đang tạm dừng không, sự cố đang mở, bộ đếm (mã 1 nếu có sự cố cần người)
#   health.sh report [--since "24 hours ago"] [--notify]   tóm tắt sự kiện; --notify gửi về kênh báo
#   health.sh pause [lý do] | resume    tạm dừng/bật lại phần TỰ SỬA (vẫn kiểm tra và báo)
#   health.sh reset [khoá]              xoá bộ đếm backoff sau khi đã xử lý tay; không khoá = xoá hết
# Việc được tự làm / phải hỏi: health/README.md. Script KHÔNG đọc .env của logger, data/, config.json, cookie.
set -uo pipefail

REPO="${CSA_AGENT_REPO:-$(cd "$(dirname "$0")/.." && pwd)}"
ENV_FILE="${TICKET_TRIAGE_ENV:-$HOME/.config/ticket-triage.env}"
# shellcheck disable=SC1090
[ -f "$ENV_FILE" ] && { set -a; source "$ENV_FILE"; set +a; }   # để notify.py lấy token/webhook; không in ra
AGENT_ENV="${CSA_AGENT_ENV:-$HOME/.config/csa-health.env}"      # cấu hình ngưỡng (không bí mật)
# shellcheck disable=SC1090
[ -f "$AGENT_ENV" ] && { set -a; source "$AGENT_ENV"; set +a; }
export TZ="${CSA_TZ:-Asia/Ho_Chi_Minh}"

STATE="${CSA_AGENT_STATE:-$HOME/.local/state/csa-health}"
SYSTEMCTL="${CSA_SYSTEMCTL:-systemctl}"
JOURNALCTL="${CSA_JOURNALCTL:-journalctl}"
CURL="${CSA_CURL:-curl}"
SS="${CSA_SS:-ss}"
SUDO="${CSA_SUDO-sudo -n}"                            # -n: thiếu quyền thì lỗi ngay, không hỏi mật khẩu (xem install.sh sudoers)
ROUTER_URL="${CSA_ROUTER_URL:-http://127.0.0.1:20128/v1/models}"
NET_URL="${CSA_NET_URL:-https://chat.zalo.me}"        # kiểm tra mạng ra ngoài bằng IPv4
HEARTBEAT_URL="${CSA_HEARTBEAT_URL:-}"                # vd https://hc-ping.com/<uuid>: dịch vụ ngoài báo bạn khi VM im lặng
HISTORY_DIR="${ZALO_HISTORY_DIR:-$REPO/zalo-logger/data/hermes-history}"
TRIAGE_STATE="${TICKET_STATE_DIR:-$HOME/.local/state/ticket-triage}"
MAX_RESTARTS="${CSA_AGENT_MAX_RESTARTS:-3}"           # số lần tự sửa tối đa cho một lỗi rồi dừng và hỏi người
BACKOFF=(0 10 30)                                     # phút chờ trước lần sửa thứ 1, 2, 3
STORM_COUNT="${CSA_STORM_COUNT:-10}"                  # khởi động lại >= STORM_COUNT lần trong STORM_MIN phút = dồn dập
STORM_MIN="${CSA_STORM_MIN:-30}"
STOP_ON_SESSION="${CSA_AGENT_STOP_ON_SESSION:-1}"     # phiên Zalo hết hạn mà vẫn bị chạy lại => dừng logger
QUIET_MIN="${CSA_QUIET_DATA_MIN:-60}"                 # không có tin mới quá N phút trong giờ làm việc thì báo
WORK_HOURS="${CSA_WORK_HOURS:-8-18}"                  # giờ làm việc thứ Hai-Sáu
DISK_WARN="${CSA_DISK_WARN:-85}"; DISK_ASK="${CSA_DISK_ASK:-95}"
TRIAGE_MAX_MIN="${CSA_TRIAGE_MAX_MIN:-90}"
NOW="${CSA_NOW:-$(date +%s)}"
DRY=0
NET_OK=1

mkdir -p "$STATE/incidents" "$STATE/restarts" "$STATE/nrestarts"
EVENTS="$STATE/events.log"
CUR_INC=" "

say() { echo "$*"; }
log_event() {  # mức, khoá, nội dung
  say "[$1] $2: $3"
  [ "$DRY" = 1 ] && return
  printf '%s\t%s\t%s\t%s\n' "$(date -d "@$NOW" '+%F %T')" "$1" "$2" "$3" >> "$EVENTS"
}
notify() {  # tiêu đề, nội dung, [khoá chống lặp], [giây], [urgent]
  if [ "$DRY" = 1 ]; then say "[dry-run] báo: $1 | $2"; return; fi
  local a=(--title "$1" --text "$2")
  [ -n "${3:-}" ] && a+=(--key "$3" --cooldown "${4:-10800}")
  [ "${5:-}" = urgent ] && a+=(--urgent)
  if [ -n "${CSA_NOTIFY_CMD:-}" ]; then "$CSA_NOTIFY_CMD" "${a[@]}"; else python3 "$REPO/notify/notify.py" "${a[@]}"; fi >/dev/null 2>&1 || true
}

# Sự cố: info (chỉ ghi), warn (báo), fixing (agent đang tự sửa), ask (cần người, báo cả giờ yên lặng).
# Báo khi MỚI xuất hiện hoặc đổi mức, nhắc lại sau 3 giờ nếu vẫn cần người, báo khi hết.
incident() {
  local id=$1 sev=$2 msg=$3 f="$STATE/incidents/$1"
  CUR_INC+="$id "
  if [ -f "$f" ]; then
    if [ "$(cut -f2 "$f")" = "$sev" ]; then
      [ "$sev" = ask ] && notify "CSA: VẪN CẦN BẠN XỬ LÝ" "$msg" "inc:$id" 10800 urgent
      return
    fi
    [ "$DRY" = 1 ] || printf '%s\t%s\t%s\n' "$(cut -f1 "$f")" "$sev" "$msg" > "$f"
  else
    [ "$DRY" = 1 ] || printf '%s\t%s\t%s\n' "$NOW" "$sev" "$msg" > "$f"
  fi
  log_event "$sev" "$id" "$msg"
  case $sev in
    ask) notify "CSA: CẦN BẠN XỬ LÝ" "$msg" "inc:$id" 10800 urgent ;;
    fixing) notify "CSA: phát hiện lỗi, đang tự xử lý" "$msg" "inc:$id" 10800 ;;
    warn) notify "CSA: cần chú ý" "$msg" "inc:$id" 10800 ;;
  esac
}
resolve_gone() {
  local f id
  for f in "$STATE"/incidents/*; do
    [ -f "$f" ] || continue
    id=$(basename "$f")
    case "$CUR_INC" in *" $id "*) continue ;; esac
    log_event resolved "$id" "Đã hết: $(cut -f3 "$f")"
    [ "$(cut -f2 "$f")" != info ] && notify "CSA: đã phục hồi" "$id: $(cut -f3 "$f") (từ $(date -d "@$(cut -f1 "$f")" '+%d/%m %H:%M'))"
    [ "$DRY" = 1 ] || rm -f "$f"
  done
}

# Tự sửa có backoff: lần 1 ngay, lần 2 sau 10 phút, lần 3 sau 30 phút; quá MAX_RESTARTS thì DỪNG hẳn và hỏi người
# (đến khi lỗi tự hết hoặc chạy `health.sh reset <khoá>`).
try_fix() {  # khoá, mô tả, lệnh...
  local key=$1 desc=$2; shift 2
  local rf="$STATE/restarts/$key"
  if [ -f "$STATE/PAUSED" ]; then say "Tự sửa đang tạm dừng ($(cat "$STATE/PAUSED")): không $desc."; return 1; fi
  local -a ts=(); [ -f "$rf" ] && mapfile -t ts < "$rf"
  local n=${#ts[@]}
  if [ -f "$rf.stop" ] || [ "$n" -ge "$MAX_RESTARTS" ]; then
    [ "$DRY" = 1 ] || touch "$rf.stop"
    incident "$key-exhausted" ask "Đã tự $desc $n lần mà lỗi vẫn còn, agent ngừng tự sửa. Xem log rồi xử lý tay; xong chạy: health/health.sh reset $key"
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
    notify "CSA: đã $desc" "Lần $((n + 1))/$MAX_RESTARTS. Lỗi còn thì agent thử lại theo backoff rồi dừng và báo bạn."
    return 0
  fi
  incident "$key-cmdfail" ask "Không $desc được: lệnh '$*' lỗi: $(head -c 300 "$STATE/.lastcmd.err"). Thiếu quyền sudo? Xem health/README.md mục sudoers."
  return 1
}
healthy() {  # khoá: lỗi đã hết thì xoá bộ đếm backoff
  if [ -f "$STATE/restarts/$1" ] || [ -f "$STATE/restarts/$1.stop" ]; then
    log_event ok "$1" "Hoạt động bình thường trở lại, xoá bộ đếm tự sửa"
    [ "$DRY" = 1 ] || rm -f "$STATE/restarts/$1" "$STATE/restarts/$1.stop"
  fi
}

declare -A P
load_props() {  # phạm vi ("" hoặc --user), unit
  P=()
  local k v
  while IFS='=' read -r k v; do [ -n "$k" ] && P[$k]=$v; done < <(
    $SYSTEMCTL ${1:+"$1"} show "$2" -p LoadState -p ActiveState -p SubState -p Result -p UnitFileState -p NRestarts -p ExecMainStatus 2>/dev/null)
}

# Số lần systemd tự khởi động lại unit trong STORM_MIN phút gần nhất (từ NRestarts, lưu mẫu mỗi lượt).
STORM=0
restart_delta() {  # unit; cần load_props trước
  local f="$STATE/nrestarts/$1" nr=${P[NRestarts]:-0} cutoff=$((NOW - STORM_MIN * 60)) t n first=""
  local keep=""
  if [ -f "$f" ]; then
    while read -r t n; do
      [ "$t" -ge "$cutoff" ] || continue
      [ "$n" -le "$nr" ] || { keep=""; first=""; continue; }   # NRestarts giảm = unit được nạp lại: bỏ mẫu cũ
      [ -n "$first" ] || first=$n
      keep+="$t $n"$'\n'
    done < "$f"
  fi
  STORM=$(( nr - ${first:-$nr} ))
  [ "$DRY" = 1 ] || printf '%s%s %s\n' "$keep" "$NOW" "$nr" > "$f"
}
storm_check() {  # unit, nhãn
  if [ "$STORM" -ge "$STORM_COUNT" ]; then
    incident "$1-storm" ask "$1 khởi động lại $STORM lần trong $STORM_MIN phút. Mạng ra ngoài: $([ "$NET_OK" = 1 ] && echo OK || echo LỖI). $2"
  fi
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

check_net() {
  local code f="$STATE/net.fail" fails=0
  code=$($CURL -4 -s -o /dev/null -m 10 -w '%{http_code}' "$NET_URL" 2>/dev/null); code=${code:-000}
  if [ "$code" != 000 ]; then [ "$DRY" = 1 ] || rm -f "$f"; return; fi
  [ -f "$f" ] && fails=$(cat "$f"); fails=$((fails + 1))
  [ "$DRY" = 1 ] || echo "$fails" > "$f"
  if [ "$fails" -ge 2 ]; then
    NET_OK=0
    incident net-down ask "VM không ra được Internet qua IPv4 ($NET_URL, $fails lượt liền). Logger và 9router sẽ lỗi theo. Xem mạng/DNS của VM: resolvectl status; ip route"
  else say "Mạng ra ngoài lỗi 1 lượt, chờ lượt sau."; fi
}

check_zalo() {
  local logs; logs=$($JOURNALCTL -u zalo-logger --since "15 min ago" --no-pager -o cat 2>/dev/null | grep -v ' | ')  # bỏ dòng nội dung tin
  load_props "" zalo-logger
  [ "${P[LoadState]:-not-found}" = loaded ] || { say "Bỏ qua zalo-logger: chưa cài."; return; }
  restart_delta zalo-logger
  local marker="$STATE/zalo.stopped-by-agent" session=0
  if [ "${P[ExecMainStatus]:-}" = 3 ] && [ "${P[ActiveState]:-}" != active ]; then session=1; fi
  grep -qE 'PHIÊN ZALO HẾT HẠN|Chưa đăng nhập|phiên đã lưu thất bại' <<<"$logs" && session=1
  [ -f "$marker" ] && [ "${P[ActiveState]:-}" != active ] && session=1
  if [ "$session" = 1 ]; then
    incident zalo-session ask "Phiên Zalo hết hạn hoặc chưa đăng nhập: cần quét QR lại (sudo systemctl stop zalo-logger; cd ~/CSA-Agent/zalo-logger && npm run login; sudo systemctl start zalo-logger). Agent không tự đăng nhập.$([ -f "$marker" ] && echo ' Agent đã dừng logger để khỏi gõ cửa Zalo liên tục.')"
    case "${P[ActiveState]:-}" in active|activating)
      if [ "$STOP_ON_SESSION" = 1 ] && [ "$STORM" -ge 3 ] && [ ! -f "$marker" ]; then
        try_fix zalo-logger-stop "dừng zalo-logger (phiên hết hạn mà systemd cứ khởi động lại, tránh gõ cửa Zalo liên tục)" $SUDO $SYSTEMCTL stop zalo-logger \
          && { [ "$DRY" = 1 ] || touch "$marker"; }
      fi ;;
    esac
    return
  fi
  if [ -f "$marker" ]; then log_event ok zalo-logger "Logger chạy lại sau khi đăng nhập"; [ "$DRY" = 1 ] || rm -f "$marker"; fi
  if grep -qE 'phiên Zalo Web khác|DuplicateConnection' <<<"$logs"; then
    incident zalo-duplicate ask "Có phiên Zalo Web/máy khác dùng cùng tài khoản nên logger bị đá. Đóng phiên đó (hoặc tắt logger Windows), logger sẽ tự nối lại."
    return
  fi
  local hint=""
  if grep -qE 'ConnectTimeoutError|ETIMEDOUT|ENETUNREACH|EAI_AGAIN|ECONNRESET|Lỗi mạng khi đăng nhập' <<<"$logs"; then
    if ! $SYSTEMCTL show zalo-logger -p Environment 2>/dev/null | grep -q ipv4first; then
      incident zalo-ipv6 ask "Logger lỗi mạng và unit thiếu NODE_OPTIONS=--dns-result-order=ipv4first. Cài lại unit: cd ~/CSA-Agent/zalo-logger && ./deploy/install.sh rồi sudo systemctl restart zalo-logger"
    else
      incident zalo-network info "Logger gặp lỗi mạng trong 15 phút qua (systemd tự khởi động lại)."
      hint="Log có lỗi mạng (timeout/kết nối)."
    fi
  fi
  storm_check zalo-logger "$hint Xem: journalctl -u zalo-logger --since '30 min ago' --no-pager | grep -v ' | ' | tail -50"
  if check_unit "" zalo-logger $SUDO $SYSTEMCTL restart zalo-logger; then healthy zalo-logger; healthy zalo-logger-stop; fi
}

check_router() {
  load_props "" 9router
  if [ "${P[LoadState]:-not-found}" = loaded ]; then restart_delta 9router; storm_check 9router "Xem: journalctl -u 9router -n 50 --no-pager"; fi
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

in_work_hours() {
  local h d s e; h=$((10#$(date -d "@$NOW" +%H))); d=$(date -d "@$NOW" +%u)
  s=${WORK_HOURS%-*}; e=${WORK_HOURS#*-}
  [ "$d" -le 5 ] && [ "$h" -ge "$s" ] && [ "$h" -lt "$e" ]
}

check_misc() {
  load_props --user hermes-gateway
  if [ "${P[LoadState]:-not-found}" = loaded ]; then restart_delta hermes-gateway; storm_check hermes-gateway "Xem: journalctl --user -u hermes-gateway -n 50 --no-pager"; fi
  if check_unit --user hermes-gateway $SYSTEMCTL --user restart hermes-gateway; then healthy hermes-gateway; fi
  # lớp 2 (Claude Code qua Telegram): chỉ kiểm khi đã cài và bật
  if check_unit --user csa-claude $SYSTEMCTL --user restart csa-claude; then healthy csa-claude; fi
  if check_unit "" zalo-export.timer $SUDO $SYSTEMCTL start zalo-export.timer; then healthy zalo-export.timer; fi
  load_props "" zalo-export.service
  if [ "${P[ActiveState]:-}" = failed ]; then
    local hint=""; [ "${P[ExecMainStatus]:-}" = 2 ] && hint=" Mã 2 = checkpoint lớn hơn dữ liệu SQLite: KHÔNG tự reset, cần xem."
    incident export-failed ask "export-hermes lỗi (mã ${P[ExecMainStatus]:-?}).$hint Xem: journalctl -u zalo-export -n 30 --no-pager"
  fi
  local used; used=${CSA_DISK_PCT:-$(df --output=pcent / | tail -1 | tr -dc '0-9')}
  if [ "$used" -ge "$DISK_ASK" ]; then incident disk ask "Đĩa / dùng ${used}%. Agent không tự xoá gì; xem: du -xh ~ --max-depth=2 | sort -h | tail"
  elif [ "$used" -ge "$DISK_WARN" ]; then incident disk warn "Đĩa / dùng ${used}%."; fi
  if in_work_hours; then
    local newest; newest=$(find "$HISTORY_DIR" -name '*.jsonl' -printf '%T@\n' 2>/dev/null | sort -n | tail -1)
    if [ -n "$newest" ] && [ $(( (NOW - ${newest%.*}) / 60 )) -ge "$QUIET_MIN" ]; then
      incident data-quiet warn "Không có tin mới $(( (NOW - ${newest%.*}) / 60 )) phút trong giờ làm việc (logger mất kết nối, hay khách đang im?)."
    fi
  fi
  if [ -f "$TRIAGE_STATE/.run.lock" ]; then
    local age=$(( (NOW - $(stat -c %Y "$TRIAGE_STATE/.run.lock")) / 60 ))
    [ "$age" -lt "$TRIAGE_MAX_MIN" ] || incident triage-late warn "Cron ticket-run chưa chạy ${age} phút (tạm dừng, hay gateway Hermes lỗi?). Xem: hermes -p ticket cron list"
  fi
}

heartbeat() {
  [ -n "$HEARTBEAT_URL" ] && [ "$DRY" != 1 ] || return 0
  $CURL -fsS -m 10 --retry 2 -o /dev/null "$HEARTBEAT_URL" >/dev/null 2>&1 || say "Không gửi được heartbeat."
}

cmd_check() {
  [ "${1:-}" = --dry-run ] && DRY=1
  exec 8>"$STATE/.lock"; flock -n 8 || { say "Lượt kiểm tra khác đang chạy."; return 0; }
  say "== CSA health lúc $(date -d "@$NOW" '+%F %T')$([ "$DRY" = 1 ] && echo ' (dry-run)')$([ -f "$STATE/PAUSED" ] && echo ' (TỰ SỬA ĐANG TẠM DỪNG)')"
  check_net
  check_zalo
  check_router
  check_misc
  resolve_gone
  heartbeat
  local n; n=$(find "$STATE/incidents" -maxdepth 1 -type f 2>/dev/null | wc -l)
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
    [ "$(cut -f2 "$f")" = ask ] && bad=1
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
  local body nr u
  body=$(
    echo "Từ $cut:"
    echo "Số lần systemd tự khởi động lại (từ lúc nạp unit):"
    for u in zalo-logger 9router; do load_props "" "$u"; [ "${P[LoadState]:-}" = loaded ] && echo "  $u: ${P[NRestarts]:-?} (đang ${P[ActiveState]:-?})"; done
    load_props --user hermes-gateway; [ "${P[LoadState]:-}" = loaded ] && echo "  hermes-gateway: ${P[NRestarts]:-?} (đang ${P[ActiveState]:-?})"
    echo "Sự kiện theo loại:"
    awk -F'\t' -v c="$cut" '$1>=c {n[$2]++} END {for (k in n) printf "  %s: %d\n", k, n[k]}' "$EVENTS" 2>/dev/null
    echo "Việc agent đã tự làm:"
    awk -F'\t' -v c="$cut" '$1>=c && $2=="action" {printf "  %s %s\n", substr($1,6,11), $4}' "$EVENTS" 2>/dev/null | tail -15
    echo "Sự cố trong khoảng (cả lúc giờ yên lặng):"
    awk -F'\t' -v c="$cut" '$1>=c && ($2=="ask" || $2=="warn" || $2=="fixing") {printf "  %s [%s] %s\n", substr($1,6,11), $2, $3}' "$EVENTS" 2>/dev/null | tail -15
    cmd_status
  )
  say "$body"
  if [ "$send" = 1 ]; then
    [ -z "$(awk -F'\t' -v c="$cut" '$1>=c && $2!="info"' "$EVENTS" 2>/dev/null)" ] && body="Không có sự cố hay việc tự sửa nào. $body"
    notify "CSA: báo cáo ngày $(date '+%d/%m')" "$body"
  fi
}

case "${1:-check}" in
  check) shift || true; cmd_check "$@" ;;
  --dry-run) cmd_check --dry-run ;;
  status) cmd_status ;;
  report) shift; cmd_report "$@" ;;
  pause) shift; echo "${*:-không ghi lý do} (từ $(date '+%F %H:%M'))" > "$STATE/PAUSED"; log_event pause agent "Tạm dừng tự sửa: ${*:-}"; say "Đã tạm dừng tự sửa." ;;
  resume) rm -f "$STATE/PAUSED"; log_event resume agent "Bật lại tự sửa"; say "Đã bật lại tự sửa." ;;
  reset)
    if [ -n "${2:-}" ]; then rm -f "$STATE/restarts/$2" "$STATE/restarts/$2.stop" "$STATE/incidents/$2-exhausted"
    else rm -f "$STATE"/restarts/* "$STATE"/incidents/*-exhausted; fi
    log_event reset "${2:-all}" "Xoá bộ đếm tự sửa"; say "Đã xoá bộ đếm ${2:-(tất cả)}." ;;
  *) sed -n '2,8p' "$0"; exit 2 ;;
esac
