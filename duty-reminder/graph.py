"""Microsoft Graph bằng tài khoản người dùng (đăng nhập bằng mã thiết bị): chỉ để tải file lịch.

Token lưu ở ~/.config/csa-duty-token.json (quyền 600). Ai có file này là đọc, sửa được file dưới tên bạn: không commit, không in ra.
"""
from __future__ import annotations

import base64
import html
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

# Files.ReadWrite: chỉ đọc được file trong OneDrive của tài khoản đăng nhập, người dùng tự duyệt được.
# Files.Read.All: đọc được cả file trên site nhóm (DUTY_FILE_URL), thường cần quản trị viên duyệt.
FILE_SCOPES = ("Files.ReadWrite", "Files.Read.All")



class GraphError(Exception):
    """Lỗi đã rút gọn, không chứa token hay URL tải."""


def _base(name: str, default: str) -> str:
    return os.environ.get(name, default).rstrip("/")


def _request(req: urllib.request.Request, what: str) -> bytes:
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        try:
            err = json.loads(exc.read()).get("error", "")
        except (ValueError, AttributeError):
            err = ""
        if isinstance(err, dict):
            err = f"{err.get('code', '')}: {err.get('message', '')}"
        # request-id để quản trị viên tra nhật ký, không phải bí mật
        rid = exc.headers.get("request-id", "") if exc.headers else ""
        raise GraphError(f"{what}: HTTP {exc.code} {str(err)[:200]}".rstrip() + (f" (request-id {rid})" if rid else "")) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise GraphError(f"{what}: lỗi mạng ({type(exc).__name__})") from exc


class Graph:
    def __init__(self) -> None:
        self.client = os.environ.get("DUTY_CLIENT_ID", "").strip()
        self.tenant = os.environ.get("DUTY_TENANT_ID", "").strip()
        if not (self.client and self.tenant):
            raise GraphError("chưa đặt DUTY_CLIENT_ID và DUTY_TENANT_ID (xem duty-reminder/README.md)")
        file_scope = os.environ.get("DUTY_FILE_SCOPE", "").strip() or FILE_SCOPES[0]
        if file_scope not in FILE_SCOPES:
            raise GraphError(f"DUTY_FILE_SCOPE phải là một trong: {', '.join(FILE_SCOPES)}")
        self.scopes = f"User.Read {file_scope} offline_access"
        self.token_file = Path(os.environ.get("DUTY_TOKEN_FILE", str(Path.home() / ".config/csa-duty-token.json")))
        self._access = ""
        self.granted = ""  # quyền Microsoft thực cấp, có thể khác quyền đã xin

    # ---------- đăng nhập ----------

    def _oauth(self, path: str, **form: str) -> dict:
        url = f"{_base('CSA_LOGIN_URL', 'https://login.microsoftonline.com')}/{self.tenant}/oauth2/v2.0/{path}"
        req = urllib.request.Request(url, data=urllib.parse.urlencode({"client_id": self.client, **form}).encode(), method="POST")
        return json.loads(_request(req, "đăng nhập Microsoft"))

    def login(self, sleep=time.sleep) -> str:
        code = self._oauth("devicecode", scope=self.scopes)
        print(f"Mở {code['verification_uri']} trên máy bất kỳ, nhập mã {code['user_code']}, rồi đăng nhập tài khoản xem được file lịch.", flush=True)
        wait, deadline = int(code.get("interval", 5)), time.monotonic() + int(code["expires_in"])
        while time.monotonic() < deadline:
            sleep(wait)
            try:
                self._save(self._oauth("token", grant_type="urn:ietf:params:oauth:grant-type:device_code", device_code=code["device_code"]))
                return self.call("đọc tài khoản", "GET", "/me?$select=userPrincipalName")["userPrincipalName"]
            except GraphError as exc:
                if "authorization_pending" in str(exc):
                    continue
                if "slow_down" in str(exc):
                    wait += 5
                    continue
                raise
        raise GraphError("hết giờ chờ nhập mã, chạy lại lệnh login")

    def _save(self, token: dict) -> None:
        self._access = token["access_token"]
        self.granted = token.get("scope", "")
        if not token.get("refresh_token"):
            raise GraphError("Microsoft không trả refresh token: kiểm tra quyền offline_access của ứng dụng")
        self.token_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.token_file.with_suffix(".tmp")
        tmp.unlink(missing_ok=True)
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            json.dump({"refresh_token": token["refresh_token"]}, f)
        tmp.replace(self.token_file)

    def _bearer(self) -> str:
        if not self._access:
            try:
                refresh = json.loads(self.token_file.read_text())["refresh_token"]
            except (OSError, ValueError, KeyError) as exc:
                raise GraphError("chưa đăng nhập Microsoft: chạy ./duty-reminder/duty-reminder.sh login") from exc
            try:
                self._save(self._oauth("token", grant_type="refresh_token", refresh_token=refresh, scope=self.scopes))
            except GraphError as exc:
                if "invalid_grant" in str(exc) or "interaction_required" in str(exc):
                    raise GraphError("đăng nhập Microsoft đã hết hạn hoặc chưa được duyệt quyền: chạy lại ./duty-reminder/duty-reminder.sh login") from exc
                raise
        return self._access

    # ---------- gọi Graph ----------

    def _send(self, what: str, method: str, path: str) -> bytes:
        req = urllib.request.Request(_base("CSA_GRAPH_URL", "https://graph.microsoft.com/v1.0") + path, method=method)
        # unredirected: Graph chuyển hướng sang máy chủ tải file, không gửi token sang đó
        req.add_unredirected_header("Authorization", f"Bearer {self._bearer()}")
        return _request(req, what)

    def call(self, what: str, method: str, path: str) -> dict:
        return json.loads(self._send(what, method, path) or b"{}")

    def download_shared(self, share_url: str, dest: Path) -> None:
        """Tải file từ link chia sẻ. Gọi thẳng /content: theo tài liệu Microsoft chỉ cần quyền đọc,
        còn lấy thông tin link (/shares/{id}) đòi tối thiểu Files.ReadWrite."""
        # Link chép từ app có thể còn "&amp;"
        share = "u!" + base64.urlsafe_b64encode(html.unescape(share_url).encode()).decode().rstrip("=")
        dest.write_bytes(self._send("tải file SharePoint", "GET", f"/shares/{share}/driveItem/content"))

    def download_mine(self, path: str, dest: Path) -> float:
        """Tải file trong OneDrive của tài khoản đăng nhập. Trả về số giờ từ lần sửa cuối."""
        item = self.call("mở file OneDrive", "GET", "/me/drive/root:/" + urllib.parse.quote(path.strip("/")))
        self._save_item(item, dest)
        changed = datetime.fromisoformat(item["lastModifiedDateTime"].replace("Z", "+00:00"))
        return (datetime.now(timezone.utc) - changed).total_seconds() / 3600

    def _save_item(self, item: dict, dest: Path) -> None:
        url = item.get("@microsoft.graph.downloadUrl")
        if not url:
            raise GraphError("đường dẫn không trỏ tới một file tải được")
        # downloadUrl tự mang quyền, không gửi kèm token
        dest.write_bytes(_request(urllib.request.Request(url), "tải file lịch"))
