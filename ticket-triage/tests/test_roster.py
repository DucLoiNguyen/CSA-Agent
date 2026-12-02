import json
import tempfile
import unittest
from pathlib import Path

from ticket_triage.roster import load_roster


class RosterTest(unittest.TestCase):
    def test_nhan_vien_tu_nhom_noi_bo_va_misa_theo_ten(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "int.jsonl").write_text(
                json.dumps({"from_id": "s1", "message_id": "1"}) + "\n" + json.dumps({"from_id": "s2", "message_id": "2"}) + "\n", encoding="utf-8")
            (Path(d) / "r.json").write_text(json.dumps({"staff_ids": ["s3"], "misa_ids": ["s2"], "misa_names": ["Misa"]}), encoding="utf-8")
            r = load_roster(d, {"int"}, Path(d) / "r.json")
            self.assertEqual(r.staff_ids, frozenset({"s1", "s3"}))   # s2 bị coi là Misa
            self.assertTrue(r.is_misa({"from_id": "x", "from_name": "Nhân viên MISA 1"}))
            self.assertFalse(r.is_misa({"from_id": "s1", "from_name": "Nguyễn Văn A"}))


if __name__ == "__main__":
    unittest.main()
