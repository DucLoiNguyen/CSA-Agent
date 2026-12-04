// Phân loại lỗi đăng nhập Zalo: lỗi MẠNG (thử lại được) khác với phiên HẾT HẠN (cần người quét QR).
// start.js thoát mã SESSION_EXIT khi phiên hỏng; unit systemd đặt RestartPreventExitStatus=3 để không chạy lại vô hạn.
export const SESSION_EXIT = 3;

const NET_RE = /fetch failed|ConnectTimeout|ETIMEDOUT|ECONNRESET|ECONNREFUSED|ENETUNREACH|EHOSTUNREACH|ENOTFOUND|EAI_AGAIN|socket hang up|network|UND_ERR/i;

/** true nếu lỗi (hoặc lỗi gốc trong `cause`) là lỗi mạng tạm thời. */
export function isNetworkError(err) {
  for (let e = err, i = 0; e && i < 5; e = e.cause, i++) {
    if (NET_RE.test(String(e.code ?? "")) || NET_RE.test(String(e.message ?? e))) return true;
  }
  return false;
}
