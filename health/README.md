# Khối 4: health
`./health/health.sh` kiểm: service 9router/zalo-logger, timer export, 9router `/v1/models`, tin mới nhất (giờ làm việc), lượt triage gần nhất, đĩa.
Thoát mã 1 và in `CẢNH BÁO: ...` khi có vấn đề.

Chạy định kỳ (mỗi 10 phút, kết quả xem bằng `journalctl -u csa-health`):
```
cd ~/CSA-Agent
for u in csa-health.service csa-health.timer; do
  sed -e "s#@USER@#$USER#g" -e "s#@DIR@#$HOME/CSA-Agent#g" health/$u | sudo tee /etc/systemd/system/$u >/dev/null
done
sudo systemctl daemon-reload && sudo systemctl enable --now csa-health.timer
```
Thông báo (Zalo/email/Teams) chưa nối vì bạn chưa chọn kênh; khi chọn, thêm vào cuối `health.sh`.
Cron triage chỉ có dấu vết khi cron `ticket-run` đã bật; trước đó cảnh báo "triage chưa chạy" là bình thường.
