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
3. [x] Gọi LLM qua 9router để đề xuất ticket JSON (`llm.py`, `triage.py`, `prompts/`, lệnh `propose`)
4. [x] Sổ ticket (ledger) và chống trùng theo mã tin neo (`ledger.py`, `pipeline.py`, lệnh `run`, `tickets`)
5. [x] Chốt chặn bằng mã khi LLM sai: `[Cần xem]`, thử lại khi JSON hỏng, luật file danh sách, đóng/mở lại (`guards.py`, `rules.py`)
6. [x] Xuất CSV (`exporter.py`), giao việc (`assign.py`), đẩy Jira (`jira.py`, mặc định tắt)
7. [x] Danh sách nhân viên từ nhóm nội bộ, lọc Misa theo ID/tên (`roster.py`); chờ khách nhắn xong (`TICKET_QUIET_SECONDS`)
8. [x] Khoá flock (`ticket-run.sh`)
9. [ ] Thông báo, health, bật cron thật

Kế hoạch tổng và câu hỏi còn mở: xem `../README.md`.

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

## Bước 3: LLM đề xuất ticket (chỉ in, chưa ghi sổ, chưa dời cursor)
Thêm khoá 9router vào `~/.config/ticket-triage.env` (file này chmod 600, KHÔNG đưa vào repo/chat):
```bash
echo 'TICKET_LLM_API_KEY=<khoá 9router>' >> ~/.config/ticket-triage.env     # dán khoá thật, tự gõ
echo 'TICKET_LLM_MODEL=csa' >> ~/.config/ticket-triage.env                  # hoặc gemini/gemini-3.5-flash-lite
cd ~/CSA-Agent/ticket-triage
set -a; source ~/.config/ticket-triage.env; set +a
PYTHONPATH=src python3 -m ticket_triage.cli --history tests/fixtures/messages.jsonl --cursor /tmp/c.json propose
```
Kỳ vọng: in ra danh sách JSON ticket (ví dụ 1 ticket "tạo tài khoản" của Khách A gộp tin chữ + tệp, 1 ticket "quên mật khẩu" của Khách C). Kết quả có thể khác nhau giữa các lần vì model không tất định.
- `llm.py`: gọi `/chat/completions` (luôn `stream: false`, vì 9router trả SSE nếu không đặt), chỉ thư viện chuẩn.
- `triage.py`: dựng prompt, rồi KIỂM TRA mọi thứ model trả (mã tin neo phải có trong cửa sổ, loại lạ thành `other`, confidence 0-1). Không tin model.
- `prompts/triage_system.md`: quy tắc phân loại, sửa ở đây khi muốn đổi hành vi.

## Bước 4: sổ ticket, chống trùng, dời cursor
```bash
cd ~/CSA-Agent && git pull && ./deploy/install-profile.sh      # chép thêm ticket-run.sh vào profile
bash ~/.hermes/profiles/ticket/scripts/ticket-run.sh --dry-run   # gọi model, chỉ in, KHÔNG ghi sổ/cursor
bash ~/.hermes/profiles/ticket/scripts/ticket-run.sh             # ghi sổ + dời cursor
bash ~/.hermes/profiles/ticket/scripts/ticket-run.sh             # lần 2: hết tin, im lặng
PYTHONPATH=src python3 -m ticket_triage.cli --ledger ~/.hermes/profiles/ticket/zalo-tickets/ledger.jsonl tickets
```
(Chạy từ thư mục `ticket-triage` cho lệnh cuối.) Dữ liệu thử là `tests/fixtures/messages.jsonl` (nhóm `messages`); chạy xong muốn thử lại thì xoá `~/.hermes/profiles/ticket/zalo-tickets/{ledger.jsonl,cursors}`.
- `ledger.py`: sổ JSONL chỉ nối thêm, dòng sau đè dòng trước cùng `key`; chống trùng nếu tin neo/tin nguồn đã được ticket cũ cùng nhóm phủ.
- `pipeline.py`: **thứ tự cố định** model -> ghi sổ (fsync) -> dời cursor. Máy tắt giữa chừng thì lần sau xử lý lại cùng cửa sổ, chống trùng ngăn ticket lặp. Lỗi model thì không ghi gì, không dời cursor.
- Rủi ro đã biết (xử lý ở bước 5): model có thể trả `{"tickets": []}` dù có yêu cầu rõ; hiện cursor vẫn dời nên yêu cầu đó bị bỏ sót.

## Danh sách nhân viên, Misa, chờ khách nhắn xong
Thêm vào `~/.config/ticket-triage.env` (KHÔNG chạy lại `install-profile.sh` vì nó ghi đè file này):
```
TICKET_INTERNAL_GROUPS=5216811275487163293     # nhóm nội bộ CSA: người nhắn trong đó = nhân viên CMC, nhóm này không tạo ticket
TICKET_ROSTER_FILE=$HOME/.hermes/profiles/ticket/zalo-tickets/roster.json   # tuỳ chọn
TICKET_QUIET_SECONDS=120                       # bỏ lượt nếu tin cuối là của khách và mới hơn 120 giây
```
`roster.json` (tuỳ chọn): `{"staff_ids": [], "staff_names": ["Nguyễn Thúy Hòa"], "misa_ids": [], "misa_names": ["Misa"]}` (`staff_names`: nhận diện nhân viên CMC theo tên khi chưa có ID). Tin của người Misa bị bỏ qua hẳn.

## Jira (mặc định TẮT)
Thêm vào `~/.config/ticket-triage.env`: `JIRA_ENABLED=1`, `JIRA_BASE_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN`, `JIRA_PROJECT`, tuỳ chọn `JIRA_ISSUE_TYPE`, `JIRA_START` (ISO, chỉ đẩy ticket sau mốc).
Chạy tay: `scripts/ticket-jira.sh`; chưa bật thì chỉ in "Jira đang TẮT". Chưa gán người xử lý (chờ luật giao việc).

## Giao việc (tùy chọn)
Trong `roster.json` thêm `"assignees": [{"id": "<ID Zalo>", "name": "...", "jira_account_id": "...", "days": [1,2,3,4,5]}]` và tuỳ chọn `"assign_order"` (mặc định `first_replier`, `schedule`, `round_robin`). Không cấu hình thì ticket không giao ai. Người giao được ghi vào sổ (`assignee_*`), cột CSV và gán trong Jira nếu có `jira_account_id`. @tag chưa hỗ trợ.

Mẫu `roster.json` (hiện để trống người nhận việc, ticket chưa giao ai): `roster.example.json`. Chép thành `$TICKET_ROSTER_FILE` và sửa; `jira_account_id` để trống thì chưa gán trong Jira.

## Mẫu ticket Jira (giống bản Windows)
Tiêu đề `[Đơn vị] Loại: nội dung`; mô tả có khung "Việc cần làm", hạn SLA, độ tin cậy, thông tin yêu cầu (loại, đơn vị, người yêu cầu, nhóm Zalo, thời điểm nhận, nền tảng), nội dung, tệp đính kèm, tin nhắn gốc, mã tin Zalo; nhãn `ai-drafted`, `hermes`, `<loại>`, `zalo`; Due date = giờ tin gốc + `TICKET_SLA_MINUTES` (mặc định 30). Tên nhóm đọc từ SQLite của logger (chỉ đọc; đặt `ZALO_DB_FILE` nếu DB không nằm cạnh thư mục lịch sử). Tệp đính kèm hiện chỉ liệt kê tên (chưa tải lên Jira).
