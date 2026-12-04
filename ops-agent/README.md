# Khối 6: agent giám sát và khắc phục lỗi trên VM

Hai lớp, dùng chung một bộ luật:

1. **`csa-agent.sh` + timer (tự động, không AI)**: mỗi 5 phút kiểm tra dịch vụ, nhận diện lỗi đã biết, tự làm việc an toàn có backoff, báo Teams khi có sự cố mới / đã tự sửa / cần bạn / đã phục hồi, 8h sáng thứ Hai-Sáu gửi báo cáo ngày. Không đọc bí mật, không cần mạng ngoài (trừ webhook Teams).
2. **Claude Code tại `~/CSA-Agent` (khi bạn cần debug)**: `CLAUDE.md` ở gốc repo là bản hướng dẫn cho Claude trên VM; `.claude/settings.json` cho phép sẵn các lệnh chỉ đọc, chặn đọc bí mật; `.claude/hooks/guard.py` chặn thêm lệnh cấm; gõ `/kiem-tra-server` để Claude kiểm tra và báo cáo. Tuỳ chọn: `CSA_AGENT_AI=1` để timer tự nhờ Claude chẩn đoán (không tool, chỉ đọc báo cáo đã che) khi có sự cố cần người.

## Việc agent ĐƯỢC tự làm
| Tình huống | Agent làm | Giới hạn |
|---|---|---|
| `9router`/`zalo-logger` ở trạng thái failed | `sudo systemctl restart <unit>` | 3 lần/lỗi, chờ 0 -> 10 -> 30 phút; quá thì ngừng và báo bạn |
| 9router chạy nhưng `/v1/models` không trả lời / 5xx 2 lượt liền | restart 9router | như trên |
| `hermes-gateway` (--user) failed | `systemctl --user restart hermes-gateway` | như trên |
| `zalo-export.timer` / `csa-health.timer` chết | `sudo systemctl start <timer>` | như trên |
| Phiên Zalo hết hạn MÀ systemd khởi động lại logger liên tục | `sudo systemctl stop zalo-logger` (đỡ gõ cửa Zalo bằng cookie hết hạn) | tắt được bằng `CSA_AGENT_STOP_ON_SESSION=0` |

Mọi việc khác chỉ báo. Unit bị tắt tay (inactive, Result=success) hoặc không `enabled` được coi là bạn chủ ý tắt: agent không bật lại.
Đang bảo trì: `./ops-agent/csa-agent.sh pause "đang nâng cấp"` (vẫn kiểm tra và báo, không sửa), xong thì `resume`.

## Việc PHẢI hỏi bạn (agent chỉ báo, kèm lệnh gợi ý)
Đăng nhập lại Zalo (QR), đóng phiên Zalo Web trùng, đăng nhập lại 9router (401/403), cổng 20128 mở ra ngoài, export-hermes lỗi (mã 2 = checkpoint), đĩa ≥ 95%, unit bị tắt tay, sửa unit/cấu hình/mã, `git pull`, xoá bất cứ thứ gì, bật cron/Jira, gửi tin ra ngoài.

## Lỗi đã biết
| Dấu hiệu trong log | Nguyên nhân | Xử lý |
|---|---|---|
| `Đăng nhập bằng phiên đã lưu thất bại`, `Chưa đăng nhập` | cookie Zalo hết hạn | Bạn: `sudo systemctl stop zalo-logger && cd ~/CSA-Agent/zalo-logger && npm run login` (quét QR) rồi `sudo systemctl start zalo-logger` |
| `Có phiên Zalo Web khác`, `DuplicateConnection` | tài khoản đăng nhập nơi khác | Bạn đóng Zalo Web / logger Windows |
| `ConnectTimeoutError`, `ETIMEDOUT` | VM không có IPv6 ra ngoài | unit phải có `NODE_OPTIONS=--dns-result-order=ipv4first` (đã có từ 04/12); thiếu thì cài lại unit |
| `quá 2 phút chưa nối lại. Thoát` | watchdog, mất mạng | systemd tự chạy lại; lặp nhiều thì xem mạng VM |
| 9router `/v1/models` 401/403 | hết phiên provider | Bạn đăng nhập lại ở dashboard `http://localhost:20128` trong VM |
| export-hermes thoát mã 2 | checkpoint > MAX(rowid) | Bạn xem; không tự reset |

