# Khối 8: nhắc lịch trực qua Teams
Đọc file Excel lịch trực trên SharePoint (Microsoft Graph, tài khoản người dùng) và gửi thẻ Teams vào webhook riêng của từng người có ca. Không dùng AI.

Trước mỗi ca 15 phút (theo giờ ghi trong file, hiện là 6:45, 11:45, 17:45):

| Nhắn cho | Nội dung |
|---|---|
| Người trực ca đó | "Sắp đến ca trực của bạn" kèm ca và ngày |
| `DUTY_SUMMARY_TO` (người phân lịch) | ai trực ca đó |
| `DUTY_UNASSIGNED_TO`, khi ca đó còn trống | "Lịch trực chưa được phân công" kèm ca và ngày |

Timer chạy mỗi 15 phút, mỗi người chỉ nhận một tin cho một ca. Lịch điền hoặc đổi người khi ca đang diễn ra thì người mới được nhắc ở lượt kế tiếp; VM bật muộn cũng vậy.

## File Excel
- Sheet `DangKy`: mỗi tuần một khối, dòng đầu có ô `Ca` và 7 ô ngày, bên dưới là `Sáng`/`Chiều`/`Tối` kèm giờ ở cột `Ca` (`7h-12h`, `13h30-18h`). Dòng `Âm lịch` được bỏ qua. Một ô nhiều người thì cách nhau bằng dấu phẩy.

Không đọc `DuLieu` và `LichTuan` vì hai sheet đó là công thức, có thể giữ giá trị cũ. Bố cục đổi mà không nhận ra thì báo lỗi, không đoán.

