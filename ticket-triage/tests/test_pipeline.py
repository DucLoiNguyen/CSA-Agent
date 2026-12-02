import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from ticket_triage.cli import main
from ticket_triage.cursor import CursorStore
from ticket_triage.errors import LedgerError, LlmError
from ticket_triage.ledger import TicketLedger
from ticket_triage.models import TicketDraft
from ticket_triage.pipeline import process_group

FIXTURE = Path(__file__).parent / "fixtures" / "messages.jsonl"


def draft(anchor="m1", sources=("m1",), title="T"):
    return TicketDraft(title, "other", anchor, tuple(sources))


class FakeClient:
    def __init__(self, *tickets, error=None):
        self.tickets, self.error, self.calls = tickets, error, 0

    def complete(self, system, user):
        self.calls += 1
        if self.error:
            raise self.error
        return json.dumps({"tickets": list(self.tickets)}, ensure_ascii=False)


T1 = {"title": "Tạo TK", "request_type": "create_account", "anchor_message_id": "m1", "source_message_ids": ["m1", "m3"]}
T2 = {"title": "Quên mật khẩu", "request_type": "reset_password", "anchor_message_id": "m4", "source_message_ids": ["m4"]}


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ledger = TicketLedger(Path(self._tmp.name) / "ledger.jsonl")

    def test_key_tang_dan(self):
        self.assertEqual(self.ledger.add("g", draft("a", ("a",))).ticket["key"], "T-00001")
        self.assertEqual(self.ledger.add("g", draft("b", ("b",))).ticket["key"], "T-00002")

    def test_chong_trung_theo_tin_neo(self):
        self.ledger.add("g", draft("a", ("a",)))
        res = self.ledger.add("g", draft("a", ("a",), title="khác tiêu đề"))
        self.assertEqual((res.ticket, res.duplicate_of), (None, "T-00001"))
        self.assertEqual(len(self.ledger.tickets()), 1)

    def test_chong_trung_khi_tin_nguon_giao_nhau(self):
        self.ledger.add("g", draft("a", ("a", "x")))
        self.assertEqual(self.ledger.add("g", draft("b", ("b", "x"))).duplicate_of, "T-00001")

    def test_khac_nhom_khong_coi_la_trung(self):
        self.ledger.add("g1", draft("a", ("a",)))
        self.assertIsNotNone(self.ledger.add("g2", draft("a", ("a",))).ticket)

    def test_dong_sau_de_dong_truoc(self):
        self.ledger.add("g", draft("a", ("a",)))
        self.ledger._append({"key": "T-00001", "status": "resolved"})
        self.assertEqual(self.ledger.tickets()[0]["status"], "resolved")
        self.assertEqual(self.ledger.tickets()[0]["title"], "T")

    def test_so_hong_bao_loi(self):
        self.ledger.path.write_text("{hong\n", encoding="utf-8")
        with self.assertRaises(LedgerError):
            self.ledger.tickets()


class ProcessGroupTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.hist = self.dir / "g.jsonl"
        shutil.copy(FIXTURE, self.hist)
        self.cursor = self.dir / "c" / "g.json"
        self.ledger = TicketLedger(self.dir / "ledger.jsonl")

    def run_group(self, client, **kw):
        return process_group("g", self.hist, self.cursor, self.ledger, client, **kw)

    def test_ghi_so_roi_doi_cursor(self):
        res = self.run_group(FakeClient(T1, T2))
        self.assertEqual((res.created, res.advanced_to), (["T-00001", "T-00002"], 4))
        self.assertEqual(CursorStore(self.cursor).get(), 4)

    def test_chay_lai_khong_con_tin_thi_khong_goi_model(self):
        self.run_group(FakeClient(T1))
        client = FakeClient(T1)
        self.assertIsNone(self.run_group(client).advanced_to)
        self.assertEqual(client.calls, 0)

    def test_loi_model_khong_doi_cursor_va_khong_ghi_so(self):
        with self.assertRaises(LlmError):
            self.run_group(FakeClient(error=LlmError("503")))
        self.assertFalse(self.cursor.exists())
        self.assertEqual(self.ledger.tickets(), [])

    def test_dry_run_khong_ghi_gi(self):
        res = self.run_group(FakeClient(T1), dry_run=True)
        self.assertEqual((res.advanced_to, self.ledger.tickets()), (None, []))
        self.assertFalse(self.cursor.exists())

    def test_xu_ly_lai_cung_cua_so_khong_tao_ticket_lap(self):
        self.run_group(FakeClient(T1, T2))
        self.cursor.unlink()            # giả lập máy tắt trước khi kịp dời cursor
        res = self.run_group(FakeClient(T1, T2))
        self.assertEqual((res.created, len(res.duplicates)), ([], 2))
        self.assertEqual(len(self.ledger.tickets()), 2)

    def test_gioi_han_cua_so_dung_giua_chung(self):
        res = self.run_group(FakeClient(), limit=2)
        self.assertEqual(res.advanced_to, 2)

    def test_cli_run_va_tickets(self):
        hist_dir = self.dir / "h"
        hist_dir.mkdir()
        shutil.copy(FIXTURE, hist_dir / "g.jsonl")
        base = ["--history-dir", str(hist_dir), "--cursor-dir", str(self.dir / "cur"), "--ledger", str(self.dir / "l.jsonl")]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(base + ["run"], client=FakeClient(T1, T2)), 0)
            self.assertEqual(main(base + ["run"], client=FakeClient(T1, T2)), 0)   # lần 2: hết tin
            main(base + ["tickets"])
        text = out.getvalue()
        self.assertIn("tạo=2", text)
        self.assertEqual(text.count("T-0000"), 2 + 2)   # 2 ở dòng run, 2 ở dòng liệt kê (lần chạy lại không in gì)
        self.assertIn("Quên mật khẩu", text)


if __name__ == "__main__":
    unittest.main()


class GuardTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        d = Path(self._tmp.name)
        shutil.copy(FIXTURE, d / "g.jsonl")
        self.args = ("g", d / "g.jsonl", d / "c.json", TicketLedger(d / "l.jsonl"))

    def test_model_tra_rong_van_co_ticket_can_xem(self):
        res = process_group(*self.args, FakeClient())
        titles = [t["title"] for t in self.args[3].tickets()]
        self.assertTrue(titles and all(t.startswith("[Cần xem]") for t in titles))
        self.assertEqual(res.advanced_to, 4)

    def test_tin_cua_nhan_vien_khong_bi_gan_can_xem(self):
        process_group(*self.args, FakeClient(), staff_ids=frozenset({"u1", "u2", "s1"}))
        self.assertEqual(self.args[3].tickets(), [])

    def test_tin_da_duoc_phu_thi_khong_them(self):
        process_group(*self.args, FakeClient(T1, T2))
        self.assertTrue(all(not t["title"].startswith("[Cần xem]") for t in self.args[3].tickets()))

    def test_loi_json_thu_lai_mot_lan(self):
        class Flaky(FakeClient):
            def complete(self, s, u):
                if self.calls == 0:
                    self.calls += 1
                    return "không phải json"
                return super().complete(s, u)
        c = Flaky(T1)
        process_group(*self.args, c)
        self.assertEqual(c.calls, 2)


class RulesPipelineTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        d = Path(self._tmp.name)
        self.hist, self.ledger = d / "g.jsonl", TicketLedger(d / "l.jsonl")
        self.args = ("g", self.hist, d / "c.json", self.ledger)

    def write(self, *msgs):
        self.hist.write_text("".join(json.dumps(m, ensure_ascii=False) + "\n" for m in msgs), encoding="utf-8")

    def test_file_ds_do_code_tao_khong_can_model(self):
        self.write({"message_id": "f1", "from_id": "u1", "from_name": "K", "text": "Danh sách THPT A.xlsx", "type": "share.file"})
        client = FakeClient()
        process_group(*self.args, client)
        self.assertEqual([t["title"] for t in self.ledger.tickets()], ["[THPT A] Tạo tài khoản: Danh sách THPT A.xlsx"])

    def test_khach_chot_thi_dong_ticket_roi_mo_lai(self):
        base = {"from_id": "u1", "from_name": "K", "type": "chat.text"}
        self.write({**base, "message_id": "a", "text": "Em quên mật khẩu"}, {**base, "message_id": "b", "text": "Đã xong rồi cảm ơn"})
        process_group(*self.args, FakeClient({"title": "MK", "request_type": "reset_password", "anchor_message_id": "a"}))
        self.assertEqual(self.ledger.tickets()[0]["status"], "resolved")
        with open(self.hist, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({**base, "message_id": "c", "text": "Em vẫn lỗi"}) + "\n")
        process_group(*self.args, FakeClient())
        self.assertEqual(self.ledger.tickets()[0]["status"], "open")


