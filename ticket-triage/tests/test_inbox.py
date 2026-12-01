import tempfile
import unittest
from pathlib import Path

from ticket_triage.cli import main
from ticket_triage.cursor import CursorStore
from ticket_triage.errors import CursorError
from ticket_triage.inbox import GroupStatus, scan_inbox

import contextlib
import io


def _write(path: Path, n: int) -> None:
    path.write_text("".join(f'{{"message_id":"m{i}"}}\n' for i in range(n)), encoding="utf-8")


class InboxTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.hist = Path(self._tmp.name) / "hist"
        self.cur = Path(self._tmp.name) / "cur"
        self.hist.mkdir()

    def test_thu_muc_khong_co_tra_rong(self):
        self.assertEqual(scan_inbox(self.hist / "khong-co", self.cur), [])

    def test_moi_nhom_mot_trang_thai_sap_theo_ten(self):
        _write(self.hist / "g2.jsonl", 3)
        _write(self.hist / "g1.jsonl", 5)
        CursorStore(self.cur / "g1.json").advance(2, total_lines=5)
        got = scan_inbox(self.hist, self.cur)
        self.assertEqual(got, [GroupStatus("g1", 5, 2), GroupStatus("g2", 3, 0)])
        self.assertEqual([g.pending for g in got], [3, 3])

    def test_cursor_vuot_tong_dong_khong_am(self):
        self.assertEqual(GroupStatus("g", 2, 9).pending, 0)

    def test_cursor_hong_bao_loi(self):
        _write(self.hist / "g1.jsonl", 1)
        self.cur.mkdir()
        (self.cur / "g1.json").write_text("hong", encoding="utf-8")
        with self.assertRaises(CursorError):
            scan_inbox(self.hist, self.cur)

    def test_scan_khong_tao_file(self):
        _write(self.hist / "g1.jsonl", 2)
        scan_inbox(self.hist, self.cur)
        self.assertFalse(self.cur.exists())

    def test_cli_status_im_lang_khi_het_tin(self):
        _write(self.hist / "g1.jsonl", 2)
        CursorStore(self.cur / "g1.json").advance(2, total_lines=2)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--history-dir", str(self.hist), "--cursor-dir", str(self.cur), "status"])
        self.assertEqual((code, out.getvalue()), (0, ""))

    def test_cli_status_liet_ke_nhom_con_tin(self):
        _write(self.hist / "g1.jsonl", 2)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["--history-dir", str(self.hist), "--cursor-dir", str(self.cur), "status"])
        self.assertEqual(out.getvalue(), "g1\tchờ=2\ttổng=2\tcursor=0\n")


if __name__ == "__main__":
    unittest.main()
