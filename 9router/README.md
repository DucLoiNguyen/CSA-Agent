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
`check.sh` kiểm tra: service chạy, `/v1/models` trả 200, cổng chỉ nghe localhost; nếu đã bật Tailscale (mục 5) thì kiểm tra thêm 9router không bị Funnel ra Internet và gọi model không có API key bị từ chối. Xác nhận combo `Ticket` còn và đăng nhập Claude còn hạn (401 = đăng nhập lại).

## 5. Truy cập từ xa (Tailscale, tuỳ chọn)
Dùng 9router từ laptop/điện thoại ở ngoài mà KHÔNG mở cổng nào ra LAN hay Internet: 9router vẫn chỉ nghe `127.0.0.1:20128`, Tailscale dựng một đường HTTPS riêng chỉ các thiết bị trong tailnet của bạn thấy. Không dùng Funnel cho 9router (Funnel = ai trên Internet cũng gọi được).

### Trước khi bật (bắt buộc)
1. **API key mạnh:** trong dashboard 9router (`http://localhost:20128` trong VM), bật yêu cầu API key cho mọi lời gọi, xoá khoá cũ/khoá thử, tạo khoá mới dài, ngẫu nhiên cho từng thiết bị. Không dán khoá vào repo, chat hay ảnh chụp. Dashboard cũng đi qua cùng đường này: đặt mật khẩu dashboard nếu 9router có tuỳ chọn đó.
2. **ACL Tailscale chỉ cho thiết bị của bạn:** ở `login.tailscale.com` > Access controls, thay quy tắc mặc định "mọi máy vào mọi máy" bằng quy tắc chỉ cho tài khoản của bạn vào cổng 8443 của VM. Ví dụ (gắn tag `tag:csa-vm` cho VM ở trang Machines, thay email bằng của bạn):
   ```json
   {
     "tagOwners": { "tag:csa-vm": ["you@example.com"] },
     "grants": [
       { "src": ["you@example.com"], "dst": ["tag:csa-vm"], "ip": ["tcp:8443"] }
     ]
   }
   ```
   Không mời người khác vào tailnet, hoặc nếu có thì ACL không cho họ tới `tag:csa-vm`. Gỡ thiết bị mất/không dùng ở trang Machines.

### Bật
```bash
./tailscale-setup.sh            # cài Tailscale nếu thiếu, `tailscale up` (mở link để đăng nhập), serve HTTPS :8443 -> 127.0.0.1:20128
./check.sh                      # phải có "chỉ ra tailnet (không Funnel)" và "không có API key bị từ chối"
```
Lần đầu Tailscale có thể in link để bật HTTPS cho tailnet: mở link, bấm bật, chạy lại script. Dùng cổng 8443 để không đụng Funnel cổng 443 của `zalo-mcp`; đổi bằng `TS_HTTPS_PORT=<cổng> ./tailscale-setup.sh` (khi đó chạy `check.sh` cũng với biến này).

### Dùng từ thiết bị khác
Cài Tailscale trên thiết bị, đăng nhập cùng tài khoản. Base URL kiểu OpenAI: `https://<tên-máy>.<tailnet>.ts.net:8443/v1`, header `Authorization: Bearer <API key 9router>`. Thử:
```bash
curl -s https://<tên-máy>.<tailnet>.ts.net:8443/v1/models -H "Authorization: Bearer $KEY" | head -c 300
```

### Xem / tắt
- `./tailscale-setup.sh --status`: cấu hình serve hiện tại.
- `./tailscale-setup.sh --off`: gỡ đường vào 9router (giữ Funnel của `zalo-mcp`). Tắt hẳn Tailscale: `sudo tailscale down`.
- Lộ khoá: xoá khoá đó trong dashboard 9router ngay, rồi tạo khoá mới.

## Xong khối 1 khi
- `./check.sh` ra toàn OK, và sau khi khởi động lại VM service tự lên.
- Gọi thử một model qua `http://localhost:20128/v1/chat/completions` với khoá của bạn trả lời được.
