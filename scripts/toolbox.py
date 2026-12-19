#!/usr/bin/env python3
"""animus-toolbox: a machine-wide catalog of the tools installed on this computer, so a new
Claude Code session knows what is already there (speech-to-text, TTS, CLIs, models...).

Layout (TOOLBOX_DIR, default ~/.claude/toolbox/):
  tools/<name>.md     one card per tool: a small header (category, summary, run, paths...) + notes
  tools/.removed/     cards taken out of the catalog (kept, never deleted)

Commands:
  context                          SessionStart hook: print the catalog compactly (<= TOOLBOX_CONTEXT_CHARS)
  add NAME [--category C] [--summary S] [--run CMD] [--path P]... [--project X] [--body]
                                   create or update a card (only the given fields change);
                                   --body: notes from stdin replace the card's notes
  show NAME                        print one card
  list [--category C]              one line per tool
  find TERM...                     tools whose card mentions every term
  remove NAME                      move the card to tools/.removed/
  check [NAME]                     do the card's paths and run command still exist? marks missing ones
  scan [--json]                    candidates found on this machine (pip envs, winget, npm -g, ollama,
                                   Hugging Face cache, pipx/uv tools), marked if already catalogued
  hook-tool                        PostToolUse hook: after an install/download command, remind to record it

Env: TOOLBOX_DIR, TOOLBOX_CONTEXT_CHARS (default 1500), TOOLBOX_NOTES_MAX (default 30 lines),
TOOLBOX_SCAN_DEPTH (venv search depth under home, default 4), CLAUDE_ECOSYSTEM_FILE.
Standard library only, Python 3.9+.
"""
import argparse
import datetime as dt
import json
import os
import re
import shlex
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


CLAUDE_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
TOOLBOX_DIR = Path(os.environ.get("TOOLBOX_DIR") or CLAUDE_DIR / "toolbox").expanduser()
TOOLS = TOOLBOX_DIR / "tools"
CONTEXT_CHARS = _int_env("TOOLBOX_CONTEXT_CHARS", 1500)
NOTES_MAX = _int_env("TOOLBOX_NOTES_MAX", 30)
SCAN_DEPTH = _int_env("TOOLBOX_SCAN_DEPTH", 4)
SUMMARY_MAX = 120
STATE_FILE = TOOLBOX_DIR / ".hook-state.json"
ECO_FILE = Path(os.environ.get("CLAUDE_ECOSYSTEM_FILE") or CLAUDE_DIR / "ecosystem.json").expanduser()
SELF = "animus-toolbox"
SCRIPT = Path(__file__).resolve()
FIELDS = ("category", "summary", "run", "paths", "projects", "added", "updated", "missing")

