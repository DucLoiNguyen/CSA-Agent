---
name: kiem-tra-server
description: Kiểm tra sức khoẻ server CSA trên VM (zalo-logger, 9router, hermes-gateway, timer, lớp 1), tìm nguyên nhân lỗi và báo cáo. Dùng khi người dùng hỏi server/logger/ticket có ổn không, hoặc báo lỗi (kể cả qua Telegram).
---

# Kiểm tra server CSA

Làm đúng thứ tự, tuân thủ CLAUDE.md (không đọc bí mật, lọc nội dung tin khách). Tin đến từ Telegram thì trả lời qua Telegram.

1. Lớp 1 thấy gì và định làm gì:
   `./health/health.sh status` rồi `./health/health.sh check --dry-run`
2. Dịch vụ:
   `systemctl status 9router zalo-logger zalo-export.timer --no-pager | head -60`
   `systemctl --user status hermes-gateway csa-health.timer --no-pager | head -30`
3. Có lỗi thì đọc log đúng dịch vụ đó trong khoảng thời gian liên quan (zalo-logger luôn kèm `| grep -v ' | '`).
   Cần toàn cảnh: `./health/collect-status.sh --since "6 hours ago"` rồi đọc file nó in ra.
4. So với bảng "Lỗi đã biết" trong CLAUDE.md. Nêu nguyên nhân bằng dòng log cụ thể; chỉ đoán thì nói là đoán.
5. Xử lý:
   - Chỉ đọc: tự làm.
   - Có thay đổi (restart, sửa file...): nói lệnh + lý do + cách hoàn tác, chạy để người dùng bấm duyệt, rồi kiểm tra lại (status + log 1 phút sau).
   - Việc của người (QR, đăng nhập 9router, xoá dữ liệu): đưa lệnh từng dòng.
6. Báo cáo 4 ý: **Tình trạng** / **Nguyên nhân** / **Đã làm** / **Cần bạn làm**. Dưới 150 từ.
