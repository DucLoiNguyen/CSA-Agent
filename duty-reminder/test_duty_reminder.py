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
from datetime import date, datetime, time, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import openpyxl

import duty_reminder as dr
from graph import Graph, GraphError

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
    wb.create_sheet("Trống")
    wb.save(path)


class FakeMicrosoft(BaseHTTPRequestHandler):
    """Giả login.microsoftonline.com, Graph, máy chủ tải file và webhook. `sent` ghi (tên, các dòng trong thẻ)."""
    xlsx: Path
    sent: list = []
    alerts: list = []
    broken: set = set()      # tên có webhook gửi lỗi
    pending = 0              # số lần báo authorization_pending
    expired = False
    download_auth: list = []
    modified = ""
    scopes: list = []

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
        if self.path.startswith("/me?"):
            return self.reply(200, {"userPrincipalName": "Reader@x.vn"})
        if self.path == "/me/drive/root:/L%E1%BB%8Bch/a%20b.xlsx":
            return self.reply(200, {"@microsoft.graph.downloadUrl": f"http://{self.headers['Host']}/download", "lastModifiedDateTime": cls.modified})
        share = self.path.split("/")[2]
        url = base64.urlsafe_b64decode(share[2:] + "=" * (-len(share[2:]) % 4)).decode()
        if url != "https://sp/Doc.aspx?a=1&b=2":
            return self.reply(404, {"error": {"code": "itemNotFound", "message": url}})
        if not self.path.endswith("/driveItem/content"):  # lấy thông tin link đòi quyền ghi
            return self.reply(403, {"error": {"code": "accessDenied", "message": "Access denied"}})
        self.send_response(302)
        self.send_header("Location", f"http://{self.headers['Host']}/download")
        self.end_headers()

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
            cls.scopes.append(form.get("scope"))
            if cls.pending:
                cls.pending -= 1
                return self.reply(400, {"error": "authorization_pending"})
            if cls.expired:
                return self.reply(400, {"error": "invalid_grant"})
            ok = form.get("device_code") == "DC" or form.get("refresh_token") == "RT"
            return self.reply(200, {"access_token": "AT", "refresh_token": "RT", "scope": "Files.Read.All User.Read"}) if ok else self.reply(400, {"error": "bad"})
        name = self.path.removeprefix("/hook/")
        if name in cls.broken:
            return self.reply(500, {})
        card = json.loads(raw)["attachments"][0]["content"]
        cls.sent.append((name, [b["text"] for b in card["body"]]))
        self.reply(202, {})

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

    def test_doi_bo_cuc_thi_bao_loi(self):
        make_book(self.xlsx)
        with self.assertRaisesRegex(dr.DutyError, "không có sheet 'Khác'"):
            dr.read_schedule(self.xlsx, "Khác")
        with self.assertRaisesRegex(dr.DutyError, "đổi bố cục"):
            dr.read_schedule(self.xlsx, "Trống")

    def test_file_hong(self):
        self.xlsx.write_text("<html>đăng nhập</html>")
        with self.assertRaisesRegex(dr.DutyError, "không mở được"):
            dr.read_schedule(self.xlsx, "DangKy")


class SpanTest(unittest.TestCase):
    def test_gio_ca(self):
        def span(label):
            return [f"{x:%d %H:%M}" for x in dr.Shift(label, ()).span(THU)]
        self.assertEqual(span("Chiều (13h30-18h)"), ["24 13:30", "24 18:00"])
        self.assertEqual(span("Tối (18h-24h)"), ["24 18:00", "25 00:00"])
        self.assertEqual(span("Đêm (22:00 - 6:00)"), ["24 22:00", "25 06:00"])
        with self.assertRaisesRegex(dr.DutyError, "không ghi giờ"):
            span("Sáng")

    def test_ca_bat_dau_luc_0h_nhac_tu_hom_truoc(self):
        book = dr.Schedule({THU: [dr.Shift("Đêm (0h-7h)", ("A",))], THU + timedelta(days=1): [dr.Shift("Đêm (0h-7h)", ("B",))]})
        due = dr.due_shifts(book, datetime(2026, 12, 24, 23, 45, tzinfo=dr.tz()))
        self.assertEqual([(d.day, s.people, on) for d, s, on in due], [(25, ("B",), False)])


