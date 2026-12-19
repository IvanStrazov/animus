"""End-to-end tests for scripts/limits.py (stdlib unittest, no dependencies)."""
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "limits.py"


def iso(d):
    return d.astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z")


class LimitsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.claude = self.tmp / "claude"
        self.proj = self.tmp / "work" / "bot"
        (self.proj / ".journal" / "log").mkdir(parents=True)
        (self.proj / ".git").mkdir()  # not a real repo: git fails, cwd is used as the root
        self.env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.claude),
                        JOURNAL_GLOBAL_DIR=str(self.tmp / "journal"),
                        ANIMUS_LIMITS_FILE=str(self.tmp / "limits.json"),
                        CLAUDE_ECOSYSTEM_FILE=str(self.tmp / "eco.json"),
                        PYTHONIOENCODING="utf-8")
        self.now = dt.datetime.now().astimezone().replace(second=0, microsecond=0)
        self.now -= dt.timedelta(minutes=self.now.minute % 10)  # off the 10-min period boundary (period_key)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_l(self, *args, ok=True, stdin=None):
        r = subprocess.run([sys.executable, str(SCRIPT), *args], env=self.env, input=stdin,
                           capture_output=True, text=True, encoding="utf-8")
        if ok:
            self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def session(self, sid, start, n, model="claude-opus-5-5", out_tokens=1000, cwd=None, sub=False, first=0):
        d = self.claude / "projects" / "p"
        f = (d / sid / "subagents" / "agent-1.jsonl") if sub else (d / f"{sid}.jsonl")
        f.parent.mkdir(parents=True, exist_ok=True)
        lines = []
        for i in range(n):
            u = {"input_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0,
                 "output_tokens": out_tokens}
            rec = {"type": "assistant", "timestamp": iso(start + dt.timedelta(minutes=i)),
                   "cwd": str(cwd or self.proj), "sessionId": sid,
                   "message": {"id": f"{sid}-{'s' if sub else 'm'}{first + i}", "model": model, "usage": u}}
            lines.append(json.dumps(rec))
            lines.append(json.dumps(rec))  # the same response often appears twice; count once
        with open(f, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

    def entry(self, when, tags, title="t"):
        log = self.proj / ".journal" / "log" / f"{when:%Y-%m}.md"
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(f"## {when:%Y-%m-%d %H:%M} {' '.join('#' + t for t in tags)} — {title}\nDone: x\n\n")

    def test_cost_dedup_and_attribution(self):
        s = self.now - dt.timedelta(hours=3)
        self.session("a", s, 10)                       # 10 x 1000 opus output = 50K wt
        self.entry(s + dt.timedelta(minutes=12), ["parser", "api"])
        self.session("b", s + dt.timedelta(hours=1), 4)  # no journal entry
        out = self.run_l("report")
        self.assertIn("70K wt, 14 responses, 2 sessions", out)
        self.assertIn("parser", out)
        self.assertIn("50K wt", out)
        self.assertIn("(no journal) bot", out)
        self.assertNotIn("api ", out)  # only the first tag is the task
        self.assertIn("14K tokens raw (14K output", out)
        self.assertRegex(out, r"parser\s+50K wt\s+71%\s+1\s+10K\s+10K")
        self.run_l("set", "parser", "100K")              # 50% used
        self.assertEqual(self.run_l("check").strip(), "")  # below the default 80%
        self.assertIn("near: parser", self.run_l("check", "--at", "40"))
        self.run_l("set", "nothing-yet", "1M")
        self.assertIn("nothing attributed to it yet", self.run_l("check", "--verbose"))

    def test_two_entries_split_a_session(self):
        s = self.now - dt.timedelta(hours=3)
        self.session("a", s, 10)
        self.entry(s + dt.timedelta(minutes=4), ["first"])   # covers 0..5 (1-min tolerance: entries are stamped to the minute)
        self.entry(s + dt.timedelta(minutes=20), ["second"])  # covers 6..9
        out = self.run_l("report")
        self.assertRegex(out, r"first\s+30K wt")
        self.assertRegex(out, r"second\s+20K wt")

    def test_session_that_moves_into_a_project(self):
        # Starts in the parent folder (its own journal, no entries), then cd's into the project,
        # where its journal entry lands: the whole session is that task, in that project.
        parent = self.proj.parent
        (parent / ".journal" / "log").mkdir(parents=True)
        (parent / ".git").mkdir()
        s = self.now - dt.timedelta(hours=3)
        self.session("a", s, 3, cwd=parent)
        self.session("a", s + dt.timedelta(minutes=3), 3, first=3)
        self.entry(s + dt.timedelta(minutes=8), ["release"])
        out = self.run_l("report")
        self.assertRegex(out, r"release\s+30K wt")
        self.assertNotIn("(no journal)", out)
        self.assertRegex(self.run_l("report", "--by", "project"), r"bot\s+30K wt")

    def test_subagents_and_models(self):
        s = self.now - dt.timedelta(hours=2)
        self.session("a", s, 2, model="claude-sonnet-5-5")
        self.session("a", s, 2, model="claude-haiku-5-5", sub=True)
        out = self.run_l("report", "--by", "model")
        self.assertIn("sonnet", out)
        self.assertIn("haiku", out)
        self.assertIn("1 sessions", out)

    def test_limits_check_and_estimate(self):
        s = self.now - dt.timedelta(hours=5)
        self.session("a", s, 8)
        self.entry(s + dt.timedelta(minutes=10), ["bot-ml"])
        self.session("b", s + dt.timedelta(hours=1), 2)
        self.entry(s + dt.timedelta(hours=1, minutes=5), ["ui"])
        self.assertEqual(self.run_l("check"), "")  # no limits: silent
        self.run_l("set", "bot-ml", "50%")
        self.run_l("set", "ui", "200M")
        out = self.run_l("check")
        self.assertIn("OVER: bot-ml", out)         # 80% of spend vs a 50% limit
        self.assertNotIn("ui", out)                 # far below 200M
        self.assertIn("ok: ui", self.run_l("check", "--verbose"))
        est = self.run_l("estimate", "bot-ml")
        self.assertIn("1 past sessions", est)
        self.assertIn("opus 100%", est)
        self.run_l("unset", "bot-ml")
        self.assertEqual(self.run_l("check"), "")
        self.assertIn("no past sessions", self.run_l("estimate", "nothing-like-this"))

    def test_bad_limit_and_old_data(self):
        r = subprocess.run([sys.executable, str(SCRIPT), "set", "x", "lots"], env=self.env,
                           capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.session("old", self.now - dt.timedelta(days=30), 3)
        self.assertIn("0 wt, 0 responses", self.run_l("report"))
        self.assertIn("3 responses", self.run_l("report", "--days", "40"))

    # ---------- plan-limit calibration ----------

    def snaps(self):
        f = self.claude / "animus" / "limit-snapshots.jsonl"
        return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []

    def test_statusline_records_only_changes(self):
        reset = int((self.now + dt.timedelta(hours=2)).timestamp())
        week = int((self.now + dt.timedelta(days=3)).timestamp())

        def sl(p5, pw):
            return self.run_l("statusline", stdin=json.dumps({
                "model": {"id": "claude-opus-5-5"}, "context_window": {"used_percentage": 12.4},
                "rate_limits": {"five_hour": {"used_percentage": p5, "resets_at": reset},
                                "seven_day": {"used_percentage": pw, "resets_at": week}}})).strip()
        self.assertEqual(sl(23.5, 41.2), "5h 24% · week 41% · ctx 12%")
        sl(23.5, 41.2)                                    # unchanged: not recorded again
        sl(30.0, 41.2)                                    # only the 5h window changed
        rows = self.snaps()
        self.assertEqual([(r["window"], r["pct"]) for r in rows], [("5h", 23.5), ("week", 41.2), ("5h", 30.0)])
        self.assertEqual(rows[0]["source"], "statusline")
        self.assertEqual(rows[0]["model"], "claude-opus-5-5")
        self.assertEqual(self.run_l("statusline", stdin="not json").strip(), "animus")    # never fails
        self.assertEqual(self.run_l("statusline", stdin="{}").strip(), "animus")          # no rate_limits yet

    def test_calibrate_report_in_week_share(self):
        start = self.now - dt.timedelta(days=2)
        self.session("a", start + dt.timedelta(hours=1), 40)          # 40 x 1000 opus output = 200K wt
        self.entry(start + dt.timedelta(hours=2), ["bot"])
        reset = start + dt.timedelta(days=7)
        self.assertIn("no snapshots yet", self.run_l("calibrate"))
        self.run_l("snapshot", "--window", "week", "--pct", "10", "--resets-at", iso(reset))
        bad = subprocess.run([sys.executable, str(SCRIPT), "snapshot", "--window", "week", "--pct", "130",
                              "--resets-at", iso(reset)], env=self.env, capture_output=True, text=True)
        self.assertNotEqual(bad.returncode, 0)
        out = self.run_l("calibrate")
        self.assertIn("1 snapshots, 1 newly calibrated", out)
        self.assertRegex(out, r"10\.0%\s+200K wt\s+2\.0M wt\s+400K\s+opus")   # limit = 200K / 10%; raw 40K / 10%
        self.assertIn("0 newly calibrated", self.run_l("calibrate"))  # rows are kept, not recomputed
        self.run_l("snapshot", "--window", "week", "--pct", "10", "--resets-at", iso(reset - dt.timedelta(seconds=1)))
        self.assertEqual(self.run_l("calibrate").count("opus"), 1)      # 1 s jitter: still one period
        rep = self.run_l("report")
        self.assertIn("10% of a weekly limit (limit ~2.0M wt, calibrated)", rep)
        self.assertRegex(rep, r"bot\s+10\.0%\s+200K wt\s+100%")
        cal = (self.claude / "animus" / "limit-calibration.jsonl").read_text(encoding="utf-8")
        self.assertEqual(json.loads(cal.splitlines()[0])["mix"]["opus"], [0, 0, 0, 0, 40000])
        self.assertIn("need 20", self.run_l("calibrate", "--fit"))

    def test_fit_recovers_weights(self):
        f = self.claude / "animus" / "limit-calibration.jsonl"
        f.parent.mkdir(parents=True)
        rows, cum, pct = [], [0, 0, 0, 0, 0], 0.0
        true = [1.0, 1.25, 0.2, 5.0]                                  # cache read twice the API ratio
        import random
        rnd = random.Random(1)
        for i in range(30):
            inc = [rnd.randint(1, 5) * 10_000, rnd.randint(1, 5) * 100_000, 0,
                   rnd.randint(5, 50) * 1_000_000, rnd.randint(1, 10) * 10_000]
            cum = [a + b for a, b in zip(cum, inc)]
            units = sum(w * x for w, x in zip(true, [inc[0], inc[1] + inc[2], inc[3], inc[4]])) * 5 / 1e6
            pct += units / 2                                          # 1% = 0.4M wt
            rows.append({"t": f"2026-01-01T{i // 2:02d}:{(i % 2) * 30:02d}:00Z", "window": "week", "pct": pct,
                         "resets_at": "2026-01-05T00:00:00Z", "cost": 0, "mix": {"opus": list(cum)}})
        f.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
        snaps = self.claude / "animus" / "limit-snapshots.jsonl"
        snaps.write_text("".join(json.dumps({k: r[k] for k in ("t", "window", "pct", "resets_at")}) + "\n"
                                 for r in rows), encoding="utf-8")
        out = self.run_l("calibrate", "--fit")
        m = __import__("re").search(r"cache read (\d\.\d+) \[0\.1\], output (\d+\.\d+) \[5\]", out)
        self.assertIsNotNone(m, out)
        self.assertAlmostEqual(float(m.group(1)), 0.2, delta=0.03)
        self.assertAlmostEqual(float(m.group(2)), 5.0, delta=0.5)

    def test_install_statusline_launcher(self):
        out = self.run_l("install-statusline")
        launcher = self.claude / "animus" / "statusline.py"
        self.assertTrue(launcher.exists())
        self.assertIn('"statusLine"', out)
        r = subprocess.run([sys.executable, str(launcher)], env=self.env, capture_output=True, text=True,
                           encoding="utf-8", input=json.dumps({"rate_limits": {"seven_day": {
                               "used_percentage": 7, "resets_at": int(self.now.timestamp()) + 3600}}}))
        self.assertEqual(r.stdout.strip(), "week 7%")
        self.assertEqual(self.snaps()[0]["pct"], 7)


if __name__ == "__main__":
    unittest.main()
