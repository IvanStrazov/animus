"""End-to-end tests for scripts/progress.py (stdlib unittest, no dependencies)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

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

    def watch(self, cwd):
        w = subprocess.Popen([sys.executable, str(SCRIPT), "watch", "--interval", "0.1"], cwd=str(cwd),
                             env=self.env, stdout=subprocess.DEVNULL)
        self.addCleanup(w.wait)
        self.addCleanup(w.kill)
        return w

    def get(self, url, **headers):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(url.replace("localhost", "127.0.0.1"), headers=headers)
        with opener.open(req, timeout=5) as r:
            return r.read().decode("utf-8")

    def test_served_page_is_live_and_ends_with_the_final_one(self):
        self.run_p("add", "x", "--total", "4")
        w = self.watch(self.tmp)
        url = self.run_p("url").stdout.strip()
        self.assertRegex(url, r"^http://localhost:\d+/$")
        self.assertIn("0 / 4", self.get(url))
        self.run_p("set", "x", "1")
        end = time.time() + 10
        while "1 / 4" not in self.get(url) and time.time() < end:
            time.sleep(0.1)
        self.assertIn("1 / 4", self.get(url))
        for bad, headers in ((url + "progress.json", {}), (url, {"Host": "evil.example"})):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.get(bad, **headers)
            e.exception.close()
        self.run_p("set", "x", "4")
        while "Watching has ended." not in self.page() and time.time() < end + 10:
            time.sleep(0.1)
        self.assertIsNone(w.poll())  # a tab is open: still serving
        self.assertIn("Watching has ended.", self.get(url))
        self.assertEqual(w.wait(timeout=20), 0)
        self.assertFalse((self.tmp / ".progress" / "server.json").exists())

    def test_two_watchers_get_different_ports(self):
        self.run_p("add", "x", "--total", "4")
        self.watch(self.tmp)
        first = self.run_p("url").stdout.strip()
        self.watch(self.tmp)  # same folder, so the same preferred port: it is taken
        end = time.time() + 10
        while self.run_p("url").stdout.strip() == first and time.time() < end:
            time.sleep(0.1)
        second = self.run_p("url").stdout.strip()
        self.assertNotEqual(first, second)
        self.assertIn("0 / 4", self.get(first))
        self.assertIn("0 / 4", self.get(second))

    def test_run_ends_the_bar_by_exit_code(self):
        (self.tmp / "run.log").write_text("262/300\n", encoding="utf-8")
        for n in ("ok", "bad"):
            self.run_p("add", n, "--log", "run.log", "--regex", r"(\d+)/(\d+)")
        self.run_p("add", "queued", "--total", "9", "--lines", "later.jsonl")
        self.run_p("run", "ok", "--", sys.executable, "-c", "pass")
        self.assertEqual(self.run_p("run", "bad", "--", sys.executable, "-c", "raise SystemExit(3)", ok=False).returncode, 3)
        out = self.run_p("status").stdout
        self.assertIn("ok: 100% (262/300), done", out)
        self.assertIn("bad: 87% (262/300), failed", out)
        self.assertIn("queued: 0% (0/9), waiting", out)
        self.run_p("done", "queued")
        self.run_p("watch", "--interval", "0.05")
        page = self.page()
        self.assertIn("Finished: 2 of 3 · failed: 1", page)
        self.assertIn("exit code 3", page)
        self.assertNotEqual(self.run_p("run", "nope", "--", "x", ok=False).returncode, 0)

    def test_run_at_full_count_is_not_done_until_exit(self):
        self.run_p("add", "x", "--total", "2")
        self.run_p("run", "x", "--", sys.executable, str(SCRIPT), "set", "x", "2")
        self.assertIn("done", self.run_p("status").stdout)
        code = f"import subprocess,sys; r=[sys.executable,{str(SCRIPT)!r}]; subprocess.call(r+['set','x','2']); subprocess.call(r+['status'])"
        self.assertIn("100% (2/2), running", self.run_p("run", "x", "--", sys.executable, "-c", code).stdout)

    def test_parallel_updates_are_not_lost(self):
        names = [f"j{i}" for i in range(12)]
        for n in names:
            self.run_p("add", n, "--total", "100")
        self.watch(self.tmp)
        jobs = [subprocess.Popen([sys.executable, str(SCRIPT), "run", n, "--", sys.executable, "-c", "pass"],
                                 cwd=str(self.tmp), env=self.env) for n in names]
        self.assertEqual([j.wait(timeout=60) for j in jobs], [0] * len(names))
        self.assertEqual(self.run_p("status").stdout.count(", done"), len(names))

    def test_queue_time_does_not_count_into_speed(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("progress_mod", SCRIPT)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        bar = {"kind": "manual", "done": 0, "total": 100, "started": 0}
        m.cfg = lambda: {"title": "", "bars": {"x": bar}}
        hist = {}
        with mock.patch.object(m.time, "time") as clock:
            for clock.return_value in (1000, 1300, 1600):
                self.assertEqual(m.compute(hist)[0]["status"], "wait")
            bar.update(done=10, live=True, updated=1610)
            clock.return_value = 1610
            self.assertEqual(m.compute(hist)[0]["speed"], "60/min")


if __name__ == "__main__":
    unittest.main()
