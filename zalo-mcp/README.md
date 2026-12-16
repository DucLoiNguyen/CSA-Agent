# zalo-mcp (POC): MCP server cho log tin nhắn Zalo

Cho một AI agent khác (kể cả ở ngoài Internet) lấy tin nhắn các nhóm Zalo qua giao thức MCP, gồm cả tin mới gần realtime.
Khối này **độc lập với `zalo-logger`**: là tiến trình riêng, chỉ mở `zalo-logger/data/zalo-logs.db` ở chế độ **chỉ đọc**,
không đăng nhập Zalo, không ghi gì. Tắt hay bật nó không ảnh hưởng logger. Logger dừng thì MCP vẫn trả dữ liệu đã có.

```
Zalo -> zalo-logger (ghi) -> SQLite (WAL) <- zalo-mcp (chỉ đọc, 127.0.0.1:8787) <- Tailscale Funnel (HTTPS) <- AI agent
```

## Tool
| Tool | Dùng để |
|---|---|
| `list_groups` | Liệt kê nhóm: id, tên, số tin, tin cuối |
| `get_messages` | Tin của một nhóm theo khoảng thời gian (mặc định hôm nay), phân trang bằng `cursor` |
| `search_messages` | Tìm cụm từ, không phân biệt hoa thường và dấu (mặc định 30 ngày, tối đa 92) |
| `get_new_messages` | Tin mới sau `cursor` (realtime). Gọi lần đầu không có `cursor` để lấy mốc, rồi gọi lặp với `cursor` mới; `wait_seconds` (≤ 25) để chờ tin (long-poll) |
| `get_attachment` | Tệp/ảnh/video logger đã tải (`exports/media`) của một tin: thông tin tệp + `download_url` có hạn 1 giờ; ảnh ≤ 5 MB trả kèm nội dung để model xem |

Mỗi tin: `group_id, group_name, msg_id, time` (ISO, giờ VN), `sender_id, sender_name, type, kind, text, recalled`.
Tin ảnh/file/video có thêm `attachment {name, size, status}`; `status: ok` thì lấy tệp bằng `get_attachment`.
Link tải `/files/<nhóm>/<tin>?exp=..&sig=..` ký HMAC bằng khoá suy từ `MCP_TOKEN` (đổi token là mọi link cũ chết), không cần header.
Tin thu hồi chỉ còn `[Tin nhắn đã thu hồi]`. Nhóm nội bộ (`internalGroups` trong config logger) bị ẩn hoàn toàn.
Độ trễ tin mới: logger ghi ngay khi Zalo đẩy về, `get_new_messages` kiểm tra mỗi giây, nên khoảng 1-2 giây.

## 1. Cài (an toàn, không đụng Zalo)
```
cd ~/CSA-Agent && git pull
cd zalo-mcp && ./deploy/install.sh
sudo systemctl enable --now zalo-mcp
systemctl status zalo-mcp --no-pager
```
`install.sh` tạo `~/.config/zalo-mcp.env` (quyền 600) với token ngẫu nhiên. Đây là bí mật: chỉ đưa cho hệ thống agent.

Thử trên VM:
```
TOKEN=$(grep ^MCP_TOKEN= ~/.config/zalo-mcp.env | cut -d= -f2)
curl -s http://127.0.0.1:8787/mcp -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"list_groups","arguments":{}}}'
```

## 2. Mở ra Internet bằng Tailscale Funnel (VM sau NAT, không cần mở cổng hay tên miền)
1. Tạo tài khoản ở tailscale.com.
2. Trên VM: `curl -fsSL https://tailscale.com/install.sh | sh`
3. `sudo tailscale up` rồi mở link nó in ra để đăng nhập.
4. `sudo tailscale funnel --bg 8787` (lần đầu nó in link để bật HTTPS + Funnel cho tailnet: mở link, bấm bật, chạy lại lệnh).
5. `tailscale funnel status` cho URL dạng `https://<tên-máy>.<tailnet>.ts.net`.
6. Thử từ máy khác: `curl -s https://<tên-máy>.<tailnet>.ts.net/health` phải ra `{"ok":true}`.

7. Đặt địa chỉ công khai để link tải tệp đúng: `echo 'MCP_PUBLIC_URL=https://<tên-máy>.<tailnet>.ts.net' >> ~/.config/zalo-mcp.env && sudo systemctl restart zalo-mcp`.

Tắt đường vào Internet: `sudo tailscale funnel --bg 8787 off` (hoặc `sudo tailscale funnel reset`).

