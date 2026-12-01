import json
import tempfile
import unittest
from pathlib import Path

from ticket_triage.cursor import CursorStore
from ticket_triage.errors import CursorError


class CursorStoreTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "cursor.json"

    def test_chua_co_file_la_0(self):
        self.assertEqual(CursorStore(self.path).get(), 0)

    def test_advance_roi_doc_lai(self):
        store = CursorStore(self.path)
        store.advance(2, total_lines=4)
        self.assertEqual(CursorStore(self.path).get(), 2)

    def test_tu_choi_vuot_tong_dong_va_khong_doi_file(self):
        store = CursorStore(self.path)
        store.advance(2, total_lines=4)
        before = self.path.read_text(encoding="utf-8")
        with self.assertRaises(CursorError):
            store.advance(99, total_lines=4)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

    def test_tu_choi_lui_cursor(self):
        store = CursorStore(self.path)
        store.advance(3, total_lines=4)
        with self.assertRaises(CursorError):
            store.advance(1, total_lines=4)

    def test_cho_phep_dung_yen(self):
        store = CursorStore(self.path)
        store.advance(2, total_lines=4)
        store.advance(2, total_lines=4)
        self.assertEqual(store.get(), 2)

    def test_file_hong_bao_loi(self):
        self.path.write_text("{khong phai json", encoding="utf-8")
        with self.assertRaises(CursorError):
            CursorStore(self.path).get()

    def test_gia_tri_am_hoac_chuoi_bi_tu_choi(self):
        for bad in (-1, "m3", True, None):
            self.path.write_text(json.dumps({"line": bad}), encoding="utf-8")
            with self.assertRaises(CursorError, msg=repr(bad)):
                CursorStore(self.path).get()

    def test_khong_de_lai_file_tam(self):
        CursorStore(self.path).advance(1, total_lines=4)
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["cursor.json"])


if __name__ == "__main__":
    unittest.main()
