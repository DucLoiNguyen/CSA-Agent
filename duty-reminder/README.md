# Khối 8: nhắc lịch trực qua Teams
Đọc file Excel lịch trực trên SharePoint và nhắn riêng trên Teams cho từng người có ca. Dùng Microsoft Graph bằng tài khoản người dùng: không cần Power Automate, webhook hay rclone. Không dùng AI.

| Giờ (hằng ngày) | Nhắn cho |
|---|---|
| 17:00 | người trực ngày mai |
| 6:30 | người trực hôm nay (trước ca sáng 7h) |

Mỗi người nhận một tin gồm mọi ca của mình trong ngày. Người không có ca không nhận gì.

## File Excel
- Sheet `DangKy`: mỗi tuần một khối, dòng đầu có ô `Ca` và 7 ô ngày, bên dưới là `Sáng`/`Chiều`/`Tối`. Dòng `Âm lịch` được bỏ qua. Một ô nhiều người thì cách nhau bằng dấu phẩy.
- Sheet `DanhMuc`: cột `Tên trên lịch` và `ID`; email = `ID` + `@` + `DUTY_EMAIL_DOMAIN`.

Không đọc `DuLieu` và `LichTuan` vì hai sheet đó là công thức, có thể giữ giá trị cũ. Bố cục đổi mà không nhận ra thì báo lỗi, không đoán.

## Cài trên VM (từng lệnh, trong `~/CSA-Agent`)
1. `sudo apt install python3-openpyxl`
2. **Ứng dụng trên [Microsoft Entra](https://entra.microsoft.com)** > App registrations > New registration, loại Single tenant, không cần Redirect URI. Sau đó:
   - Authentication: **Allow public client flows** = Yes.
   - API permissions > Microsoft Graph > **Delegated**: `User.Read` (có sẵn), `Chat.Create`, `ChatMessage.Send`, `Files.ReadWrite`, `offline_access`. Mã chỉ đọc file, nhưng Graph đòi `Files.ReadWrite` khi mở link chia sẻ. Tổ chức có thể đòi quản trị viên duyệt.
   - Không tạo Client secret.
3. Thêm vào `~/.config/ticket-triage.env` (giữ dấu nháy đơn quanh link vì có ký tự `&`):
   ```
   DUTY_CLIENT_ID=<Application (client) ID>
   DUTY_TENANT_ID=<Directory (tenant) ID>
   DUTY_EMAIL_DOMAIN=<tên miền email Teams>
   DUTY_FILE_URL='<link SharePoint của file lịch>'
   ```
4. Đăng nhập một lần bằng tài khoản sẽ gửi tin: `./duty-reminder/duty-reminder.sh login`
5. `./duty-reminder/install.sh preflight`
6. Xem lịch và email đọc được, chưa gửi gì: `./duty-reminder/duty-reminder.sh check`
7. Gửi một tin thử cho một người: `./duty-reminder/duty-reminder.sh test --to <email>`
8. Bật: `./duty-reminder/install.sh timer`

Ai có email khác quy tắc, hoặc chưa có trong `DanhMuc`: `cp duty-reminder/people.example.json ~/.config/csa-duty-people.json` rồi sửa (tên trên lịch -> email).
Tuỳ chọn: `DUTY_SHEET=<tên>` (mặc định `DangKy`), `DUTY_FILE=/duong/dan.xlsx` (đọc file trên máy, để thử). Đổi giờ: sửa `systemd/*.timer` rồi chạy lại bước 8.

## Cần biết
- Tin hiện là do tài khoản đã đăng nhập gửi. Tài khoản đó KHÔNG tự nhắn cho mình được: ca của người gửi bị bỏ qua (có ghi trong journal). Dùng một tài khoản phụ của tổ chức thì ai cũng nhận được.
- Đăng nhập tự gia hạn mỗi lần chạy, nhưng mất hiệu lực khi đổi mật khẩu, khi quản trị viên thu hồi, hoặc 90 ngày không dùng. Khi đó chạy lại bước 4.
- `~/.config/csa-duty-token.json` cho phép nhắn tin và đọc file dưới tên bạn: không commit, không dán vào chat.

## Khi có lỗi
Lỗi, ca trống và người thiếu email được ghi vào journal, và gửi vào kênh cảnh báo của lớp 1 nếu `notify/` đã cấu hình.
- Không tải hoặc không đọc được file mới: dùng bản tốt gần nhất, trong tin có ghi giờ lưu.
- Nhắn lỗi: chạy lại sau 5 phút, tối đa 3 lần, chỉ gửi tiếp cho người chưa nhận.
- Log: `journalctl --user -u 'csa-duty@*' -n 30 --no-pager`

Test: `cd duty-reminder && python3 -m unittest test_duty_reminder` (Microsoft giả, không cần mạng).
