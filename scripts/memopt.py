#!/usr/bin/env python3
"""animus memory-optimization: keep Claude Code's auto-memory small by moving notes where they belong.

Auto-memory lives in ~/.claude/projects/<sanitized project path>/memory/: MEMORY.md (the index, one
line per note, loaded at every session start, only its first 200 lines / 25 KB) plus one file per note.
Notes about one project's work belong in that project's journal; notes about a tool belong in its
toolbox card. This script measures how full MEMORY.md is and moves notes; Claude decides what goes where.

Commands:
  context                          SessionStart hook: the routing rule in one line, plus an offer to
                                   optimize when MEMORY.md is fuller than the threshold
  hook-tool                        PostToolUse hook (Write/Edit): after a note is written into memory,
                                   remind the routing rule once a session and offer optimization past the threshold
  status [--dir D]                 fill %, every note with its type, and hints (project / tool it mentions)
  to-journal NOTE --project DIR [--tags a,b]
                                   move a note into DIR's journal (full text in .journal/data/memory-NOTE.md
                                   + an entry), drop it and its index line from memory
  to-tool NOTE --tool NAME [--category C] [--summary S]
                                   append a note to the toolbox card NAME (created if missing), replace its
                                   index line with a link to the card under "## Tools"
Every move first copies MEMORY.md and the note to ~/.claude/backups/memory/<memory>/<time>/.

Env: MEMOPT_THRESHOLD (% , default 50), MEMOPT_MAX_LINES (200), MEMOPT_MAX_KB (25) - the load limit
the % is measured against; MEMOPT_DIR forces the memory folder; CLAUDE_CONFIG_DIR, TOOLBOX_DIR,
JOURNAL_GLOBAL_DIR as in the other animus scripts. Standard library only, Python 3.9+.
"""
import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def _int_env(name, default):
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


THRESHOLD = _int_env("MEMOPT_THRESHOLD", 50)
MAX_LINES = _int_env("MEMOPT_MAX_LINES", 200)
MAX_BYTES = _int_env("MEMOPT_MAX_KB", 25) * 1024
CLAUDE_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
STATE_FILE = CLAUDE_DIR / "animus-memopt-state.json"
HERE = Path(__file__).resolve().parent
SCRIPT = Path(__file__).resolve()
JOURNAL = HERE / "journal.py"
LINK_RE = re.compile(r"\[([^\]]*)\]\(([^)]+)\)")

