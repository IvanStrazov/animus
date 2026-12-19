"""End-to-end tests for scripts/memopt.py (stdlib unittest, no dependencies)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "memopt.py"

NOTE = """---
name: {name}
description: {desc}
metadata:
  type: project
---

{body}
"""


class MemoptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.claude = self.tmp / "claude"
        self.proj = self.tmp / "invest-bot"
        self.proj.mkdir()
        self.mem = self.claude / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(self.proj.resolve())) / "memory"
        self.mem.mkdir(parents=True)
        self.env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.claude), TOOLBOX_DIR=str(self.tmp / "toolbox"),
                        JOURNAL_GLOBAL_DIR=str(self.tmp / "journal"), CLAUDE_ECOSYSTEM_FILE=str(self.tmp / "eco.json"),
                        PYTHONIOENCODING="utf-8")
        self.env.pop("MEMOPT_DIR", None)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def note(self, name, desc, body="text"):
        (self.mem / f"{name}.md").write_text(NOTE.format(name=name, desc=desc, body=body), encoding="utf-8")

    def index(self, *lines):
        (self.mem / "MEMORY.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def run_m(self, *args, stdin="", env=None):
        r = subprocess.run([sys.executable, str(SCRIPT), *args], input=stdin, cwd=str(self.proj),
                           env=dict(self.env, **(env or {})), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_context_rule_and_threshold(self):
        self.index("- [A](a.md) — a")
        out = self.run_m("context", stdin=json.dumps({"cwd": str(self.proj)}))
        self.assertIn("Routing for new auto-memory notes", out)
        self.assertNotIn("offer the user a memory optimization", out)
        self.index(*[f"- [N{i}](n{i}.md) — hook" for i in range(120)])  # 120/200 lines = 60%
        out = self.run_m("context", stdin=json.dumps({"cwd": str(self.proj)}))
        self.assertIn("60% full", out)
        self.assertIn("offer the user a memory optimization", out)

    def test_status_lists_notes(self):
        self.note("deepseek-budget", "DeepSeek balance ~$60")
        self.index("- [DeepSeek budget](deepseek-budget.md) — balance")
        out = self.run_m("status")
        self.assertIn(str(self.mem), out)
        self.assertIn("deepseek-budget.md [project]", out)

    def test_to_journal(self):
        self.note("invest-bot-macro", "planned macro news layer", "line\n" * 30)
        self.note("keep", "about the user")
        self.index("- [Macro](invest-bot-macro.md) — planned", "- [Keep](keep.md) — user")
        self.run_m("to-journal", "invest-bot-macro", "--project", str(self.proj), "--tags", "invest-bot,memory")
        self.assertFalse((self.mem / "invest-bot-macro.md").exists())
        idx = (self.mem / "MEMORY.md").read_text(encoding="utf-8")
        self.assertNotIn("invest-bot-macro", idx)
        self.assertIn("keep.md", idx)
        j = self.proj / ".journal"
        self.assertTrue((j / "data" / "memory-invest-bot-macro.md").is_file())
        self.assertIn("#invest-bot #memory", (j / "INDEX.md").read_text(encoding="utf-8"))
        log = next((j / "log").glob("*.md")).read_text(encoding="utf-8")
        self.assertIn("Full note: .journal/data/memory-invest-bot-macro.md", log)
        baks = list((self.claude / "backups" / "memory").rglob("invest-bot-macro.md"))
        self.assertEqual(len(baks), 1)

    def test_to_tool_creates_card_and_link(self):
        self.note("deepseek-budget", "DeepSeek balance ~$60", "Balance about $60.")
        self.index("- [DeepSeek budget](deepseek-budget.md) — balance, cost stop")
        self.run_m("to-tool", "deepseek-budget", "--tool", "deepseek", "--category", "llm")
        card = (self.tmp / "toolbox" / "tools" / "deepseek.md").read_text(encoding="utf-8")
        self.assertIn("category: llm", card)
        self.assertIn("Balance about $60.", card)
        idx = (self.mem / "MEMORY.md").read_text(encoding="utf-8")
        self.assertIn("## Tools", idx)
        self.assertIn("deepseek.md) — balance, cost stop", idx)
        self.assertNotIn("deepseek-budget.md", idx)
        self.assertFalse((self.mem / "deepseek-budget.md").exists())

    def test_hook_tool(self):
        self.note("x", "d")
        self.index("- [X](x.md) — x")
        data = {"session_id": "s1", "tool_input": {"file_path": str(self.mem / "x.md")}}
        out = self.run_m("hook-tool", stdin=json.dumps(data))
        self.assertIn("project's journal", out)
        self.assertEqual(self.run_m("hook-tool", stdin=json.dumps(data)), "")  # once a session
        other = {"session_id": "s1", "tool_input": {"file_path": str(self.proj / "a.py")}}
        self.assertEqual(self.run_m("hook-tool", stdin=json.dumps(other)), "")


if __name__ == "__main__":
    unittest.main()
