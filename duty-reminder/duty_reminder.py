#!/usr/bin/env python3
"""Nhắc lịch trực trên kênh Teams, đọc từ file Excel trên SharePoint (tải bằng rclone).

  duty_reminder.py remind --when today|tomorrow [--dry-run] [--force]   nhắc người trực (timer gọi)
  duty_reminder.py check [--days 14]                                    chỉ in: lịch đọc được, tên chưa có email

Cấu hình bằng biến môi trường (~/.config/ticket-triage.env), xem duty-reminder/README.md:
  DUTY_RCLONE_PATH        vd sharepoint:CSA/Lich truc.xlsx     (hoặc DUTY_FILE=<file trên máy>, để thử)
  DUTY_TEAMS_WEBHOOK_URL  webhook của kênh nhận nhắc trực (bí mật)
  DUTY_EMAIL_DOMAIN       tên miền email Teams; email = <ID ở sheet DanhMuc>@<tên miền>
  DUTY_SHEET              tuỳ chọn, mặc định DangKy
  DUTY_PEOPLE             tuỳ chọn, mặc định ~/.config/csa-duty-people.json: {"tên trên lịch": "email"}, ưu tiên hơn DanhMuc
Lỗi kỹ thuật báo qua notify/notify.py (kênh cảnh báo của lớp 1), không đăng vào kênh nhắc trực.
Mã thoát: 0 = xong; 1 = lỗi (systemd chạy lại, không gửi trùng).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import unicodedata
import warnings
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "notify"))
import notify  # noqa: E402
import teams_notify  # noqa: E402

WEEKDAYS = ("thứ Hai", "thứ Ba", "thứ Tư", "thứ Năm", "thứ Sáu", "thứ Bảy", "Chủ nhật")
PEOPLE_SHEET = "DanhMuc"
# Giờ ca do nhóm chốt, dùng thay cho giờ ghi trong file (file ghi ca chiều 12h-18h). Ca lạ thì lấy theo file.
SHIFT_LABELS = {"sang": "Ca 1 sáng (7h-12h)", "chieu": "Ca 2 chiều (13h30-18h)", "toi": "Ca 3 tối (18h-24h)"}
NAME_SPLIT = re.compile(r"[\n,;/&+]|\s+và\s+")


class DutyError(Exception):
    """Lỗi có thông báo rõ cho người vận hành."""


@dataclass(frozen=True)
class Shift:
    label: str                 # "Ca 1 sáng (7h-12h)"
    people: tuple[str, ...]    # rỗng = chưa có ai đăng ký


@dataclass
class Schedule:
    days: dict[date, list[Shift]] = field(default_factory=dict)
    ids: dict[str, str] = field(default_factory=dict)  # tên trên lịch -> ID (sheet DanhMuc)
    note: str = ""


def fold(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).split())


def tidy(text: object) -> str:
    return unicodedata.normalize("NFC", " ".join(str(text).split()))


# ---------- đọc Excel ----------

def split_names(value: object) -> tuple[str, ...]:
    if not isinstance(value, str):
        return ()
    return tuple(n for n in (tidy(p) for p in NAME_SPLIT.split(value)) if any(c.isalpha() for c in n))


def read_days(ws) -> dict[date, list[Shift]]:
    """Sheet DangKy: mỗi tuần một khối, dòng đầu có ô "Ca" rồi 7 ô ngày; các dòng dưới là ca (tên ca ở bên trái, giờ ở cột "Ca").
    Dòng không có tên ca (vd "Âm lịch") bị bỏ qua."""
    days: dict[date, list[Shift]] = {}
    ca_col, columns = 0, {}
    for row in ws.iter_rows(values_only=True):
        head = next((c for c, v in enumerate(row) if isinstance(v, str) and fold(v) == "ca"), None)
        if head is not None:
            ca_col, columns = head, {c: v.date() for c, v in enumerate(row) if c > head and isinstance(v, datetime)}
            for day in columns.values():
                days.setdefault(day, [])
            continue
        name = tidy(row[ca_col - 1] or "") if ca_col else ""
        if not (columns and name):
            continue
        hours = tidy(row[ca_col] or "")
        label = SHIFT_LABELS.get(fold(name)) or (f"{name} ({hours})" if hours else name)
        for col, day in columns.items():
            days[day].append(Shift(label, split_names(row[col])))
    return days


def read_ids(wb) -> dict[str, str]:
    """Sheet DanhMuc: cột "Tên trên lịch" -> cột "ID". Không có sheet hoặc cột thì trả về rỗng."""
    if PEOPLE_SHEET not in wb.sheetnames:
        return {}
    rows = wb[PEOPLE_SHEET].iter_rows(values_only=True)
    heads = [fold(v) if isinstance(v, str) else "" for v in next(rows, ())]
    if "ten tren lich" not in heads or "id" not in heads:
        return {}
    name_col, id_col = heads.index("ten tren lich"), heads.index("id")
    return {tidy(r[name_col]): tidy(r[id_col]) for r in rows if r[name_col] and r[id_col]}


def read_schedule(path: Path, sheet: str) -> Schedule:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # openpyxl kêu về định dạng có điều kiện, không ảnh hưởng dữ liệu
            wb = openpyxl.load_workbook(path, data_only=True)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, openpyxl.utils.exceptions.InvalidFileException) as exc:
        raise DutyError(f"không mở được file Excel ({type(exc).__name__})") from exc
    if sheet not in wb.sheetnames:
        raise DutyError(f"không có sheet '{sheet}'; các sheet hiện có: {', '.join(wb.sheetnames)}")
    days = read_days(wb[sheet])
    if not any(days.values()):
        raise DutyError(f"sheet '{sheet}' đã đổi bố cục: không tìm thấy khối tuần nào (dòng có ô 'Ca' và các ô ngày, bên dưới là Sáng/Chiều/Tối)")
    return Schedule(days, read_ids(wb))


# ---------- người trực -> tài khoản Teams ----------

class People:
    """Tra email theo tên trong file: khớp đúng dấu trước, sau đó khớp không dấu nếu chỉ ra đúng một người."""

    def __init__(self, mapping: dict[str, str]):
        self.exact = {tidy(k).lower(): v.strip() for k, v in mapping.items() if v.strip()}
        self.folded: dict[str, set[str]] = {}
        for k, v in self.exact.items():
            self.folded.setdefault(fold(k), set()).add(v)

    @classmethod
    def load(cls, ids: dict[str, str]) -> "People":
        domain = os.environ.get("DUTY_EMAIL_DOMAIN", "").strip().lstrip("@")
        mapping = {name: f"{user}@{domain}" for name, user in ids.items()} if domain else {}
        path = Path(os.environ.get("DUTY_PEOPLE", str(Path.home() / ".config/csa-duty-people.json")))
        if path.exists():
            try:
                mapping.update({tidy(k): str(v) for k, v in json.loads(path.read_text(encoding="utf-8")).items()})
            except (OSError, ValueError, AttributeError) as exc:
                raise DutyError(f"file {path} sai định dạng JSON") from exc
        return cls(mapping)

    def email(self, name: str) -> str:
        found = self.exact.get(name.lower())
        if found:
            return found
        options = self.folded.get(fold(name), set())
        return next(iter(options)) if len(options) == 1 else ""


# ---------- tin Teams ----------

def day_text(day: date) -> str:
    return f"{WEEKDAYS[day.weekday()]} {day:%d/%m/%Y}"


def build_card(day: date, when: str, shifts: list[Shift], people: People, note: str = "") -> dict:
    prefix = "Lịch trực hôm nay" if when == "today" else "Nhắc trước: lịch trực ngày mai"
    entities: dict[str, dict] = {}
    body = [{"type": "TextBlock", "text": f"{prefix}, {day_text(day)}", "weight": "Bolder", "size": "Medium", "wrap": True}]
    for shift in shifts:
        shown = []
        for name in shift.people:
            email = people.email(name)
            if email:
                tag = f"<at>{name}</at>"
                entities[tag] = {"type": "mention", "text": tag, "mentioned": {"id": email, "name": name}}
                shown.append(tag)
            else:
                shown.append(name)
        who = ", ".join(shown) or "chưa có người trực"
        body.append({"type": "TextBlock", "text": f"{shift.label}: {who}", "wrap": True})
    if note:
        body.append({"type": "TextBlock", "text": note, "isSubtle": True, "wrap": True})
    card = {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard", "version": "1.4",
            "body": body, "msteams": {"entities": list(entities.values())}}
    return {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": card}]}


# ---------- tải file ----------

def state_dir() -> Path:
    path = Path(os.environ.get("CSA_DUTY_STATE", str(Path.home() / ".local/state/csa-duty")))
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def download(remote: str, dest: Path) -> None:
    # SharePoint có thể tự sửa file Office nên kích thước/mã băm lệch với thông tin nó báo; file hỏng sẽ lộ ra khi mở.
    cmd = [os.environ.get("CSA_RCLONE", "rclone"), "copyto", remote, str(dest), "--ignore-size", "--ignore-checksum", "--retries", "2"]
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except FileNotFoundError as exc:
        raise DutyError("chưa cài rclone (sudo apt install rclone)") from exc
    except subprocess.TimeoutExpired as exc:
        raise DutyError("rclone quá 120 giây chưa tải xong") from exc
    if done.returncode != 0 or not dest.exists():
        last = (done.stderr.strip().splitlines() or ["không rõ lý do"])[-1]
        raise DutyError(f"rclone không tải được file (mã {done.returncode}): {last[:300]}")


def load_schedule() -> Schedule:
    """Tải hoặc đọc bản mới lỗi thì dùng bản tốt gần nhất, có ghi chú trong tin và cảnh báo người vận hành."""
    sheet = os.environ.get("DUTY_SHEET", "").strip() or "DangKy"
    local = os.environ.get("DUTY_FILE", "").strip()
    if local:
        return read_schedule(Path(local), sheet)
    remote = os.environ.get("DUTY_RCLONE_PATH", "").strip()
    if not remote:
        raise DutyError("chưa đặt DUTY_RCLONE_PATH (xem duty-reminder/README.md)")
    good, fresh = state_dir() / "lich-truc.xlsx", state_dir() / "lich-truc.new.xlsx"
    fresh.unlink(missing_ok=True)
    try:
        download(remote, fresh)
        schedule = read_schedule(fresh, sheet)
        fresh.replace(good)
        os.utime(good)  # rclone giữ giờ sửa của SharePoint; ở đây cần giờ tải
        return schedule
    except DutyError as exc:
        if not good.exists():
            raise
        saved = datetime.fromtimestamp(good.stat().st_mtime, tz()).strftime("%H:%M %d/%m/%Y")
        alert(f"Dùng bản lưu lúc {saved} vì: {exc}")
        schedule = read_schedule(good, sheet)
        schedule.note = f"Chưa đọc được file mới nhất, đây là lịch lưu lúc {saved}."
        return schedule


# ---------- lệnh ----------

alerts_on = False  # chỉ bật khi nhắc thật; check và --dry-run không gửi gì ra ngoài

def tz() -> ZoneInfo:
    return ZoneInfo(os.environ.get("CSA_TZ", "Asia/Ho_Chi_Minh"))


def alert(text: str) -> None:
    """Báo người vận hành, tối đa một tin mỗi 3 giờ cho cùng nội dung lỗi."""
    print(f"CẢNH BÁO: {text}", file=sys.stderr)
    if alerts_on:
        notify.main(["--title", "Nhắc lịch trực: cần xem", "--text", text, "--key", f"duty:{text[:80]}", "--cooldown", "10800"])


def cmd_remind(when: str, dry_run: bool, force: bool, today: date) -> int:
    day = today + timedelta(days=1 if when == "tomorrow" else 0)
    marker = state_dir() / f"sent-{when}-{day.isoformat()}"
    if marker.exists() and not (force or dry_run):
        print(f"Đã nhắc lịch {day_text(day)} rồi, bỏ qua (--force để gửi lại).")
        return 0
    url = os.environ.get("DUTY_TEAMS_WEBHOOK_URL", "").strip()
    if not url and not dry_run:
        raise DutyError("chưa đặt DUTY_TEAMS_WEBHOOK_URL (xem duty-reminder/README.md)")
    schedule = load_schedule()
    shifts = schedule.days.get(day)
    if not shifts:
        raise DutyError(f"file lịch trực không có ngày {day_text(day)}")
    people = People.load(schedule.ids)
    payload = build_card(day, when, shifts, people, schedule.note)
    if dry_run:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    if not teams_notify.post(url, payload):
        raise DutyError("không gửi được tin nhắc trực vào Teams")
    marker.touch()
    missing = sorted({n for s in shifts for n in s.people if not people.email(n)})
    print(f"Đã nhắc lịch {day_text(day)}." + (f" Chưa @tag được: {', '.join(missing)}" if missing else ""))
    return 0


def cmd_check(days: int, today: date) -> int:
    schedule = load_schedule()
    people = People.load(schedule.ids)
    if schedule.note:
        print(schedule.note)
    names: set[str] = set()
    for i in range(days):
        day = today + timedelta(days=i)
        shifts = schedule.days.get(day, [])
        names.update(n for s in shifts for n in s.people)
        print(f"{day_text(day)}: " + ("; ".join(f"{s.label}: {', '.join(s.people) or '(trống)'}" for s in shifts) or "(không có trong file)"))
    for name in sorted(names):
        print(f"{name} -> {people.email(name) or 'CHƯA CÓ EMAIL, sẽ không @tag được'}")
    return 0


def main(argv: list[str] | None = None, today: date | None = None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    remind = sub.add_parser("remind")
    remind.add_argument("--when", choices=("today", "tomorrow"), required=True)
    remind.add_argument("--dry-run", action="store_true", help="chỉ in thẻ Teams, không gửi, không cảnh báo")
    remind.add_argument("--force", action="store_true", help="gửi lại dù đã nhắc")
    check = sub.add_parser("check")
    check.add_argument("--days", type=int, default=14)
    args = ap.parse_args(argv)
    today = today or datetime.now(tz()).date()
    global alerts_on
    alerts_on = args.cmd == "remind" and not args.dry_run
    try:
        if args.cmd == "check":
            return cmd_check(args.days, today)
        return cmd_remind(args.when, args.dry_run, args.force, today)
    except DutyError as exc:
        alert(str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
