# Cảnh báo về kênh Teams
`notify.py` gửi cảnh báo tới kênh Teams (và Telegram nếu có cấu hình; hiện Telegram để dành cho lớp 2). Được gọi tự động bởi:
- `health/health.sh` (lớp 1): sự cố mới, đã tự sửa, cần bạn (nhắc lại sau 3 giờ), đã phục hồi, báo cáo 8h sáng.
- `ticket-run.sh` và `ticket-jira.sh` khi thoát mã khác 0 (tối đa 1 tin/giờ cho mỗi cron).

Báo 24/7. Tuỳ chọn giờ yên lặng: đặt `CSA_QUIET_HOURS=22-7` thì trong khung đó chỉ gửi tin `--urgent` (sự cố cần người).
Chưa cấu hình kênh nào thì mọi thứ chạy bình thường, chỉ không gửi gì. Lỗi mạng khi gửi không làm hỏng cron hay health.

## Teams (kênh chính)
1. Trong Teams, vào kênh cần nhận cảnh báo, bấm `...` cạnh tên kênh, chọn **Workflows** (hoặc Manage channel > Workflows).
2. Chọn mẫu **Post to a channel when a webhook request is received**, đặt tên, chọn đúng kênh, tạo xong copy **URL webhook**.
   (Nếu tổ chức chặn Workflows thì cần quản trị viên cho phép; connector "Incoming Webhook" cũ đang bị Microsoft thay thế.)
3. Thêm `TEAMS_WEBHOOK_URL=<url>` vào `~/.config/ticket-triage.env` (bí mật: ai có URL là đăng được vào kênh; không dán vào chat/repo).
4. Thử: `set -a; source ~/.config/ticket-triage.env; set +a; python3 ~/CSA-Agent/notify/notify.py --title "Thử CSA" --text "Tin thử"` rồi xem kênh Teams.

## Telegram (tuỳ chọn, hiện không dùng cho lớp 1)
Nếu sau này muốn lớp 1 báo cả Telegram. Bot này phải KHÁC bot của Claude Code (lớp 2): nó chỉ gửi tin, không đọc tin nên không xung đột với bot kia.
1. Trong Telegram, nhắn `@BotFather`: `/newbot`, đặt tên (vd `CSA cảnh báo`), username kết thúc bằng `bot`, copy token.
2. Nhắn một tin bất kỳ cho bot vừa tạo (bot chỉ gửi được cho người đã nhắn nó trước).
3. Lấy chat id của bạn, trên VM:
   ```
   read -rs TOKEN   # dán token rồi Enter (không hiện, không vào lịch sử lệnh)
   curl -s "https://api.telegram.org/bot$TOKEN/getUpdates" | python3 -c 'import json,sys; print({u["message"]["chat"]["id"] for u in json.load(sys.stdin)["result"] if "message" in u})'
   ```
4. Thêm vào `~/.config/ticket-triage.env` (bí mật: ai có token là gửi tin bằng bot được; không dán vào chat/repo):
   ```
   CSA_TG_ALERT_TOKEN=<token>
   CSA_TG_CHAT_ID=<chat id>
   ```
5. Thử: `set -a; source ~/.config/ticket-triage.env; set +a; python3 ~/CSA-Agent/notify/notify.py --title "Thử CSA" --text "Tin thử" --urgent`

Đặt cả hai thì tin đi cả hai kênh.

Test: `cd notify && python3 -m unittest test_notify test_teams_notify`.
