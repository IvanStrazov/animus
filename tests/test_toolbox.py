"""End-to-end tests for scripts/toolbox.py (stdlib unittest, no dependencies)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "toolbox.py"


class ToolboxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.box = self.tmp / "toolbox"
        self.env = dict(os.environ, TOOLBOX_DIR=str(self.box),
                        CLAUDE_ECOSYSTEM_FILE=str(self.tmp / "eco.json"), PYTHONIOENCODING="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_t(self, *args, stdin="", ok=True, env=None):
        r = subprocess.run([sys.executable, str(SCRIPT), *args], input=stdin, cwd=str(self.tmp),
                           env=dict(self.env, **(env or {})), capture_output=True, text=True, encoding="utf-8")
        if ok:
            self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def test_empty_context_and_register(self):
        out = self.run_t("context").stdout
        self.assertIn("No tools catalogued yet", out)
        eco = json.loads((self.tmp / "eco.json").read_text(encoding="utf-8"))
        self.assertIn("toolbox.py", eco["plugins"]["animus-toolbox"]["cmd"])

    def test_add_update_show_find_list(self):
        venv = self.tmp / "venv"
        venv.mkdir()
        self.run_t("add", "Faster-Whisper", "--category", "STT", "--summary", "Речь в текст, large-v3 на CUDA",
                   "--run", f"{sys.executable} -m whisper", "--path", str(venv), "--project", "voice",
                   "--body", stdin="Модели: large-v3 (3 GB)\n")
        card = (self.box / "tools" / "faster-whisper.md").read_text(encoding="utf-8")
        self.assertIn("name: Faster-Whisper", card)
        self.assertIn("category: stt", card)
        self.assertIn("Модели: large-v3", card)
        # update: only given fields change, paths are appended, notes kept without --body
        self.run_t("add", "faster-whisper", "--path", str(self.tmp), "--project", "bot")
        meta = self.run_t("show", "faster-whisper").stdout
        self.assertIn(f"paths: {venv}; {self.tmp}", meta)
        self.assertIn("projects: voice; bot", meta)
        self.assertIn("summary: Речь в текст", meta)
        self.assertIn("Модели: large-v3", meta)
        self.assertIn("updated:", meta)
        self.run_t("add", "piper", "--category", "tts", "--summary", "Text to speech, ru voices")
        self.assertIn("Faster-Whisper", self.run_t("find", "cuda").stdout)
        self.assertNotIn("piper", self.run_t("find", "cuda").stdout)
        self.assertIn("nothing matches", self.run_t("find", "zzz").stdout)
        lst = self.run_t("list").stdout.splitlines()
        self.assertEqual(lst[0].split()[0], "[stt]")
        self.assertEqual(self.run_t("list", "--category", "tts").stdout.count("\n"), 1)
        ctx = self.run_t("context").stdout
        self.assertIn("stt: Faster-Whisper — Речь в текст", ctx)
        self.assertIn("tts: piper — Text to speech", ctx)
        self.assertIn("2 tools", ctx)

    def test_context_budget(self):
        for i in range(30):
            self.run_t("add", f"tool{i}", "--category", "cli", "--summary", "x" * 100)
        ctx = self.run_t("context", env={"TOOLBOX_CONTEXT_CHARS": "300"}).stdout
        body = ctx.split("use what exists:\n", 1)[1]
        self.assertLessEqual(len(body), 310)
        self.assertNotIn("xxxx", body)  # fell back to names only

    def test_check_marks_and_clears_missing(self):
        gone = self.tmp / "gone"
        self.run_t("add", "old", "--path", str(gone), "--summary", "s")
        self.run_t("add", "fine", "--run", f'"{sys.executable}" --version', "--summary", "s")
        out = self.run_t("check").stdout
        self.assertIn("✗ old: path gone", out)
        self.assertIn("✓ fine", out)
        self.assertIn("old (missing?)", self.run_t("context").stdout)
        gone.mkdir()
        self.run_t("check", "old")
        self.assertNotIn("missing", self.run_t("show", "old").stdout)

    def test_remove_keeps_card(self):
        self.run_t("add", "tmp-tool", "--summary", "s")
        self.run_t("remove", "tmp-tool")
        self.assertFalse((self.box / "tools" / "tmp-tool.md").exists())
        self.assertEqual(len(list((self.box / "tools" / ".removed").glob("tmp-tool.*.md"))), 1)
        self.assertIn("catalog is empty", self.run_t("list").stdout)
        self.assertNotEqual(self.run_t("remove", "tmp-tool", ok=False).returncode, 0)

    def hook(self, cmd, sid="s1"):
        data = {"session_id": sid, "tool_name": "Bash", "tool_input": {"command": cmd}, "tool_response": {}}
        return self.run_t("hook-tool", stdin=json.dumps(data)).stdout

    def test_hook_detects_installs(self):
        for cmd in ("pip install faster-whisper", "python -m pip install -U piper-tts",
                    "winget install Gyan.FFmpeg", "npm install -g @anthropic-ai/foo", "ollama pull llama3",
                    "git clone https://github.com/x/y", "huggingface-cli download Systran/faster-whisper-small",
                    "curl -L -o model.onnx https://example.com/m.onnx"):
            out = self.hook(cmd, sid=cmd)
            self.assertIn("additionalContext", out, cmd)
        for cmd in ("pip install -r requirements.txt", "pip install -e .", "pip install -U pip",
                    "npm install lodash", "ls -la", "python toolbox.py add x"):
            self.assertEqual(self.hook(cmd, sid=cmd).strip(), "", cmd)

    def test_hook_caps_per_session(self):
        outs = [self.hook(f"pip install pkg{i}") for i in range(5)]
        self.assertEqual(sum(1 for o in outs if o.strip()), 3)
        self.assertTrue(self.hook("pip install other", sid="s2").strip())


if __name__ == "__main__":
    unittest.main()
