# Cảnh báo lỗi về kênh Teams
`teams_notify.py` gửi một thẻ tin vào kênh Teams qua webhook. Được gọi tự động bởi:
- `health/health.sh` (service/timer chết, 9router lỗi, không có tin trong giờ làm việc, dòng lỗi trong log logger, đĩa đầy): chỉ báo khi tập cảnh báo đổi hoặc sau 3 giờ vẫn còn; báo "đã phục hồi" khi hết.
- `ticket-run.sh` và `ticket-jira.sh` khi thoát mã khác 0 (tối đa 1 tin/giờ cho mỗi cron).

## Tạo webhook (một lần)
1. Trong Teams, vào kênh cần nhận cảnh báo, bấm `...` cạnh tên kênh, chọn **Workflows** (hoặc Manage channel > Workflows).
2. Chọn mẫu **Post to a channel when a webhook request is received**, đặt tên, chọn đúng kênh, tạo xong copy **URL webhook**.
   (Nếu tổ chức chặn Workflows thì cần quản trị viên cho phép; connector "Incoming Webhook" cũ đang bị Microsoft thay thế.)
3. Thêm vào `~/.config/ticket-triage.env` (URL là bí mật, ai có URL là đăng được vào kênh; không dán vào chat/repo):
```
TEAMS_WEBHOOK_URL=<url vừa copy>
```
4. Thử: `set -a; source ~/.config/ticket-triage.env; set +a; python3 ~/CSA-Agent/notify/teams_notify.py --title "Thử CSA" --text "Tin thử"` rồi xem kênh Teams.

Chưa đặt `TEAMS_WEBHOOK_URL` thì mọi thứ chạy bình thường, chỉ không gửi gì. Lỗi mạng khi gửi không làm hỏng cron hay health.
Test: `cd notify && python3 -m unittest test_teams_notify`.
