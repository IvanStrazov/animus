"""End-to-end tests for scripts/progress.py (stdlib unittest, no dependencies)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "progress.py"


class ProgressTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.env = dict(os.environ, PYTHONIOENCODING="utf-8")
        self.env.pop("PROGRESS_LANG", None)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_p(self, *args, ok=True):
        r = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=str(self.tmp), env=self.env,
                           capture_output=True, text=True, encoding="utf-8")
        if ok:
            self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def page(self):
        return (self.tmp / ".progress" / "progress.html").read_text(encoding="utf-8")

    def test_lines_glob_log_manual(self):
        (self.tmp / "out.jsonl").write_text("a\nb\nc\n", encoding="utf-8")
        (self.tmp / "imgs").mkdir()
        for i in range(4):
            (self.tmp / "imgs" / f"{i}.png").write_text("x")
        (self.tmp / "run.log").write_text("step 1/40\nstep 12/40\n", encoding="utf-8")
        self.run_p("add", "lab", "--total", "10", "--lines", "out.jsonl", "--label", "Labelling", "--title", "Demo")
        self.run_p("add", "img", "--total", "8", "--glob", "imgs/*.png")
        self.run_p("add", "dl", "--log", "run.log", "--regex", r"(\d+)/(\d+)")
        self.run_p("add", "m", "--total", "5")
        self.run_p("set", "m", "5")
        out = self.run_p("status").stdout
        self.assertIn("Labelling: 30% (3/10), running", out)
        self.assertIn("img: 50% (4/8)", out)
        self.assertIn("dl: 30% (12/40)", out)
        self.assertIn("m: 100% (5/5), done", out)
        page = self.page()
        self.assertIn("<h1>Demo</h1>", page)
        self.assertIn('http-equiv="refresh"', page)
        self.assertEqual((self.tmp / ".progress" / ".gitignore").read_text(), "*\n")

    def test_fail_and_watch_ends(self):
        self.run_p("add", "a", "--total", "2")
        self.run_p("add", "b", "--total", "2")
        self.run_p("set", "a", "2")
        self.run_p("fail", "b", "server said 502")
        self.run_p("watch", "--interval", "0.05")  # every bar ended: returns by itself
        page = self.page()
        self.assertNotIn('http-equiv="refresh"', page)
        self.assertIn("Watching has ended.", page)
        self.assertIn("server said 502", page)
        self.assertIn("failed", self.run_p("status").stdout)
        self.assertNotEqual(self.run_p("fail", "nope", ok=False).returncode, 0)

    def test_stale(self):
        log = self.tmp / "run.log"
        log.write_text("5/10\n", encoding="utf-8")
        old = log.stat().st_mtime - 3600
        os.utime(log, (old, old))
        self.run_p("add", "x", "--log", "run.log", "--regex", r"(\d+)/(\d+)", "--stale", "1")
        self.assertIn("looks stuck", self.run_p("status").stdout)

    def test_russian_and_escaping(self):
        self.run_p("add", "x", "--total", "1000", "--label", "<b>Разметка</b>", "--lang", "ru")
        self.run_p("set", "x", "250")
        self.assertIn("<b>Разметка</b>: 25% (250/1 000), идёт", self.run_p("status").stdout)
        page = self.page()
        self.assertIn("&lt;b&gt;Разметка&lt;/b&gt;", page)
        self.assertIn('lang="ru"', page)

    def test_clear(self):
        self.run_p("add", "x", "--total", "1")
        self.run_p("add", "y", "--total", "1")
        self.run_p("clear", "x")
        bars = json.loads((self.tmp / ".progress" / "progress.json").read_text(encoding="utf-8"))["bars"]
        self.assertEqual(list(bars), ["y"])
        self.run_p("clear")
        self.assertEqual(self.run_p("status").stdout.strip(), "no jobs")


if __name__ == "__main__":
    unittest.main()
