"""Đẩy ticket trong sổ lên Jira (Jira Cloud REST v3). Mặc định TẮT; không có bí mật nào trong repo.

Cấu hình qua biến môi trường (file ~/.config/ticket-triage.env):
  JIRA_ENABLED=1            bật đẩy (mặc định tắt)
  JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN, JIRA_PROJECT (vd KAN), JIRA_ISSUE_TYPE (mặc định Task)
  JIRA_START=<ISO>          chỉ đẩy ticket tạo sau mốc này (tránh đẩy ticket cũ)
Mã issue Jira được ghi ngược vào sổ (`jira_key`) nên chạy lại không tạo trùng.
Ticket resolved -> chuyển Done; ticket mở lại -> chuyển về trạng thái chưa xong.
"""
from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from .errors import TicketTriageError
from .ledger import STATUS_OPEN, STATUS_RESOLVED, TicketLedger


class JiraError(TicketTriageError):
    pass


class JiraApi(Protocol):
    def call(self, method: str, path: str, body: dict | None = None) -> tuple[int, Any]: ...


class JiraClient:
    def __init__(self, base_url: str, email: str, token: str) -> None:
        self.base = base_url.rstrip("/")
        self.auth = "Basic " + base64.b64encode(f"{email}:{token}".encode()).decode()

    def call(self, method: str, path: str, body: dict | None = None) -> tuple[int, Any]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            self.base + path, method=method, data=data,
            headers={"Authorization": self.auth, "Accept": "application/json", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
                return resp.status, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                return exc.code, json.loads(raw)
            except ValueError:
                return exc.code, {"error": raw.decode("utf-8", "replace")[:200]}
        except (urllib.error.URLError, TimeoutError) as exc:
            raise JiraError(f"Không gọi được Jira: {exc}") from exc


def _aware(value: datetime) -> datetime:
    """Mốc không ghi múi giờ thì coi là giờ Việt Nam (+07:00) để so sánh được với created_at (UTC)."""
    return value if value.tzinfo else value.replace(tzinfo=timezone(timedelta(hours=7)))


@dataclass(frozen=True)
class JiraConfig:
    enabled: bool
    project: str
    issue_type: str
    start: datetime | None

    @classmethod
    def from_env(cls) -> "JiraConfig":
        start = os.environ.get("JIRA_START", "").strip()
        return cls(
            enabled=os.environ.get("JIRA_ENABLED", "").strip() in ("1", "true", "yes", "on"),
            project=os.environ.get("JIRA_PROJECT", "").strip(),
            issue_type=os.environ.get("JIRA_ISSUE_TYPE", "Task").strip() or "Task",
            start=_aware(datetime.fromisoformat(start)) if start else None,
        )


def client_from_env() -> JiraClient:
    base, email, token = (os.environ.get(k, "").strip() for k in ("JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN"))
    if not (base and email and token):
        raise JiraError("Thiếu JIRA_BASE_URL, JIRA_EMAIL hoặc JIRA_API_TOKEN")
    return JiraClient(base, email, token)


def _adf(text: str) -> dict:
    paras = [{"type": "paragraph", "content": [{"type": "text", "text": line}]} for line in text.split("\n") if line.strip()]
    return {"type": "doc", "version": 1, "content": paras or [{"type": "paragraph", "content": []}]}


def description_of(ticket: dict[str, Any]) -> str:
    rows = [
        f"Mã sổ: {ticket['key']} (nhóm {ticket.get('group_id', '')})",
        f"Đơn vị: {ticket.get('unit') or 'chưa rõ'}",
        f"Khách: {ticket.get('customer_name') or 'chưa rõ'}",
        f"Loại: {ticket.get('request_type', '')}",
        f"Tóm tắt: {ticket.get('summary', '')}",
        f"Tin gốc: {ticket.get('anchor_message_id', '')}",
    ]
    return "\n".join(rows)


def _transition(api: JiraApi, issue: str, want_done: bool) -> bool:
    code, data = api.call("GET", f"/rest/api/3/issue/{issue}/transitions")
    if code != 200:
        return False
    for tr in data.get("transitions", []):
        category = (tr.get("to") or {}).get("statusCategory", {}).get("key")
        if (category == "done") == want_done and (want_done or category == "new"):
            return api.call("POST", f"/rest/api/3/issue/{issue}/transitions", {"transition": {"id": str(tr["id"])}})[0] in (200, 204)
    return False


@dataclass
class PushReport:
    created: list[str]
    closed: list[str]
    reopened: list[str]
    errors: list[str]


def push_tickets(ledger: TicketLedger, api: JiraApi, cfg: JiraConfig, limit: int = 20, form_builder=None) -> PushReport:
    """Một lượt đồng bộ sổ -> Jira. Lỗi từng ticket được gom lại, không chặn các ticket khác."""
    rep = PushReport([], [], [], [])
    if not cfg.project:
        raise JiraError("Thiếu JIRA_PROJECT")
    made = 0
    for t in ledger.tickets():
        issue = t.get("jira_key")
        try:
            if not issue:
                if made >= limit:
                    continue
                if cfg.start and datetime.fromisoformat(t["created_at"]) < cfg.start:
                    continue
                form = form_builder(t) if form_builder else None
                fields = {
                    "project": {"key": cfg.project}, "issuetype": {"name": cfg.issue_type},
                    "summary": t["title"][:250], "description": form.description if form else _adf(description_of(t)),
                    "labels": form.labels if form else ["zalo-csa", t.get("request_type", "other")],
                }
                if form and form.due_date:
                    fields["duedate"] = form.due_date
                code, res = api.call("POST", "/rest/api/3/issue", {"fields": fields})
                if code not in (200, 201) or "key" not in res:
                    rep.errors.append(f"{t['key']}: Jira trả {code}")
                    continue
                issue = res["key"]
                if t.get("assignee_jira"):
                    api.call("PUT", f"/rest/api/3/issue/{issue}/assignee", {"accountId": t["assignee_jira"]})
                ledger._append({"key": t["key"], "jira_key": issue, "jira_status": "open"})   # ghi ngay để không tạo trùng
                rep.created.append(f"{t['key']}->{issue}")
                made += 1
            jira_status = t.get("jira_status", "open")
            if t["status"] == STATUS_RESOLVED and jira_status != "done":
                if _transition(api, issue, True):
                    ledger._append({"key": t["key"], "jira_status": "done"})
                    rep.closed.append(issue)
                else:
                    rep.errors.append(f"{issue}: không chuyển được Done")
            elif t["status"] == STATUS_OPEN and jira_status == "done":
                if _transition(api, issue, False):
                    ledger._append({"key": t["key"], "jira_status": "open"})
                    rep.reopened.append(issue)
                else:
                    rep.errors.append(f"{issue}: không mở lại được")
        except JiraError as exc:
            rep.errors.append(f"{t['key']}: {exc}")
    return rep
