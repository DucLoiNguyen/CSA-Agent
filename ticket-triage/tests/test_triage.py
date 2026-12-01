import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from ticket_triage.cli import main
from ticket_triage.errors import LlmError
from ticket_triage.history import HistoryReader
from ticket_triage.llm import parse_completion
from ticket_triage.triage import build_user_prompt, parse_tickets, propose_tickets

FIXTURE = Path(__file__).parent / "fixtures" / "messages.jsonl"
IDS = {"m1", "m2", "m3", "m4"}


class FakeClient:
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def complete(self, system, user):
        self.calls.append((system, user))
        return self.reply


def reply(*tickets):
    return json.dumps({"tickets": list(tickets)}, ensure_ascii=False)


GOOD = {"title": "Tạo tài khoản trường X", "request_type": "create_account", "anchor_message_id": "m1",
        "source_message_ids": ["m1", "m3"], "customer_name": "Khách A", "unit": "Trường X", "summary": "s", "confidence": 0.9}


class ParseTicketsTest(unittest.TestCase):
    def test_hop_le(self):
        drafts, warnings = parse_tickets(reply(GOOD), IDS)
        self.assertEqual((len(drafts), warnings), (1, []))
        self.assertEqual(drafts[0].source_message_ids, ("m1", "m3"))

    def test_json_boc_trong_code_fence(self):
        drafts, _ = parse_tickets("```json\n" + reply(GOOD) + "\n```", IDS)
        self.assertEqual(len(drafts), 1)

    def test_bo_ticket_co_ma_neo_la(self):
        drafts, warnings = parse_tickets(reply({**GOOD, "anchor_message_id": "zzz"}), IDS)
        self.assertEqual(drafts, [])
        self.assertEqual(len(warnings), 1)

    def test_ma_tin_la_so_nguyen_duoc_ep_ve_chuoi(self):
        drafts, _ = parse_tickets(reply({**GOOD, "anchor_message_id": 1}), {"1", "m3"})
        self.assertEqual(drafts[0].anchor_message_id, "1")

    def test_loc_ma_nguon_la_va_them_neo(self):
        drafts, _ = parse_tickets(reply({**GOOD, "source_message_ids": ["m3", "zzz"]}), IDS)
        self.assertEqual(drafts[0].source_message_ids, ("m1", "m3"))

    def test_loai_la_thanh_other_va_confidence_bi_chan(self):
        drafts, _ = parse_tickets(reply({**GOOD, "request_type": "xyz", "confidence": 7}), IDS)
        self.assertEqual((drafts[0].request_type, drafts[0].confidence), ("other", 1.0))

    def test_thieu_tieu_de_bi_bo(self):
        self.assertEqual(parse_tickets(reply({**GOOD, "title": " "}), IDS)[0], [])

    def test_khong_phai_json_bao_loi(self):
        for bad in ("xin chào", "{hỏng", '{"x": 1}'):
            with self.assertRaises(LlmError, msg=bad):
                parse_tickets(bad, IDS)

    def test_mang_rong_hop_le(self):
        self.assertEqual(parse_tickets('{"tickets": []}', IDS), ([], []))


class LlmParseTest(unittest.TestCase):
    def test_json_thuong(self):
        raw = json.dumps({"choices": [{"message": {"content": "OK"}}]})
        self.assertEqual(parse_completion(raw), "OK")

    def test_sse(self):
        raw = ('data: {"choices":[{"delta":{"role":"assistant"}}]}\n\n'
               'data: {"choices":[{"delta":{"content":"O"}}]}\n\n'
               'data: {"choices":[{"delta":{"content":"K"}}]}\n\ndata: [DONE]\n')
        self.assertEqual(parse_completion(raw), "OK")

    def test_dinh_dang_la(self):
        with self.assertRaises(LlmError):
            parse_completion("<html>")


class ProposeTest(unittest.TestCase):
    def test_prompt_co_ma_tin_va_nguoi_gui(self):
        prompt = build_user_prompt(HistoryReader(FIXTURE).read_from(0))
        self.assertIn("[m1] Khách A (chat.text): Anh ơi", prompt)

    def test_cua_so_rong_khong_goi_model(self):
        client = FakeClient(reply(GOOD))
        self.assertEqual(propose_tickets([], client), ([], []))
        self.assertEqual(client.calls, [])

    def test_goi_model_dung_mot_lan(self):
        client = FakeClient(reply(GOOD))
        drafts, _ = propose_tickets(HistoryReader(FIXTURE).read_from(0), client)
        self.assertEqual((len(drafts), len(client.calls)), (1, 1))

    def test_cli_propose_in_json_va_khong_doi_cursor(self):
        with tempfile.TemporaryDirectory() as tmp:
            cursor = Path(tmp) / "c.json"
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--history", str(FIXTURE), "--cursor", str(cursor), "propose"], client=FakeClient(reply(GOOD)))
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out.getvalue())[0]["anchor_message_id"], "m1")
            self.assertFalse(cursor.exists())


if __name__ == "__main__":
    unittest.main()