## Cài trên VM (từng lệnh, chạy trong `~/CSA-Agent`)
0. Lấy mã (sau khi PR được merge; trước đó dùng nhánh PR để thử):
   ```
   cd ~/CSA-Agent && git pull
   ```
1. Kiểm tra điều kiện (không đổi gì; dòng nào `THIẾU` thì chạy lệnh gợi ý bên cạnh):
   ```
   ./ops-agent/install.sh preflight
   ```
2. Chạy thử, chỉ in, không làm gì:
   ```
   ./ops-agent/csa-agent.sh check --dry-run
   ```
3. Cấp quyền sudo hẹp (chỉ restart/stop/start đúng 5 lệnh ở bảng trên; script in nội dung và kiểm tra cú pháp bằng `visudo` trước khi cài):
   ```
   ./ops-agent/install.sh sudoers
   ```
4. Cho dịch vụ --user chạy cả khi không đăng nhập (nếu bước 1 báo thiếu):
   ```
   sudo loginctl enable-linger $USER
   ```
5. Bật timer (kiểm tra mỗi 5 phút + báo cáo 8h sáng):
   ```
   ./ops-agent/install.sh timer
   ```
6. Xem kết quả lượt đầu:
   ```
   journalctl --user -u csa-agent -n 40 --no-pager
   ./ops-agent/csa-agent.sh status
   ```
7. Claude Code để debug cùng bạn:
   ```
   curl -fsSL https://claude.ai/install.sh | bash
   cd ~/CSA-Agent && claude
   ```
   Lần đầu đăng nhập theo hướng dẫn trên màn hình, chấp nhận "trust" thư mục, rồi gõ `/kiem-tra-server`.
8. (Tuỳ chọn) Tự chẩn đoán bằng Claude khi có sự cố cần người: sửa `~/.config/csa-agent.env` thành `CSA_AGENT_AI=1`. Thử tay trước: `./ops-agent/csa-agent.sh diagnose`.

Gỡ: `./ops-agent/install.sh uninstall`.

## Lệnh hằng ngày
- `./ops-agent/csa-agent.sh status`: sự cố đang mở, bộ đếm tự sửa.
- `./ops-agent/csa-agent.sh report --since "7 days ago"`: việc agent đã làm.
- `./ops-agent/csa-agent.sh reset 9router`: sau khi tự xử lý xong lỗi mà agent đã ngừng tự sửa.
- Trạng thái lưu ở `~/.local/state/csa-agent/` (`events.log`, `incidents/`, `restarts/`, `reports/` giữ 14 ngày).

## An toàn
- Agent không đọc `.env`, `data/`, `config.json`, cookie; log zalo-logger được lọc bỏ dòng nội dung tin (`grep -v ' | '`).
- Chẩn đoán AI chạy `claude -p --tools ""` trong thư mục rỗng: Claude chỉ nhận báo cáo của `health/collect-status.sh` (đã che khoá/token/webhook và nội dung tin; vẫn có tên nhóm và tiêu đề ticket rút gọn), không chạy được lệnh nào.
- Hook và `permissions.deny` là lớp chặn phụ cho phiên Claude tương tác; lớp chính là bạn duyệt từng lệnh không nằm trong danh sách cho phép. Đừng chạy Claude trên VM với `--dangerously-skip-permissions`.

## Test
```
bash ops-agent/test/test_csa_agent.sh                                  # systemctl/journalctl/curl giả
python3 -m unittest discover -s ops-agent/test -p 'test_guard.py'      # hook chặn lệnh
```
