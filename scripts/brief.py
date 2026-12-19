#!/usr/bin/env python3
"""animus-brief: one compact status brief across all your projects, from animus-journal.

Finds every journal (the global ~/journal plus <project>/.journal for each project seen
in Claude Code transcripts), and prints per project: last activity, what is in progress,
the next steps, and whether it has gone stale. Topics in the global journal are listed
by their first tag. If animus-limits is installed, its warnings are appended.

Commands:
  show [--days N] [--stale N] [--max-lines N]   the brief (default: active in 30 days, stale after 7)
  where                                          list the journals found
  hide NAME / unhide NAME                        leave a project out of the brief (its journal is untouched)

Standard library only, Python 3.9+. No network.
"""
import argparse
import datetime as dt
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

CLAUDE_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
JOURNAL_GLOBAL = Path(os.environ.get("JOURNAL_GLOBAL_DIR") or Path.home() / "journal").expanduser()
ECO_FILE = Path(os.environ.get("CLAUDE_ECOSYSTEM_FILE") or CLAUDE_DIR / "ecosystem.json").expanduser()
CFG_FILE = Path(os.environ.get("ANIMUS_BRIEF_FILE") or CLAUDE_DIR / "animus" / "brief.json").expanduser()
SCRIPT = Path(__file__).resolve()
SELF = "animus-brief"
ENTRY_RE = re.compile(r"^## (\d{4}-\d{2}-\d{2} \d{2}:\d{2})\s+(.*?)\s+—\s+(.*)$")
STATE_KEYS = ("in progress", "next", "open questions", "blocked", "в работе", "дальше", "следующ")

