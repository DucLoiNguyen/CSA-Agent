#!/usr/bin/env python3
"""Nhắc lịch trực: đọc file Excel trên SharePoint, gửi thẻ Teams vào webhook riêng của từng người có ca.

  duty_reminder.py login                                       đăng nhập Microsoft một lần, để đọc file lịch
  duty_reminder.py check [--days 14]                           chỉ in: lịch đọc được, ai chưa có webhook
  duty_reminder.py test --to TÊN [--when today|tomorrow]       gửi một tin thử cho một người (--when: kèm lịch cả ngày)
  duty_reminder.py remind --when today|tomorrow [--dry-run]    nhắc người trực (timer gọi)

Cấu hình bằng biến môi trường (~/.config/ticket-triage.env), xem duty-reminder/README.md:
  DUTY_CLIENT_ID, DUTY_TENANT_ID   mã ứng dụng và mã tổ chức trên Microsoft Entra
  DUTY_ONEDRIVE_PATH               file lịch trong OneDrive của tài khoản đăng nhập, vd "Lich truc/Lich_truc_OT.xlsx" (ưu tiên)
  DUTY_FILE_URL                    hoặc link chia sẻ của file lịch  (hoặc DUTY_FILE=<file trên máy>, để thử)
  DUTY_FILE_SCOPE                  tuỳ chọn, Files.ReadWrite (mặc định) hoặc Files.Read.All (cần cho DUTY_FILE_URL trên site nhóm)
  DUTY_SHEET                       tuỳ chọn, mặc định DangKy
  DUTY_WEBHOOKS                    tuỳ chọn, mặc định ~/.config/csa-duty-webhooks.json: {"tên trên lịch": "URL webhook"} (bí mật)
  DUTY_SUMMARY_TO                  tuỳ chọn, "Tên 1,Tên 2": nhận lịch của mọi người mỗi lần nhắc
  DUTY_UNASSIGNED_TO               tuỳ chọn, "Tên 1,Tên 2": 6:30 mà hôm đó còn ca trống thì nhận "Lịch trực chưa được phân công"
Lỗi (và ca trống, khi chưa đặt hai biến trên) báo qua notify/notify.py (kênh cảnh báo của lớp 1, nếu có) và ghi vào journal.
Mã thoát: 0 = xong; 1 = lỗi (systemd chạy lại, chỉ gửi tiếp người chưa nhận).
"""
from __future__ import annotations

import argparse
import json
import os
import re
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
from graph import Graph, GraphError  # noqa: E402

WEEKDAYS = ("thứ Hai", "thứ Ba", "thứ Tư", "thứ Năm", "thứ Sáu", "thứ Bảy", "Chủ nhật")
COPY_MAX_HOURS = 24  # flow chép file vào OneDrive chạy mỗi 15 phút; cũ hơn mức này thì báo
NAME_SPLIT = re.compile(r"[\n,;/&+]|\s+và\s+")


class DutyError(Exception):
    """Lỗi có thông báo rõ cho người vận hành."""


@dataclass(frozen=True)
class Shift:
    label: str                 # "Sáng (7h-12h)"
    people: tuple[str, ...]    # rỗng = chưa có ai đăng ký


@dataclass
class Schedule:
    days: dict[date, list[Shift]] = field(default_factory=dict)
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
        for col, day in columns.items():
            days[day].append(Shift(f"{name} ({hours})" if hours else name, split_names(row[col])))
    return days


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
    return Schedule(days)


# ---------- người trực -> webhook ----------

class Webhooks:
    """Tra webhook theo tên trên lịch: khớp đúng dấu trước, sau đó khớp không dấu nếu chỉ ra đúng một người."""

    def __init__(self, mapping: dict[str, str]):
        self.exact = {tidy(k).lower(): v.strip() for k, v in mapping.items() if v.strip()}
        self.folded: dict[str, set[str]] = {}
        for k, v in self.exact.items():
            self.folded.setdefault(fold(k), set()).add(v)

    @classmethod
    def load(cls) -> "Webhooks":
        path = Path(os.environ.get("DUTY_WEBHOOKS", str(Path.home() / ".config/csa-duty-webhooks.json")))
        if not path.exists():
            raise DutyError(f"chưa có file webhook {path} (xem duty-reminder/README.md)")
        try:
            mapping = {str(k): str(v) for k, v in json.loads(path.read_text(encoding="utf-8")).items()}
        except (OSError, ValueError, AttributeError) as exc:
            raise DutyError(f"file {path} sai định dạng JSON") from exc
        bad = [k for k, v in mapping.items() if v.strip() and not v.strip().startswith(("https://", "http://127.0.0.1:"))]
        if bad:
            raise DutyError(f"webhook không phải https:// của: {', '.join(bad)}")  # không in URL
        return cls(mapping)

    def url(self, name: str) -> str:
        found = self.exact.get(tidy(name).lower())
        if found:
            return found
        options = self.folded.get(fold(name), set())
        return next(iter(options)) if len(options) == 1 else ""