for _s in (sys.stdin, sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass


# ---------- locating memory ----------

def sanitize(p):
    """Claude Code's folder name for a project: every character but A-Z a-z 0-9 becomes '-'."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(p))


def _git_root(p):
    try:
        top = subprocess.run(["git", "-C", str(p), "rev-parse", "--show-toplevel"], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=5).stdout.strip()
        return Path(top).resolve() if top else None
    except Exception:
        return None


def memory_dir(cwd=None, explicit=None):
    """The memory folder of the project at cwd: the first existing one for cwd, its git root, or a parent."""
    if explicit or os.environ.get("MEMOPT_DIR"):
        return Path(explicit or os.environ["MEMOPT_DIR"]).expanduser()
    p = Path(cwd or os.getcwd()).resolve()
    cands = [p]
    g = _git_root(p)
    if g and g != p:
        cands.append(g)
    cands += [q for q in p.parents if q != Path(q.anchor)]
    base = CLAUDE_DIR / "projects"
    for c in cands:
        d = base / sanitize(c) / "memory"
        if d.is_dir():
            return d
    return base / sanitize(p) / "memory"


def is_memory_file(path):
    try:
        p = Path(path).resolve()
        base = (CLAUDE_DIR / "projects").resolve()
    except (OSError, RuntimeError):
        return False
    return p.parent.name == "memory" and p.parent.parent.parent == base


def fill(mdir):
    idx = mdir / "MEMORY.md"
    if not idx.is_file():
        return 0, 0, 0
    raw = idx.read_bytes()
    lines = len(raw.decode("utf-8", "replace").splitlines())
    pct = max(lines / MAX_LINES if MAX_LINES else 0, len(raw) / MAX_BYTES if MAX_BYTES else 0) * 100
    return lines, len(raw), round(pct)


# ---------- notes ----------

def parse_note(path):
    text = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    meta, body = {}, text
    m = re.match(r"\A---\n(.*?)\n---\n?(.*)\Z", text, re.S)
    if m:
        for line in m.group(1).splitlines():
            k, sep, v = line.strip().partition(":")
            if sep and k and v.strip() and k not in meta:
                meta[k] = v.strip().strip('"')
        body = m.group(2)
    meta.setdefault("name", path.stem)
    return meta, body.strip("\n")


def notes(mdir):
    return [p for p in sorted(mdir.glob("*.md")) if p.name != "MEMORY.md"] if mdir.is_dir() else []


def index_lines(mdir):
    idx = mdir / "MEMORY.md"
    return idx.read_text(encoding="utf-8", errors="replace").splitlines() if idx.is_file() else []


def links_to(line, fname):
    return any(Path(t.strip()).name == fname for _, t in LINK_RE.findall(line))


def find_note(mdir, name):
    for c in (mdir / name, mdir / f"{name}.md"):
        if c.is_file() and c.name != "MEMORY.md":
            return c
    sys.exit(f"[memory] no note {name!r} in {mdir}")


def backup(mdir, note):
    dest = CLAUDE_DIR / "backups" / "memory" / mdir.parent.name / dt.datetime.now().strftime("%Y-%m-%d-%H%M%S-%f")
    dest.mkdir(parents=True, exist_ok=True)
    for f in (mdir / "MEMORY.md", note):
        if f.is_file():
            shutil.copy2(f, dest / f.name)
    return dest


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def drop_index(mdir, fname):
    """Remove the index lines that link to fname; return the first one's hook text."""
    lines, hook, keep = index_lines(mdir), "", []
    for l in lines:
        if links_to(l, fname):
            if not hook:
                hook = l.split(")", 1)[-1].strip(" —-–")
            continue
        keep.append(l)
    if lines:
        write_text(mdir / "MEMORY.md", "\n".join(keep).rstrip("\n") + "\n")
    return hook


def add_to_section(mdir, heading, line):
    lines = index_lines(mdir)
    if heading not in lines:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ["", heading, line]
    else:
        i = lines.index(heading) + 1
        while i < len(lines) and lines[i].startswith("- "):
            i += 1
        lines.insert(i, line)
    write_text(mdir / "MEMORY.md", "\n".join(lines) + "\n")


# ---------- known projects and tools ----------

def known_projects():
    try:
        sys.path.insert(0, str(HERE))
        import brief
        js = brief.journals()
        g = brief.path_key(brief.JOURNAL_GLOBAL)
    except Exception:
        return []
    return [(j.parent.name, j.parent) for j in js if brief.path_key(j) != g]


def toolbox():
    sys.path.insert(0, str(HERE))
    import toolbox as tb
    return tb


def known_tools():
    try:
        return [m["name"] for m, _ in toolbox().all_cards()]
    except Exception:
        return []


def mentions(text, names):
    t = text.lower()
    return [n for n in names if len(n) >= 3 and re.search(r"(?<![a-z0-9])" + re.escape(n.lower()) + r"(?![a-z0-9])", t)]


# ---------- commands ----------

def cmd_status(a):
    mdir = memory_dir(explicit=a.dir)
    lines, size, pct = fill(mdir)
    verdict = "optimization recommended" if pct > THRESHOLD else "optimization not needed"
    print(f"[memory] dir: {mdir}")
    print(f"MEMORY.md: {lines} lines, {size} B = {pct}% of the load limit ({MAX_LINES} lines / "
          f"{MAX_BYTES // 1024} KB); threshold {THRESHOLD}% -> {verdict}")
    projs, tools = known_projects(), known_tools()
    idx = "\n".join(index_lines(mdir))
    ns = notes(mdir)
    print(f"Notes ({len(ns)}):")
    for p in ns:
        meta, body = parse_note(p)
        blob = " ".join((p.stem, meta.get("name", ""), meta.get("description", ""), body))
        hints = [f"project {n}" for n in mentions(blob, [n for n, _ in projs])]
        hints += [f"tool {n}" for n in mentions(blob, tools)]
        flags = "" if links_to(idx, p.name) else " (not in index)"
        print(f"  {p.name} [{meta.get('type', '?')}] {len(body.splitlines())} lines{flags} — "
              f"{meta.get('description', '')[:140]}" + (f"  => {', '.join(hints)}" if hints else ""))
    dead = [t for _, t in LINK_RE.findall(idx) if not t.startswith(("http", "/", "~")) and ":" not in t
            and not (mdir / t).exists()]
    if dead:
        print("Index links to missing files: " + ", ".join(dead))
    print("Projects with journals: " + ("; ".join(f"{n} = {d}" for n, d in projs) or "none found"))
    print("Toolbox cards: " + (", ".join(tools) or "none"))


def _journal(args, cwd, stdin=""):
    r = subprocess.run([sys.executable, str(JOURNAL), *args], cwd=str(cwd), input=stdin, capture_output=True,
                       text=True, encoding="utf-8", env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    if r.returncode:
        sys.exit(f"[memory] journal failed: {r.stderr.strip() or r.stdout.strip()}")
    return r.stdout.strip()


def cmd_to_journal(a):
    mdir = memory_dir(explicit=a.dir)
    note = find_note(mdir, a.note)
    proj = Path(a.project).expanduser()
    if not proj.is_dir():
        sys.exit(f"[memory] not a folder: {proj}")
    meta, body = parse_note(note)
    bak = backup(mdir, note)
    data_name = f"memory-{note.stem}.md"
    _journal(["save", str(note), "--data", "--name", data_name], proj)
    lines = body.splitlines()
    head = [f"From auto-memory ({dt.date.today():%Y-%m-%d}): {meta.get('description', meta['name'])}"]
    tail = [f"Full note: .journal/data/{data_name}"]
    room = 20 - len(head) - len(tail)
    shown = lines if len(lines) <= room else lines[:room - 1] + ["…"]
    title = "Memory note: " + (meta.get("description") or meta["name"])[:90]
    _journal(["add", "--title", title, "--tags", a.tags or "memory"], proj, "\n".join(head + shown + tail))
    hook = drop_index(mdir, note.name)
    note.unlink()
    print(f"[memory] {note.name} -> journal of {proj} (entry + data/{data_name}); index line removed"
          f"{' (' + hook[:60] + ')' if hook else ''}. Backup: {bak}")


def cmd_to_tool(a):
    tb = toolbox()
    mdir = memory_dir(explicit=a.dir)
    note = find_note(mdir, a.note)
    meta, body = parse_note(note)
    bak = backup(mdir, note)
    old = tb.load(a.tool)
    cmeta, cnotes = old if old else ({}, "")
    name = cmeta.pop("name", None) or a.tool.strip()
    today = dt.date.today().isoformat()
    if a.category:
        cmeta["category"] = tb.slug(a.category)
    if a.summary or not cmeta.get("summary"):
        s = " ".join((a.summary or meta.get("description", "")).split())
        if s:
            cmeta["summary"] = s if len(s) <= tb.SUMMARY_MAX else s[:tb.SUMMARY_MAX - 1] + "…"
    cmeta.setdefault("category", "other")
    cmeta["added" if not old else "updated"] = today
    add = f"From memory ({today}): {meta.get('description', meta['name'])}\n{body}".rstrip()
    cnotes = (cnotes.rstrip("\n") + "\n\n" + add) if cnotes.strip() else add
    if len(cnotes.splitlines()) > tb.NOTES_MAX:
        print(f"[memory] card notes are now {len(cnotes.splitlines())} lines (> {tb.NOTES_MAX}); "
              "consider tightening them with toolbox add --body", file=sys.stderr)
    path = tb.card_path(a.tool)
    tb.atomic_write(path, tb.render(name, cmeta, cnotes))
    hook = drop_index(mdir, note.name) or meta.get("description", "")
    add_to_section(mdir, "## Tools", f"- [{name}]({path.as_posix()}) — {hook[:150]}")
    note.unlink()
    print(f"[memory] {note.name} -> toolbox card {path}; index now links to the card under ## Tools. Backup: {bak}")


RULE = ("[memory] Routing for new auto-memory notes: a note about one project's work goes to that project's "
        "journal (journal skill), a note about a tool goes to its toolbox card (toolbox skill); memory keeps only "
        "notes about the user, how to work with them, and facts spanning projects, plus index links.")


def cmd_context(_):
    try:
        data = json.loads(sys.stdin.read() or "{}") if not sys.stdin.isatty() else {}
    except Exception:
        data = {}
    mdir = memory_dir(cwd=data.get("cwd"))
    lines, _, pct = fill(mdir)
    out = [RULE + f" MEMORY.md: {pct}% full."]
    if pct > THRESHOLD:
        out.append(f"[memory] MEMORY.md is {pct}% full ({lines} lines; threshold {THRESHOLD}%). Before other work, "
                   "offer the user a memory optimization (memory-optimization skill) and run it only on their yes. "
                   f"cmd: \"{sys.executable}\" \"{SCRIPT}\"")
    print("\n".join(out))


def _state():
    try:
        s = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def cmd_hook_tool(_):
    try:
        data = json.loads(sys.stdin.read() or "{}")
        path = (data.get("tool_input") or {}).get("file_path") or ""
        if not path or not is_memory_file(path):
            return
        mdir = Path(path).resolve().parent
        sid = data.get("session_id") or ""
        st = _state()
        seen = st.get(sid) or []
        msgs = []
        if Path(path).name != "MEMORY.md" and "rule" not in seen:
            seen.append("rule")
            msgs.append("[memory] You just wrote an auto-memory note. If it is about one project's work, it belongs "
                        "in that project's journal; if about a tool, in its toolbox card. Move it with "
                        f"\"{sys.executable}\" \"{SCRIPT}\" to-journal NOTE --project DIR / to-tool NOTE --tool NAME, "
                        "or keep it if it is about the user, how to work, or spans projects.")
        _, _, pct = fill(mdir)
        if pct > THRESHOLD and "full" not in seen:
            seen.append("full")
            msgs.append(f"[memory] MEMORY.md is now {pct}% full (threshold {THRESHOLD}%): when this task allows, offer "
                        "the user a memory optimization (memory-optimization skill); run it only on their yes.")
        if not msgs:
            return
        if len(st) > 50:
            st = {}
        st[sid] = seen
        try:
            write_text(STATE_FILE, json.dumps(st))
        except OSError:
            pass
    except Exception:
        return
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                             "additionalContext": " ".join(msgs)}}, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(prog="memopt.py", description=__doc__.split("\n")[0])
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("context").set_defaults(f=cmd_context)
    sp.add_parser("hook-tool").set_defaults(f=cmd_hook_tool)
    s = sp.add_parser("status"); s.add_argument("--dir"); s.set_defaults(f=cmd_status)
    j = sp.add_parser("to-journal"); j.add_argument("note"); j.add_argument("--project", required=True)
    j.add_argument("--tags"); j.add_argument("--dir"); j.set_defaults(f=cmd_to_journal)
    t = sp.add_parser("to-tool"); t.add_argument("note"); t.add_argument("--tool", required=True)
    t.add_argument("--category"); t.add_argument("--summary"); t.add_argument("--dir"); t.set_defaults(f=cmd_to_tool)
    args = ap.parse_args()
    args.f(args)


if __name__ == "__main__":
    main()
