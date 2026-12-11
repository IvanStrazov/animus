"""End-to-end tests for scripts/coach.py (stdlib unittest, no dependencies)."""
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
SCRIPT = ROOT / "scripts" / "coach.py"
OPUS = "claude-opus-5-5"


def iso(d):
    return d.astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z")


class Transcript:
    """Builds a fake Claude Code transcript, one event at a time."""

    def __init__(self, start, cwd):
        self.t, self.cwd, self.lines, self.n = start, str(cwd), [], 0

    def _rec(self, d, minutes):
        self.t += dt.timedelta(minutes=minutes)
        d.update(timestamp=iso(self.t), cwd=self.cwd)
        self.lines.append(d)

    def prompt(self, text, minutes=0.5):
        self._rec({"type": "user", "message": {"role": "user", "content": text}}, minutes)

    def resp(self, ctx, write=0, ttl1h=False, model=OPUS, minutes=0.5, tool=None, path=None):
        self.n += 1
        u = {"input_tokens": 10, "cache_read_input_tokens": ctx - write - 10, "cache_creation_input_tokens": write,
             "output_tokens": 200,
             "cache_creation": {"ephemeral_1h_input_tokens": write if ttl1h else 0,
                                "ephemeral_5m_input_tokens": 0 if ttl1h else write}}
        content = [{"type": "text", "text": "ok"}]
        if tool:
            content.append({"type": "tool_use", "id": f"tu{self.n}", "name": tool,
                            "input": {"file_path": path} if path else {"command": "x"}})
        self._rec({"type": "assistant", "message": {"id": f"m{self.n}", "model": model, "usage": u,
                                                     "content": content}}, minutes)

    def result(self, chars, text=None):
        body = text if text is not None else "x" * chars
        self._rec({"type": "user", "toolUseResult": {}, "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": f"tu{self.n}", "content": body}]}}, 0.1)

    def interrupt(self):
        self._rec({"type": "user", "message": {"role": "user", "content": [
            {"type": "text", "text": "[Request interrupted by user]"}]}}, 0.1)

    def compact(self, pre):
        self._rec({"type": "system", "subtype": "compact_boundary", "compactMetadata": {"preTokens": pre}}, 0.1)

    def write(self, f):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in self.lines) + "\n", encoding="utf-8")
        return f


class CoachTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.claude = self.tmp / "claude"
        self.proj = self.tmp / "work" / "bot"
        self.proj.mkdir(parents=True)
        self.env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.claude),
                        JOURNAL_GLOBAL_DIR=str(self.tmp / "journal"),
                        ANIMUS_LIMITS_FILE=str(self.tmp / "limits.json"),
                        ANIMUS_LIMIT_SNAPSHOTS=str(self.tmp / "snaps.jsonl"),
                        ANIMUS_COACH_FILE=str(self.tmp / "coach.json"),
                        CLAUDE_ECOSYSTEM_FILE=str(self.tmp / "eco.json"),
                        PYTHONIOENCODING="utf-8")
        for k in ("RELAY_CONTEXT_WINDOW", "COACH_PER_DAY", "COACH_BIG_CHARS", "COACH_PAUSE_MIN_CTX"):
            self.env.pop(k, None)
        self.now = dt.datetime.now().astimezone().replace(microsecond=0)
        self.pdir = self.claude / "projects" / "p"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_c(self, *args, stdin=None, ok=True):
        r = subprocess.run([sys.executable, str(SCRIPT), *args], env=self.env, input=stdin,
                           capture_output=True, text=True, encoding="utf-8")
        if ok:
            self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def scan(self):
        return json.loads(self.run_c("scan"))

    def test_scan_counts_each_kind(self):
        t = Transcript(self.now - dt.timedelta(hours=5), self.proj)
        t.prompt("сделай отчёт")
        t.resp(40_000, write=40_000, tool="Read", path="/a/big.md")
        t.result(80_000)                                    # big output (~23k tokens)
        for _ in range(30):
            t.resp(150_000)                                 # 75% of 200k: past 50%
        t.prompt("нет, не то — нужен отчёт по неделе")      # a correction after the first prompt
        t.resp(150_000, write=140_000, minutes=20)          # 20 min > 5 min TTL: cold cache
        t.resp(150_000, tool="Read", path="/a/x.py")
        t.result(4_000)
        t.resp(150_000, tool="Read", path="/a/x.py")
        t.result(4_000)
        t.resp(150_000, tool="Read", path="/a/x.py")
        t.result(4_000)
        t.prompt("ещё раз")
        t.resp(150_000)
        t.interrupt()
        t.prompt("Нет, продолжаем")                         # answer to a question: not a correction
        t.resp(150_000)
        t.compact(190_000)
        t.write(self.pdir / "s1.jsonl")
        sub = Transcript(self.now - dt.timedelta(hours=4), self.proj)
        sub.resp(20_000, write=20_000)
        sub.write(self.pdir / "s1" / "subagents" / "agent-1.jsonl")
        f = self.scan()
        self.assertEqual(f["sessions"], 1)
        self.assertGreater(f["context"]["turns_past_50pct"], 5)
        self.assertGreater(f["context"]["handoff_at_50pct_would_save"]["wt"], 0)
        self.assertEqual(f["context"]["auto_compactions"], 1)
        self.assertEqual(f["context"]["avg_tokens_before_compaction"], 190_000)
        self.assertEqual(f["pause"]["count"], 1)
        self.assertEqual(f["pause"]["longest_min"], 20)
        self.assertGreater(f["pause"]["handoff_before_break_would_save"]["wt"], 0)
        self.assertEqual(f["big"]["count"], 1)
        self.assertIn("Read", f["big"]["by_tool"])
        self.assertEqual(f["rereads"]["files"][0]["file"], "x.py")
        self.assertEqual(f["rereads"]["files"][0]["reads"], 3)
        self.assertGreater(f["models"]["opus_in_subagents"]["wt"], 0)
        whys = sorted(m["then"] for m in f["prompts"]["worst"])
        self.assertEqual(whys, ["correction", "interrupt"])  # «Нет, продолжаем» is not counted
        self.assertTrue(any(m["prompt"] == "сделай отчёт" for m in f["prompts"]["worst"]))
        self.assertNotIn("$", json.dumps(f))
        self.assertIsNone(f["total"]["week_pct"])            # no calibration yet
        tips = self.run_c("tips").splitlines()
        self.assertTrue(1 <= len(tips) <= 3, tips)
        self.assertTrue(all(" wt" in l for l in tips))
        self.run_c("mute", "brief")
        self.assertEqual(self.run_c("tips").strip(), "")

    def test_tips_skip_muted_and_small(self):
        t = Transcript(self.now - dt.timedelta(hours=2), self.proj)
        t.prompt("go")
        t.resp(10_000, write=10_000)
        t.write(self.pdir / "s2.jsonl")
        self.assertEqual(self.run_c("tips").strip(), "")     # nothing worth saying

    def hook_prompt(self, transcript, prompt="продолжим", sid="s"):
        out = self.run_c("hook-prompt", stdin=json.dumps({"transcript_path": str(transcript), "session_id": sid,
                                                           "prompt": prompt}))
        return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out.strip() else None

    def test_hook_prompt_after_cold_cache(self):
        t = Transcript(self.now - dt.timedelta(minutes=30), self.proj)
        t.prompt("go")
        t.resp(150_000, write=150_000)
        f = t.write(self.pdir / "s3.jsonl")
        hint = self.hook_prompt(f)
        self.assertIn("[coach]", hint)
        self.assertIn("~150k", hint)
        self.assertIn("5 minutes", hint)
        self.assertNotIn("$", hint)
        self.assertIsNone(self.hook_prompt(f))               # once per session
        self.assertIsNotNone(self.hook_prompt(f, sid="other"))
        self.assertIsNone(self.hook_prompt(f, sid="third"))  # 2 a day
        self.env["COACH_PER_DAY"] = "5"
        self.assertIsNone(self.hook_prompt(f, sid="u", prompt="срочно почини"))  # urgent: quiet
        self.run_c("mute", "pause")
        self.assertIsNone(self.hook_prompt(f, sid="v"))
        self.run_c("unmute", "pause")
        self.assertIsNotNone(self.hook_prompt(f, sid="v"))

    def test_hook_prompt_quiet_cases(self):
        t = Transcript(self.now - dt.timedelta(minutes=30), self.proj)
        t.prompt("go")
        t.resp(150_000, write=150_000, ttl1h=True)           # 1-hour cache, 30 min: still warm
        self.assertIsNone(self.hook_prompt(t.write(self.pdir / "s4.jsonl")))
        t = Transcript(self.now - dt.timedelta(minutes=30), self.proj)
        t.prompt("go")
        t.resp(20_000, write=20_000)                         # small context: not worth a hint
        self.assertIsNone(self.hook_prompt(t.write(self.pdir / "s5.jsonl")))
        self.assertEqual(self.run_c("hook-prompt", stdin="not json").strip(), "")   # never breaks a turn

    def test_hook_tool_big_output(self):
        def hook(chars, sid="s"):
            out = self.run_c("hook-tool", stdin=json.dumps({"tool_name": "Read", "session_id": sid,
                                                             "tool_response": {"content": "y" * chars}}))
            return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out.strip() else None
        self.assertIsNone(hook(1000))
        first = hook(100_000)
        self.assertIn("Read output was ~28k tokens", first)
        self.assertIn("ONE short line", first)
        second = hook(100_000)                               # Claude still gets it, the user doesn't
        self.assertIn("Say nothing about it to the user", second)
        self.run_c("mute", "big")
        self.assertIsNone(hook(100_000))
        st = self.run_c("status")
        self.assertIn("muted: big", st)

    def test_hooks_registered(self):
        h = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        self.assertIn('coach.py" hook-prompt', h["UserPromptSubmit"][0]["hooks"][0]["command"])
        self.assertIn('coach.py" hook-tool', h["PostToolUse"][0]["hooks"][0]["command"])


if __name__ == "__main__":
    unittest.main()
