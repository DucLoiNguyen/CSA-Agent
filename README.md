# CSA-Agent: chuyển Zalo-Logs + Hermes sang Ubuntu

Triển khai từng khối, mỗi khối có README riêng. Không commit `.env`, `data/`, token, khoá API.

## Trạng thái các khối (02/12/2026)
| Khối | Nội dung | Trạng thái |
|---|---|---|
| 1 | `9router/`: proxy model AI | Chạy trên VM |
| 2 | Hermes: gateway host + profile `ticket` + cron `ticket-run`, `ticket-jira` | Gateway chạy, `ticket-run` ĐANG BẬT, `ticket-jira` bật nhưng Jira TẮT |
| 3 | `zalo-logger/`: logger, SQLite, export-hermes, báo cáo Excel ngày, MongoDB (tuỳ chọn) | Chạy trên VM (đã cutover từ Windows, 6 nhóm); Mongo và rclone chưa cấu hình |
| 4 | `health/`: lớp 1 của agent giám sát (kiểm tra, tự sửa an toàn có backoff, báo, báo cáo ngày) | Có mã + test; timer --user chưa cài |
| 4b | `notify/`: cảnh báo lớp 1 về kênh Teams, báo 24/7 (Telegram tuỳ chọn, dành cho lớp 2) | Có mã + test; cần `TEAMS_WEBHOOK_URL` |
| 6 | `claude-ops/` + `CLAUDE.md` + `.claude/`: lớp 2, Claude Code thường trực trên VM, chat qua Telegram, lệnh có thay đổi phải bấm duyệt | Có mã + test; chưa cài |
| 5 | `ticket-triage/`: tin -> ticket, giao việc, Jira, CSV | Chạy thật; giao việc để trống; Jira tắt |
| 7 | `zalo-mcp/`: MCP server (POC) chỉ đọc SQLite của logger, cho AI agent ngoài lấy tin (cả tin mới gần realtime) qua Tailscale Funnel | Có mã + test; chưa cài |
| 8 | `duty-reminder/`: đọc Excel lịch trực trên SharePoint, nhắn riêng trên Teams cho từng người có ca (Microsoft Graph) lúc 17:00 hôm trước và 6:30 sáng | Có mã + test; chưa cài |

## Kế hoạch hoàn thiện (việc còn lại, theo thứ tự đề xuất)
1. **Xác nhận dữ liệu thật chảy**: SQLite có tin, `hermes-history/*.jsonl` được tạo, trỏ `ZALO_HISTORY_DIR` của ticket-triage vào đó.
2. **Chạy thử `propose` (chỉ in)** trên log thật, xem chất lượng ticket; dựng bộ mẫu vàng `tests/golden/` từ các ca thật.
3. **Luật của code còn thiếu**: lấy danh sách nhân viên CMC từ nhóm nội bộ CSA (`5216811275487163293`); lọc nhân viên Misa (coi "CMC" như "Clex"); luật nhiễu nhóm nội bộ; gom tin cùng người gửi trong ~3 phút; gắn câu chốt/mở lại vào đúng ticket (hiện đóng ticket mới nhất của nhóm).
4. **Giao việc** (@tag, người trả lời đầu, lịch trực, xoay vòng) và trạng thái/hạn xử lý trong sổ; cần luật bạn chốt và accountId Jira.
5. **Jira**: đẩy ticket mới (site/project/loại theo bản Windows: `loind.atlassian.net`, `KAN`, Task), chống trùng, chuyển Done/mở lại, công tắc mặc định TẮT; email/token ở file env ngoài repo.
6. **Thông báo**: chọn kênh (bạn chưa chốt) cho ticket mới, `[Cần xem]`, quá hạn.
7. **Báo cáo ngày + backup**: xuất Excel hằng ngày (nếu còn cần) và đồng bộ lên SharePoint/OneDrive nhóm nội bộ bằng rclone (hoặc Graph API); bản Windows dùng thư mục OneDrive đồng bộ, Ubuntu cần cách khác.
8. **MongoDB Atlas** (tùy chọn): thêm lại ghi song song và `sync-mongo` nếu còn cần; đổi mật khẩu Atlas đã lộ trước khi dùng.
9. **Chờ khách nhắn xong** (~2 phút), flock, gateway Hermes (`hermes gateway install`).
10. **Health** (khối 4, lớp 1): cài theo `health/README.md`. Lớp 2 (Claude Code trên VM, chat qua Telegram): cài theo `claude-ops/README.md`.
11. **Bật cron thật** `ticket-scan` / `ticket-run` sau khi chất lượng ổn; theo dõi token vài ngày.
12. **Dọn Windows**: xoá bản sao lưu chứa dữ liệu nhạy cảm, gỡ tác vụ Windows khi chắc chắn.

## Câu hỏi còn mở (cần bạn trả lời)
- Nhận diện nhân viên Misa: theo ID Zalo hay theo tên?
- Hai nhóm chưa chắc: Quảng Ngãi - CMC AI, Cục Pháp Chế - có tạo ticket không?
- Luật giao việc, danh sách người nhận và accountId Jira.
- Kênh thông báo.
- Có giữ báo cáo Excel hàng ngày và Mongo không; SharePoint nhóm cho đăng nhập bằng tài khoản của bạn qua rclone được không.
