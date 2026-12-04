"""Test .claude/hooks/guard.py: python3 -m unittest discover -s ops-agent/test -p 'test_guard.py'"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

GUARD = Path(__file__).resolve().parents[2] / ".claude" / "hooks" / "guard.py"


def rc(tool: str, **ti) -> int:
    data = json.dumps({"tool_name": tool, "tool_input": ti})
    return subprocess.run([sys.executable, str(GUARD)], input=data, text=True, capture_output=True).returncode


class GuardTest(unittest.TestCase):
    def test_blocks(self):
        for cmd in ["cat zalo-logger/.env", "cat ~/.config/ticket-triage.env", "ls zalo-logger/data", "npm start",
                    "cd zalo-logger && npm run login", "env", "printenv | grep KEY", "source ~/.config/ticket-triage.env",
                    "git push origin main", "rm -rf exports", "sudo systemctl disable zalo-logger",
                    "journalctl -u zalo-logger -n 100", "sqlite3 zalo-logger/data/zalo.db", "cat /proc/123/environ",
                    "cat ~/.9router/db.json"]:
            self.assertEqual(rc("Bash", command=cmd), 2, cmd)
        for path in ["/home/u/CSA-Agent/zalo-logger/.env", "/home/u/CSA-Agent/zalo-logger/data/credentials.json",
                     "/home/u/CSA-Agent/zalo-logger/config/config.json", "/home/u/.ssh/id_ed25519"]:
            self.assertEqual(rc("Read", file_path=path), 2, path)

    def test_allows(self):
        for cmd in ["systemctl status 9router zalo-logger", "./ops-agent/csa-agent.sh status",
                    "./health/collect-status.sh --since '2 hours ago'", "journalctl -u 9router -n 50 --no-pager",
                    "journalctl -u zalo-logger -n 80 --no-pager | grep -v ' | '", "sudo systemctl restart 9router",
                    "cat zalo-logger/.env.example", "git diff", "source ~/.nvm/nvm.sh && node -v",
                    "cat ~/csa-status-20261204-1100.txt"]:
            self.assertEqual(rc("Bash", command=cmd), 0, cmd)
        self.assertEqual(rc("Read", file_path="/home/u/CSA-Agent/ops-agent/README.md"), 0)


if __name__ == "__main__":
    unittest.main()
