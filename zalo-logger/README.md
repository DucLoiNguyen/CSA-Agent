# zalo-logger (khối 3, bản Ubuntu)

Nghe tin các nhóm Zalo bằng `zca-js` (tài khoản phụ, không chính thức, có rủi ro bị khoá), ghi SQLite, rồi
`export-hermes` nối tin mới vào `data/hermes-history/<group_id>.jsonl` cho `ticket-triage` đọc.
So với bản Windows: bỏ MongoDB Atlas, Excel/báo cáo ngày, dọn exports, health (health làm ở khối sau).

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
- KHÔNG đọc/in/commit `data/` (có cookie đăng nhập) và `config/config.json`.
- Đừng mở Zalo Web cùng lúc, và đừng chạy `login`/`start` ở hai máy.
