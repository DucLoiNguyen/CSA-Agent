# Khối 6: lớp 2, Claude Code trên VM chat qua Telegram

Một phiên Claude Code chạy thường trực trong `~/CSA-Agent` (tmux, unit `--user` `csa-claude`). Bạn nhắn bot Telegram, Claude kiểm tra/debug bằng lệnh chỉ đọc rồi trả lời. Lệnh có thay đổi (restart, sửa file, `daemon-reload`...) hiện thành tin có nút **Allow / Deny** trên Telegram: bạn bấm thì Claude mới chạy. Dùng tính năng [channels](https://code.claude.com/docs/en/channels) chính thức và plugin `telegram@claude-plugins-official` (research preview, cú pháp có thể đổi).

Lớp 1 (`health/`) vẫn chạy độc lập và báo Teams: phiên Claude chết thì cảnh báo vẫn đến, và lớp 1 tự khởi động lại `csa-claude` (tối đa 3 lần).

## Thành phần
| File | Vai trò |
|---|---|
| `CLAUDE.md` (gốc repo) | hướng dẫn cho Claude trên VM: được làm gì, phải hỏi gì, cách trả lời qua Telegram, lỗi đã biết |
| `.claude/settings.json` | lệnh chỉ đọc được phép sẵn; chặn đọc/sửa file bí mật; gắn hook |
| `.claude/hooks/guard.py` | chặn thêm: đọc bí mật, `npm start`/`login`, in biến môi trường, `git push`, `rm -r`, `disable/mask`, log logger không lọc tin khách, tự tắt phiên `csa-claude`, gọi thẳng API ra ngoài |
| `.claude/skills/kiem-tra-server` | quy trình kiểm tra: nhắn "kiểm tra server" hoặc gõ `/kiem-tra-server` |
| `claude-ops/run-claude.sh` | lệnh chạy trong tmux: `claude --channels plugin:telegram@claude-plugins-official` (KHÔNG bỏ qua quyền) |
| `claude-ops/systemd/` | `csa-claude.service` (tmux riêng `-L csa-claude`), timer làm mới phiên 4h sáng (ngữ cảnh sạch) |

## Cài trên VM (từng bước, trong `~/CSA-Agent`)
Cần lớp 1 đã cài (`health/README.md`), vì lớp 2 dùng chung sudoers hẹp để restart khi bạn duyệt.

1. **Cài công cụ** (bỏ qua cái đã có):
   ```
   curl -fsSL https://claude.ai/install.sh | bash
   curl -fsSL https://bun.sh/install | bash
   sudo apt install -y tmux
   exec bash -l
   ```
2. **Tạo bot Telegram cho Claude** (KHÁC bot cảnh báo nếu có): nhắn `@BotFather`, `/newbot`, đặt tên (vd `CSA Claude`), username kết thúc bằng `bot`, copy token. Không dán token vào chat hay repo.
3. **Lưu token vào file riêng** (gõ ẩn, không qua Claude nên token không nằm trong lịch sử hội thoại):
   ```
   mkdir -p ~/.claude/channels/telegram && chmod 700 ~/.claude/channels/telegram
   (umask 077; read -rsp "Token bot: " T; echo; printf 'TELEGRAM_BOT_TOKEN=%s\n' "$T" > ~/.claude/channels/telegram/.env; unset T)
   ```
   **Đăng nhập Claude, tin thư mục, cài plugin**:
   ```
   cd ~/CSA-Agent && claude
   ```
   Đăng nhập theo hướng dẫn, chọn tin thư mục (trust). Trong phiên gõ lần lượt:
   ```
   /plugin install telegram@claude-plugins-official
   ```
   (Chọn phạm vi user. Không cần `/telegram:configure` vì token đã ở file.)
   (Báo không thấy marketplace: `/plugin marketplace add anthropics/claude-plugins-official` rồi cài lại.) Thoát bằng `/exit`.
4. **Ghép đôi tài khoản Telegram của bạn** (chạy tay một lần, có kênh):
   ```
   claude --channels plugin:telegram@claude-plugins-official
   ```
   Trên Telegram nhắn bot một tin bất kỳ, bot trả mã ghép đôi. Trong phiên gõ:
   ```
   /telegram:access pair <mã>
   /telegram:access policy allowlist
   ```
   Từ giờ chỉ tài khoản của bạn nhắn được. Thoát `/exit`.
5. **Kiểm tra điều kiện**: `./claude-ops/install.sh preflight` (dòng `THIẾU` có lệnh gợi ý).
6. **Bật phiên thường trực**: `./claude-ops/install.sh service`, rồi nhắn bot: "kiểm tra server".

Tài khoản Claude thuộc gói Team/Enterprise: chủ tổ chức phải bật channels (Organization settings > Claude Code > Channels) thì tin mới tới. Gói cá nhân Pro/Max không cần.

## Dùng hằng ngày
- Nhắn bot: "kiểm tra server", "vì sao logger restart nhiều?", "xem log 9router 1 giờ qua", "restart 9router" (sẽ hiện nút duyệt).
- Xem phiên trên VM: `./claude-ops/install.sh status`, hoặc vào hẳn `tmux -L csa-claude attach -t csa-claude` (thoát mà không tắt: `Ctrl-b` rồi `d`).
- Phiên tự làm mới lúc 4h sáng; làm mới tay: `systemctl --user restart csa-claude`.
- Tắt lớp 2: `systemctl --user stop csa-claude` (bật lại: `start`). Gỡ hẳn: `./claude-ops/install.sh uninstall`.

## An toàn
- Không bao giờ chạy với `--dangerously-skip-permissions` (preflight báo lỗi nếu có): nút duyệt trên Telegram là chỗ bạn kiểm soát.
- Ai trong allowlist cũng duyệt được lệnh, nên allowlist chỉ có bạn. Không thêm bot vào nhóm chat.
- Token bot nằm ở `~/.claude/channels/telegram/.env`; Claude bị chặn đọc thư mục này. Lộ token: `@BotFather` > `/revoke`, rồi ghi token mới bằng lệnh ở bước 3.
- Câu trả lời đi qua máy chủ Telegram: Claude chỉ gửi trạng thái và log đã che, không gửi nội dung tin khách.
- Hook và `permissions.deny` là lớp chặn phụ; lớp chính là bạn đọc lệnh trước khi bấm Allow.

## Test
```
python3 -m unittest discover -s claude-ops/test -p 'test_guard.py'
```
