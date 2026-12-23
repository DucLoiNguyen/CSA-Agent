import base64
import contextlib
import io
import json
import os
import stat
import tempfile
import threading
import unittest
import urllib.parse
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import openpyxl

import duty_reminder as dr
from graph import Graph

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


class FakeMicrosoft(BaseHTTPRequestHandler):
    """Giả login.microsoftonline.com, Graph và máy chủ tải file. `sent` ghi (email, nội dung)."""
    xlsx: Path
    sent: list = []
    alerts: list = []
    mails: list = []
    broken: set = set()      # email gửi lỗi
    pending = 0              # số lần báo authorization_pending
    expired = False
    download_auth: list = []

    def reply(self, status, body):
        self.send_response(status)
        self.end_headers()
        self.wfile.write(body if isinstance(body, bytes) else json.dumps(body).encode())

    def do_GET(self):
        cls = FakeMicrosoft
        if self.path == "/download":
            cls.download_auth.append(self.headers.get("Authorization"))
            return self.reply(200, cls.xlsx.read_bytes()) if cls.xlsx.exists() else self.reply(404, {})
        if self.headers.get("Authorization") != "Bearer AT":
            return self.reply(401, {"error": {"code": "InvalidAuthenticationToken", "message": "x"}})
        if self.path.startswith("/me"):
            return self.reply(200, {"id": "ME", "userPrincipalName": "Sender@x.vn", "mail": None})
        share = self.path.split("/")[2]
        url = base64.urlsafe_b64decode(share[2:] + "=" * (-len(share[2:]) % 4)).decode()
        if url != "https://sp/Doc.aspx?a=1&b=2":
            return self.reply(404, {"error": {"code": "itemNotFound", "message": url}})
        self.reply(200, {"@microsoft.graph.downloadUrl": f"http://{self.headers['Host']}/download"})

    def do_POST(self):
        cls = FakeMicrosoft
        raw = self.rfile.read(int(self.headers["Content-Length"])).decode()
        if self.path == "/alert":
            cls.alerts.append(raw)
            return self.reply(202, {})
        if self.path == "/T/oauth2/v2.0/devicecode":
            return self.reply(200, {"device_code": "DC", "user_code": "ABC", "verification_uri": "https://ms/device", "interval": 1, "expires_in": 900})
        if self.path == "/T/oauth2/v2.0/token":
            form = dict(urllib.parse.parse_qsl(raw))
            if cls.pending:
                cls.pending -= 1
                return self.reply(400, {"error": "authorization_pending"})
            if cls.expired:
                return self.reply(400, {"error": "invalid_grant"})
            ok = form.get("device_code") == "DC" or form.get("refresh_token") == "RT"
            return self.reply(200, {"access_token": "AT", "refresh_token": "RT"}) if ok else self.reply(400, {"error": "bad"})
        body = json.loads(raw)
        if self.path == "/me/sendMail":
            msg = body["message"]
            cls.mails.append((msg["toRecipients"][0]["emailAddress"]["address"], msg["subject"], msg["body"]["content"]))
            return self.reply(202, b"")
        if self.path == "/chats":
            users = [m["user@odata.bind"].split("'")[1] for m in body["members"]]
            assert users[0] == "ME"
            return self.reply(201, {"id": f"19:{users[1]}"})
        email = self.path.split("/")[2].removeprefix("19:")
        if email in cls.broken:
            return self.reply(403, {"error": {"code": "Forbidden", "message": "không được"}})
        cls.sent.append((email, body["body"]["content"]))
        self.reply(201, {})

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
        self.assertEqual(got.days[THU], [dr.Shift("Sáng (7h-12h)", ("A",)), dr.Shift("Chiều (12h-18h)", ("B", "C")), dr.Shift("Tối (18h-24h)", ())])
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
        self.ms = ms = FakeMicrosoft
        ms.xlsx = self.tmp / "remote.xlsx"
        ms.sent, ms.alerts, ms.mails, ms.broken, ms.pending, ms.expired, ms.download_auth = [], [], [], set(), 0, False, []
        srv = HTTPServer(("127.0.0.1", 0), ms)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        self.token = self.tmp / "token.json"
        self.token.write_text('{"refresh_token": "RT"}')
        people = self.tmp / "people.json"
        people.write_text(json.dumps({"B": "khac@x.vn"}), encoding="utf-8")
        env = {"HOME": str(self.tmp), "PATH": os.environ["PATH"], "CSA_LOGIN_URL": base, "CSA_GRAPH_URL": base,
               "TEAMS_WEBHOOK_URL": base + "/alert", "DUTY_CLIENT_ID": "C", "DUTY_TENANT_ID": "T", "DUTY_TOKEN_FILE": str(self.token),
               "DUTY_FILE_URL": "https://sp/Doc.aspx?a=1&amp;b=2", "DUTY_PEOPLE": str(people), "DUTY_EMAIL_DOMAIN": "x.vn"}
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        make_book(ms.xlsx, thu=("A", "B, A", "B"))

    def run_cmd(self, *args, today=THU):
        self.out = io.StringIO()
        with contextlib.redirect_stdout(self.out), contextlib.redirect_stderr(self.out):
            return dr.main(list(args), today=today)

    def to(self):
        return [e for e, _ in self.ms.sent]

    def test_nhan_rieng_moi_nguoi_mot_tin_mot_lan(self):
        for _ in range(2):
            self.assertEqual(self.run_cmd("remind", "--when", "today"), 0)
        self.assertEqual(self.to(), ["ANV@x.vn", "khac@x.vn"])
        self.assertEqual(self.ms.sent[0][1], "<p><b>Hôm nay bạn có ca trực, thứ Năm 24/12/2026</b></p>"
                                             "<ul><li>Sáng (7h-12h)</li><li>Chiều (12h-18h)</li></ul>")
        self.assertIn("<li>Chiều (12h-18h)</li><li>Tối (18h-24h)</li>", self.ms.sent[1][1])
        self.assertEqual(self.ms.alerts, [])
        self.assertEqual(set(self.ms.download_auth), {None})  # không gửi token cho máy chủ tải file

    def test_nhac_truoc_mot_ngay(self):
        self.assertEqual(self.run_cmd("remind", "--when", "tomorrow", today=date(2026, 12, 23)), 0)
        self.assertIn("ngày mai bạn có ca trực, thứ Năm 24/12", self.ms.sent[0][1])

    def test_nguoi_gui_nhan_email_ca_trong_va_thieu_email_thi_canh_bao(self):
        make_book(self.ms.xlsx, thu=("Sender", "C", None))
        (self.tmp / "people.json").write_text(json.dumps({"Sender": "sender@x.vn"}))
        self.assertEqual(self.run_cmd("remind", "--when", "today"), 0)
        self.assertEqual(self.to(), [])
        self.assertEqual([m[:2] for m in self.ms.mails], [("Sender@x.vn", "Nhắc ca trực thứ Năm 24/12/2026")])
        self.assertIn("<li>Sáng (7h-12h)</li>", self.ms.mails[0][2])
        for text in ("chưa có người trực: Tối", "chưa có email của C"):
            self.assertIn(text, self.out.getvalue())
        self.assertEqual(len(self.ms.alerts), 1)

    def test_mot_nguoi_loi_thi_lan_sau_chi_gui_nguoi_do(self):
        self.ms.broken = {"ANV@x.vn"}
        self.assertEqual(self.run_cmd("remind", "--when", "today"), 1)
        self.assertEqual(self.to(), ["khac@x.vn"])
        self.ms.broken = set()
        self.assertEqual(self.run_cmd("remind", "--when", "today"), 0)
        self.assertEqual(self.to(), ["khac@x.vn", "ANV@x.vn"])

    def test_check_va_dry_run_khong_gui(self):
        self.assertEqual(self.run_cmd("remind", "--when", "today", "--dry-run"), 0)
        self.assertIn("[dry-run] ANV@x.vn", self.out.getvalue())
        self.ms.xlsx.unlink()
        self.assertEqual(self.run_cmd("check"), 0)  # dùng bản lưu, vẫn không cảnh báo ra ngoài
        self.assertIn("lịch lưu lúc", self.out.getvalue())
        self.assertEqual((self.ms.sent, self.ms.alerts), ([], []))

    def test_tai_loi_thi_dung_ban_luu(self):
        self.run_cmd("check")
        self.ms.xlsx.write_text("hỏng")
        self.assertEqual(self.run_cmd("remind", "--when", "today"), 0)
        self.assertIn("lịch lưu lúc", self.ms.sent[0][1])
        self.assertEqual(len(self.ms.alerts), 1)

    def test_loi_khong_co_gi_de_gui(self):
        self.assertEqual(self.run_cmd("remind", "--when", "today", today=date(2027, 3, 1)), 1)
        self.assertIn("không có ngày", self.out.getvalue())
        self.ms.expired = True
        self.assertEqual(self.run_cmd("test", "--to", "a@x.vn"), 1)
        self.assertIn("đã hết hạn: chạy lại", self.out.getvalue())
        self.token.unlink()
        self.assertEqual(self.run_cmd("test", "--to", "a@x.vn"), 1)
        self.assertIn("chưa đăng nhập", self.out.getvalue())

    def test_dang_nhap(self):
        self.token.unlink()
        self.ms.pending = 2
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(Graph().login(sleep=lambda s: None), "Sender@x.vn")
        self.assertIn("nhập mã ABC", out.getvalue())
        self.assertEqual(stat.S_IMODE(self.token.stat().st_mode), 0o600)
        self.assertEqual(json.loads(self.token.read_text()), {"refresh_token": "RT"})
        self.assertEqual(self.run_cmd("test", "--to", "a@x.vn"), 0)
        self.assertEqual(self.to(), ["a@x.vn"])


if __name__ == "__main__":
    unittest.main()
