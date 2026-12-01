import tempfile
import unittest
from pathlib import Path

from ticket_triage.history import HistoryReader

FIXTURE = Path(__file__).parent / "fixtures" / "messages.jsonl"


class HistoryReaderTest(unittest.TestCase):
    def test_tong_dong(self):
        self.assertEqual(HistoryReader(FIXTURE).total_lines(), 4)

    def test_doc_tu_dau(self):
        got = HistoryReader(FIXTURE).read_from(0)
        self.assertEqual([n for n, _ in got], [1, 2, 3, 4])

    def test_doc_sau_cursor(self):
        got = HistoryReader(FIXTURE).read_from(2)
        self.assertEqual([n for n, _ in got], [3, 4])
        self.assertEqual(got[0][1]["message_id"], "m3")

    def test_gioi_han_cua_so(self):
        self.assertEqual(len(HistoryReader(FIXTURE).read_from(0, limit=2)), 2)

    def test_file_chua_co(self):
        reader = HistoryReader(FIXTURE.with_name("khong-co.jsonl"))
        self.assertEqual(reader.total_lines(), 0)
        self.assertEqual(reader.read_from(0), [])

    def test_bo_qua_dong_hong_nhung_van_dem_so_dong(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "h.jsonl"
            path.write_text('{"message_id":"a"}\n{hong\n\n{"message_id":"d"}\n', encoding="utf-8")
            reader = HistoryReader(path)
            self.assertEqual(reader.total_lines(), 4)
            self.assertEqual([n for n, _ in reader.read_from(0)], [1, 4])


if __name__ == "__main__":
    unittest.main()