# ---------- tin Teams ----------

def day_text(day: date) -> str:
    return f"{WEEKDAYS[day.weekday()]} {day:%d/%m/%Y}"


def build_card(title: str, lines: list[str], note: str = "") -> dict:
    body = [{"type": "TextBlock", "text": title, "weight": "Bolder", "size": "Medium", "wrap": True}]
    body += [{"type": "TextBlock", "text": x, "wrap": True} for x in lines]
    if note:
        body.append({"type": "TextBlock", "text": note, "isSubtle": True, "wrap": True})
    card = {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard", "version": "1.4", "body": body}
    return {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": card}]}


# ---------- tải file ----------

def state_dir() -> Path:
    path = Path(os.environ.get("CSA_DUTY_STATE", str(Path.home() / ".local/state/csa-duty")))
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def load_schedule() -> Schedule:
    """Tải hoặc đọc bản mới lỗi thì dùng bản tốt gần nhất, có ghi chú trong tin và cảnh báo người vận hành."""
    sheet = os.environ.get("DUTY_SHEET", "").strip() or "DangKy"
    local = os.environ.get("DUTY_FILE", "").strip()
    if local:
        return read_schedule(Path(local), sheet)
    mine, url = os.environ.get("DUTY_ONEDRIVE_PATH", "").strip(), os.environ.get("DUTY_FILE_URL", "").strip()
    if not (mine or url):
        raise DutyError("chưa đặt DUTY_ONEDRIVE_PATH hoặc DUTY_FILE_URL (xem duty-reminder/README.md)")
    good, fresh = state_dir() / "lich-truc.xlsx", state_dir() / "lich-truc.new.xlsx"
    fresh.unlink(missing_ok=True)
    try:
        if mine:
            age = Graph().download_mine(mine, fresh)
            if age > COPY_MAX_HOURS:
                alert(f"Bản sao lịch trong OneDrive đã {age:.0f} giờ chưa cập nhật, flow chép file có thể đã dừng.")
        else:
            Graph().download_shared(url, fresh)
        schedule = read_schedule(fresh, sheet)
        fresh.replace(good)
        return schedule
    except (DutyError, GraphError) as exc:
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


def people_from(var: str) -> list[str]:
    return [tidy(x) for x in os.environ.get(var, "").split(",") if x.strip()]


def summary_lines(shifts: list[Shift]) -> list[str]:
    return [f"{s.label}: {', '.join(s.people) or 'chưa phân công'}" for s in shifts]


def cmd_remind(when: str, dry_run: bool, today: date) -> int:
    is_today = when == "today"
    day = today + timedelta(days=0 if is_today else 1)
    schedule = load_schedule()
    shifts = schedule.days.get(day, [])
    summary_to = people_from("DUTY_SUMMARY_TO")
    unassigned_to = people_from("DUTY_UNASSIGNED_TO") if is_today else []
    if not shifts and not unassigned_to:
        raise DutyError(f"file lịch trực không có ngày {day_text(day)}")

    # (khoá chống gửi trùng, người nhận, tiêu đề, các dòng)
    messages: list[tuple[str, str, str, list[str]]] = []
    todo: dict[str, list[str]] = {}
    for shift in shifts:
        for name in shift.people:
            todo.setdefault(name, []).append(shift.label)
    title = ("Hôm nay bạn có ca trực, " if is_today else "Nhắc trước: ngày mai bạn có ca trực, ") + day_text(day)
    messages += [(name, name, title, labels) for name, labels in todo.items()]
    if shifts and (todo or not unassigned_to):  # trống cả ngày thì tin "chưa được phân công" bên dưới là đủ
        title = f"Lịch trực {'hôm nay' if is_today else 'ngày mai'}, {day_text(day)}"
        messages += [(f"{name}|tổng hợp", name, title, summary_lines(shifts)) for name in summary_to]
    empty = [s.label for s in shifts if not s.people]
    if empty or not shifts:
        lines = [f"{day_text(day)}: {', '.join(empty) or 'file lịch chưa có ngày này'}"]
        messages += [(f"{name}|trống", name, "Lịch trực chưa được phân công", lines) for name in unassigned_to]
    if dry_run:
        for _, name, title, lines in messages:
            print(f"[dry-run] {name}: {title}: {'; '.join(lines)}")
        return 0

    hooks = Webhooks.load()
    # Đã có người nhận tin về ca trống thì không báo thêm vào kênh vận hành
    problems = [] if (unassigned_to or (summary_to and not is_today)) else [f"chưa có người trực: {x}" for x in empty]
    marker = state_dir() / f"sent-{when}-{day.isoformat()}.json"
    sent: list[str] = json.loads(marker.read_text()) if marker.exists() else []
    failed = []
    for key, name, title, lines in messages:
        url = hooks.url(name)
        if key in sent:
            print(f"{key}: đã gửi rồi, bỏ qua.")
        elif not url:
            problems.append(f"{name} chưa có webhook, không gửi được ({'; '.join(lines)})")
        elif teams_notify.post(url, build_card(title, lines, schedule.note)):
            sent.append(key)
            marker.write_text(json.dumps(sent))
            print(f"{key}: đã gửi {'; '.join(lines)}.")
        else:
            failed.append(key)
    if problems:
        alert(f"Lịch trực {day_text(day)}: " + "; ".join(problems))
    if failed:
        raise DutyError(f"gửi webhook lỗi: {', '.join(failed)}")
    return 0


def cmd_test(name: str, when: str | None, today: date) -> int:
    url = Webhooks.load().url(name)
    if not url:
        raise DutyError(f"{name} chưa có webhook")
    card = build_card("Tin thử của hệ thống nhắc lịch trực", ["Nhận được tin này là đã cài đúng."])
    if when:
        day = today + timedelta(days=1 if when == "tomorrow" else 0)
        schedule = load_schedule()
        lines = summary_lines(schedule.days.get(day, [])) or ["file lịch chưa có ngày này"]
        card = build_card(f"Tin thử: lịch trực {'ngày mai' if when == 'tomorrow' else 'hôm nay'}, {day_text(day)}", lines, schedule.note)
    if not teams_notify.post(url, card):
        raise DutyError(f"gửi webhook lỗi: {name}")
    print(f"Đã gửi tin thử cho {name}. Không thấy tin thì xem lịch sử chạy của flow.")
    return 0


def cmd_check(days: int, today: date) -> int:
    schedule = load_schedule()
    hooks = Webhooks.load()
    if schedule.note:
        print(schedule.note)
    names = {*people_from("DUTY_SUMMARY_TO"), *people_from("DUTY_UNASSIGNED_TO")}
    for i in range(days):
        day = today + timedelta(days=i)
        shifts = schedule.days.get(day, [])
        names.update(n for s in shifts for n in s.people)
        print(f"{day_text(day)}: " + ("; ".join(f"{s.label}: {', '.join(s.people) or '(trống)'}" for s in shifts) or "(không có trong file)"))
    for name in sorted(names):
        print(f"{name} -> {'có webhook' if hooks.url(name) else 'CHƯA CÓ WEBHOOK, sẽ không nhắc được'}")
    return 0


def main(argv: list[str] | None = None, today: date | None = None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    remind = sub.add_parser("remind")
    remind.add_argument("--when", choices=("today", "tomorrow"), required=True)
    remind.add_argument("--dry-run", action="store_true", help="chỉ in tin, không gửi, không cảnh báo")
    sub.add_parser("login")
    test = sub.add_parser("test")
    test.add_argument("--to", required=True, metavar="TÊN")
    test.add_argument("--when", choices=("today", "tomorrow"), help="gửi thử lịch của cả ngày đó")
    check = sub.add_parser("check")
    check.add_argument("--days", type=int, default=14)
    args = ap.parse_args(argv)
    today = today or datetime.now(tz()).date()
    global alerts_on
    alerts_on = args.cmd == "remind" and not args.dry_run
    try:
        if args.cmd == "login":
            graph = Graph()
            print(f"Đã đăng nhập: {graph.login()}. Quyền được cấp: {graph.granted or 'không rõ'}.")
            return 0
        if args.cmd == "test":
            return cmd_test(args.to, args.when, today)
        if args.cmd == "check":
            return cmd_check(args.days, today)
        return cmd_remind(args.when, args.dry_run, today)
    except (DutyError, GraphError) as exc:
        alert(str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
