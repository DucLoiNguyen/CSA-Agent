# Khối 1: 9router trên Ubuntu

9router là proxy model AI chạy tại `127.0.0.1:20128`, giữ đăng nhập Claude/Gemini và các combo (`Ticket`, `ZaloLab`). Hermes và `triage_llm.py` gọi model qua nó, nên dựng khối này trước. Khối này không đụng tài khoản Zalo, chạy song song với bản Windows được.

## 1. Thông tin từ WSL (đã xác nhận 27/11)
Trong WSL: `9router@0.5.95`, Node `v24.21.0`, thư mục dữ liệu `~/.9router`. Nếu cần kiểm tra lại:
```bash
source ~/.nvm/nvm.sh && npm ls -g --depth=0     # ghi lại phiên bản 9router và node -v
ls -a ~ | head -50                               # tìm thư mục dữ liệu của 9router (đừng đoán, kiểm tra tên thật)
```
Lệnh khởi động đang dùng: `9router -H 127.0.0.1 -n -l --skip-update`.

## 2. Cài trên Ubuntu
```bash
./install.sh --version 0.5.95     # mặc định Node 24, khớp bản trong WSL
```
Cài nvm, Node, 9router đúng phiên bản và file service. Chưa bật gì.

## 3. Cấu hình bản mới trên Ubuntu (khuyên dùng, không chép token)
Không cần SSH và không chép khoá nào sang. Bản Ubuntu là một 9router mới, bạn thiết lập lại trong dashboard:

1. Bật service (mục 4), mở trình duyệt TRONG VM Ubuntu và vào `http://localhost:20128`.
2. Mở dashboard 9router trên Windows/WSL cạnh bên để xem cấu hình cũ (provider nào, combo `Ticket` gồm model nào theo thứ tự, combo `ZaloLab`).
3. Trên Ubuntu: đăng nhập lại Claude (OAuth) và thêm lại khoá Gemini/provider khác, tạo lại combo `Ticket` (và `ZaloLab` nếu `cskh` còn dùng) giống cũ.
4. Tạo API key mới trong dashboard. Hermes cần khoá này: đặt `TRIAGE_LLM_API_KEY` trong `.env` của profile `ticket` (làm ở khối Hermes). Không dán khoá vào repo hay chat.

Ưu điểm: không có khoá đi qua mạng, không tranh token OAuth với bản Windows. Nhược điểm: phải tự nhập lại vài thứ.

### Cách khác: chép `~/.9router` từ WSL (cần SSH hoặc thư mục chia sẻ)
Chỉ dùng nếu muốn giữ nguyên cấu hình. "Chép" là copy thư mục (không phải `git clone`) và thư mục chứa khoá nên không bao giờ đưa lên git:
```bash
# trong WSL
tar czf /tmp/9router-data.tgz -C ~ .9router
# chuyển file sang Ubuntu bằng scp/SSH, rồi trên Ubuntu:
tar xzpf /tmp/9router-data.tgz -C ~ && chmod -R go-rwx ~/.9router
shred -u /tmp/9router-data.tgz            # và xoá bản trong WSL
```
Hai máy cùng dùng token OAuth làm mới được thì bản Windows có thể mất phiên.

## 4. Bật và kiểm tra
```bash
sudo systemctl enable --now 9router
./check.sh
```
`check.sh` kiểm tra: service chạy, `/v1/models` trả 200, cổng không mở ra LAN. Xác nhận combo `Ticket` còn và đăng nhập Claude còn hạn (401 = đăng nhập lại).

## Xong khối 1 khi
- `./check.sh` ra toàn OK, và sau khi khởi động lại VM service tự lên.
- Gọi thử một model qua `http://localhost:20128/v1/chat/completions` với khoá của bạn trả lời được.
