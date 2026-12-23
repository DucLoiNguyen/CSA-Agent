"""Microsoft Graph bằng tài khoản người dùng (đăng nhập bằng mã thiết bị): tải file theo link chia sẻ, nhắn riêng trên Teams,
gửi email cho chính tài khoản đó.

Token lưu ở ~/.config/csa-duty-token.json (quyền 600). Ai có file này là nhắn tin và đọc file được dưới tên bạn: không commit, không in ra.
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
from pathlib import Path

SCOPES = "User.Read Chat.Create ChatMessage.Send Mail.Send Files.Read.All offline_access"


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
        raise GraphError(f"{what}: HTTP {exc.code} {str(err)[:200]}".rstrip()) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise GraphError(f"{what}: lỗi mạng ({type(exc).__name__})") from exc


class Graph:
    def __init__(self) -> None:
        self.client = os.environ.get("DUTY_CLIENT_ID", "").strip()
        self.tenant = os.environ.get("DUTY_TENANT_ID", "").strip()
        if not (self.client and self.tenant):
            raise GraphError("chưa đặt DUTY_CLIENT_ID và DUTY_TENANT_ID (xem duty-reminder/README.md)")
        self.token_file = Path(os.environ.get("DUTY_TOKEN_FILE", str(Path.home() / ".config/csa-duty-token.json")))
        self._access = ""
        self._me: dict = {}

    # ---------- đăng nhập ----------

    def _oauth(self, path: str, **form: str) -> dict:
        url = f"{_base('CSA_LOGIN_URL', 'https://login.microsoftonline.com')}/{self.tenant}/oauth2/v2.0/{path}"
        req = urllib.request.Request(url, data=urllib.parse.urlencode({"client_id": self.client, **form}).encode(), method="POST")
        return json.loads(_request(req, "đăng nhập Microsoft"))

    def login(self, sleep=time.sleep) -> str:
        code = self._oauth("devicecode", scope=SCOPES)
        print(f"Mở {code['verification_uri']} trên máy bất kỳ, nhập mã {code['user_code']}, rồi đăng nhập tài khoản sẽ GỬI tin nhắc.", flush=True)
        wait, deadline = int(code.get("interval", 5)), time.monotonic() + int(code["expires_in"])
        while time.monotonic() < deadline:
            sleep(wait)
            try:
                self._save(self._oauth("token", grant_type="urn:ietf:params:oauth:grant-type:device_code", device_code=code["device_code"]))
                return self.me()["userPrincipalName"]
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
                self._save(self._oauth("token", grant_type="refresh_token", refresh_token=refresh, scope=SCOPES))
            except GraphError as exc:
                if "invalid_grant" in str(exc) or "interaction_required" in str(exc):
                    raise GraphError("đăng nhập Microsoft đã hết hạn: chạy lại ./duty-reminder/duty-reminder.sh login") from exc
                raise
        return self._access

    # ---------- gọi Graph ----------

    def call(self, what: str, method: str, path: str, body: dict | None = None) -> dict:
        req = urllib.request.Request(_base("CSA_GRAPH_URL", "https://graph.microsoft.com/v1.0") + path, method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {self._bearer()}", "Content-Type": "application/json"})
        return json.loads(_request(req, what) or b"{}")

    def me(self) -> dict:
        self._me = self._me or self.call("đọc tài khoản", "GET", "/me?$select=id,userPrincipalName,mail")
        return self._me

    def is_me(self, email: str) -> bool:
        return email.lower() in {str(self.me().get(k) or "").lower() for k in ("userPrincipalName", "mail")}

    def download(self, share_url: str, dest: Path) -> None:
        # Link chép từ app có thể còn "&amp;"
        share = "u!" + base64.urlsafe_b64encode(html.unescape(share_url).encode()).decode().rstrip("=")
        item = self.call("mở link SharePoint", "GET", f"/shares/{share}/driveItem")
        url = item.get("@microsoft.graph.downloadUrl")
        if not url:
            raise GraphError("link SharePoint không trỏ tới một file tải được")
        # downloadUrl tự mang quyền, không gửi kèm token
        dest.write_bytes(_request(urllib.request.Request(url), "tải file lịch"))

    def mail_me(self, subject: str, body_html: str) -> None:
        """Teams không cho tự nhắn mình, nên ca của chính tài khoản gửi được nhắc qua email."""
        me = self.me()
        self.call("gửi email cho tài khoản gửi", "POST", "/me/sendMail", {"message": {
            "subject": subject, "importance": "high", "body": {"contentType": "HTML", "content": body_html},
            "toRecipients": [{"emailAddress": {"address": me.get("mail") or me["userPrincipalName"]}}]}})

    def send_chat(self, email: str, body_html: str) -> None:
        def member(user: str) -> dict:
            user = urllib.parse.quote(user.replace("'", "''"), safe="@'")
            return {"@odata.type": "#microsoft.graph.aadUserConversationMember", "roles": ["owner"],
                    "user@odata.bind": f"https://graph.microsoft.com/v1.0/users('{user}')"}
        # Đã có chat riêng thì Graph trả về chat cũ, không tạo thêm
        chat = self.call(f"mở chat với {email}", "POST", "/chats",
                         {"chatType": "oneOnOne", "members": [member(self.me()["id"]), member(email)]})
        self.call(f"nhắn {email}", "POST", f"/chats/{urllib.parse.quote(chat['id'], safe=':@')}/messages",
                  {"body": {"contentType": "html", "content": body_html}})