for _s in (sys.stdin, sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass


# ---------- cards ----------

def slug(name):
    s = re.sub(r"[^\w.+-]+", "-", name.strip().lower()).strip("-._")
    if not s:
        sys.exit(f"[toolbox] bad tool name: {name!r}")
    return s


def card_path(name):
    return TOOLS / f"{slug(name)}.md"


def parse(text):
    """Card = '---' header of `key: value` lines '---', then free notes."""
    meta, notes = {}, text
    m = re.match(r"\A---\n(.*?)\n---\n?(.*)\Z", text.replace("\r\n", "\n"), re.S)
    if m:
        for line in m.group(1).splitlines():
            k, sep, v = line.partition(":")
            if sep and k.strip():
                meta[k.strip()] = v.strip()
        notes = m.group(2)
    return meta, notes.strip("\n")


def render(name, meta, notes):
    head = [f"name: {name}"] + [f"{k}: {meta[k]}" for k in FIELDS if meta.get(k)]
    return "---\n" + "\n".join(head) + "\n---\n" + (notes.strip("\n") + "\n" if notes.strip() else "")


def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def load(name):
    p = card_path(name)
    if not p.exists():
        return None
    meta, notes = parse(p.read_text(encoding="utf-8"))
    meta.setdefault("name", p.stem)
    return meta, notes


def all_cards():
    out = []
    if TOOLS.is_dir():
        for p in sorted(TOOLS.glob("*.md")):
            try:
                meta, notes = parse(p.read_text(encoding="utf-8"))
            except OSError:
                continue
            meta.setdefault("name", p.stem)
            out.append((meta, notes))
    return out


def split_list(v):
    return [x.strip() for x in (v or "").split(";") if x.strip()]


def one_line(meta, with_cat=True):
    s = meta.get("name", "?")
    if meta.get("missing"):
        s += " (missing?)"
    if meta.get("summary"):
        s += f" — {meta['summary']}"
    if with_cat:
        s = f"[{meta.get('category') or 'other'}] " + s
    return s


# ---------- commands ----------

def cmd_add(a):
    old = load(a.name)
    meta, notes = old if old else ({}, "")
    name = meta.get("name") or a.name.strip()
    today = dt.date.today().isoformat()
    if a.category is not None:
        meta["category"] = slug(a.category)
    if a.summary is not None:
        s = " ".join(a.summary.split())
        meta["summary"] = s if len(s) <= SUMMARY_MAX else s[:SUMMARY_MAX - 1] + "…"
    if a.run is not None:
        meta["run"] = " ".join(a.run.split())
    if a.path:
        paths = split_list(meta.get("paths"))
        for p in a.path:
            if p.strip() and p.strip() not in paths:
                paths.append(p.strip())
        meta["paths"] = "; ".join(paths)
    if a.project:
        projs = split_list(meta.get("projects"))
        if a.project.strip() not in projs:
            projs.append(a.project.strip())
        meta["projects"] = "; ".join(projs)
    if a.body:
        lines = [l.rstrip() for l in sys.stdin.read().strip("\n").splitlines()]
        if len(lines) > NOTES_MAX:
            print(f"[toolbox] notes cut to {NOTES_MAX} lines (were {len(lines)})", file=sys.stderr)
            lines = lines[:NOTES_MAX]
        notes = "\n".join(lines)
    if not old:
        meta["added"] = today
        meta.setdefault("category", "other")
    else:
        meta["updated"] = today
    meta.pop("missing", None)
    meta.pop("name", None)
    atomic_write(card_path(a.name), render(name, meta, notes))
    if not meta.get("summary"):
        print("[toolbox] note: no --summary yet; the session-start list shows the summary", file=sys.stderr)
    print(f"[toolbox] {'updated' if old else 'added'}: {name} -> {card_path(a.name)}")


def cmd_show(a):
    c = load(a.name)
    if not c:
        hits = [m["name"] for m, n in all_cards() if a.name.lower() in m["name"].lower()]
        sys.exit(f"[toolbox] no card '{a.name}'" + (f"; similar: {', '.join(hits)}" if hits else ""))
    print(card_path(a.name).read_text(encoding="utf-8").rstrip())


def cmd_list(a):
    cards = all_cards()
    if a.category:
        cards = [c for c in cards if c[0].get("category") == slug(a.category)]
    if not cards:
        print("[toolbox] catalog is empty" if not a.category else f"[toolbox] nothing in '{a.category}'")
        return
    for meta, _ in sorted(cards, key=lambda c: (c[0].get("category") or "other", c[0]["name"])):
        print(one_line(meta))


def cmd_find(a):
    terms = [t.lower() for t in a.terms]
    hits = []
    for meta, notes in all_cards():
        hay = (" ".join(f"{k} {v}" for k, v in meta.items()) + " " + notes).lower()
        if all(t in hay for t in terms):
            hits.append(meta)
    if not hits:
        print(f"[toolbox] nothing matches: {' '.join(a.terms)}")
    for meta in hits:
        print(one_line(meta))


def cmd_remove(a):
    p = card_path(a.name)
    if not p.exists():
        sys.exit(f"[toolbox] no card '{a.name}'")
    dst = TOOLS / ".removed" / f"{p.stem}.{dt.datetime.now():%Y%m%d-%H%M%S}.md"
    dst.parent.mkdir(parents=True, exist_ok=True)
    os.replace(p, dst)
    print(f"[toolbox] removed: {p.stem} (kept in {dst})")


def _exists(p):
    try:
        return Path(os.path.expandvars(os.path.expanduser(p))).exists()
    except (OSError, ValueError):
        return False


def _run_ok(run):
    """The run command's program still exists (a path, or a name on PATH)."""
    try:
        argv = shlex.split(run, posix=os.name != "nt")
    except ValueError:
        argv = run.split()
    if not argv:
        return True
    prog = argv[0].strip('"').strip("'")
    if prog.lower() in ("cd", "set", "export", "source", ".", "&", "call"):
        return True  # a compound command: don't guess
    return bool(_exists(prog) or shutil.which(prog))


def cmd_check(a):
    cards = [load(a.name)] if a.name else all_cards()
    if a.name and not cards[0]:
        sys.exit(f"[toolbox] no card '{a.name}'")
    today = dt.date.today().isoformat()
    bad = 0
    for meta, notes in cards:
        problems = [f"path gone: {p}" for p in split_list(meta.get("paths")) if not _exists(p)]
        if meta.get("run") and not _run_ok(meta["run"]):
            problems.append(f"command not found: {meta['run'].split()[0]}")
        name = meta["name"]
        if problems:
            bad += 1
            print(f"✗ {name}: " + "; ".join(problems))
            if not meta.get("missing"):
                meta["missing"] = today
                m = dict(meta); m.pop("name", None)
                atomic_write(card_path(name), render(name, m, notes))
        else:
            print(f"✓ {name}")
            if meta.get("missing"):
                m = dict(meta); m.pop("name", None); m.pop("missing", None)
                atomic_write(card_path(name), render(name, m, notes))
    if not cards:
        print("[toolbox] catalog is empty")
    elif bad:
        print(f"[toolbox] {bad} card(s) marked missing; fix them with `add` (clears the mark) or `remove`")


def cmd_context(_):
    register()  # the hook's stdin (session info) is not needed: the catalog is machine-wide
    cmd = f'"{sys.executable}" "{SCRIPT}"'
    cards = all_cards()
    head = f"[toolbox] machine-wide tool catalog. cmd: {cmd}"
    if not cards:
        print(head + "\nNo tools catalogued yet. After installing a reusable tool or model, record it "
              "with the `toolbox` skill; `scan` lists what is already on this machine.")
        return
    groups = {}
    for meta, _ in cards:
        groups.setdefault(meta.get("category") or "other", []).append(meta)

    def build(with_summary):
        lines = []
        for cat in sorted(groups):
            items = [one_line(m, with_cat=False) if with_summary else
                     m["name"] + (" (missing?)" if m.get("missing") else "") for m in groups[cat]]
            lines.append(f"{cat}: " + "; ".join(items))
        return lines

    lines = build(True)
    if len("\n".join(lines)) > CONTEXT_CHARS:
        lines = build(False)
    body = "\n".join(lines)
    if len(body) > CONTEXT_CHARS:
        body = body[:CONTEXT_CHARS].rsplit(";", 1)[0] + " …"
    print(head + f" ({len(cards)} tools; details: `show NAME`, search: `find WORD`)\n"
          "Installed here — check this before installing or downloading anything, and use what exists:\n" + body)


# ---------- scan ----------

def _run(argv, timeout=60):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


SKIP_DIRS = {"node_modules", ".git", "AppData", "Library", "site-packages", "__pycache__", ".cache",
             ".npm", ".cargo", ".rustup", "Lib", "lib", "include", "Include", "share", "proc", ".Trash"}


def find_venvs(root, depth):
    out = []

    def walk(d, left):
        try:
            if (d / "pyvenv.cfg").is_file():
                out.append(d)
                return
            if left <= 0:
                return
            for c in d.iterdir():
                if c.is_dir() and not c.is_symlink() and c.name not in SKIP_DIRS:
                    walk(c, left - 1)
        except (OSError, PermissionError):
            pass

    walk(root, depth)
    return out


def venv_python(v):
    for rel in ("Scripts/python.exe", "bin/python", "bin/python3"):
        if (v / rel).exists():
            return str(v / rel)
    return None


def pip_top(python):
    """Top-level packages of an environment (not needed by other packages)."""
    raw = _run([python, "-m", "pip", "list", "--not-required", "--format=json",
                "--disable-pip-version-check"], timeout=60)
    try:
        return sorted(p["name"] for p in json.loads(raw or "[]")
                      if p["name"].lower() not in ("pip", "setuptools", "wheel"))
    except (ValueError, KeyError, TypeError):
        return []


def base_pythons():
    seen, out = set(), []
    cands = []
    if os.name == "nt" and shutil.which("py"):
        for line in _run(["py", "-0p"], timeout=20).splitlines():
            m = re.search(r"([A-Za-z]:\\\S.*python[^\\]*\.exe)\s*$", line.strip())
            if m:
                cands.append(m.group(1))
    for n in ("python3", "python"):
        w = shutil.which(n)
        if w and "WindowsApps" not in w:
            cands.append(w)
    for c in cands:
        try:
            k = str(Path(c).resolve()).lower()
        except OSError:
            continue
        if k not in seen:
            seen.add(k)
            out.append(c)
    return out


def scan():
    res = {}
    for py in base_pythons():
        pk = pip_top(py)
        if pk:
            res[f"pip {py}"] = pk
    for v in find_venvs(Path.home(), SCAN_DEPTH):
        py = venv_python(v)
        if py:
            pk = pip_top(py)
            if pk:
                res[f"venv {v}"] = pk
    if shutil.which("pipx"):
        try:
            d = json.loads(_run(["pipx", "list", "--json"]) or "{}")
            names = sorted(d.get("venvs", {}))
            if names:
                res["pipx"] = names
        except ValueError:
            pass
    if shutil.which("uv"):
        names = [l.split()[0] for l in _run(["uv", "tool", "list"]).splitlines()
                 if l.strip() and not l.startswith("-")]
        if names:
            res["uv tool"] = names
    npm = shutil.which("npm")
    if npm:
        try:
            d = json.loads(_run([npm, "ls", "-g", "--depth=0", "--json"]) or "{}")
            names = sorted(k for k in d.get("dependencies", {}) if k not in ("npm", "corepack"))
            if names:
                res["npm -g"] = names
        except ValueError:
            pass
    if shutil.which("ollama"):
        names = [l.split()[0] for l in _run(["ollama", "list"], timeout=20).splitlines()[1:] if l.strip()]
        if names:
            res["ollama"] = names
    hub = Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub"
    if hub.is_dir():
        names = sorted(p.name[len("models--"):].replace("--", "/") for p in hub.glob("models--*"))
        if names:
            res[f"huggingface {hub}"] = names
    if os.name == "nt" and shutil.which("winget"):
        out = _run(["winget", "list", "--accept-source-agreements", "--disable-interactivity"], timeout=120)
        names = []
        lines = [l.split("\r")[-1] for l in out.replace("\r\n", "\n").split("\n")]
        dash = next((i for i, l in enumerate(lines) if l.startswith("-----")), None)
        if dash:  # the header above the dashes is localized: take the 2nd column's start from it
            cols = [m.start() for m in re.finditer(r"(?:^|(?<=\s))\S", lines[dash - 1])]
            start = cols[1] if len(cols) > 1 else None
            for l in lines[dash + 1:]:
                n = (l[:start] if start else l).strip()
                ident = (l[start:].split() or [""])[0] if start else ""
                if (n and "Steam App" not in l and not ident.startswith("MSIX\\")
                        and not n.startswith(("Microsoft ", "Microsoft.", "Windows ", "WindowsAppRuntime", "Realtek", "Intel", "NVIDIA "))):
                    names.append(n)
        if names:
            res["winget"] = sorted(set(names))
    elif shutil.which("brew"):
        names = _run(["brew", "leaves"]).split()
        if names:
            res["brew"] = names
    return res


def cmd_scan(a):
    res = scan()
    known = {m["name"].lower() for m, _ in all_cards()}
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return
    if not res:
        print("[toolbox] scan found nothing")
        return
    for src, names in res.items():
        marked = [n + (" ✓" if n.lower() in known or re.sub(r"[^\w.+-]+", "-", n.lower()).strip("-._") in known else "")
                  for n in names]
        print(f"{src} ({len(names)}): " + ", ".join(marked))
    print("[toolbox] ✓ = already in the catalog. Catalogue tools worth reusing, not every dependency.")


# ---------- hook ----------

INSTALL_PATTERNS = [
    (r"\b(?:uv\s+)?pip3?\s+install\b|\bpython[\d.]*(?:\.exe)?\s+-m\s+pip\s+install\b|\bpy\s+-m\s+pip\s+install\b", "pip"),
    (r"\bpipx\s+install\b|\buv\s+tool\s+install\b", "pipx/uv tool"),
    (r"\bconda\s+(?:install|create)\b|\bmamba\s+install\b", "conda"),
    (r"\bnpm\s+(?:i|install|add)\b[^|;&]*\s(?:-g|--global)\b|\bpnpm\s+add\s+-g\b|\byarn\s+global\s+add\b", "npm -g"),
    (r"\bwinget\s+install\b|\bchoco\s+install\b|\bscoop\s+install\b", "winget/choco/scoop"),
    (r"\bbrew\s+install\b|\bapt(?:-get)?\s+install\b|\bdnf\s+install\b|\bpacman\s+-S\b", "system package"),
    (r"\bcargo\s+install\b|\bgo\s+install\b|\bdotnet\s+tool\s+install\b", "cargo/go/dotnet"),
    (r"\bgit\s+clone\b", "git clone"),
    (r"\bollama\s+pull\b", "ollama model"),
    (r"\bhuggingface-cli\s+download\b|\bhf\s+download\b|snapshot_download\(|hf_hub_download\(", "Hugging Face model"),
    (r"(?:curl|wget|Invoke-WebRequest|iwr)\b[^|;&]*\.(?:exe|msi|zip|7z|tar\.gz|tgz|gguf|onnx|safetensors|pt|pth|bin|ckpt)\b", "download"),
]


def detect(cmd):
    if not cmd or "toolbox.py" in cmd:
        return None
    for pat, kind in INSTALL_PATTERNS:
        m = re.search(pat, cmd, re.I)
        if not m:
            continue
        if kind == "pip":
            rest = cmd[m.end():].split("\n")[0]
            rest = re.split(r"[|;&]", rest)[0]
            toks = [t for t in rest.split() if not t.startswith("-")]
            if re.search(r"(?:^|\s)(?:-r|--requirement|-e|--editable)\b", rest) or toks in ([], ["."], ["pip"]):
                continue  # project dependencies, not a tool
        return kind
    return None


def load_state():
    try:
        s = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def cmd_hook_tool(_):
    try:
        data = json.loads(sys.stdin.read() or "{}")
        cmd = (data.get("tool_input") or {}).get("command") or ""
        kind = detect(cmd)
        if not kind:
            return
        resp = data.get("tool_response")
        if isinstance(resp, dict) and (resp.get("interrupted") or resp.get("is_error")):
            return
        sid = data.get("session_id") or ""
        st = load_state()
        seen = st.get(sid, 0)
        if seen >= 3:
            return  # don't nag: at most 3 reminders per session
        st = {k: v for k, v in st.items() if k == sid} if len(st) > 50 else st
        st[sid] = seen + 1
        try:
            atomic_write(STATE_FILE, json.dumps(st))
        except OSError:
            pass
    except Exception:
        return
    tb = f'"{sys.executable}" "{SCRIPT}"'
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext":
        f"[toolbox] That command looks like a {kind} install/download. If it succeeded and is a tool or model "
        f"worth reusing in later sessions (not a throwaway project dependency), record it in the machine-wide "
        f"catalog once it works, with the `toolbox` skill: {tb} add NAME --category C --summary \"…\" --run \"…\" "
        f"--path \"…\". Say nothing about this reminder to the user."}}, ensure_ascii=False))


