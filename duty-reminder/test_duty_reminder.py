import contextlib
import io
import json
import os
import stat
import tempfile
import threading
import unittest
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import openpyxl

import duty_reminder as dr

THU = date(2026, 12, 24)  # thứ Năm
WEEK = ["Thứ 2", "Thứ 3", "Thứ 4", "Thứ 5", "Thứ 6", "Thứ 7", "Chủ nhật"]


def make_book(path, thu=("A", "B, C", None), sheet="DangKy"):
    """Bố cục như file thật: khối tuần 21/12 (có dòng Âm lịch) và 28/12 (chưa ai đăng ký)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    ws.append(["BẢNG 1 - ĐĂNG KÝ CA TRỰC"])
    ws.append(["Tuần cần đăng ký:"])
    ws.append([None, None, *WEEK])
    for first in (21, 28):
        ws.append([None, "Ca", *(datetime(2026, 12, first) + timedelta(days=i) for i in range(7)), None, None, "----", "Ngày thường"])
        if first == 21:
            ws.append([None, "Âm lịch", "13/11", "14/11", "15/11", "16/11"])
        for name, hours, who in zip(("Sáng", "Chiều", "Tối"), ("7h-12h", "12h-18h", "18h-24h"), thu):
            ws.append([name, hours, "D", "D", "D", who if first == 21 else None] if first == 21 else [name, hours])
    dm = wb.create_sheet("DanhMuc")
    dm.append(["Tên trên lịch", "Họ và tên", "Team", "ID"])
    dm.append(["A", "Nguyễn Văn A", "CSA", "ANV"])
    dm.append(["B", "Trần B", "CSA", "BT"])
    wb.save(path)


class Handler(BaseHTTPRequestHandler):
    got: list = []
    status = 202

    def do_POST(self):
        Handler.got.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        self.send_response(Handler.status)
        self.end_headers()

    def log_message(self, *a):
        pass


class ReadTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.xlsx = Path(tmp.name) / "lich.xlsx"

    def test_doc_khoi_tuan(self):
        make_book(self.xlsx)
        got = dr.read_schedule(self.xlsx, "DangKy")
        self.assertEqual(got.days[THU], [dr.Shift("Ca 1 sáng (7h-12h)", ("A",)), dr.Shift("Ca 2 chiều (13h30-18h)", ("B", "C")), dr.Shift("Ca 3 tối (18h-24h)", ())])
        self.assertEqual([s.people for s in got.days[date(2027, 1, 3)]], [(), (), ()])
        self.assertEqual(len(got.days), 14)
        self.assertEqual(got.ids, {"A": "ANV", "B": "BT"})

    def test_doi_bo_cuc_thi_bao_loi(self):
        make_book(self.xlsx)
        with self.assertRaisesRegex(dr.DutyError, "không có sheet 'Khác'"):
            dr.read_schedule(self.xlsx, "Khác")
        with self.assertRaisesRegex(dr.DutyError, "đổi bố cục"):
            dr.read_schedule(self.xlsx, "DanhMuc")

    def test_file_hong(self):
        self.xlsx.write_text("<html>đăng nhập</html>")
        with self.assertRaisesRegex(dr.DutyError, "không mở được"):
            dr.read_schedule(self.xlsx, "DangKy")


class PeopleTest(unittest.TestCase):
    def test_khop_ten(self):
        p = dr.People({"Nguyễn Văn Đức": "duc@x", "Hòa": "hoa1@x", "Hoa": "hoa2@x"})
        self.assertEqual(p.email("nguyen van duc"), "duc@x")
        self.assertEqual(p.email("Hòa"), "hoa1@x")
        self.assertEqual(p.email("Hoá"), "")  # hai người cùng tên không dấu: không đoán


class RemindTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        Handler.got, Handler.status = [], 202
        srv = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        people = self.tmp / "people.json"
        people.write_text(json.dumps({"B": "khac@x.vn"}), encoding="utf-8")
        self.remote = self.tmp / "remote.xlsx"
        fake = self.tmp / "rclone"
        fake.write_text('#!/bin/sh\n[ -f "$2" ] || { echo "directory not found" >&2; exit 3; }\ncp "$2" "$3"\n')
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
        env = {"HOME": str(self.tmp), "PATH": os.environ["PATH"], "CSA_RCLONE": str(fake), "DUTY_RCLONE_PATH": str(self.remote),
               "DUTY_TEAMS_WEBHOOK_URL": base + "/duty", "TEAMS_WEBHOOK_URL": base + "/alert", "DUTY_PEOPLE": str(people),
               "DUTY_EMAIL_DOMAIN": "x.vn"}
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        make_book(self.remote)

    def run_cmd(self, *args, today=THU):
        self.out = io.StringIO()
        with contextlib.redirect_stdout(self.out), contextlib.redirect_stderr(self.out):
            return dr.main(list(args), today=today)

    def paths(self):
        return [p for p, _ in Handler.got]

    def test_gui_mot_lan_va_tag(self):
        for _ in range(2):
            self.assertEqual(self.run_cmd("remind", "--when", "today"), 0)
        self.assertEqual(self.paths(), ["/duty"])
        card = Handler.got[0][1]["attachments"][0]["content"]
        self.assertIn("hôm nay, thứ Năm 24/12/2026", card["body"][0]["text"])
        self.assertEqual([b["text"] for b in card["body"][1:]],
                         ["Ca 1 sáng (7h-12h): <at>A</at>", "Ca 2 chiều (13h30-18h): <at>B</at>, C", "Ca 3 tối (18h-24h): chưa có người trực"])
        # A lấy ID từ DanhMuc, B lấy từ file người (ưu tiên hơn), C không có email nên không tag
        self.assertEqual([(e["text"], e["mentioned"]["id"]) for e in card["msteams"]["entities"]],
                         [("<at>A</at>", "ANV@x.vn"), ("<at>B</at>", "khac@x.vn")])

    def test_nhac_truoc_mot_ngay(self):
        self.assertEqual(self.run_cmd("remind", "--when", "tomorrow", today=date(2026, 12, 23)), 0)
        self.assertIn("ngày mai, thứ Năm 24/12", Handler.got[0][1]["attachments"][0]["content"]["body"][0]["text"])

    def test_dry_run_va_check_khong_gui(self):
        self.assertEqual(self.run_cmd("remind", "--when", "today", "--dry-run"), 0)
        self.assertEqual(self.run_cmd("check"), 0)
        self.assertIn("C -> CHƯA CÓ EMAIL", self.out.getvalue())
        self.remote.unlink()
        self.assertEqual(self.run_cmd("check"), 0)  # dùng bản lưu, vẫn không cảnh báo ra Teams
        self.assertEqual(Handler.got, [])

    def test_gui_loi_thi_ma_1_va_lan_sau_gui_lai(self):
        Handler.status = 500
        self.assertEqual(self.run_cmd("remind", "--when", "today"), 1)
        Handler.status = 202
        self.assertEqual(self.run_cmd("remind", "--when", "today"), 0)
        self.assertEqual(self.paths(), ["/duty", "/alert", "/duty"])

    def test_tai_loi_thi_dung_ban_luu(self):
        self.run_cmd("check")
        self.remote.write_text("hỏng")
        self.assertEqual(self.run_cmd("remind", "--when", "today"), 0)
        self.assertEqual(self.paths(), ["/alert", "/duty"])
        self.assertIn("lịch lưu lúc", json.dumps(Handler.got[1][1], ensure_ascii=False))

    def test_tai_loi_chua_co_ban_luu(self):
        self.remote.unlink()
        self.assertEqual(self.run_cmd("remind", "--when", "today"), 1)
        self.assertEqual(self.paths(), ["/alert"])

    def test_ngay_khong_co_trong_file(self):
        self.assertEqual(self.run_cmd("remind", "--when", "today", today=date(2027, 3, 1)), 1)
        self.assertEqual(self.paths(), ["/alert"])


if __name__ == "__main__":
    unittest.main()
