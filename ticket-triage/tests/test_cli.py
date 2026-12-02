import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from ticket_triage.cli import main

FIXTURE = str(Path(__file__).parent / "fixtures" / "messages.jsonl")


class CliTest(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_quy_trinh_show_advance_show(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = ["--history", FIXTURE, "--cursor", str(Path(tmp) / "c.json")]
            code, out, _ = self.run_cli(*base, "show")
            self.assertEqual(code, 0)
            self.assertIn("tin_mới=4", out)
            self.assertEqual(self.run_cli(*base, "advance", "2")[0], 0)
            self.assertIn("tin_mới=2", self.run_cli(*base, "show")[1])

    def test_advance_sai_tra_ma_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = ["--history", FIXTURE, "--cursor", str(Path(tmp) / "c.json")]
            code, _, err = self.run_cli(*base, "advance", "99")
            self.assertEqual(code, 2)
            self.assertIn("LỖI", err)
            self.assertFalse((Path(tmp) / "c.json").exists())


if __name__ == "__main__":
    unittest.main()


class ExportCsvTest(unittest.TestCase):
    def test_csv_va_loc_can_xem(self):
        import tempfile
        from ticket_triage.ledger import TicketLedger
        from ticket_triage.models import TicketDraft
        with tempfile.TemporaryDirectory() as d:
            led = TicketLedger(Path(d) / "l.jsonl")
            led.add("g", TicketDraft("[Cần xem] K: x", "other", "a", ("a",)))
            led.add("g", TicketDraft("Bình thường", "other", "b", ("b",)))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                main(["--ledger", str(led.path), "tickets", "--review"])
                main(["--ledger", str(led.path), "tickets", "--csv", str(Path(d) / "o.csv")])
            lines = out.getvalue().splitlines()
            self.assertEqual(len([l for l in lines if l.startswith("T-")]), 1)
            raw = (Path(d) / "o.csv").read_bytes()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf") and b"B\xc3\xacnh" in raw)
