---
name: kiem-tra-server
description: Kiểm tra sức khoẻ server CSA trên VM (zalo-logger, 9router, hermes-gateway, timer), tìm nguyên nhân lỗi, tự sửa việc an toàn và báo cáo. Dùng khi người dùng hỏi server/logger/ticket có ổn không, hoặc báo lỗi.
---

# Kiểm tra server CSA

Làm đúng thứ tự, tuân thủ CLAUDE.md (không đọc bí mật, lọc nội dung tin khách).

1. Trạng thái agent và việc nó định làm:
   `./ops-agent/csa-agent.sh status` rồi `./ops-agent/csa-agent.sh check --dry-run`
2. Dịch vụ:
   `systemctl status 9router zalo-logger zalo-export.timer csa-health.timer --no-pager | head -60`
   `systemctl --user status hermes-gateway csa-agent.timer --no-pager | head -30`
3. Nếu có lỗi, đọc log của đúng dịch vụ đó trong khoảng thời gian liên quan (zalo-logger luôn kèm `| grep -v ' | '`).
   Cần toàn cảnh: `./health/collect-status.sh --since "6 hours ago"` rồi đọc file nó in ra.
4. So với bảng "Lỗi đã biết" trong `ops-agent/README.md`. Xác định nguyên nhân bằng dòng log cụ thể; nếu chỉ đoán thì nói là đoán.
5. Xử lý:
   - Nằm trong "Được tự làm" của CLAUDE.md: làm, rồi kiểm tra lại (status + log 1 phút sau).
   - Còn lại: dừng, đưa người dùng lệnh cụ thể, lý do và cách hoàn tác.
6. Báo cáo 4 ý: **Tình trạng** / **Nguyên nhân** / **Đã làm** / **Cần bạn làm**. Ngắn, dưới 200 từ.
