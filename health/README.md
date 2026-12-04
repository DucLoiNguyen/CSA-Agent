# Khối 4: health (lớp 1 của agent giám sát, không AI)

`health/health.sh` chạy mỗi 5 phút bằng timer **--user**: kiểm tra dịch vụ, nhận diện lỗi đã biết, tự làm vài việc an toàn có giới hạn, báo về kênh Teams (Telegram tuỳ chọn; Telegram dành cho lớp 2), và gửi báo cáo 8h sáng thứ Hai-Sáu. Không dùng AI, không cần 9router hay Claude: các thứ đó chết thì lớp 1 vẫn báo được. Thiết kế: tài liệu SA "Agent giám sát server Ubuntu".

## Kiểm tra gì
| Kiểm tra | Ngưỡng báo |
|---|---|
| `zalo-logger`, `9router`, `hermes-gateway` (--user), `zalo-export.timer`, `csa-claude` (lớp 2, nếu đã cài) | failed, hoặc tắt dù vẫn enabled |
| Khởi động lại dồn dập (`NRestarts`) | ≥ 10 lần trong 30 phút (báo khẩn, kèm trạng thái mạng) |
| Mạng ra ngoài qua IPv4 (`CSA_NET_URL`) | lỗi 2 lượt liền |
| 9router `/v1/models` | lỗi/5xx 2 lượt liền; 401/403 = cần đăng nhập lại |
| Cổng 20128 | mở ra ngoài 127.0.0.1 |
| Phiên Zalo | logger thoát mã 3, hoặc log "phiên đã lưu thất bại"/"Chưa đăng nhập" |
| export-hermes | `zalo-export.service` failed (mã 2 = checkpoint) |
| Tin mới (`hermes-history/*.jsonl`) | không có tin 60 phút, 8h-18h thứ Hai-Sáu |
| Cron `ticket-run` | khoá chạy cũ hơn 90 phút |
| Đĩa `/` | ≥ 85% cảnh báo, ≥ 95% cần người |

## Việc lớp 1 ĐƯỢC tự làm
| Tình huống | Làm | Giới hạn |
|---|---|---|
| `9router` / `zalo-logger` failed | `sudo systemctl restart <unit>` | 3 lần/lỗi, chờ 0 → 10 → 30 phút; quá thì ngừng và báo |
| 9router chạy nhưng `/v1/models` lỗi 2 lượt | restart 9router | như trên |
| `hermes-gateway` failed | `systemctl --user restart hermes-gateway` | như trên |
| `csa-claude` (lớp 2) failed | `systemctl --user restart csa-claude` | như trên |
| `zalo-export.timer` chết | `sudo systemctl start zalo-export.timer` | như trên |
| Phiên Zalo hết hạn mà logger vẫn bị chạy lại (unit cũ) | `sudo systemctl stop zalo-logger` | tắt bằng `CSA_AGENT_STOP_ON_SESSION=0` |

Mọi việc khác chỉ báo, kèm lệnh gợi ý: quét QR Zalo, đóng phiên Zalo Web trùng, đăng nhập lại 9router, cổng mở ra ngoài, export mã 2, đĩa đầy, mạng VM, unit bị tắt tay, sửa unit/cấu hình/mã, xoá bất cứ thứ gì. Unit bị tắt tay (inactive, Result=success) hoặc không `enabled` thì coi là chủ ý: không tự bật lại.

## Báo thế nào
- Sự cố mới: một tin. Cần người: nhắc lại sau 3 giờ nếu chưa xử lý. Hết: tin "đã phục hồi".
- Báo 24/7. Muốn ban đêm chỉ nhận tin cần người thì đặt `CSA_QUIET_HOURS=22-7` trong `~/.config/csa-health.env`.
- Không gửi nội dung tin nhắn khách, token hay URL webhook.

## Cài trên VM (từng lệnh, trong `~/CSA-Agent`)
1. Cài lại unit logger (không chạy lại khi phiên Zalo hết hạn, chờ tăng dần khi lỗi):
   ```
   cd ~/CSA-Agent/zalo-logger && ./deploy/install.sh && sudo systemctl restart zalo-logger && cd ..
   ```
2. Kênh báo: tạo webhook Teams và đặt `TEAMS_WEBHOOK_URL`, xem `../notify/README.md` mục Teams.
3. Kiểm tra điều kiện (không đổi gì; dòng `THIẾU` có lệnh gợi ý): `./health/install.sh preflight`
4. Chạy thử, chỉ in: `./health/health.sh check --dry-run`
5. Cấp sudo hẹp (đúng 4 lệnh systemctl, kiểm tra bằng `visudo` trước): `./health/install.sh sudoers`
6. Bật timer: `./health/install.sh timer` (nếu còn timer hệ thống `csa-health` kiểu cũ, script in lệnh gỡ)
7. Xem lượt đầu: `journalctl --user -u csa-health -n 40 --no-pager` và `./health/health.sh status`
8. (Tuỳ chọn) Heartbeat ra ngoài VM: tạo một check ở healthchecks.io (chu kỳ 5 phút, grace 15 phút), đặt `CSA_HEARTBEAT_URL` trong `~/.config/csa-health.env`. VM chết hay mất mạng thì dịch vụ đó báo bạn.

Ngưỡng chỉnh ở `~/.config/csa-health.env` (mẫu: `health.env.example`). Gỡ: `./health/install.sh uninstall`.

## Lệnh hằng ngày
- `./health/health.sh status`: sự cố đang mở, bộ đếm tự sửa.
- `./health/health.sh report --since "7 days ago"`: việc đã làm.
- `./health/health.sh pause "đang nâng cấp"` / `resume`: bảo trì (vẫn kiểm tra và báo, không tự sửa).
- `./health/health.sh reset 9router`: sau khi tự xử lý xong lỗi mà agent đã ngừng tự sửa.
- `./health/collect-status.sh`: gom trạng thái + log lỗi (đã che bí mật, bỏ nội dung tin) vào một file để gửi người hỗ trợ.
- Trạng thái ở `~/.local/state/csa-health/` (`events.log`, `incidents/`, `restarts/`).

## Test
```
bash health/test/test_health.sh      # systemctl/journalctl/curl/ss giả, không đụng dịch vụ thật
```