class WebhooksTest(unittest.TestCase):
    def test_khop_ten(self):
        w = dr.Webhooks({"Đức": "u1", "Hòa": "u2", "Hoa": "u3", "Hoàng TT": "u4", "Trống": ""})
        self.assertEqual(w.url("duc"), "u1")
        self.assertEqual(w.url("Hòa"), "u2")
        self.assertEqual(w.url("Hoá"), "")  # hai người cùng tên không dấu: không đoán
        self.assertEqual(w.url("Hoàng LQ"), "")
        self.assertEqual(w.url("Trống"), "")


class RemindTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.ms = ms = FakeMicrosoft
        ms.xlsx = self.tmp / "remote.xlsx"
        ms.sent, ms.alerts, ms.broken, ms.pending, ms.expired, ms.download_auth = [], [], set(), 0, False, []
        srv = HTTPServer(("127.0.0.1", 0), ms)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        self.token = self.tmp / "token.json"
        self.token.write_text('{"refresh_token": "RT"}')
        self.hooks = self.tmp / "hooks.json"
        self.hooks.write_text(json.dumps({"A": base + "/hook/A", "B": base + "/hook/B"}))
        env = {"HOME": str(self.tmp), "PATH": os.environ["PATH"], "CSA_LOGIN_URL": base, "CSA_GRAPH_URL": base,
               "TEAMS_WEBHOOK_URL": base + "/alert", "DUTY_CLIENT_ID": "C", "DUTY_TENANT_ID": "T", "DUTY_TOKEN_FILE": str(self.token),
               "DUTY_FILE_URL": "https://sp/Doc.aspx?a=1&amp;b=2", "DUTY_WEBHOOKS": str(self.hooks)}
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        make_book(ms.xlsx, thu=("A", "B, A", "B"))

    def run_cmd(self, *args, today=THU, at="06:45"):
        self.out = io.StringIO()
        now = datetime.combine(today, time.fromisoformat(at), dr.tz())
        with contextlib.redirect_stdout(self.out), contextlib.redirect_stderr(self.out):
            return dr.main(list(args), now=now)

    def to(self):
        return [e for e, _ in self.ms.sent]

    def test_moi_ca_nhac_truoc_15_phut_mot_lan(self):
        got = {}
        for minute in range(0, 24 * 60, 15):  # như timer chạy cả ngày
            at = f"{minute // 60:02}:{minute % 60:02}"
            self.assertEqual(self.run_cmd("remind", at=at), 0)
            if self.ms.sent:
                got[at] = self.ms.sent[:]
                self.ms.sent.clear()
        title, day = "Sắp đến ca trực của bạn", "thứ Năm 24/12/2026"
        self.assertEqual(got, {
            "06:45": [("A", [title, f"Sáng (7h-12h), {day}"])],
            "11:45": [("B", [title, f"Chiều (12h-18h), {day}"]), ("A", [title, f"Chiều (12h-18h), {day}"])],
            "17:45": [("B", [title, f"Tối (18h-24h), {day}"])],
        })
        self.assertEqual(self.ms.alerts, [])
        self.assertEqual(set(self.ms.download_auth), {None})  # không gửi token cho máy chủ tải file

    def test_nguoi_phan_lich_duoc_bao_moi_ca(self):
        os.environ["DUTY_SUMMARY_TO"] = "B"
        for at in ("06:45", "07:00", "18:00"):
            self.assertEqual(self.run_cmd("remind", at=at), 0)
        self.assertEqual(self.to(), ["A", "B", "B"])  # ca Tối chính B trực: chỉ một tin
        self.assertEqual(self.ms.sent[1][1], ["Sắp đến ca Sáng (7h-12h), thứ Năm 24/12/2026", "Người trực: A"])

    def test_ca_trong_thi_bao_nguoi_phan_lich_roi_nhac_khi_da_dien(self):
        os.environ.update(DUTY_SUMMARY_TO="B", DUTY_UNASSIGNED_TO="B, A")
        make_book(self.ms.xlsx, thu=(None, None, None))
        for at in ("06:45", "07:00"):
            self.assertEqual(self.run_cmd("remind", at=at), 0)
        want = ["Lịch trực chưa được phân công", "Sáng (7h-12h), thứ Năm 24/12/2026"]
        self.assertEqual(self.ms.sent, [("B", want), ("A", want)])
        make_book(self.ms.xlsx, thu=("A", None, None))
        self.ms.sent.clear()
        self.assertEqual(self.run_cmd("remind", at="07:15"), 0)
        self.assertEqual([(n, x[0]) for n, x in self.ms.sent], [("A", "Ca trực của bạn đã bắt đầu"), ("B", "Đang trong ca Sáng (7h-12h), thứ Năm 24/12/2026")])
        self.assertEqual(self.ms.alerts, [])

    def test_file_chua_co_ngay_thi_coi_nhu_ca_trong(self):
        os.environ["DUTY_UNASSIGNED_TO"] = "A"
        for at in ("00:00", "06:45", "11:45", "17:45"):
            self.assertEqual(self.run_cmd("remind", today=date(2027, 3, 1), at=at), 0)
        self.assertEqual([x[1] for _, x in self.ms.sent], [f"{s}, thứ Hai 01/03/2027" for s in ("Sáng (7h-12h)", "Chiều (12h-18h)", "Tối (18h-24h)")])

    def test_ca_trong_va_thieu_webhook_thi_canh_bao(self):
        make_book(self.ms.xlsx, thu=("C", None, "A"))
        self.assertEqual(self.run_cmd("remind"), 0)
        self.assertIn("C chưa có webhook", self.out.getvalue())
        self.assertEqual(self.run_cmd("remind", at="12:00"), 0)
        self.assertIn("chưa có người trực: Chiều", self.out.getvalue())
        self.assertEqual((self.to(), len(self.ms.alerts)), ([], 2))

    def test_mot_nguoi_loi_thi_lan_sau_chi_gui_nguoi_do(self):
        self.ms.broken = {"B"}
        self.assertEqual(self.run_cmd("remind", at="12:00"), 1)
        self.assertEqual(self.to(), ["A"])
        self.ms.broken = set()
        self.assertEqual(self.run_cmd("remind", at="12:05"), 0)
        self.assertEqual(self.to(), ["A", "B"])

    def test_bat_tat(self):
        self.assertEqual(self.run_cmd("status"), 0)
        self.assertIn("BẬT", self.out.getvalue())
        self.assertEqual(self.run_cmd("off", at="06:00"), 0)
        self.run_cmd("off", at="06:30")  # tắt lần nữa vẫn giữ giờ tắt đầu tiên
        self.assertIn("TẮT từ 06:00 24/12/2026", self.out.getvalue())
        self.ms.xlsx.unlink()  # đang tắt thì không đọc file nên cũng không cảnh báo
        self.assertEqual(self.run_cmd("remind"), 0)
        self.assertEqual((self.ms.sent, self.ms.alerts), ([], []))
        make_book(self.ms.xlsx)
        self.run_cmd("remind", "--dry-run")
        self.assertIn("[dry-run] A", self.out.getvalue())
        self.run_cmd("on")
        self.assertEqual(self.run_cmd("remind"), 0)
        self.assertEqual(self.to(), ["A"])

    def test_bat_tat_tung_nguoi(self):
        self.run_cmd("off", "a")
        self.assertIn("lịch trực: BẬT.\n  A: TẮT\n  B: bật", self.out.getvalue())
        self.assertEqual(self.run_cmd("remind", at="12:00"), 0)
        self.assertEqual(self.to(), ["B"])
        self.run_cmd("remind", "--dry-run", "--at", "11:45")
        self.assertIn("[dry-run] A (đang tắt", self.out.getvalue())
        self.run_cmd("on", "A")  # bật lại giữa ca thì được nhắc
        self.assertEqual(self.run_cmd("remind", at="12:15"), 0)
        self.assertEqual(self.to(), ["B", "A"])

    def test_tat_chung_giu_bat_mot_nguoi(self):
        make_book(self.ms.xlsx, thu=("A", "B, A", "C"))
        self.run_cmd("off")
        self.run_cmd("on", "A,", "b")
        self.assertIn("A: bật\n  B: bật", self.out.getvalue())
        self.run_cmd("off", "B")
        self.assertEqual(self.run_cmd("remind", at="12:00"), 0)
        self.assertEqual(self.run_cmd("remind", at="18:00"), 0)
        self.assertEqual((self.to(), self.ms.alerts), (["A"], []))  # C thiếu webhook cũng không cảnh báo
        self.run_cmd("on")  # bật chung bỏ các thiết lập riêng
        self.assertIn("BẬT.\n  A: bật\n  B: bật", self.out.getvalue())
        self.assertEqual(self.run_cmd("off", "Z"), 1)
        self.assertIn("các tên đang có: A, B", self.out.getvalue())

    def test_check_va_dry_run_khong_gui(self):
        self.assertEqual(self.run_cmd("remind", "--dry-run", "--at", "11:45", at="00:10"), 0)
        self.assertIn("[dry-run] A: Sắp đến ca trực của bạn: Chiều", self.out.getvalue())
        self.assertNotIn("Sáng", self.out.getvalue())
        self.ms.xlsx.unlink()
        self.assertEqual(self.run_cmd("check"), 0)  # dùng bản lưu, vẫn không cảnh báo ra ngoài
        self.assertIn("lịch lưu lúc", self.out.getvalue())
        self.assertIn("A -> có webhook", self.out.getvalue())
        self.assertIn("D -> CHƯA CÓ WEBHOOK", self.out.getvalue() + self.check_from(21))
        self.assertEqual((self.ms.sent, self.ms.alerts), ([], []))

    def check_from(self, day):
        self.run_cmd("check", today=date(2026, 12, day))
        return self.out.getvalue()

    def test_tai_loi_thi_dung_ban_luu(self):
        self.run_cmd("check")
        self.ms.xlsx.write_text("hỏng")
        self.assertEqual(self.run_cmd("remind"), 0)
        self.assertIn("lịch lưu lúc", self.ms.sent[0][1][-1])
        self.assertEqual(len(self.ms.alerts), 1)

    def test_doc_ban_sao_onedrive_va_bao_khi_cu(self):
        os.environ["DUTY_ONEDRIVE_PATH"] = "/Lịch/a b.xlsx"
        self.ms.modified = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(self.run_cmd("remind"), 0)
        self.assertEqual((self.to(), self.ms.alerts), (["A"], []))
        self.ms.modified = "2020-01-01T00:00:00Z"
        self.assertEqual(self.run_cmd("remind", at="11:45"), 0)
        self.assertEqual(len(self.ms.alerts), 1)
        self.assertIn("flow chép file có thể đã dừng", self.out.getvalue())

    def test_loi_cau_hinh(self):
        self.assertEqual(self.run_cmd("check"), 0)
        (self.tmp / ".local/state/csa-duty/lich-truc.xlsx").unlink()  # không còn bản lưu để dùng tạm
        self.ms.expired = True
        self.assertEqual(self.run_cmd("check"), 1)
        self.assertIn("chạy lại", self.out.getvalue())
        self.token.unlink()
        self.assertEqual(self.run_cmd("check"), 1)
        self.assertIn("chưa đăng nhập", self.out.getvalue())
        self.hooks.write_text('{"A": "bi-mat"}')
        self.assertEqual(self.run_cmd("test", "--to", "A"), 1)
        self.assertIn("không phải https:// của: A", self.out.getvalue())
        self.assertNotIn("bi-mat", self.out.getvalue())

    def test_dang_nhap(self):
        self.token.unlink()
        self.ms.pending = 2
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(Graph().login(sleep=lambda s: None), "Reader@x.vn")
        self.assertIn("nhập mã ABC", out.getvalue())
        self.assertEqual(stat.S_IMODE(self.token.stat().st_mode), 0o600)
        self.assertEqual(json.loads(self.token.read_text()), {"refresh_token": "RT"})

    def test_chon_quyen_doc_file(self):
        self.ms.scopes = []
        self.run_cmd("check")
        os.environ["DUTY_FILE_SCOPE"] = "Files.Read.All"
        self.run_cmd("check")
        self.assertEqual(self.ms.scopes, ["User.Read Files.ReadWrite offline_access", "User.Read Files.Read.All offline_access"])
        os.environ["DUTY_FILE_SCOPE"] = "Mail.Read"
        with self.assertRaisesRegex(GraphError, "DUTY_FILE_SCOPE"):
            Graph()

    def test_gui_thu(self):
        self.assertEqual(self.run_cmd("test", "--to", "a"), 0)
        self.assertEqual(self.to(), ["A"])
        self.assertEqual(self.run_cmd("test", "--to", "Z"), 1)
        self.assertEqual(self.run_cmd("test", "--to", "A", "--when", "today"), 0)
        self.assertEqual(self.ms.sent[1][1][:2], ["Tin thử: lịch trực hôm nay, thứ Năm 24/12/2026", "Sáng (7h-12h): A"])


if __name__ == "__main__":
    unittest.main()
