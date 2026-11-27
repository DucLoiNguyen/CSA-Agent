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

## 3. Chép dữ liệu đăng nhập (chứa khoá, token OAuth)
"Chép" ở đây là copy thư mục `~/.9router` từ WSL sang Ubuntu bằng `tar` + `scp`, KHÔNG phải `git clone`: thư mục này chứa khoá nên không bao giờ đưa lên git.
Chỉ chép qua SSH. Không dùng OneDrive, chat hay email.
```bash
# trong WSL
tar czf /tmp/9router-data.tgz -C ~ .9router
scp /tmp/9router-data.tgz posei@192.168.100.111:/tmp/
# trên Ubuntu
tar xzpf /tmp/9router-data.tgz -C ~ && chmod -R go-rwx ~/.9router
shred -u /tmp/9router-data.tgz            # và xoá bản trong WSL
```
Nếu hai máy cùng dùng token OAuth làm mới được, bản Windows có thể bị mất phiên. Không sao nếu chỉ dùng thử; khi cắt chuyển thì tắt bản Windows.

## 4. Bật và kiểm tra
```bash
sudo systemctl enable --now 9router
./check.sh
```
`check.sh` kiểm tra: service chạy, `/v1/models` trả 200, cổng không mở ra LAN. Mở dashboard từ Windows bằng `ssh -L 20128:localhost:20128 <user>@192.168.100.111` rồi vào `http://localhost:20128`. Xác nhận combo `Ticket` còn và đăng nhập Claude còn hạn (401 = đăng nhập lại).

## Xong khối 1 khi
- `./check.sh` ra toàn OK, và sau khi khởi động lại VM service tự lên.
- Gọi thử một model qua `http://localhost:20128/v1/chat/completions` với khoá của bạn trả lời được.