# ---------- ecosystem ----------

def register():
    try:
        e = json.loads(ECO_FILE.read_text(encoding="utf-8"))
        if not isinstance(e, dict):
            e = {}
    except (OSError, ValueError):
        e = {}
    e.setdefault("plugins", {})
    me = {"cmd": f'"{sys.executable}" "{SCRIPT}"'}
    if e["plugins"].get(SELF) != me:
        e["plugins"][SELF] = me
        try:
            atomic_write(ECO_FILE, json.dumps(e, ensure_ascii=False, indent=2) + "\n")
        except OSError:
            pass


def main():
    ap = argparse.ArgumentParser(prog="toolbox.py", description=__doc__.split("\n")[0])
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("context").set_defaults(f=cmd_context)
    a = sp.add_parser("add")
    a.add_argument("name"); a.add_argument("--category"); a.add_argument("--summary"); a.add_argument("--run")
    a.add_argument("--path", action="append"); a.add_argument("--project")
    a.add_argument("--body", action="store_true"); a.set_defaults(f=cmd_add)
    s = sp.add_parser("show"); s.add_argument("name"); s.set_defaults(f=cmd_show)
    l = sp.add_parser("list"); l.add_argument("--category"); l.set_defaults(f=cmd_list)
    f = sp.add_parser("find"); f.add_argument("terms", nargs="+"); f.set_defaults(f=cmd_find)
    r = sp.add_parser("remove"); r.add_argument("name"); r.set_defaults(f=cmd_remove)
    c = sp.add_parser("check"); c.add_argument("name", nargs="?"); c.set_defaults(f=cmd_check)
    n = sp.add_parser("scan"); n.add_argument("--json", action="store_true"); n.set_defaults(f=cmd_scan)
    sp.add_parser("hook-tool").set_defaults(f=cmd_hook_tool)
    args = ap.parse_args()
    args.f(args)


if __name__ == "__main__":
    main()
