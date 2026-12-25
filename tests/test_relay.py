"""End-to-end tests for scripts/relay.py (stdlib unittest, no dependencies)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "relay.py"


def find_bash():
    if os.name != "nt":
        return shutil.which("bash")
    git = shutil.which("git")
    cands = [Path(git).resolve().parent.parent / "bin" / "bash.exe"] if git else []
    cands.append(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "bin" / "bash.exe")
    return next((str(c) for c in cands if c.is_file()), None)


BASH = find_bash()


class RelayTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.proj = self.tmp / "proj"
        self.proj.mkdir()
        self.env = dict(os.environ, JOURNAL_GLOBAL_DIR=str(self.tmp / "journal"),
                        CLAUDE_ECOSYSTEM_FILE=str(self.tmp / "eco.json"), PYTHONIOENCODING="utf-8",
                        CLAUDE_CONFIG_DIR=str(self.tmp / "claude"))
        self.env.pop("RELAY_CONTEXT_WINDOW", None)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_r(self, *args, stdin="", ok=True, cwd=None):
        r = subprocess.run([sys.executable, str(SCRIPT), *args], input=stdin, cwd=str(cwd or self.proj),
                           env=self.env, capture_output=True, text=True, encoding="utf-8")
        if ok:
            self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def ctx(self):
        return self.run_r("context", stdin=json.dumps({"cwd": str(self.proj)})).stdout

    def test_save_context_take_cycle(self):
        self.assertEqual(self.ctx(), "")  # nothing waiting: silent
        r = self.run_r("save", "--title", "Парсер: этап 2", stdin="Goal: g\nNext step: run tests")
        self.assertIn("saved 2 lines", r.stdout)
        d = self.proj / ".journal" / "relay"
        files = list(d.glob("*.md"))
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].read_text(encoding="utf-8").startswith("# Парсер: этап 2"))
        self.assertEqual((self.proj / ".journal" / ".gitignore").read_text(encoding="utf-8"), "*\n")
        out = self.ctx()
        self.assertIn('[relay] handoff waiting: "Парсер: этап 2"', out)
        self.assertIn("relay.py", out)
        taken = self.run_r("take").stdout
        self.assertIn("Next step: run tests", taken)
        self.assertIn("marked as taken", taken)
        self.assertEqual(self.ctx(), "")
        self.assertIn("taken", self.run_r("list").stdout)
        self.assertIn("no handoff waiting", self.run_r("take", ok=False).stderr)

    def test_newest_in_same_minute_show_drop_and_guard(self):
        self.assertIn("refused", self.run_r("save", "--title", "cut", stdin="Goal: g", ok=False).stderr)
        self.run_r("save", "--title", "zzz real work", stdin="Goal: g\nNext step: a")
        self.run_r("save", "--title", "aaa newest", stdin="Goal: g\nNext step: b")   # same minute
        d = self.proj / ".journal" / "relay"
        old, new = sorted(d.glob("*.md"), key=lambda f: "aaa" in f.name)
        os.utime(old, (old.stat().st_mtime - 30, old.stat().st_mtime - 30))
        self.assertIn("Next step: b", self.run_r("show").stdout)           # newest by save time, not by name
        self.assertEqual(len(list(d.glob("*.md"))), 2)                    # show does not take
        self.assertIn("dropped", self.run_r("drop", new.name).stdout)
        self.assertIn("Next step: a", self.run_r("take").stdout)

    def test_limits_and_projectless(self):
        r = self.run_r("save", "--title", "x", stdin="\n".join(["l"] * 200), ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertNotEqual(self.run_r("save", "--title", "x", stdin="", ok=False).returncode, 0)
        r = self.run_r("where", cwd=tempfile.gettempdir())
        self.assertEqual(Path(r.stdout.strip()), self.tmp / "journal" / "relay")

    def test_gather_in_git_repo(self):
        if not shutil.which("git"):
            self.skipTest("git not available")
        g = lambda *a: subprocess.run(["git", *a], cwd=str(self.proj), capture_output=True)
        g("init", "-q")
        g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "first commit")
        (self.proj / "a.txt").write_text("x", encoding="utf-8")
        (self.proj / ".journal" / "log").mkdir(parents=True)
        (self.proj / ".journal" / "STATE.md").write_text("# s\nIn progress: thing\n", encoding="utf-8")
        (self.proj / ".journal" / "log" / "2026-11.md").write_text(
            "## 2026-11-17 10:00 #t — Did a thing\nDone: x\nNext: y\n", encoding="utf-8")
        out = self.run_r("gather").stdout
        self.assertIn("first commit", out)
        self.assertIn("a.txt", out)
        self.assertIn("In progress: thing", out)
        self.assertIn("Did a thing", out)

    def test_check_safe_to_close(self):
        if not shutil.which("git"):
            self.skipTest("git not available")
        g = lambda cwd, *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                           cwd=str(cwd), capture_output=True)
        work = self.tmp / "scratch-workspaces" / "s1"   # looks like a temporary session folder
        repo = work / "repo"
        repo.mkdir(parents=True)
        bare = self.tmp / "remote.git"
        g(self.tmp, "init", "-q", "--bare", str(bare))
        g(repo, "init", "-q", "-b", "main")
        (repo / "a.txt").write_text("x", encoding="utf-8")
        g(repo, "add", "-A")
        g(repo, "commit", "-q", "-m", "c1")
        check = lambda: self.run_r("check", str(work), ok=False)

        r = check()                                      # committed, but there is no remote
        self.assertEqual(r.returncode, 1)
        self.assertIn("no remote", r.stdout)
        g(repo, "remote", "add", "origin", str(bare))
        g(repo, "push", "-q", "-u", "origin", "main")
        r = check()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("SAFE to close", r.stdout)
        self.assertIn("no handoff waiting", r.stdout)    # a note, not a blocker

        (repo / "a.txt").write_text("changed", encoding="utf-8")
        (repo / "new.txt").write_text("n", encoding="utf-8")
        r = check()
        self.assertIn("1 uncommitted change(s): a.txt", r.stdout)
        self.assertIn("1 untracked file(s): new.txt", r.stdout)
        g(repo, "add", "-A")
        g(repo, "commit", "-q", "-m", "c2")
        r = check()
        self.assertIn("ahead 1", r.stdout)               # committed but not pushed
        g(repo, "push", "-q")
        (work / "notes.md").write_text("only here", encoding="utf-8")
        r = check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("will be deleted with the session: notes.md", r.stdout)
        (work / "notes.md").unlink()
        self.assertEqual(check().returncode, 0)

    def test_check_local_repo_without_remote_is_a_note(self):
        g = lambda cwd, *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                           cwd=str(cwd), capture_output=True)
        repo = self.tmp / "projects" / "hobby"   # a kept folder, not a temporary session one
        repo.mkdir(parents=True)
        g(repo, "init", "-q", "-b", "main")
        (repo / "a.txt").write_text("x", encoding="utf-8")
        g(repo, "add", "-A")
        g(repo, "commit", "-q", "-m", "c1")
        r = self.run_r("check", str(repo), ok=False)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("· hobby: no remote", r.stdout)
        self.assertIn("SAFE to close", r.stdout)
        (repo / "a.txt").write_text("changed", encoding="utf-8")
        r = self.run_r("check", str(repo), ok=False)
        self.assertEqual(r.returncode, 0, r.stdout)        # a kept folder loses nothing when the session goes
        self.assertIn("! hobby: 1 uncommitted change(s): a.txt", r.stdout)
        self.assertIn("Not backed up yet", r.stdout)

    @unittest.skipUnless(BASH, "bash not available")
    def test_hook_command_runs(self):
        self.run_r("save", "--title", "Hooked", stdin="Goal: g\nNext step: x")
        hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))
        cmd = next(h["command"] for h in hooks["hooks"]["SessionStart"][0]["hooks"] if "/scripts/relay.py" in h["command"])
        env = dict(self.env, CLAUDE_PLUGIN_ROOT=ROOT.as_posix())
        r = subprocess.run([BASH, "-c", cmd], input=json.dumps({"cwd": str(self.proj)}), cwd=str(self.proj),
                           env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('"Hooked"', r.stdout)

    def transcript(self, *tokens, sidechain=0):
        t = self.tmp / "t.jsonl"
        lines = [json.dumps({"type": "user", "message": {"role": "user", "content": "hi"}})]
        for n in tokens:
            lines.append(json.dumps({"type": "assistant", "message": {"role": "assistant", "model": "m", "usage": {
                "input_tokens": 2, "cache_read_input_tokens": n - 2, "cache_creation_input_tokens": 0}}}))
        if sidechain:
            lines.append(json.dumps({"type": "assistant", "isSidechain": True, "message": {
                "usage": {"input_tokens": sidechain}}}))
        t.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return t

    def stop(self, t, sid="s1", **extra):
        payload = dict({"session_id": sid, "transcript_path": str(t)}, **extra)
        r = self.run_r("stop", stdin=json.dumps(payload))
        return json.loads(r.stdout) if r.stdout.strip() else None

    def test_stop_offers_once_per_threshold(self):
        self.env["RELAY_STATE_FILE"] = str(self.tmp / "offers.json")
        self.assertIsNone(self.stop(self.transcript(50_000, 90_000)))            # 45%: quiet
        out = self.stop(self.transcript(50_000, 110_000, sidechain=150_000))     # 55%, sidechain ignored
        self.assertEqual(out["decision"], "block")
        self.assertIn("55% full", out["reason"])
        self.assertIn("80%", out["reason"])
        self.assertIsNone(self.stop(self.transcript(120_000)))                   # already offered at 50
        self.assertIsNotNone(self.stop(self.transcript(120_000), sid="other"))   # per session
        out = self.stop(self.transcript(170_000))                                # 85%: second offer
        self.assertIn("don't ask again in this session", out["reason"])
        self.assertIsNone(self.stop(self.transcript(190_000)))
        self.assertIsNone(self.stop(self.transcript(40_000)))                    # compacted: reset
        self.assertIsNotNone(self.stop(self.transcript(105_000)))

    def test_stop_fork_keeps_the_offer_clear_resets_it(self):
        self.env["RELAY_STATE_FILE"] = str(self.tmp / "offers.json")

        def tr(name, first_uuid, derived=None, tokens=110_000):
            t = self.tmp / f"{name}.jsonl"
            lines = []
            if derived:
                lines.append(json.dumps({"type": "derived-from", "sessionId": name, "sessions": derived}))
            lines.append(json.dumps({"type": "user", "uuid": first_uuid, "message": {"content": "hi"}}))
            lines.append(json.dumps({"type": "assistant", "uuid": first_uuid + "-a", "message": {
                "model": "m", "usage": {"input_tokens": 2, "cache_read_input_tokens": tokens - 2}}}))
            t.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return t
        self.assertIsNotNone(self.stop(tr("a", "u1"), sid="a"))                    # 55%: offered
        # the app forks the session: new id, same conversation -> no second offer at 57%
        fork = tr("b", "u1", [{"id": "a", "via": "fork"}], tokens=114_000)
        self.assertIsNone(self.stop(fork, sid="b"))
        self.assertIsNone(self.stop(tr("c", "u1", tokens=114_000), sid="c"))       # same first message, no record
        # after /clear the conversation is new: offer again
        cleared = tr("d", "u9", [{"id": "b", "via": "clear"}], tokens=114_000)
        self.assertIsNotNone(self.stop(cleared, sid="d"))
        self.assertIsNotNone(self.stop(tr("e", "u1", [{"id": "a", "via": "fork"}], tokens=170_000), sid="e"))  # 85%

    def test_stop_window_loop_guard_and_off(self):
        self.env["RELAY_STATE_FILE"] = str(self.tmp / "offers.json")
        self.assertIsNone(self.stop(self.transcript(300_000)))                   # 1M window: 30%
        self.assertIsNone(self.stop(self.transcript(150_000), sid="g", stop_hook_active=True))
        self.assertIsNone(self.run_r("stop", stdin="not json").stdout.strip() or None)
        self.env["RELAY_CONTEXT_WINDOW"] = "100000"
        self.assertIn("60% full", self.stop(self.transcript(60_000), sid="w")["reason"])
        self.env["RELAY_OFFER_AT"] = "0"
        self.assertIsNone(self.stop(self.transcript(99_000), sid="off"))

    def test_stop_hook_command_runs(self):
        hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))
        cmd = next(h["command"] for h in hooks["hooks"]["Stop"][0]["hooks"] if "/scripts/relay.py" in h["command"])
        env = dict(self.env, CLAUDE_PLUGIN_ROOT=ROOT.as_posix(), RELAY_STATE_FILE=str(self.tmp / "o.json"))
        payload = json.dumps({"session_id": "h", "transcript_path": str(self.transcript(150_000))})
        r = subprocess.run([BASH, "-c", cmd], input=payload, cwd=str(self.proj),
                           env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["decision"], "block")

    def test_context_after_clear_takes_fresh_handoff(self):
        self.run_r("save", "--title", "Old", stdin="Goal: g\nNext step: old")
        d = self.proj / ".journal" / "relay"
        old = next(d.glob("*.md"))
        t = old.stat().st_mtime - 3600
        os.utime(old, (t, t))
        clear = json.dumps({"cwd": str(self.proj), "source": "clear"})
        out = self.run_r("context", stdin=clear).stdout                       # only a stale one: just listed
        self.assertNotIn("Continuing after /clear", out)
        self.assertIn('handoff waiting: "Old"', out)
        self.run_r("save", "--title", "Fresh", stdin="Goal: g\nNext step: run the tests")
        out = self.run_r("context", stdin=json.dumps({"cwd": str(self.proj), "source": "startup"})).stdout
        self.assertNotIn("Continuing after /clear", out)                     # plain start: not taken
        self.assertIn("only a go-ahead", out)                                # ...but «го» means take it
        self.assertIn('newest handoff ("Fresh")', out)
        out = self.run_r("context", stdin=clear).stdout
        self.assertIn("[relay] Continuing after /clear", out)
        self.assertIn("Next step: run the tests", out)
        self.assertIn('handoff waiting: "Old"', out)
        self.assertFalse(any("fresh" in f.name for f in d.glob("*.md")))
        self.assertTrue(any("fresh" in f.name for f in (d / "taken").glob("*.md")))
        self.assertNotIn("Continuing", self.run_r("context", stdin=clear).stdout)  # once only

    def test_pending_choice_is_asked_again(self):
        clear = json.dumps({"cwd": str(self.proj), "source": "clear"})
        body = "Goal: g\nPending choice: how deep?\n- A: full (recommended)\n- B: short\nNext step: ask the pending choice"
        self.run_r("save", "--title", "Choice", stdin=body)
        out = self.run_r("context", stdin=clear).stdout
        self.assertIn("has NOT answered", out)
        self.assertNotIn("before that yes, start nothing", out)
        self.assertIn("- B: short", out)
        self.run_r("save", "--title", "Choice 2", stdin=body.replace("Pending choice: how deep?", "**Pending choice:**"))
        out = self.run_r("context", stdin="{}").stdout
        self.assertIn("before that yes, start nothing", out)
        self.assertIn("a go-ahead does not pick one", out)
        self.assertIn("has NOT answered", self.run_r("take").stdout)
        for i, none in enumerate(("", "Pending choice: none\n", "Pending choice: нет.\n", "Pending choice: —\n")):
            self.run_r("save", "--title", f"Plain {i}", stdin=f"Goal: g\n{none}Next step: x")
            out = self.run_r("context", stdin=clear).stdout
            self.assertIn("before that yes, start nothing", out)
            self.assertNotIn("has NOT answered", out)

    def test_stop_window_from_settings(self):
        self.env["RELAY_STATE_FILE"] = str(self.tmp / "offers.json")
        user = self.tmp / "claude"
        user.mkdir()
        (self.proj / ".claude").mkdir()

        def put(f, v):
            f.write_text(json.dumps({"autoCompactWindow": v}) if not isinstance(v, str) or v == "auto"
                         else v, encoding="utf-8")
        put(user / "settings.json", 400_000)
        payload = {"cwd": str(self.proj)}
        self.assertIsNone(self.stop(self.transcript(121_000), sid="a", **payload))   # 30% of 400k: quiet
        out = self.stop(self.transcript(200_000), sid="a", **payload)                 # 50%: offer
        self.assertIn("50% full (~200k of 400k tokens, autoCompactWindow)", out["reason"])
        put(self.proj / ".claude" / "settings.local.json", 250_000)                   # project wins
        self.assertIn("of 250k", self.stop(self.transcript(200_000), sid="b", **payload)["reason"])
        put(self.proj / ".claude" / "settings.local.json", {"m": {"autoCompactWindow": 500_000}})
        self.assertIn("of 500k", self.stop(self.transcript(300_000), sid="c", **payload)["reason"])
        put(self.proj / ".claude" / "settings.local.json", {"other-model": 100_000})  # no entry: user's 400k
        self.assertIn("of 400k", self.stop(self.transcript(200_000), sid="d", **payload)["reason"])
        put(self.proj / ".claude" / "settings.local.json", "auto")                    # ignored
        put(user / "settings.local.json", "{broken json")                             # ignored
        put(self.proj / ".claude" / "settings.json", 50_000)                          # out of range: ignored
        self.assertIn("of 400k", self.stop(self.transcript(200_000), sid="e", **payload)["reason"])
        self.env["RELAY_CONTEXT_WINDOW"] = "100000"                                   # env beats settings
        self.assertIn("RELAY_CONTEXT_WINDOW", self.stop(self.transcript(60_000), sid="f", **payload)["reason"])
        del self.env["RELAY_CONTEXT_WINDOW"]
        (user / "settings.json").unlink()                                             # nothing: default 200k
        self.assertIn("of 200k tokens, default", self.stop(self.transcript(110_000), sid="g", **payload)["reason"])

    def test_stop_window_reported_by_app(self):
        self.env["RELAY_STATE_FILE"] = str(self.tmp / "offers.json")
        self.env["RELAY_WINDOW_FILE"] = str(self.tmp / "window.json")
        user = self.tmp / "claude"
        user.mkdir()
        (user / "settings.json").write_text(json.dumps({"autoCompactWindow": 400_000}), encoding="utf-8")
        payload = {"cwd": str(self.proj)}
        out = self.stop(self.transcript(200_000), sid="a", **payload)["reason"]      # settings: 50%
        self.assertIn("get_usage", out)                                               # asks to check
        self.assertIn("window <contextWindow> --model m", out)
        self.assertIn("under 50%", out)
        self.assertIn("remembered for m", self.run_r("window", "1000000", "--model", "m").stdout)
        self.assertIsNone(self.stop(self.transcript(210_000), sid="a", **payload))  # 21% of 1M: quiet
        out = self.stop(self.transcript(500_000), sid="a", **payload)["reason"]      # 50% of 1M: offer
        self.assertIn("of 1000k tokens, reported by the app", out)
        self.assertNotIn("get_usage", out)                                            # no second check
        (user / "settings.json").write_text(json.dumps({"autoCompactWindow": 300_000}), encoding="utf-8")
        self.assertIn("of 300k tokens, autoCompactWindow",                            # setting changed
                      self.stop(self.transcript(160_000), sid="b", **payload)["reason"])
        self.assertNotEqual(self.run_r("window", "0", ok=False).returncode, 0)

    def test_clear_finds_handoff_saved_in_a_child_project(self):
        # session started in a folder of repos, handoff saved from inside one repo (the shell's cwd)
        child = self.proj / "repo"
        (child / ".git").mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(child)], capture_output=True)
        self.run_r("save", "--title", "Child work", stdin="Goal: g\nNext step: go on", cwd=child)
        cd = child / ".journal" / "relay"
        self.assertEqual(len(list(cd.glob("*.md"))), 1)
        out = self.run_r("context", stdin=json.dumps({"cwd": str(self.proj), "source": "startup"})).stdout
        self.assertIn('handoff waiting in repo: "Child work"', out)
        self.assertIn("take \"", out)                                         # take by full path
        out = self.run_r("context", stdin=json.dumps({"cwd": str(self.proj), "source": "clear"})).stdout
        self.assertIn("Continuing after /clear", out)
        self.assertIn("Next step: go on", out)
        self.assertEqual(list(cd.glob("*.md")), [])
        self.assertEqual(len(list((cd / "taken").glob("*.md"))), 1)
        out = self.run_r("context", stdin=json.dumps({"cwd": str(self.proj), "source": "clear"})).stdout
        self.assertIn("no handoff was saved", out)                            # says so instead of a blank start
        # and the reverse: saved in the parent, session cleared inside the child
        self.run_r("save", "--title", "Parent work", stdin="Goal: g\nNext step: p")
        out = self.run_r("context", stdin=json.dumps({"cwd": str(child), "source": "clear"}), cwd=child).stdout
        self.assertIn("Next step: p", out)
        # take FILE by full path marks it taken in its own folder
        self.run_r("save", "--title", "Third", stdin="Goal: g\nNext step: t", cwd=child)
        f = next(cd.glob("*.md"))
        self.assertIn("Next step: t", self.run_r("take", f.as_posix()).stdout)
        self.assertFalse(f.exists())

    def test_context_without_handoff_is_silent(self):
        self.assertEqual(self.ctx().strip(), "")


if __name__ == "__main__":
    unittest.main()
