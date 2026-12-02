# Backup lên SharePoint/OneDrive (rclone)
1. `sudo apt install rclone` rồi `rclone config` (tạo remote loại OneDrive, chọn SharePoint site của nhóm; đăng nhập bằng trình duyệt một lần).
2. Thêm vào `~/.config/ticket-triage.env`: `RCLONE_REMOTE=<tên remote>` và `RCLONE_DEST=<thư mục đích>`.
3. Thử: `./backup/backup-rclone.sh`. Mỗi ngày chạy bằng cron của Hermes (`--no-agent`) hoặc systemd timer.
Chỉ đẩy: `tickets.csv`, bản chụp sổ theo ngày; `exports/` chỉ đẩy khi đặt `ZALO_EXPORT_DIR` (hiện logger Ubuntu chưa xuất Excel).
Dữ liệu Zalo là dữ liệu nhạy cảm: chỉ trỏ tới thư mục SharePoint nội bộ có kiểm soát quyền.
