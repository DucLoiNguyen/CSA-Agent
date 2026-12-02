import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import teams_notify as tn


class Handler(BaseHTTPRequestHandler):
    got = []

    def do_POST(self):
        Handler.got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(202)
        self.end_headers()

    def log_message(self, *a):
        pass


class NotifyTest(unittest.TestCase):
    def setUp(self):
        Handler.got = []
        self.srv = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.shutdown)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/hook"
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def env(self, **kw):
        return mock.patch.dict(os.environ, {"CSA_NOTIFY_STATE": self._tmp.name, **kw})

    def test_gui_the_adaptive_card(self):
        with self.env(TEAMS_WEBHOOK_URL=self.url):
            self.assertEqual(tn.main(["--title", "Lỗi", "--text", "logger chết"]), 0)
        card = Handler.got[0]["attachments"][0]["content"]
        self.assertEqual(card["type"], "AdaptiveCard")
        self.assertIn("logger chết", json.dumps(card, ensure_ascii=False))

    def test_chua_cau_hinh_thi_im_lang(self):
        with self.env(TEAMS_WEBHOOK_URL=""):
            self.assertEqual(tn.main(["--title", "x"]), 0)
        self.assertEqual(Handler.got, [])

    def test_chong_gui_lap_theo_khoa(self):
        with self.env(TEAMS_WEBHOOK_URL=self.url):
            tn.main(["--title", "a", "--key", "k", "--cooldown", "3600"])
            tn.main(["--title", "a", "--key", "k", "--cooldown", "3600"])
            tn.main(["--title", "b", "--key", "khac", "--cooldown", "3600"])
        self.assertEqual(len(Handler.got), 2)

    def test_loi_mang_khong_lam_hong_tien_trinh(self):
        with self.env(TEAMS_WEBHOOK_URL="http://127.0.0.1:1/hook"):
            self.assertEqual(tn.main(["--title", "x"]), 0)

    def test_cat_noi_dung_dai(self):
        self.assertLessEqual(len(tn.build_payload("t", "x" * 9999)["attachments"][0]["content"]["body"][2]["text"]), tn.MAX_TEXT)


if __name__ == "__main__":
    unittest.main()
