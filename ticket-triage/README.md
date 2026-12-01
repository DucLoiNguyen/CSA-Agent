# ticket-triage

Phần Hermes của CSA-Agent: đọc lịch sử tin nhắn nhóm Zalo (JSONL) và biến thành ticket.
Xây dựng từng bước (xem lộ trình ở dưới); mỗi bước có test.

## Chạy
```bash
cd ticket-triage
PYTHONPATH=src python3 -m unittest discover -s tests
PYTHONPATH=src python3 -m ticket_triage.cli --history tests/fixtures/messages.jsonl --cursor /tmp/cursor.json show
PYTHONPATH=src python3 -m ticket_triage.cli --history tests/fixtures/messages.jsonl --cursor /tmp/cursor.json advance 2
```

## Lộ trình
1. [x] Đọc tin mới theo cursor (số dòng) + chốt chặn dời cursor (`cursor.py`, `history.py`)
2. [x] Profile `ticket` và cron `--no-agent` của Hermes (`inbox.py`, `scripts/ticket-scan.sh`, `../deploy/install-profile.sh`)
3. [ ] Gọi LLM qua 9router để tạo ticket JSON
4. [ ] Sổ ticket (ledger) và chống trùng theo mã tin neo
5. [ ] Chốt chặn bằng mã khi LLM sai
6. [ ] Xuất CSV, đẩy Jira
7. [ ] Khoá flock, bỏ lượt khi khách còn nhắn

## Quy ước
`snake_case` tiếng Anh cho tên; comment và thông báo tiếng Việt; không ghi bí mật vào repo.

## Bước 2: profile và cron (chạy trên Ubuntu, Hermes đã cài)
```bash
cd ~/CSA-Agent && git pull
./deploy/install-profile.sh            # tạo profile ticket + cron ticket-scan ở trạng thái TẠM DỪNG
hermes -p ticket cron list             # thấy ticket-scan [paused]
bash ~/.hermes/profiles/ticket/scripts/ticket-scan.sh   # chạy tay: in "messages  chờ=4 ..." (dữ liệu giả)
hermes -p ticket cron run <id>         # (tuỳ chọn) bắt Hermes chạy job một lần
```
Cấu hình nằm ở `~/.config/ticket-triage.env` (thư mục lịch sử, state). Lịch cron đọc theo giờ Việt Nam nhờ `--timezone Asia/Ho_Chi_Minh` (bản Hermes mới có cờ này).

## Cấu trúc
- `src/ticket_triage/`: `history.py` (đọc tin), `cursor.py` (nhớ vị trí), `inbox.py` (quét nhiều nhóm), `cli.py` (lệnh).
- `scripts/`: script chạy trong cron của Hermes (cầu nối giữa Hermes và mã Python).
- `../deploy/`: script cài đặt trên máy (profile, cron).