## 3. Cấu hình phía AI agent
- Loại kết nối: MCP **Streamable HTTP** (không phải SSE kiểu cũ).
- URL: `https://<tên-máy>.<tailnet>.ts.net/mcp`
- Header: `Authorization: Bearer <MCP_TOKEN>`
- Theo dõi realtime: gọi `get_new_messages` không tham số một lần, lưu `cursor`, sau đó lặp `get_new_messages {cursor, wait_seconds: 20}` và luôn lưu `cursor` mới.

## 4. Kết nối từ Claude (claude.ai, Claude Desktop, mobile)
Connector tuỳ chỉnh của Claude đăng nhập bằng OAuth. Server có sẵn OAuth tối giản (không lưu trạng thái, token ký HMAC bằng khoá suy từ `MCP_TOKEN`):
1. Bắt buộc đặt `MCP_PUBLIC_URL` (mục 2, bước 7) rồi `sudo systemctl restart zalo-mcp`.
2. Tuỳ chọn: đặt mật khẩu duyệt riêng `MCP_OAUTH_PASSWORD=...` trong `~/.config/zalo-mcp.env` (không đặt thì mật khẩu là chính `MCP_TOKEN`).
3. Trong Claude: Settings > Connectors > Add custom connector, URL `https://<tên-máy>.<tailnet>.ts.net/mcp`, để trống OAuth Client ID/Secret.
4. Bấm Connect: trình duyệt mở trang "Cho phép truy cập log Zalo", nhập mật khẩu, bấm Cho phép.
- Access token sống 1 giờ, Claude tự làm mới bằng refresh token (30 ngày). Thu hồi mọi kết nối OAuth: đổi `MCP_TOKEN` rồi restart.
- Claude Code dùng được cả hai cách: OAuth như trên, hoặc token cố định:
  `claude mcp add --transport http zalo-logs https://<tên-máy>.<tailnet>.ts.net/mcp --header "Authorization: Bearer <MCP_TOKEN>"`

## Biến môi trường (`~/.config/zalo-mcp.env`)
| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `MCP_TOKEN` | (bắt buộc, ≥ 16 ký tự) | Token Bearer |
| `MCP_HOST` / `MCP_PORT` | `127.0.0.1` / `8787` | Đừng đổi host thành `0.0.0.0` |
| `ZALO_DB` | `../zalo-logger/data/zalo-logs.db` | DB của logger |
| `ZALO_CONFIG` | `../zalo-logger/config/config.json` | Chỉ đọc `timezone`, `internalGroups` |
| `ZALO_MEDIA_DIR` | `../zalo-logger/exports/media` | Tệp logger đã tải |
| `MCP_PUBLIC_URL` | theo header Host | Địa chỉ công khai cho link tải tệp, vd `https://<máy>.<tailnet>.ts.net` |
| `MCP_OAUTH_PASSWORD` | = `MCP_TOKEN` | Mật khẩu nhập ở trang duyệt OAuth khi Claude kết nối |
| `MCP_HIDE_GROUPS` | trống | Ẩn thêm nhóm (ID, cách nhau dấu phẩy) |
| `MCP_SHOW_INTERNAL` | trống | `1` = không ẩn nhóm nội bộ |

Đổi token: sửa `MCP_TOKEN` trong file env, `sudo systemctl restart zalo-mcp`, cập nhật phía agent.

## Lưu ý an toàn (POC)
- Dữ liệu là tin nhắn của khách: ai có token và URL đều đọc được mọi nhóm không bị ẩn. Thu hồi ngay bằng cách đổi token hoặc tắt Funnel.
- Tệp chỉ có khi logger đã tải được (`downloadMedia` trong config logger, link Zalo có thể hết hạn) và chưa bị dọn khỏi `exports/`.
- Chưa có: che số điện thoại/email, phân quyền theo từng agent, giới hạn tần suất. OAuth chỉ có một mật khẩu chung, mọi kết nối thấy cùng dữ liệu. Log truy cập: `journalctl -u zalo-mcp` (ghi tên tool + tham số, không ghi nội dung tin).
- Tool mô tả rõ nội dung tin là dữ liệu, không phải lệnh, để agent phía kia không làm theo câu nào trong tin.

## Phát triển
`npm test`: test bằng SQLite giả + MCP client thật qua HTTP, không cần mạng. `npm run stdio`: chạy qua stdio cho client cùng máy.
Cấu trúc bảng SQLite thuộc `zalo-logger/src/db.js`: đổi bảng ở đó thì phải sửa `src/store.js` (test sẽ báo).
