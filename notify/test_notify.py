import json
import os
import tempfile
import threading
import unittest
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock
from zoneinfo import ZoneInfo

import notify as nt

TZ = ZoneInfo("Asia/Ho_Chi_Minh")
NOON = datetime(2026, 12, 4, 12, 0, tzinfo=TZ).timestamp()
NIGHT = datetime(2026, 12, 4, 23, 30, tzinfo=TZ).timestamp()


class Handler(BaseHTTPRequestHandler):
    got = []

    def do_POST(self):
        Handler.got.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *a):
        pass


class NotifyTest(unittest.TestCase):
    def setUp(self):
        Handler.got = []
        self.srv = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.shutdown)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def env(self, **kw):
        base = {"CSA_NOTIFY_STATE": self._tmp.name, "CSA_TG_API": self.base, "CSA_TG_ALERT_TOKEN": "T0K",
                "CSA_TG_CHAT_ID": "42", "TEAMS_WEBHOOK_URL": "", "CSA_QUIET_HOURS": "22-7"}
        return mock.patch.dict(os.environ, {**base, **kw})

    def test_gui_telegram(self):
        with self.env():
            nt.main(["--title", "Lỗi", "--text", "logger chết"], now=NOON)
        path, body = Handler.got[0]
        self.assertEqual(path, "/botT0K/sendMessage")
        self.assertEqual(body["chat_id"], "42")
        self.assertIn("logger chết", body["text"])

    def test_gui_ca_teams(self):
        with self.env(TEAMS_WEBHOOK_URL=self.base + "/hook"):
            nt.main(["--title", "x"], now=NOON)
        self.assertEqual(sorted(p for p, _ in Handler.got), ["/botT0K/sendMessage", "/hook"])

    def test_gio_yen_lang_chi_gui_khan(self):
        with self.env():
            nt.main(["--title", "thường"], now=NIGHT)
            nt.main(["--title", "khẩn", "--urgent"], now=NIGHT)
        self.assertEqual([b["text"].split("\n")[0] for _, b in Handler.got], ["khẩn"])

    def test_mac_dinh_bao_24_7(self):
        with self.env():
            del os.environ["CSA_QUIET_HOURS"]
            nt.main(["--title", "x"], now=NIGHT)
        self.assertEqual(len(Handler.got), 1)

    def test_chong_lap(self):
        with self.env():
            for _ in range(2):
                nt.main(["--title", "a", "--key", "k", "--cooldown", "3600"], now=NOON)
        self.assertEqual(len(Handler.got), 1)

    def test_chua_cau_hinh_im_lang(self):
        with self.env(CSA_TG_ALERT_TOKEN="", TEAMS_WEBHOOK_URL=""):
            self.assertEqual(nt.main(["--title", "x"], now=NOON), 0)
        self.assertEqual(Handler.got, [])

    def test_loi_mang_khong_lo_token(self):
        with self.env(CSA_TG_API="http://127.0.0.1:1"), mock.patch("sys.stderr") as err:
            self.assertEqual(nt.main(["--title", "x"], now=NOON), 0)
        self.assertNotIn("T0K", "".join(str(c) for c in err.write.call_args_list))

    def test_quiet_hours(self):
        self.assertTrue(nt.in_quiet_hours("22-7", 23))
        self.assertTrue(nt.in_quiet_hours("22-7", 3))
        self.assertFalse(nt.in_quiet_hours("22-7", 7))
        self.assertTrue(nt.in_quiet_hours("12-14", 13))
        self.assertFalse(nt.in_quiet_hours("sai", 3))


if __name__ == "__main__":
    unittest.main()
