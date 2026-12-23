# Khối 8: nhắc lịch trực qua Teams
Tải file Excel lịch trực từ SharePoint (rclone), tìm người trực, đăng vào kênh Teams và @tag họ. Không dùng AI.

| Giờ (hằng ngày) | Nhắc |
|---|---|
| 17:00 | người trực ngày mai |
| 6:30 | người trực hôm nay (trước ca sáng 7h) |

Tin liệt kê cả ba ca trong ngày; ca trống ghi "chưa có người trực".

Giờ ca trong tin: ca 1 7h-12h, ca 2 13h30-18h, ca 3 18h-24h. Giờ này đặt ở `SHIFT_LABELS` trong `duty_reminder.py`, không lấy từ file (file đang ghi ca chiều 12h-18h).

## File Excel
Đọc đúng bố cục của `Lich_truc_OT.xlsx`:
- Sheet `DangKy`: mỗi tuần một khối, dòng đầu có ô `Ca` và 7 ô ngày, bên dưới là `Sáng`/`Chiều`/`Tối`. Dòng `Âm lịch` được bỏ qua. Một ô nhiều người thì cách nhau bằng dấu phẩy.
- Sheet `DanhMuc`: cột `Tên trên lịch` và `ID`, dùng để ra email @tag.

Không đọc `DuLieu` và `LichTuan` vì hai sheet đó là công thức, có thể giữ giá trị cũ. Bố cục đổi mà không nhận ra thì báo lỗi, không đoán.

## Cài trên VM (từng lệnh, trong `~/CSA-Agent`)
1. `sudo apt install rclone python3-openpyxl`
2. **Nối SharePoint** (đã có remote của khối `backup/` thì dùng lại): `rclone config`, loại `onedrive`, đăng nhập bằng trình duyệt một lần, chọn SharePoint site chứa file. Chỉ cần quyền đọc. Tổ chức có thể đòi quản trị viên duyệt ứng dụng rclone.
   File nằm trong OneDrive của người khác: rclone không đọc mục "Shared with me"; bấm **Add shortcut to My files** cho thư mục chứa file rồi dùng remote OneDrive của bạn.
   Tìm đường dẫn: `rclone lsf sharepoint: --recursive --include "*.xlsx"`, rồi thêm vào `~/.config/ticket-triage.env`:
   ```
   DUTY_RCLONE_PATH='sharepoint:CSA/Lich_truc_OT.xlsx'
   ```
3. **Webhook Teams**: tạo như `../notify/README.md` mục Teams nhưng chọn kênh nhận nhắc trực (nên khác kênh cảnh báo kỹ thuật). Giữ dấu nháy đơn vì URL có ký tự `&`:
   ```
   DUTY_TEAMS_WEBHOOK_URL='<url>'
   ```
4. **Email để @tag**: email = `ID` ở sheet `DanhMuc` + `@` + tên miền. Đặt `DUTY_EMAIL_DOMAIN=<tên miền email Teams>`.
   Ai có email khác quy tắc, hoặc chưa có trong `DanhMuc`: `cp duty-reminder/people.example.json ~/.config/csa-duty-people.json` rồi sửa (tên trên lịch -> email). Người chưa có email vẫn hiện tên, chỉ không được tag. Người được tag phải là thành viên của kênh.
5. `./duty-reminder/install.sh preflight`
6. Xem lịch đọc được, chưa gửi gì: `./duty-reminder/duty-reminder.sh check`
7. Xem trước thẻ: `./duty-reminder/duty-reminder.sh remind --when tomorrow --dry-run`. Bỏ `--dry-run` để gửi thật một tin, xem kênh có hiện và có thông báo @tag không.
8. Bật: `./duty-reminder/install.sh timer`

Tuỳ chọn: `DUTY_SHEET=<tên>` (mặc định `DangKy`), `DUTY_FILE=/duong/dan.xlsx` (đọc file trên máy thay cho SharePoint, để thử). Đổi giờ: sửa `systemd/*.timer` rồi chạy lại bước 8.

## Khi có lỗi
Lỗi báo vào kênh cảnh báo của lớp 1 (`TEAMS_WEBHOOK_URL`), không vào kênh nhắc trực.
- Không tải hoặc không đọc được file mới: dùng bản tốt gần nhất, trong tin có ghi giờ lưu.
- Ngày cần nhắc không có trong file: chỉ cảnh báo, không đăng vào kênh nhắc trực.
- Gửi Teams lỗi: chạy lại sau 5 phút, tối đa 3 lần; mỗi ngày mỗi loại chỉ gửi một tin. Workflows trả mã 202 ngay khi nhận nên lỗi bên trong flow phải xem ở lịch sử chạy của flow.
- Log: `journalctl --user -u 'csa-duty@*' -n 30 --no-pager`

`~/.config/rclone/rclone.conf` chứa token đăng nhập Microsoft: không commit, không dán vào chat.

Test: `cd duty-reminder && python3 -m unittest test_duty_reminder`.