## Cài trên VM (từng lệnh, trong `~/CSA-Agent`)
1. `sudo apt install python3-openpyxl`
2. **Ứng dụng trên [Microsoft Entra](https://entra.microsoft.com)** > App registrations > New registration, loại Single tenant, không cần Redirect URI. Sau đó:
   - Authentication: **Allow public client flows** = Yes.
   - API permissions > Microsoft Graph > **Delegated**: `User.Read` (có sẵn), `Files.ReadWrite`, `offline_access`. Mã chỉ đọc file.
   - Không tạo Client secret.
3. Thêm vào `~/.config/ticket-triage.env` (giữ dấu nháy đơn):
   ```
   DUTY_CLIENT_ID=<Application (client) ID>
   DUTY_TENANT_ID=<Directory (tenant) ID>
   DUTY_ONEDRIVE_PATH='Lich_truc_OT.xlsx'
   DUTY_SUMMARY_TO='<người phân lịch>'
   DUTY_UNASSIGNED_TO='<người phân lịch>,<người vận hành>'
   ```
   Đây là bản sao file lịch trong OneDrive của tài khoản đăng nhập, vì `Files.ReadWrite` không mở được file nằm trên site nhóm (403), còn `Files.Read.All` cần quản trị viên duyệt. Giữ bản sao luôn mới bằng một flow Power Automate:
   - Chép tay file gốc vào OneDrive một lần (Copy to > My files).
   - Scheduled cloud flow, Recurrence 15 phút; SharePoint **Get file content** (chọn file gốc); OneDrive for Business **Update file** (chọn bản sao, File Content = kết quả bước trước; Settings > tắt **Allow chunking**, nếu để bật thì báo `InvalidProtocolResponse`).
   Bản sao quá 24 giờ chưa cập nhật thì có cảnh báo.

   **Khi quản trị viên đã duyệt `Files.Read.All`** thì đọc thẳng file gốc, không cần bản sao và flow: thay dòng `DUTY_ONEDRIVE_PATH` bằng `DUTY_FILE_SCOPE=Files.Read.All` và `DUTY_FILE_URL='<link từ nút Copy link>'`, rồi `login` lại.
4. **Webhook từng người** (một người tạo hết được, mỗi người một flow):
   - Trong Teams mở ứng dụng **Workflows**, chọn mẫu **Send webhook alerts to a chat**, chọn một chat bất kỳ, Save.
   - Mở flow vừa tạo, bấm Edit, ở bước đăng thẻ đặt **Post as** = `Flow bot`, **Post in** = `Chat with Flow bot`, **Recipient** = email của người đó, Save. Như vậy chỉ người đó thấy tin.
   - Bấm **Copy webhook link**. Người tiếp theo: Save as một bản sao rồi đổi Recipient.
   - `install -m 600 duty-reminder/webhooks.example.json ~/.config/csa-duty-webhooks.json`, rồi `nano ~/.config/csa-duty-webhooks.json`: mỗi dòng là tên đúng như trên lịch và URL.
5. Đăng nhập một lần bằng tài khoản xem được file lịch: `./duty-reminder/duty-reminder.sh login`
6. `./duty-reminder/install.sh preflight`
7. Xem lịch đọc được và ai chưa có webhook, chưa gửi gì: `./duty-reminder/duty-reminder.sh check`
8. Gửi một tin thử cho từng người: `./duty-reminder/duty-reminder.sh test --to <tên trên lịch>` (thêm `--when today` để gửi kèm lịch cả ngày)
9. Bật: `./duty-reminder/install.sh timer`

Tuỳ chọn: `DUTY_SHEET=<tên>` (mặc định `DangKy`), `DUTY_FILE=/duong/dan.xlsx` (đọc file trên máy, để thử). Đổi giờ ca: sửa trong file lịch, theo mốc 15 phút (7h, 13h30...). Xem trước lúc nào nhắc ai: `./duty-reminder/duty-reminder.sh remind --dry-run --at 11:45`.

## Bật, tắt
Đổi có hiệu lực từ lượt kế tiếp, giữ nguyên qua khởi động lại VM và `git pull`.

| Lệnh (`./duty-reminder/duty-reminder.sh ...`) | Tác dụng |
|---|---|
| `off` / `on` | tắt / bật cho mọi người, bỏ các thiết lập riêng |
| `off Tấn` / `on Tấn` | chỉ đổi cho người đó; nhiều người: `off Tấn, Hoàng TT` |
| `off` rồi `on Lợi` | tắt hết, chỉ giữ cho Lợi |
| `status` | xem ai đang bật, ai đang tắt |

- Tắt một người là ngừng mọi tin gửi cho người đó, gồm cả tin tổng hợp và "Lịch trực chưa được phân công".
- Tắt chung (`off`) thì cảnh báo lỗi của khối này cũng ngừng.
- Bật lại giữa ca mà chưa nhắc thì được nhắc ở lượt kế tiếp; ca đã tan thì thôi.
- `check`, `test` và `remind --dry-run` vẫn dùng được khi đang tắt.

## Cần biết
- Tin hiện là của bot Workflows. Flow thuộc người tạo: người đó nghỉ hoặc tắt flow thì ngừng nhắc.
- Đăng nhập tự gia hạn mỗi lần chạy, nhưng mất hiệu lực khi đổi mật khẩu, khi quản trị viên thu hồi, hoặc 90 ngày không dùng. Khi đó chạy lại bước 5.
- `~/.config/csa-duty-token.json` (đọc, sửa file dưới tên bạn) và `~/.config/csa-duty-webhooks.json` (ai có URL là gửi tin được) là bí mật: không commit, không dán vào chat.

## Khi có lỗi
Lỗi, người thiếu webhook (và ca trống, khi chưa đặt `DUTY_UNASSIGNED_TO`) được ghi vào journal, và gửi vào kênh cảnh báo của lớp 1 nếu `notify/` đã cấu hình.
- Không tải hoặc không đọc được file mới: dùng bản tốt gần nhất, trong tin có ghi giờ lưu.
- Gửi lỗi: chạy lại sau 5 phút, tới khi ca đó tan, chỉ gửi tiếp cho người chưa nhận. Webhook trả mã 202 ngay khi nhận, nên lỗi bên trong flow phải xem ở lịch sử chạy của flow.
- Log: `journalctl --user -u csa-duty -n 30 --no-pager`

Test: `cd duty-reminder && python3 -m unittest test_duty_reminder` (Microsoft giả, không cần mạng).
