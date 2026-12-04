# zalo-logger (khối 3, bản Ubuntu)

Nghe tin các nhóm Zalo bằng `zca-js` (tài khoản phụ, không chính thức, có rủi ro bị khoá), ghi SQLite, rồi
`export-hermes` nối tin mới vào `data/hermes-history/<group_id>.jsonl` cho `ticket-triage` đọc.
Giữ đủ như bản Windows (trừ PowerShell): MongoDB Atlas (tuỳ chọn), báo cáo Excel ngày, dọn `exports/`, tải media.

## 1. Cài (an toàn, chưa đụng Zalo)
```
cd ~/CSA-Agent && git pull
cd zalo-logger && ./deploy/install.sh
```
Script cài thư viện, tạo `config/config.json` từ mẫu, chạy selftest, chép unit systemd (chưa bật).

## 2. Chỉ khi sẵn sàng cutover (Zalo chỉ cho 1 listener/tài khoản)
1. Tắt logger bản Windows (`npm run stop`).
2. Đăng nhập: `npm run login` (quét QR, tạo `data/credentials.json`).
3. Lấy ID nhóm: `npm run groups`, ghi tên hoặc ID nhóm vào `config/config.json`.
4. Bật: `sudo systemctl enable --now zalo-logger.service zalo-export.timer`.
5. Xem log: `journalctl -u zalo-logger -f` hoặc `data/start.log`.

## 3. Trỏ ticket-triage vào dữ liệu
Trong `~/.config/ticket-triage.env` đặt `ZALO_HISTORY_DIR=$HOME/CSA-Agent/zalo-logger/data/hermes-history`.

## Lưu ý
- Phiên Zalo hết hạn: `start.js` thoát mã 3 và unit có `RestartPreventExitStatus=3`, nên systemd KHÔNG chạy lại (đỡ gõ cửa Zalo bằng cookie hỏng); lớp 1 (`health/`) báo bạn quét QR: `sudo systemctl stop zalo-logger; npm run login; sudo systemctl start zalo-logger`. Lỗi mạng lúc đăng nhập vẫn thoát mã 1 và được chạy lại (chờ tăng dần 15 giây -> 5 phút, quá 20 lần/30 phút thì dừng hẳn để lớp 1 xử lý).
- KHÔNG đọc/in/commit `data/` (có cookie đăng nhập) và `config/config.json`.
- Đừng mở Zalo Web cùng lúc, và đừng chạy `login`/`start` ở hai máy.

## MongoDB Atlas (tuỳ chọn)
Tạo `zalo-logger/.env` (không commit; xem `.env.example`) với `MONGODB_URI` và `MONGODB_DB`. Có URI thì logger ghi song song SQLite + Atlas; không có thì chỉ SQLite.
Đẩy bù toàn bộ: `npm run sync-mongo` (idempotent). **Đổi mật khẩu Atlas đã lộ trước khi dùng**, và whitelist IP của VM.

## Báo cáo Excel hằng ngày
Sau 0h logger xuất `exports/Zalo_<ngày>.xlsx` (mỗi nhóm một sheet), gửi tới `reportTo` nếu có, chép sang `exportCopyDir` nếu có, rồi dọn `exports/` (giữ `keepExportDays` ngày, mặc định 7).
Xuất tay: `npm run export -- --date 2026-12-01`. Thêm vào `config/config.json` (tuỳ chọn): `"reportTo": {"type": "user", "id": "<id>"}`, `"exportCopyDir": "<thư mục>"`.
Backup lên SharePoint/OneDrive: đặt `exportCopyDir` vào thư mục được rclone mount, hoặc dùng `../backup/backup-rclone.sh` (đặt `ZALO_EXPORT_DIR=$HOME/CSA-Agent/zalo-logger/exports`). Nhớ rằng `exports/media` có dữ liệu nhạy cảm.
