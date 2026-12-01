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
2. [ ] Profile `ticket` và cron `--no-agent` của Hermes
3. [ ] Gọi LLM qua 9router để tạo ticket JSON
4. [ ] Sổ ticket (ledger) và chống trùng theo mã tin neo
5. [ ] Chốt chặn bằng mã khi LLM sai
6. [ ] Xuất CSV, đẩy Jira
7. [ ] Khoá flock, bỏ lượt khi khách còn nhắn

## Quy ước
`snake_case` tiếng Anh cho tên; comment và thông báo tiếng Việt; không ghi bí mật vào repo.
