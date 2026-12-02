import contextlib
import io
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from ticket_triage.cli import main
from ticket_triage.jira import JiraConfig, push_tickets
from ticket_triage.ledger import TicketLedger
from ticket_triage.models import TicketDraft


class FakeJira:
    def __init__(self):
        self.calls, self.n = [], 0

    def call(self, method, path, body=None):
        self.calls.append((method, path))
        if method == "POST" and path == "/rest/api/3/issue":
            self.n += 1
            return 201, {"key": f"KAN-{self.n}"}
        if path.endswith("/transitions") and method == "GET":
            return 200, {"transitions": [{"id": "1", "to": {"statusCategory": {"key": "new"}}}, {"id": "2", "to": {"statusCategory": {"key": "done"}}}]}
        return 204, {}


class JiraTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ledger = TicketLedger(Path(self._tmp.name) / "l.jsonl")
        self.cfg = JiraConfig(True, "KAN", "Task", None)
        self.ledger.add("g", TicketDraft("A", "other", "a", ("a",)))

    def test_tao_mot_lan_khong_trung(self):
        api = FakeJira()
        self.assertEqual(push_tickets(self.ledger, api, self.cfg).created, ["T-00001->KAN-1"])
        self.assertEqual(push_tickets(self.ledger, api, self.cfg).created, [])
        self.assertEqual(self.ledger.tickets()[0]["jira_key"], "KAN-1")

    def test_resolved_thanh_done_roi_mo_lai(self):
        api = FakeJira()
        push_tickets(self.ledger, api, self.cfg)
        self.ledger.set_status("T-00001", "resolved")
        self.assertEqual(push_tickets(self.ledger, api, self.cfg).closed, ["KAN-1"])
        self.assertEqual(push_tickets(self.ledger, api, self.cfg).closed, [])
        self.ledger.set_status("T-00001", "open")
        self.assertEqual(push_tickets(self.ledger, api, self.cfg).reopened, ["KAN-1"])

    def test_ticket_truoc_moc_start_khong_day(self):
        cfg = JiraConfig(True, "KAN", "Task", datetime(2999, 1, 1, tzinfo=timezone.utc))
        self.assertEqual(push_tickets(self.ledger, FakeJira(), cfg).created, [])

    def test_mac_dinh_tat(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"JIRA_ENABLED": ""}), contextlib.redirect_stdout(out):
            self.assertEqual(main(["--ledger", str(self.ledger.path), "jira-push"]), 0)
        self.assertIn("TẮT", out.getvalue())


if __name__ == "__main__":
    unittest.main()


class StartTest(unittest.TestCase):
    def test_moc_khong_mui_gio_van_so_sanh_duoc(self):
        with mock.patch.dict(os.environ, {"JIRA_START": "2026-12-02T16:30:00", "JIRA_ENABLED": "1", "JIRA_PROJECT": "KAN"}):
            cfg = JiraConfig.from_env()
        self.assertIsNotNone(cfg.start.tzinfo)


class FormTest(unittest.TestCase):
    def test_mau_giong_ban_windows(self):
        import json as _j
        from ticket_triage.jira_form import build_form
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "g.jsonl").write_text("\n".join(_j.dumps(x, ensure_ascii=False) for x in [
                {"message_id": "m1", "from_id": "u", "from_name": "Khách", "text": "Tạo giúp em", "timestamp": 1790000000.0, "type": "chat.text"},
                {"message_id": "m2", "from_id": "u", "from_name": "Khách", "text": "ds.xlsx", "timestamp": 1790000060.0, "type": "share.file"},
                {"type": "attachment", "message_id": "m2", "attachment": {"name": "ds.xlsx"}}]) + "\n", encoding="utf-8")
            t = {"key": "T-00001", "group_id": "g", "request_type": "create_account", "anchor_message_id": "m1",
                 "source_message_ids": ["m1", "m2"], "unit": "THPT A", "customer_name": "Khách", "confidence": 0.9,
                 "summary": "Khách gửi danh sách", "platform": "Clex", "created_at": "2026-12-02T10:00:00+00:00", "title": "x"}
            f = build_form(t, d, {"g": "Nhóm AI QG 2"}, set())
            self.assertEqual(f.labels, ["ai-drafted", "hermes", "tao-tai-khoan", "zalo"])
            self.assertEqual(f.due_date, "2026-09-21")
            text = _j.dumps(f.description, ensure_ascii=False)
            for part in ("Việc cần làm", "Hạn xử lý (SLA)", "Nhóm AI QG 2 (khách hàng)", "Nền tảng", "ds.xlsx", "zalo-ticket-key", "T-00001"):
                self.assertIn(part, text)