class RosterPipelineTest(RulesPipelineTest):
    def test_nhom_noi_bo_khong_tao_ticket_nhung_cursor_di_qua(self):
        from ticket_triage.roster import Roster
        self.write({"message_id": "a", "from_id": "s1", "from_name": "NV", "text": "Tạo tài khoản cho trường X", "type": "chat.text"})
        res = process_group(*self.args, FakeClient(), roster=Roster(internal_groups=frozenset({"g"})))
        self.assertEqual((self.ledger.tickets(), res.skipped, res.advanced_to), ([], "nhóm nội bộ", 1))

    def test_tin_misa_bi_bo_qua(self):
        from ticket_triage.roster import Roster
        self.write({"message_id": "a", "from_id": "m1", "from_name": "Trợ lý Misa", "text": "Quên mật khẩu thì bấm vào đây", "type": "chat.text"})
        process_group(*self.args, FakeClient(), roster=Roster(misa_names=("misa",)))
        self.assertEqual(self.ledger.tickets(), [])

    def test_cho_khach_nhan_xong(self):
        self.write({"message_id": "a", "from_id": "u1", "from_name": "K", "text": "Em quên mật khẩu", "type": "chat.text", "timestamp": 1000.0})
        r = process_group(*self.args, FakeClient(), quiet_seconds=120, now_ts=1030.0)
        self.assertEqual((r.skipped != "", r.advanced_to, self.ledger.tickets()), (True, None, []))
        r = process_group(*self.args, FakeClient(), quiet_seconds=120, now_ts=1200.0)
        self.assertEqual(r.advanced_to, 1)


class AssignPipelineTest(RulesPipelineTest):
    def test_ticket_moi_duoc_giao_theo_xoay_vong(self):
        from ticket_triage.assign import Assigner
        from ticket_triage.roster import Roster
        self.write({"message_id": "a", "from_id": "u", "from_name": "K", "text": "Em quên mật khẩu", "type": "chat.text"})
        roster = Roster(assigner=Assigner.from_config({"assignees": [{"id": "s1", "name": "S1"}], "assign_order": ["round_robin"]}))
        process_group(*self.args, FakeClient({"title": "MK", "request_type": "reset_password", "anchor_message_id": "a"}), roster=roster)
        self.assertEqual(self.ledger.tickets()[0]["assignee_id"], "s1")


class QuietCapTest(RulesPipelineTest):
    def test_chat_lien_tuc_qua_15_phut_thi_van_xu_ly(self):
        base = {"from_id": "u1", "from_name": "K", "type": "chat.text"}
        self.write({**base, "message_id": "a", "text": "Em quên mật khẩu", "timestamp": 1000.0}, {**base, "message_id": "b", "text": "alo", "timestamp": 1990.0})
        r = process_group(*self.args, FakeClient(), quiet_seconds=120, now_ts=2000.0)
        self.assertEqual(r.advanced_to, 2)


class DoneHintTest(RulesPipelineTest):
    def test_cau_bao_da_lam_xong_khong_thanh_can_xem_va_dong_ticket(self):
        base = {"from_id": "x", "from_name": "NV lạ", "type": "chat.text"}
        self.write({"message_id": "a", "from_id": "u", "from_name": "K", "type": "chat.text", "text": "Em quên mật khẩu"},
                   {**base, "message_id": "b", "text": "@K CMC Clex đã tạo tài khoản và gửi thông tin đăng nhập qua mail"})
        process_group(*self.args, FakeClient({"title": "MK", "request_type": "reset_password", "anchor_message_id": "a"}))
        ts = self.ledger.tickets()
        self.assertEqual(len(ts), 1)
        self.assertEqual(ts[0]["status"], "resolved")


class StaffNameTest(RulesPipelineTest):
    def test_nhan_vien_khai_bao_theo_ten_khong_bi_can_xem(self):
        from ticket_triage.roster import Roster
        self.write({"message_id": "a", "from_id": "x1", "from_name": "Nguyễn Thúy Hòa", "type": "chat.text", "text": "Em quên mật khẩu rồi"})
        process_group(*self.args, FakeClient(), roster=Roster(staff_names=("nguyen thuy hoa",)))
        self.assertEqual(self.ledger.tickets(), [])