for _s in (sys.stdin, sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass


def _inside_journal(cwd):
    """A folder inside a journal (~/journal/... or <project>/.journal/...) belongs to that journal,
    so running a command from there never creates a nested .journal."""
    try:
        p = Path(cwd).resolve()
        g = JOURNAL_GLOBAL.resolve()
    except (OSError, RuntimeError):
        return None
    if p == g or g in p.parents:
        return JOURNAL_GLOBAL
    for q in (p, *p.parents):
        if q.name == ".journal":
            return q
    return None


def journal_dir(cwd):
    """Same rule as animus-journal: git root/.journal, or the global dir for projectless sessions."""
    _j = _inside_journal(cwd)
    if _j is not None:
        return _j
    p = Path(cwd)
    s = str(p).replace("\\", "/").lower()
    if "scratch-workspaces" in s or not p.exists():
        return JOURNAL_GLOBAL
    for base in (Path.home(), Path(tempfile.gettempdir())):
        try:
            if p.resolve() == base.resolve():
                return JOURNAL_GLOBAL
        except OSError:
            pass
    try:
        top = subprocess.run(["git", "-C", str(p), "rev-parse", "--show-toplevel"], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=5).stdout.strip()
    except Exception:
        top = ""
    return Path(top or p) / ".journal"


CWD_RE = re.compile(rb'"cwd"\s*:\s*"((?:[^"\\]|\\.)*)"')


def known_cwds():
    """Every folder a session worked in, not just the one it started in: a session that starts in a
    parent folder and moves into a project (cd) must still surface that project's journal."""
    root = CLAUDE_DIR / "projects"
    raw = set()
    for f in root.glob("*/*.jsonl") if root.is_dir() else []:
        try:
            raw.update(CWD_RE.findall(f.read_bytes()))
        except OSError:
            pass
    cwds = set()
    for r in raw:
        try:
            cwds.add(json.loads(b'"' + r + b'"'))
        except ValueError:
            pass
    return cwds


def path_key(d):
    """One key per folder however it is spelled (Windows 8.3 short names like RUNNER~1, case)."""
    try:
        return str(Path(d).resolve()).lower()
    except (OSError, RuntimeError):
        return str(d).lower()


def journals():
    seen, out = set(), []
    # the current folder counts even if no transcript mentions it yet
    for d in [JOURNAL_GLOBAL, journal_dir(os.getcwd())] + sorted({journal_dir(c) for c in known_cwds()}, key=str):
        k = path_key(d)
        if k not in seen and (d / "INDEX.md").is_file():
            seen.add(k)
            out.append(d)
    return out


def entries(jdir):
    out, cur = [], None
    for log in sorted((jdir / "log").glob("*.md")) if (jdir / "log").is_dir() else []:
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            m = ENTRY_RE.match(line)
            if m:
                tags = re.findall(r"#([^\s#]+)", m.group(2))
                cur = {"when": dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M"),
                       "tag": tags[0] if tags else "untagged", "tags": tags or ["untagged"],
                       "title": m.group(3), "next": []}
                out.append(cur)
            elif cur and re.match(r"^\s*(Next|Дальше)\s*:", line, re.I):
                cur["next"].append(line.split(":", 1)[1].strip())
    out.sort(key=lambda e: e["when"])
    return out


def state_lines(jdir):
    try:
        text = (jdir / "STATE.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        low = line.strip().lower().lstrip("-* ")
        if any(low.startswith(k) for k in STATE_KEYS) and ":" in line and line.split(":", 1)[1].strip():
            out.append(line.strip().lstrip("-* "))
    return out


def clip(s, n=160):
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def ago(when, now):
    d = (now - when).days
    return "today" if d == 0 else ("yesterday" if d == 1 else f"{d}d ago")


def limits_lines():
    return plugin_lines("animus-limits", ["check"])


def coach_lines():
    """Up to 3 tips from animus-coach: where the last week's limit went for avoidable reasons."""
    return plugin_lines("animus-coach", ["tips"])


def plugin_lines(name, args):
    try:
        e = json.loads(ECO_FILE.read_text(encoding="utf-8"))
        cmd = e.get("plugins", {}).get(name, {}).get("cmd")
        if not cmd:
            return []
        # non-POSIX split keeps Windows backslashes but also keeps the quotes: strip them
        argv = [t[1:-1] if len(t) > 1 and t[0] == t[-1] == '"' else t
                for t in shlex.split(cmd, posix=os.name != "nt")]
        r = subprocess.run(argv + args, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=60)
        return [l for l in r.stdout.splitlines() if l.strip()]
    except Exception:
        return []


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
            ECO_FILE.parent.mkdir(parents=True, exist_ok=True)
            ECO_FILE.write_text(json.dumps(e, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except OSError:
            pass


def load_cfg():
    try:
        c = json.loads(CFG_FILE.read_text(encoding="utf-8"))
        return c if isinstance(c, dict) else {}
    except (OSError, ValueError):
        return {}


def save_cfg(c):
    CFG_FILE.parent.mkdir(parents=True, exist_ok=True)
    CFG_FILE.write_text(json.dumps(c, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def cmd_show(a):
    register()
    now = dt.datetime.now()
    hidden = {h.lower() for h in load_cfg().get("hidden", [])}
    blocks, dormant, n_hidden = [], [], 0
    for j in journals():
        if j != JOURNAL_GLOBAL and j.parent.name.lower() in hidden:
            n_hidden += 1
            continue
        all_es = entries(j)
        es = [e for e in all_es if (now - e["when"]).days <= a.days]
        if not es:
            if all_es and j != JOURNAL_GLOBAL:
                dormant.append((all_es[-1]["when"], j.parent.name))
            continue
        if j == JOURNAL_GLOBAL:  # one block per topic (first tag), skipping topics a newer entry covers
            by_tag = {}
            for e in es:
                by_tag[e["tag"]] = e
            latest = sorted(by_tag.values(), key=lambda e: e["when"], reverse=True)
            for i, e in enumerate(latest):
                if any(set(e["tags"]) <= set(n["tags"]) for n in es if n["when"] > e["when"]):
                    continue
                blocks.append((e["when"], f"~/journal #{e['tag']}", e, []))
        else:
            blocks.append((es[-1]["when"], j.parent.name, es[-1], state_lines(j)))
    dormant.sort(reverse=True)
    tail = []
    if dormant:
        tail.append(f"Dormant (no entry in {a.days} days): "
                    + ", ".join(f"{n} ({ago(w, now)})" for w, n in dormant[:6])
                    + (f" +{len(dormant) - 6} more" if len(dormant) > 6 else "")
                    + " — `show --days N` for details, `hide NAME` to drop one")
    if n_hidden:
        tail.append(f"({n_hidden} hidden project(s): `unhide NAME`)")
    if not blocks:
        print("\n".join([f"no journal activity in the last {a.days} days"] + tail))
        return
    blocks.sort(key=lambda b: b[0], reverse=True)
    out = [f"Brief — {now:%Y-%m-%d}, {len(blocks)} active (last {a.days} days)"]
    for when, name, e, state in blocks:
        stale = " · STALE" if (now - when).days >= a.stale else ""
        out.append(f"■ {name} — {ago(when, now)}{stale}: {e['title']}")
        for s in state[:3]:
            out.append(f"   {clip(s)}")
        if not state:
            for n in e["next"][:2]:
                out.append(f"   Next: {clip(n)}")
    out += tail
    lim = limits_lines()
    if lim:
        out.append("Limits:")
        out += [f"   {l}" for l in lim]
    tips = coach_lines()
    if tips:
        out.append("Tips (last 7 days):")
        out += [f"   {l}" for l in tips]
    if len(out) > a.max_lines:
        cut = len(out) - a.max_lines + 1
        out = out[:a.max_lines - 1] + [f"(+{cut} lines; use --days or --max-lines)"]
    print("\n".join(out))


def cmd_where(_):
    hidden = {h.lower() for h in load_cfg().get("hidden", [])}
    for j in journals():
        print(f"{j}" + ("  (hidden)" if j != JOURNAL_GLOBAL and j.parent.name.lower() in hidden else ""))


def cmd_hide(a):
    c = load_cfg()
    h = [x for x in c.get("hidden", []) if x.lower() != a.name.lower()]
    if a.cmd == "hide":
        h.append(a.name)
    c["hidden"] = h
    save_cfg(c)
    print(f"[brief] {'hidden' if a.cmd == 'hide' else 'shown again'}: {a.name} (hidden now: {', '.join(h) or 'none'})")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="brief.py", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("show")
    p.add_argument("--days", type=int, default=30)
    p.add_argument("--stale", type=int, default=7)
    p.add_argument("--max-lines", type=int, default=40)
    p.set_defaults(fn=cmd_show)
    sub.add_parser("where").set_defaults(fn=cmd_where)
    for c in ("hide", "unhide"):
        h = sub.add_parser(c)
        h.add_argument("name", help="project folder name as shown in the brief")
        h.set_defaults(fn=cmd_hide)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
