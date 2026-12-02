"""Mẫu ticket Jira theo bản Windows: khung lưu ý (Việc cần làm, hạn SLA, độ tin cậy), thông tin yêu cầu,
nội dung, tệp đính kèm, tin nhắn gốc, mã tin Zalo; nhãn ai-drafted/hermes/<loại>/zalo; hạn xử lý = giờ tin gốc + SLA."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .rules import TYPE_LABELS

TZ = timezone(timedelta(hours=7))
SLUGS = {"create_account": "tao-tai-khoan", "reset_password": "dat-lai-mat-khau", "update_account": "thay-doi-tai-khoan",
         "lock_account": "khoa-tai-khoan", "other": "ho-tro"}
VIEC = {"create_account": "Tạo tài khoản theo tệp/danh sách khách gửi", "reset_password": "Đặt lại mật khẩu cho khách",
        "update_account": "Điều chỉnh tài khoản theo yêu cầu của khách", "lock_account": "Khoá/mở khoá tài khoản theo yêu cầu của khách",
        "other": "Xem yêu cầu của khách và xử lý"}
DEFAULT_SLA_MINUTES = 30


def group_names(db_file: Path) -> dict[str, str]:
    """Tên nhóm từ SQLite của logger (mở chỉ đọc). Không đọc được thì trả rỗng."""
    try:
        con = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True)
        try:
            return {str(g): n for g, n in con.execute("select group_id, name from groups")}
        finally:
            con.close()
    except sqlite3.Error:
        return {}


def read_history(history_dir: Path, group_id: str) -> tuple[dict[str, dict], dict[str, dict]]:
    """(tin theo mã, tệp đính kèm theo mã tin) từ JSONL của nhóm; sự kiện attachment đến sau tin."""
    msgs: dict[str, dict] = {}
    atts: dict[str, dict] = {}
    path = history_dir / f"{group_id}.jsonl"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("message_id") and "from_id" in r:
                msgs[str(r["message_id"])] = r
            elif r.get("type") == "attachment" and r.get("message_id"):
                atts[str(r["message_id"])] = r.get("attachment") or {}
    return msgs, atts


def clock(ts: Any) -> str:
    return datetime.fromtimestamp(float(ts), TZ).strftime("%H:%M:%S")


def _conf_label(c: float) -> str:
    return "Cao" if c >= 0.8 else "Trung bình" if c >= 0.6 else "Thấp"


@dataclass(frozen=True)
class JiraForm:
    labels: list[str]
    due_date: str | None        # YYYY-MM-DD (trường Due date của Jira chỉ nhận ngày)
    description: dict           # ADF


def _tx(text: str, bold: bool = False, code: bool = False, red: bool = False) -> dict:
    marks = ([{"type": "strong"}] if bold else []) + ([{"type": "code"}] if code else []) \
        + ([{"type": "textColor", "attrs": {"color": "#de350b"}}] if red else [])
    return {"type": "text", "text": text, **({"marks": marks} if marks else {})}


def _p(*nodes: dict) -> dict:
    return {"type": "paragraph", "content": [n for n in nodes if n.get("text")]}


def _h(text: str) -> dict:
    return {"type": "heading", "attrs": {"level": 3}, "content": [_tx(text)]}


def _li(label: str, value: str, bold_value: bool = True, unknown: bool = False) -> dict:
    return {"type": "listItem", "content": [_p(_tx(label + ": ", bold=True), _tx(value, bold=bold_value and not unknown, red=unknown))]}


def build_form(ticket: dict[str, Any], history_dir: Path, names: dict[str, str], internal_groups: set[str],
               sla_minutes: int = DEFAULT_SLA_MINUTES) -> JiraForm:
    gid = str(ticket.get("group_id", ""))
    msgs, atts = read_history(history_dir, gid)
    anchor_id = str(ticket.get("anchor_message_id", ""))
    ids = list(dict.fromkeys([anchor_id, *[str(i) for i in ticket.get("source_message_ids", [])]]))
    rtype = ticket.get("request_type", "other")
    unit = ticket.get("unit") or "chưa rõ"
    unit_unknown = unit == "chưa rõ"
    platform = ticket.get("platform") or "Chưa rõ"
    conf = float(ticket.get("confidence", 0.5))
    low = conf < 0.6
    anchor_msg = msgs.get(anchor_id)
    if anchor_msg and anchor_msg.get("timestamp"):
        anchor_dt = datetime.fromtimestamp(float(anchor_msg["timestamp"]), TZ)
    else:
        anchor_dt = datetime.fromisoformat(ticket["created_at"]).astimezone(TZ)
    due = anchor_dt + timedelta(minutes=sla_minutes)
    orig, files = [], []
    for mid in ids:
        m = msgs.get(mid)
        if not m:
            continue
        a = atts.get(mid) or m.get("attachment") or {}
        if a.get("name"):
            files.append((a["name"], clock(m["timestamp"]) if m.get("timestamp") else ""))
            body = f"[Tập tin] {a['name']}"
        else:
            body = str(m.get("text", "")).replace("\n", " ").strip()[:300]
        orig.append((clock(m["timestamp"]) if m.get("timestamp") else "--:--:--", m.get("from_name") or m.get("from_id") or "?", body))
    gname = f"{names.get(gid) or gid} ({'nội bộ' if gid in internal_groups else 'khách hàng'})"
    head = [_p(_tx("Việc cần làm: ", bold=True), _tx(VIEC.get(rtype, VIEC["other"]), bold=True), _tx(" — " + unit, bold=True, red=unit_unknown)),
            _p(_tx("Hạn xử lý (SLA): ", bold=True), _tx(f"{due:%Y-%m-%d %H:%M}", bold=True)),
            _p(_tx("Ticket do AI (Hermes) tạo từ tin nhắn Zalo, cần người kiểm tra. Độ tin cậy: "), _tx(_conf_label(conf), bold=True, red=low),
               _tx(". Xem file đính kèm và tin nhắn gốc bên dưới trước khi xử lý."))]
    info = [_li("Loại", TYPE_LABELS.get(rtype, TYPE_LABELS["other"])), _li("Đơn vị", unit, unknown=unit_unknown),
            _li("Người yêu cầu", ticket.get("customer_name") or "-"), _li("Nhóm Zalo", gname, bold_value=False),
            _li("Thời điểm nhận", f"{anchor_dt:%Y-%m-%d %H:%M:%S}", bold_value=False),
            _li("Nền tảng", platform, unknown=platform == "Chưa rõ"), _li("Số tài khoản", "chưa rõ (xem tệp đính kèm)", unknown=True)]
    doc: list[dict] = [{"type": "panel", "attrs": {"panelType": "warning" if (low or unit_unknown) else "info"}, "content": head},
                       _h("Thông tin yêu cầu"), {"type": "bulletList", "content": info},
                       _h("Nội dung"), _p(_tx(ticket.get("summary") or ticket.get("title", "")))]
    if files:
        doc.append(_h("File đính kèm"))
        doc.append({"type": "bulletList", "content": [{"type": "listItem", "content": [_p(_tx(n, bold=True), _tx((f" ({w})" if w else "") + " - tệp lưu trên máy chủ, chưa đính kèm vào Jira"))]} for n, w in files]})
    doc.append(_h("Tin nhắn gốc"))
    if orig:
        doc.append({"type": "blockquote", "content": [_p(_tx(f"[{w}] {who}: ", bold=True), _tx(body)) for w, who, body in orig]})
    doc.append(_p(_tx("Mã tin Zalo: "), _tx(", ".join(ids), code=True)))
    doc.append(_p(_tx("zalo-ticket-key: "), _tx(ticket["key"], code=True)))
    return JiraForm(["ai-drafted", "hermes", SLUGS.get(rtype, "ho-tro"), "zalo"], f"{due:%Y-%m-%d}",
                    {"type": "doc", "version": 1, "content": doc})
