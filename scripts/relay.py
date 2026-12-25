#!/usr/bin/env python3
"""animus-relay: hand work over to a fresh Claude Code session without losing the thread.

A handoff is a short Markdown file kept next to the project's journal
(<project>/.journal/relay/, or ~/journal/relay/ for sessions with no project), so it
is never committed. The next session in that project sees one line at start-up
while a handoff is waiting, and takes it with `take`.

Commands:
  context                  SessionStart hook: one line per waiting handoff, nothing otherwise;
                           after /clear, takes a handoff saved in the last RELAY_CLEAR_WINDOW_MIN (15) min;
                           otherwise tells Claude that a bare «го» as the first message means "take the newest"
  gather                   facts for writing a handoff: git state, STATE.md, recent journal entries
  save --title T           stdin -> a new handoff file (<= RELAY_MAX_LINES lines)
  take [FILE]              print the newest waiting handoff (or FILE) and mark it taken
  list                     waiting and taken handoffs
  where                    print the relay dir
  check [PATH]             is it safe to close/delete this session? exit 1 if work would be lost
  stop                     Stop hook: past 50% / 80% of the context, ask Claude to offer a handoff (buttons)
  window N [--model M]     remember the context window the app reports (e.g. desktop get_usage)

RELAY_OFFER_AT (default "50,80", "0" = off) sets the offer thresholds in % of the context window;
The context window is RELAY_CONTEXT_WINDOW if set; else the window the app last reported for the model
(`window`, kept while autoCompactWindow stays the same); else Claude Code's autoCompactWindow (settings
cascade: ~/.claude/settings.json, settings.local.json, then <project>/.claude/ ones; later wins); else 200k,
1M once a session goes past 200k.

Standard library only, Python 3.9+. No network.
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

JOURNAL_GLOBAL = Path(os.environ.get("JOURNAL_GLOBAL_DIR") or Path.home() / "journal").expanduser()
CLAUDE_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
ECO_FILE = Path(os.environ.get("CLAUDE_ECOSYSTEM_FILE") or CLAUDE_DIR / "ecosystem.json").expanduser()
MAX_LINES = int(os.environ.get("RELAY_MAX_LINES") or 120)
SCRIPT = Path(__file__).resolve()
SELF = "animus-relay"
ENTRY_RE = re.compile(r"^## (\d{4}-\d{2}-\d{2} \d{2}:\d{2})\s")

for _s in (sys.stdin, sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass


def run(args, cwd):
    try:
        return subprocess.run(args, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=10).stdout.strip()
    except Exception:
        return ""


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
    top = run(["git", "rev-parse", "--show-toplevel"], p)
    return Path(top or p) / ".journal"


def relay_dir(cwd=None):
    j = journal_dir(cwd or os.getcwd())
    d = j / "relay"
    return d


def ensure(d):
    (d / "taken").mkdir(parents=True, exist_ok=True)
    gi = d.parent / ".gitignore"
    if d.parent != JOURNAL_GLOBAL and not gi.exists():
        gi.write_text("*\n", encoding="utf-8")  # same convention as animus-journal
    return d


def waiting(d):
    """Waiting handoffs, oldest first by save time (two saved in the same minute must not sort by title)."""
    return sorted(d.glob("*.md"), key=lambda f: (f.stat().st_mtime, f.name)) if d.is_dir() else []


def find_handoff(d, name):
    for f in (Path(name), d / name, d / "taken" / name):
        if f.is_file():
            return f
    hits = [f for f in waiting(d) + sorted((d / "taken").glob("*.md") if (d / "taken").is_dir() else [])
            if f.name.startswith(name)]
    if len(hits) == 1:
        return hits[0]
    sys.exit(f"[relay] not found: {name}" if not hits else f"[relay] '{name}' matches {len(hits)} handoffs")


def title_of(f):
    for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return f.stem


def age(f):
    mins = int((dt.datetime.now().timestamp() - f.stat().st_mtime) // 60)
    return f"{mins} min ago" if mins < 90 else (f"{mins // 60} h ago" if mins < 48 * 60 else f"{mins // 1440} d ago")


PENDING_RE = re.compile(r"(?im)^[\s#*>-]*pending choice\**[ \t]*:\**[ \t]*(.*)$")


def pending_choice(text):
    """True if the handoff carries a question the user was asked and has not answered yet."""
    return any(not re.fullmatch(r"(none|no|n/a|нет|[-—–])?[\s.]*", m.strip(), re.I) or not m.strip()
               for m in PENDING_RE.findall(text))


RECAP = ("in 2-4 short plain lines say where the work stopped and what you are about to do (its Next step), ask whether to "
         "go ahead, then stop and wait for the yes. A go-ahead («го», \"go\") only means \"pick up the handoff\": "
         "before that yes, start nothing")
ASK_FIRST = ("This handoff has a Pending choice: the user was asked and has NOT answered. A go-ahead («го», \"go\") is not "
             "an answer, and neither is your recommendation. Say in 1-2 lines where the work stopped, show the question "
             "and every option again in full, then stop and wait for the pick (it is also the yes to go on); "
             "start none of them before that.")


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


# ---------- commands ----------

CLEAR_WINDOW_MIN = float(os.environ.get("RELAY_CLEAR_WINDOW_MIN") or 15)


NEARBY_HOURS = float(os.environ.get("RELAY_NEARBY_HOURS") or 24)


def path_key(d):
    """One key per folder however it is spelled (Windows 8.3 short names like RUNNER~1, case)."""
    try:
        return str(Path(d).resolve()).lower()
    except (OSError, RuntimeError):
        return str(d).lower()


def nearby_relay_dirs(cwd, depth=2):
    """Relay dirs of the projects around cwd: its parent folders' and the projects up to `depth` levels below.
    A session started in a folder of repos often saves its handoff from inside one repo (the shell's cwd),
    and the reverse; without this, /clear would not find it."""
    own = relay_dir(cwd)
    out, seen = [], {path_key(own)}

    def add(d):
        k = path_key(d)
        if k not in seen and d.is_dir():
            seen.add(k)
            out.append(d)
    try:
        p = Path(cwd).resolve()
    except (OSError, RuntimeError):
        return out
    home = Path.home().resolve()
    for q in p.parents:
        if q == home or q == q.parent:
            break
        add(q / ".journal" / "relay")

    def walk(d, level):
        if level > depth:
            return
        try:
            kids = [k for k in d.iterdir() if k.is_dir() and k.name not in SKIP_DIRS and not k.name.startswith(".")]
        except OSError:
            return
        for k in kids:
            add(k / ".journal" / "relay")
            walk(k, level + 1)
    if p != home:
        walk(p, 1)
    return out


def cmd_context(_):
    cwd, source = os.getcwd(), ""
    try:
        data = json.loads(sys.stdin.read() or "{}")
        cwd, source = data.get("cwd") or cwd, data.get("source") or ""
    except Exception:
        pass
    now = dt.datetime.now().timestamp()
    try:
        register()
        d = relay_dir(cwd)
        files = waiting(d)
        # handoffs saved from a project next to this one (parent or child folder), recent ones only
        near = sorted((f for nd in nearby_relay_dirs(cwd) for f in waiting(nd)
                       if now - f.stat().st_mtime <= NEARBY_HOURS * 3600),
                      key=lambda f: (f.stat().st_mtime, f.name))
        resumed = None
        # "Save and continue here": a handoff saved minutes before /clear is taken at once,
        # wherever it was saved (here or in a project next to this one).
        if source == "clear":
            cands = sorted(files + near, key=lambda f: (f.stat().st_mtime, f.name))
            if cands and now - cands[-1].stat().st_mtime <= CLEAR_WINDOW_MIN * 60:
                f = cands[-1]
                (files if f in files else near).remove(f)
                resumed = f.read_text(encoding="utf-8", errors="replace").strip()
                ensure(f.parent)
                f.replace(f.parent / "taken" / f.name)
    except Exception:
        return  # never break session start
    if resumed:
        print("[relay] Continuing after /clear. Just before clearing, this session saved the handoff below "
              "and the user chose to continue from it here. If the user's next message is only a go-ahead (e.g. «го»): "
              + (ASK_FIRST if pending_choice(resumed) else RECAP + ".")
              + " If it asks for something specific, do that. The handoff is already taken: don't run `take`.")
        print(resumed)
    elif source == "clear":
        print(f"[relay] This session was cleared, but no handoff was saved in the last {CLEAR_WINDOW_MIN:g} min "
              "here or in the projects next to this folder. If the user's next message expects you to continue "
              "earlier work (e.g. just «го»), tell them in one line that no handoff was found and ask what to do; "
              "don't guess the task.")
    cmd = f'"{sys.executable}" "{SCRIPT}"'
    for f in files[-3:]:
        print(f"[relay] handoff waiting: \"{title_of(f)}\" ({age(f)}). To continue it: {cmd} take")
    for f in near[-3:]:
        proj = f.parent.parent.parent.name
        print(f"[relay] handoff waiting in {proj}: \"{title_of(f)}\" ({age(f)}). To continue it: "
              f"{cmd} take \"{f.as_posix()}\"")
    files = sorted(files + near, key=lambda f: (f.stat().st_mtime, f.name))
    if files:
        print(f"[relay] If the user's first message is only a go-ahead to continue (e.g. «го», «давай», «продолжай», "
              f"\"go\", \"continue\") and names no other task, that is the go-ahead for the newest handoff "
              f"(\"{title_of(files[-1])}\"): run `{take_cmd(files[-1], d, cmd)}`, then {RECAP}. "
              f"If it leaves a choice to the user, show all the options again: a go-ahead does not pick one.")


def take_cmd(f, d, cmd):
    return f"{cmd} take" if f.parent == d else f'{cmd} take "{f.as_posix()}"'


def cmd_gather(_):
    cwd = Path.cwd()
    j = journal_dir(cwd)
    out = [f"cwd: {cwd}", f"journal: {j}" + ("" if (j / "log").is_dir() else " (no entries yet)")]
    if run(["git", "rev-parse", "--is-inside-work-tree"], cwd) == "true":
        out.append(f"git branch: {run(['git', 'branch', '--show-current'], cwd) or '(detached)'}")
        stash = run(["git", "stash", "list"], cwd).splitlines()
        ahead = run(["git", "rev-list", "--count", "@{u}..HEAD"], cwd)
        if stash:
            out.append(f"stash: {len(stash)} entr{'y' if len(stash) == 1 else 'ies'}")
        if ahead.isdigit() and int(ahead):
            out.append(f"unpushed commits: {ahead}")
        status = run(["git", "status", "--short"], cwd).splitlines()
        out.append(f"uncommitted: {len(status)} file(s)")
        out += [f"  {l}" for l in status[:20]]
        if len(status) > 20:
            out.append(f"  (+{len(status) - 20} more)")
        log = run(["git", "log", "--oneline", "-5"], cwd)
        if log:
            out.append("recent commits:")
            out += [f"  {l}" for l in log.splitlines()]
    state = j / "STATE.md"
    if state.is_file() and j != JOURNAL_GLOBAL:
        out.append("STATE.md:")
        out += [f"  {l}" for l in state.read_text(encoding="utf-8", errors="replace").splitlines()[:40]]
    logs = sorted((j / "log").glob("*.md")) if (j / "log").is_dir() else []
    if logs:
        secs = re.split(r"(?m)^(?=## \d{4})", logs[-1].read_text(encoding="utf-8", errors="replace"))
        secs = [s.strip() for s in secs if ENTRY_RE.match(s)]
        if secs:
            out.append("recent journal entries:")
            for s in secs[-3:]:
                out += [f"  {l}" for l in s.splitlines()[:8]]
    files = waiting(relay_dir(cwd))
    if files:
        out.append("handoffs already waiting: " + ", ".join(f.name for f in files))
    print("\n".join(out))


def slug(s):
    s = re.sub(r"[^\w\s-]", "", s.lower(), flags=re.U).strip()
    s = re.sub(r"[\s_-]+", "-", s)
    if len(s) > 40:  # cut at a word boundary, not mid-word
        s = s[:41].rsplit("-", 1)[0] if "-" in s[:41] else s[:40]
    return s.strip("-") or "handoff"


def cmd_save(a):
    text = sys.stdin.read().strip()
    n = len(text.splitlines())
    if not text:
        sys.exit("refused: empty handoff")
    if n > MAX_LINES:
        sys.exit(f"refused: {n} lines > {MAX_LINES}. A handoff is a map, not a transcript: compress and retry.")
    if not a.force and not re.search(r"(?im)^[\s#*>-]*next step\**\s*:", text):
        sys.exit("refused: no 'Next step:' line - a handoff must say what to do first (cut-off heredoc?). "
                 "Write the body to a file and run `save --title T < file`, or pass --force.")
    if not text.startswith("# "):
        text = f"# {a.title}\n\n{text}"
    d = ensure(relay_dir())
    f = d / f"{dt.datetime.now():%Y-%m-%d-%H%M}-{slug(a.title)}.md"
    k = 2
    while f.exists() or (d / "taken" / f.name).exists():  # same title in the same minute: never overwrite
        f, k = f.with_name(f"{f.stem.rsplit('~', 1)[0]}~{k}.md"), k + 1
    f.write_text(text + "\n", encoding="utf-8")
    print(f"[relay] saved {n} lines -> {f}")
    print(f'[relay] in the new session, open this project and say: continue from the handoff "{a.title}"')


def cmd_take(a):
    d = relay_dir()
    if a.file:
        f = find_handoff(d, a.file)
    else:
        files = waiting(d)
        if not files:
            sys.exit("[relay] no handoff waiting here")
        f = files[-1]
    if not f.is_file():
        sys.exit(f"[relay] not found: {a.file}")
    text = f.read_text(encoding="utf-8", errors="replace")
    print(text)
    if pending_choice(text):
        print(f"[relay] {ASK_FIRST}")
    if f.parent.name == "relay":  # a waiting one, here or in a project next to this one
        ensure(f.parent)
        f.replace(f.parent / "taken" / f.name)
        print(f"[relay] marked as taken -> {f.parent / 'taken' / f.name}")


def cmd_show(a):
    """Print a handoff without taking it."""
    d = relay_dir()
    if a.file:
        f = find_handoff(d, a.file)
    else:
        files = waiting(d)
        if not files:
            sys.exit("[relay] no handoff waiting here (`list` shows taken ones; `show <file>`)")
        f = files[-1]
    print(f.read_text(encoding="utf-8", errors="replace"))


def cmd_drop(a):
    """Delete a mistaken or test handoff."""
    f = find_handoff(relay_dir(), a.file)
    f.unlink()
    print(f"[relay] dropped {f.name}")


def cmd_list(_):
    d = relay_dir()
    w = waiting(d)
    t = sorted((d / "taken").glob("*.md")) if (d / "taken").is_dir() else []
    for f in w:
        print(f"waiting  {f.name}  — {title_of(f)} ({age(f)})")
    for f in t[-10:]:
        print(f"taken    {f.name}  — {title_of(f)}")
    if not w and not t:
        print("[relay] no handoffs here")


def cmd_where(_):
    print(relay_dir())


# ---------- safe to close? ----------

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".journal"}


def git_repos(root, depth=2):
    """The repo containing root (if any) plus repos nested up to `depth` levels below it."""
    out = []
    top = run(["git", "rev-parse", "--show-toplevel"], root)
    if top:
        out.append(Path(top))

    def walk(d, level):
        if level > depth:
            return
        try:
            kids = [k for k in d.iterdir() if k.is_dir() and k.name not in SKIP_DIRS]
        except OSError:
            return
        for k in kids:
            if (k / ".git").exists():
                out.append(k)
            else:
                walk(k, level + 1)
    walk(root, 1)
    seen, uniq = set(), []
    for r in out:
        key = str(r.resolve()).lower()
        if key not in seen:
            seen.add(key)
            uniq.append(r)
    return uniq


def repo_problems(repo, scratch=False):
    """(blockers, notes). A repo with no remote is only a note outside a temporary folder:
    closing or deleting the session does not delete the folder, so local commits survive."""
    probs, notes = [], []
    status = run(["git", "status", "--porcelain"], repo).splitlines()
    # `run` strips the output, so the first line may have lost its leading space: path = l[2:].lstrip()
    changed = [l[2:].lstrip() for l in status if not l.startswith("??")]
    untracked = [l[2:].lstrip() for l in status if l.startswith("??")]
    if changed:
        probs.append(f"{len(changed)} uncommitted change(s): " + ", ".join(changed[:5]))
    if untracked:
        probs.append(f"{len(untracked)} untracked file(s): " + ", ".join(untracked[:5]))
    if not run(["git", "remote"], repo):
        if run(["git", "rev-parse", "--verify", "HEAD"], repo):
            (probs if scratch else notes).append("no remote: commits exist only on this machine"
                                                 + (" and this folder is deleted with the session" if scratch else ""))
    else:
        branches = run(["git", "for-each-ref", "--format=%(refname:short)|%(upstream:short)|%(upstream:track)",
                        "refs/heads"], repo).splitlines()
        for b in branches:
            name, up, track = (b.split("|") + ["", ""])[:3]
            if not up:
                probs.append(f"branch {name} has no upstream (never pushed?)")
            elif "ahead" in track:
                probs.append(f"branch {name} is {track.strip('[]')} of {up}: not pushed")
    stash = run(["git", "stash", "list"], repo).splitlines()
    if stash:
        probs.append(f"{len(stash)} stash entr{'y' if len(stash) == 1 else 'ies'}")
    return probs, notes


def outside_repos(root, repos, limit=10):
    """Top-level items in root that are not inside any git repo."""
    inside = [str(r.resolve()).lower() for r in repos]
    items = []
    try:
        for k in sorted(root.iterdir()):
            if k.name in SKIP_DIRS:
                continue
            path = str(k.resolve()).lower()
            if any(path == r or path.startswith(r + os.sep) for r in inside):
                continue
            if k.is_dir() and any(r.startswith(path + os.sep) for r in inside):
                continue  # a folder that only holds repos
            items.append(k.name + ("/" if k.is_dir() else ""))
    except OSError:
        pass
    return items[:limit], len(items)


def cmd_check(a):
    root = Path(a.path or os.getcwd()).resolve()
    scratch = "scratch-workspaces" in str(root).replace("\\", "/").lower()
    blockers, unsaved, notes = [], [], []
    repos = git_repos(root)
    for r in repos:
        probs, rnotes = repo_problems(r, scratch)
        # a temporary folder is deleted with the session: its problems lose work. A kept folder stays on disk,
        # so the same problems only mean "no copy elsewhere yet".
        (blockers if scratch else unsaved).extend(f"{r.name}: {p}" for p in probs)
        notes += [f"{r.name}: {n}" for n in rnotes]
    if scratch:
        loose, n = outside_repos(root, repos)
        if n:
            blockers.append(f"{n} item(s) in this session's temporary folder are in no git repo and will be "
                            f"deleted with the session: " + ", ".join(loose) + (" …" if n > len(loose) else ""))
    j = journal_dir(root)
    logs = sorted((j / "log").glob("*.md")) if (j / "log").is_dir() else []
    last = max((f.stat().st_mtime for f in logs), default=0)
    hours = (dt.datetime.now().timestamp() - last) / 3600
    if not logs:
        notes.append("no journal here: if the work matters, record it (animus-journal) before closing")
    elif hours > a.fresh:
        notes.append(f"last journal entry is {hours:.0f} h old: record this session if it did real work")
    if not waiting(relay_dir(root)):
        notes.append("no handoff waiting: save one (`save`) if the work continues in another session")
    print(f"[relay] check {root}")
    print(f"[relay] {len(repos)} git repo(s) checked" + (" · temporary session folder" if scratch else ""))
    for b in blockers:
        print(f"  ✗ {b}")
    for u in unsaved:
        print(f"  ! {u}")
    for n in notes:
        print(f"  · {n}")
    if blockers:
        print("[relay] NOT SAFE to close: fix the ✗ lines first")
    elif unsaved:
        print("[relay] SAFE to close: this folder stays on disk, nothing is deleted with the session. "
              "Not backed up yet (! lines): commit/push them only if the user wants a copy elsewhere")
    else:
        print("[relay] SAFE to close")
    if blockers:
        sys.exit(1)


# ---------- context-fill offer (Stop hook) ----------

def _float_list(s, default):
    try:
        v = sorted(float(x) for x in str(s).split(",") if x.strip())
        return v or default
    except ValueError:
        return default


OFFER_AT = _float_list(os.environ.get("RELAY_OFFER_AT", "50,80"), [50.0, 80.0])  # % of the context window
OFFER_STATE = Path(os.environ.get("RELAY_STATE_FILE") or CLAUDE_DIR / "animus-relay-offers.json").expanduser()
WINDOW_STATE = Path(os.environ.get("RELAY_WINDOW_FILE") or CLAUDE_DIR / "animus-relay-window.json").expanduser()


def conversation_keys(transcript, sid):
    """Keys under which this conversation's offers are remembered. A desktop-app fork or resume gets a new
    session id but carries the same conversation (same first message, and a `derived-from` record naming
    the old id "via fork"), so an offer made before it still counts. A /clear starts a new conversation."""
    keys, root = [sid] if sid else [], None
    try:
        with open(transcript, encoding="utf-8", errors="replace") as f:
            for n, line in enumerate(f):
                if n > 400 and root:
                    break
                if '"derived-from"' not in line and '"uuid"' not in line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if rec.get("type") == "derived-from":
                    keys += [x.get("id") for x in rec.get("sessions") or []
                             if isinstance(x, dict) and x.get("id") and x.get("via") != "clear"]
                elif not root and rec.get("type") in ("user", "assistant") and rec.get("uuid") \
                        and not rec.get("isSidechain"):
                    root = "root:" + rec["uuid"]
    except OSError:
        pass
    if root:
        keys.append(root)
    return list(dict.fromkeys(k for k in keys if k))


def context_used(transcript):
    """(tokens in the context at the last main-chain reply, largest seen, model of the last reply)
    from a session transcript (JSONL)."""
    last = peak = 0
    model = ""
    with open(transcript, encoding="utf-8", errors="replace") as f:
        for line in f:
            if '"usage"' not in line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("isSidechain"):
                continue
            msg = rec.get("message") or {}
            u = msg.get("usage")
            if not isinstance(u, dict):
                continue
            n = sum(int(u.get(k) or 0) for k in
                    ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
            if n:
                last, peak = n, max(peak, n)
                model = msg.get("model") or model
    return last, peak, model


def _compact_window(value, model):
    """A valid autoCompactWindow (int 100000..1000000) from a settings value, or None.
    Accepts a plain int, or an object keyed by model ({model: int} or {model: {"autoCompactWindow": int}});
    "auto" and anything else -> None."""
    if isinstance(value, dict):
        value = value.get(model) if model else None
        if isinstance(value, dict):
            value = value.get("autoCompactWindow")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value) if 100_000 <= value <= 1_000_000 else None


def settings_window(cwd, model):
    """autoCompactWindow from the Claude Code settings cascade (later wins), or None."""
    files = [CLAUDE_DIR / "settings.json", CLAUDE_DIR / "settings.local.json"]
    if cwd:
        files += [Path(cwd) / ".claude" / "settings.json", Path(cwd) / ".claude" / "settings.local.json"]
    found = None
    for f in files:
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(s, dict) and "autoCompactWindow" in s:
            w = _compact_window(s["autoCompactWindow"], model)
            if w:
                found = w
    return found


def _load_windows():
    try:
        d = json.loads(WINDOW_STATE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def app_window(model, setting):
    """The window the app reported for this model (`window`), while the autoCompactWindow setting is
    what it was then; else None."""
    e = _load_windows().get(model or "")
    if not isinstance(e, dict) or e.get("setting") != setting:
        return None
    w = e.get("window")
    return int(w) if isinstance(w, int) and not isinstance(w, bool) and w > 0 else None


def context_window(peak, cwd=None, model=""):
    """(window, source): RELAY_CONTEXT_WINDOW if set; else the window the app reported (`window`) while
    autoCompactWindow is unchanged; else autoCompactWindow from Claude Code settings; else 200k, or 1M once
    the session has gone past 200k."""
    try:
        w = int(os.environ.get("RELAY_CONTEXT_WINDOW") or 0)
    except ValueError:
        w = 0
    if w > 0:
        return w, "RELAY_CONTEXT_WINDOW"
    try:
        setting = settings_window(cwd, model)
    except Exception:
        setting = None
    w = app_window(model, setting)
    if w:
        return w, "reported by the app"
    if setting:
        return setting, "autoCompactWindow"
    return (1_000_000 if peak > 200_000 else 200_000), "default"


def _load_offers():
    try:
        d = json.loads(OFFER_STATE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_offers(d):
    cutoff = dt.datetime.now().timestamp() - 30 * 86400
    d = {k: v for k, v in d.items() if isinstance(v, dict) and v.get("t", 0) > cutoff}
    OFFER_STATE.parent.mkdir(parents=True, exist_ok=True)
    OFFER_STATE.write_text(json.dumps(d, indent=1) + "\n", encoding="utf-8")


def cmd_window(a):
    """Remember the context window the app reported, per model, with the autoCompactWindow setting of
    the moment: once that setting changes, the stored value is no longer used."""
    if a.n <= 0:
        sys.exit("window must be a positive number of tokens")
    model = a.model or ""
    d = _load_windows()
    d[model] = {"window": a.n, "setting": settings_window(os.getcwd(), model),
                "t": dt.datetime.now().isoformat(timespec="seconds")}
    WINDOW_STATE.parent.mkdir(parents=True, exist_ok=True)
    WINDOW_STATE.write_text(json.dumps(d, indent=1) + "\n", encoding="utf-8")
    print(f"context window {a.n // 1000}k remembered" + (f" for {model}" if model else ""))


def cmd_stop(_):
    """Stop hook. Once the context passes a threshold (50%, then 80%), ask Claude to offer a handoff with buttons."""
    try:
        data = json.loads(sys.stdin.read() or "{}")
        sid, tr = data.get("session_id") or "", data.get("transcript_path")
        if data.get("stop_hook_active") or not tr or not OFFER_AT or OFFER_AT[0] <= 0:
            return
        used, peak, model = context_used(tr)
        window, source = context_window(peak, data.get("cwd") or os.getcwd(), model)
        pct = 100.0 * used / window
        offers = _load_offers()
        keys = conversation_keys(tr, sid)
        done = max((float((offers.get(k) or {}).get("at", 0)) for k in keys), default=0.0)
        if pct < OFFER_AT[0]:
            if done:  # compacted or cleared: offer again next time it fills up
                for k in keys:
                    offers.pop(k, None)
                _save_offers(offers)
            return
        due = max(x for x in OFFER_AT if x <= pct)
        if due <= done:
            return
        now = dt.datetime.now().timestamp()
        for k in keys:
            offers[k] = {"at": due, "t": now}
        _save_offers(offers)
    except Exception:
        return  # an offer must never break a turn
    later = [x for x in OFFER_AT if x > due]
    again = f"don't ask again before {later[0]:g}%" if later else "don't ask again in this session"
    me = f'"{Path(sys.executable).as_posix()}" "{Path(__file__).resolve().as_posix()}"'
    mflag = f" --model {model}" if model else ""
    check = "" if source == "reported by the app" else (
        "First, if you have a tool that reports this session's context window (e.g. "
        "mcp__ccd_session_mgmt__get_usage), call it, run "
        f"`{me} window <contextWindow>{mflag}`, and use its percentUsed below; "
        f"if that is under {due:g}%, skip the offer and say nothing about it; otherwise go on. ")
    reason = (f"[relay] The context is {pct:.0f}% full (~{used // 1000}k of {window // 1000}k tokens, {source}). "
              + check +
              "Offer the user a handoff now, with buttons: ask ONE question in the user's language — "
              "save the context and continue in a fresh session? — via your question/buttons tool "
              "(AskUserQuestion, or the app's next-step box if this host has one), with two options: "
              "yes (recommended; e.g. «Да, сохраняем») and no («Нет, продолжаем»). Say the % in the question. "
              "On yes: follow the `relay` skill's 'Handing over' steps, then continue in THIS session: if you have a tool "
              "that clears this session (e.g. mcp__ccd_session_mgmt__clear_session with session_id \"self\"), call it "
              "last and tell the user to send any short message after the clear (e.g. «го»); otherwise tell them to "
              "type /clear and then «го». The handoff is loaded automatically after the clear. "
              f"On no: continue as before; {again}. "
              "Don't repeat your previous answer.")
    print(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=False))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="relay.py", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("context").set_defaults(fn=cmd_context)
    sub.add_parser("stop").set_defaults(fn=cmd_stop)
    sub.add_parser("gather").set_defaults(fn=cmd_gather)
    p = sub.add_parser("window", help="remember the context window the app reports")
    p.add_argument("n", type=int)
    p.add_argument("--model", default="")
    p.set_defaults(fn=cmd_window)
    p = sub.add_parser("save")
    p.add_argument("--title", required=True)
    p.add_argument("--force", action="store_true", help="save even without a 'Next step:' line")
    p.set_defaults(fn=cmd_save)
    p = sub.add_parser("show", help="print a handoff without taking it")
    p.add_argument("file", nargs="?")
    p.set_defaults(fn=cmd_show)
    p = sub.add_parser("drop", help="delete a mistaken or test handoff")
    p.add_argument("file")
    p.set_defaults(fn=cmd_drop)
    p = sub.add_parser("take")
    p.add_argument("file", nargs="?")
    p.set_defaults(fn=cmd_take)
    sub.add_parser("list").set_defaults(fn=cmd_list)
    sub.add_parser("where").set_defaults(fn=cmd_where)
    p = sub.add_parser("check", help="is it safe to close or delete this session?")
    p.add_argument("path", nargs="?")
    p.add_argument("--fresh", type=float, default=6, help="hours after which the journal counts as stale")
    p.set_defaults(fn=cmd_check)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
