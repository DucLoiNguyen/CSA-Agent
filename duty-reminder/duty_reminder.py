#!/usr/bin/env python3
"""Nhắc lịch trực: đọc file Excel trên SharePoint, gửi thẻ Teams vào webhook riêng của từng người có ca.

  duty_reminder.py login                                       đăng nhập Microsoft một lần, để đọc file lịch
  duty_reminder.py check [--days 14]                           chỉ in: lịch đọc được, ai chưa có webhook
  duty_reminder.py test --to TÊN [--when today|tomorrow]       gửi một tin thử cho một người (--when: kèm lịch cả ngày)
  duty_reminder.py remind [--dry-run [--at 11:45]]             nhắc ca sắp bắt đầu trong 15 phút (timer gọi mỗi 15 phút)
  duty_reminder.py on|off [TÊN, TÊN]                           bật, tắt nhắc tự động cho mọi người hoặc cho người được nêu
  duty_reminder.py status                                      xem ai đang bật, ai đang tắt

Cấu hình bằng biến môi trường (~/.config/ticket-triage.env), xem duty-reminder/README.md:
  DUTY_CLIENT_ID, DUTY_TENANT_ID   mã ứng dụng và mã tổ chức trên Microsoft Entra
  DUTY_ONEDRIVE_PATH               file lịch trong OneDrive của tài khoản đăng nhập, vd "Lich truc/Lich_truc_OT.xlsx" (ưu tiên)
  DUTY_FILE_URL                    hoặc link chia sẻ của file lịch  (hoặc DUTY_FILE=<file trên máy>, để thử)
  DUTY_FILE_SCOPE                  tuỳ chọn, Files.ReadWrite (mặc định) hoặc Files.Read.All (cần cho DUTY_FILE_URL trên site nhóm)
  DUTY_SHEET                       tuỳ chọn, mặc định DangKy
  DUTY_WEBHOOKS                    tuỳ chọn, mặc định ~/.config/csa-duty-webhooks.json: {"tên trên lịch": "URL webhook"} (bí mật)
  DUTY_SUMMARY_TO                  tuỳ chọn, "Tên 1,Tên 2": mỗi ca được báo ai trực
  DUTY_UNASSIGNED_TO               tuỳ chọn, "Tên 1,Tên 2": ca sắp tới còn trống thì nhận "Lịch trực chưa được phân công"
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
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "notify"))
import notify  # noqa: E402
import teams_notify  # noqa: E402
from graph import Graph, GraphError  # noqa: E402

WEEKDAYS = ("thứ Hai", "thứ Ba", "thứ Tư", "thứ Năm", "thứ Sáu", "thứ Bảy", "Chủ nhật")
COPY_MAX_HOURS = 24  # flow chép file vào OneDrive chạy mỗi 15 phút; cũ hơn mức này thì báo
LEAD = timedelta(minutes=15)  # nhắc trước giờ vào ca; timer chạy mỗi 15 phút
HOURS = re.compile(r"(\d{1,2})\s*[hg:]\s*(\d{2})?", re.I)
NAME_SPLIT = re.compile(r"[\n,;/&+]|\s+và\s+")


class DutyError(Exception):
    """Lỗi có thông báo rõ cho người vận hành."""


@dataclass(frozen=True)
class Shift:
    label: str                 # "Sáng (7h-12h)"
    people: tuple[str, ...]    # rỗng = chưa có ai đăng ký

    def span(self, day: date) -> tuple[datetime, datetime]:
        """Giờ vào ca và tan ca, lấy từ phần giờ trong nhãn ("13h30-18h"). Ca qua đêm thì tan vào ngày hôm sau."""
        found = [timedelta(hours=int(h), minutes=int(m or 0)) for h, m in HOURS.findall(self.label)]
        if len(found) != 2:
            raise DutyError(f"ca '{self.label}' không ghi giờ dạng 7h-12h nên không biết khi nào nhắc")
        midnight = datetime.combine(day, time(), tz())
        start, end = (midnight + x for x in found)
        return start, end if end > start else end + timedelta(days=1)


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
        self.names = [tidy(k) for k, v in mapping.items() if v.strip()]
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
        notify.main(["--title", "Nhắc lịch trực: cần xem", "--text", text, "--key", "duty:" + re.sub(r"\(request-id.*?\)|\d+", "", text)[:80], "--cooldown", "10800"])


def people_from(var: str) -> list[str]:
    return [tidy(x) for x in os.environ.get(var, "").split(",") if x.strip()]


def summary_lines(shifts: list[Shift]) -> list[str]:
    return [f"{s.label}: {', '.join(s.people) or 'chưa phân công'}" for s in shifts]


def due_shifts(schedule: Schedule, now: datetime) -> list[tuple[date, Shift, bool]]:
    """Các ca đã tới giờ nhắc mà chưa tan: (ngày, ca, đã bắt đầu chưa). Gồm cả ca đang diễn ra, để VM bật muộn
    hoặc lịch sửa sát giờ vẫn nhắc được; người đã nhận thì không gửi lại."""
    filled = [d for d in sorted(schedule.days) if schedule.days[d]]
    due = []
    for day in (now.date() + timedelta(days=i) for i in (-1, 0, 1)):  # hôm qua: ca qua đêm; ngày mai: ca bắt đầu lúc 0h
        shifts = schedule.days.get(day)
        if not shifts:  # file chưa có ngày này: coi như mọi ca đều trống, giờ ca lấy theo ngày gần nhất có trong file
            near = max((d for d in filled if d < day), default=filled[0])
            shifts = [Shift(s.label, ()) for s in schedule.days[near]]
        for shift in shifts:
            start, end = shift.span(day)
            if start - LEAD <= now < end:
                due.append((day, shift, now >= start))
    return due


class Switch:
    """Bật tắt chung (file `off`) và riêng từng người (`people.json`: {"tan": "off"}). Riêng thắng chung."""

    def __init__(self) -> None:
        self.flag, self.file = state_dir() / "off", state_dir() / "people.json"
        self.since = (self.flag.read_text().strip() or "không rõ") if self.flag.exists() else ""  # rỗng = đang bật
        self.people: dict[str, str] = json.loads(self.file.read_text()) if self.file.exists() else {}

    def is_on(self, name: str) -> bool:
        return self.people.get(fold(name), "off" if self.since else "on") == "on"

    def all_off(self) -> bool:
        return bool(self.since) and "on" not in self.people.values()


def cmd_switch(cmd: str, names: list[str], now: datetime) -> int:
    old = Switch()
    if cmd != "status" and names:
        hooks = Webhooks.load()
        unknown = [n for n in names if not hooks.url(n)]
        if unknown:
            raise DutyError(f"không có webhook tên {', '.join(unknown)}; các tên đang có: {', '.join(hooks.names)}")
        old.file.write_text(json.dumps({**old.people, **{fold(n): cmd for n in names}}))
    elif cmd != "status":  # áp dụng cho tất cả, bỏ các thiết lập riêng
        old.file.unlink(missing_ok=True)
        if cmd == "on":
            old.flag.unlink(missing_ok=True)
        elif not old.since:
            old.flag.write_text(f"{now:%H:%M %d/%m/%Y}")
    switch = Switch()
    print(f"Nhắc lịch trực: TẮT từ {switch.since}." if switch.since else "Nhắc lịch trực: BẬT.")
    for name in Webhooks.load().names:
        print(f"  {name}: {'bật' if switch.is_on(name) else 'TẮT'}")
    return 0


def cmd_remind(dry_run: bool, now: datetime) -> int:
    switch = Switch()
    if not dry_run and switch.all_off():
        print("Nhắc lịch trực đang tắt, bỏ qua.")
        return 0
    if switch.since:  # tắt chung, chỉ còn vài người bật riêng: không báo gì vào kênh cảnh báo
        global alerts_on
        alerts_on = False
    schedule = load_schedule()
    summary_to, unassigned_to = people_from("DUTY_SUMMARY_TO"), people_from("DUTY_UNASSIGNED_TO")
    hooks = None if dry_run else Webhooks.load()
    problems, failed = [], []
    for day, shift, started in due_shifts(schedule, now):
        if dry_run and started:
            continue  # ca này đã nhắc ở lượt trước, in ra chỉ gây hiểu nhầm
        where = f"{shift.label}, {day_text(day)}"
        # (khoá chống gửi trùng, người nhận, tiêu đề, dòng nội dung)
        messages = [(name, name, "Ca trực của bạn đã bắt đầu" if started else "Sắp đến ca trực của bạn", where) for name in shift.people]
        if shift.people:
            messages += [(f"{name}|tổng hợp", name, f"{'Đang trong ca' if started else 'Sắp đến ca'} {where}", f"Người trực: {', '.join(shift.people)}")
                         for name in summary_to if (name,) != shift.people]
        else:
            messages += [(f"{name}|trống", name, "Lịch trực chưa được phân công", where) for name in unassigned_to]
            if not unassigned_to:
                problems.append(f"chưa có người trực: {where}")
        if dry_run:
            for _, name, title, line in messages:
                print(f"[dry-run] {name}{'' if switch.is_on(name) else ' (đang tắt, sẽ không gửi)'}: {title}: {line}")
            continue

        marker = state_dir() / f"sent-{day.isoformat()}.json"
        sent: list[str] = json.loads(marker.read_text()) if marker.exists() else []
        for key, name, title, line in messages:
            key = f"{shift.label}|{key}"
            if key in sent or not switch.is_on(name):
                continue
            url = hooks.url(name)
            if not url:
                problems.append(f"{name} chưa có webhook, không gửi được ({where})")
            elif teams_notify.post(url, build_card(title, [line], schedule.note)):
                sent.append(key)
                marker.write_text(json.dumps(sent))
                print(f"{name}: đã gửi \"{title}\", {line}.")
            else:
                failed.append(f"{name} ({where})")
    if problems:
        alert("; ".join(problems))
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


def main(argv: list[str] | None = None, now: datetime | None = None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    remind = sub.add_parser("remind")
    remind.add_argument("--dry-run", action="store_true", help="chỉ in tin, không gửi, không cảnh báo")
    remind.add_argument("--at", type=time.fromisoformat, metavar="HH:MM", help="chỉ dùng với --dry-run: xem lúc đó sẽ nhắc ai")
    sub.add_parser("login")
    sub.add_parser("status")
    for name in ("on", "off"):
        sub.add_parser(name).add_argument("names", nargs="*", metavar="TÊN", help="nhiều người thì cách nhau bằng dấu phẩy; bỏ trống = mọi người")
    test = sub.add_parser("test")
    test.add_argument("--to", required=True, metavar="TÊN")
    test.add_argument("--when", choices=("today", "tomorrow"), help="gửi thử lịch của cả ngày đó")
    check = sub.add_parser("check")
    check.add_argument("--days", type=int, default=14)
    args = ap.parse_args(argv)
    now = now or datetime.now(tz())
    today = now.date()
    if args.cmd == "remind" and args.at:
        if not args.dry_run:
            ap.error("--at chỉ dùng với --dry-run")
        now = datetime.combine(today, args.at, tz())
    global alerts_on
    alerts_on = args.cmd == "remind" and not args.dry_run
    try:
        if args.cmd == "login":
            graph = Graph()
            print(f"Đã đăng nhập: {graph.login()}. Quyền được cấp: {graph.granted or 'không rõ'}.")
            return 0
        if args.cmd in ("on", "off", "status"):
            names = [tidy(x) for x in " ".join(getattr(args, "names", [])).split(",") if x.strip()]
            return cmd_switch(args.cmd, names, now)
        if args.cmd == "test":
            return cmd_test(args.to, args.when, today)
        if args.cmd == "check":
            return cmd_check(args.days, today)
        return cmd_remind(args.dry_run, now)
    except (DutyError, GraphError) as exc:
        alert(str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
