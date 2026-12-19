#!/usr/bin/env python3
"""animus-limits: token spend per task, per-task limits and cost estimates for Claude Code.

Reads Claude Code transcripts (~/.claude/projects/**.jsonl, subagents included) and,
when present, animus-journal entries, and attributes every model response to the
journal task it led to (the first tag of the entry written after it in that session).

Unit: weighted tokens (wt). 1 wt = one fresh Opus input token; cache reads count 0.1, cache writes
1.25 (5 min) or 2 (1 h), output 5, and other models by their list price relative to Opus (PRICES
below). Raw token counts are dominated by cheap cache reads; weighted tokens track how fast plan
limits drain. Once snapshots of the plan's usage card exist, spend is also shown in % of the
weekly limit (see calibration below).

Commands:
  report [--days N] [--by task|project|day|model] [--top N]   spend table
  set KEY LIMIT [--days N]     limit for a task tag or project: "30%" of your total, or "50M" weighted tokens
  unset KEY
  check [--days N] [--at P]    limits at >= 80% (or P%), one line each (silent when all fine)
  estimate TERM...             past sessions of a task: median / max cost, models, requests
  where                        print the config path

Plan-limit calibration (how big the 5-hour and weekly limits are, and how that changes over time):
  snapshot --window 5h|week --pct P --resets-at T     record one reading of the plan's usage card
  statusline                   statusLine command: prints the limits, records a snapshot when % changes
  install-statusline [--print] write the stable launcher ~/.claude/animus/statusline.py (and print the setting)
  calibrate [--fit]            size of each limit in weighted tokens per period; --fit: per-token-type weights
Snapshots: ~/.claude/animus/limit-snapshots.jsonl (append-only). Calibration rows, with the token mix
since each window started, go to limit-calibration.jsonl next to it, so they outlive the transcripts.

Config: ~/.claude/animus/limits.json (override with ANIMUS_LIMITS_FILE).
Standard library only, Python 3.9+. No network.
"""
import argparse
import datetime as dt
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

CLAUDE_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
JOURNAL_GLOBAL = Path(os.environ.get("JOURNAL_GLOBAL_DIR") or Path.home() / "journal").expanduser()
CFG = Path(os.environ.get("ANIMUS_LIMITS_FILE") or CLAUDE_DIR / "animus" / "limits.json").expanduser()
SNAPS = Path(os.environ.get("ANIMUS_LIMIT_SNAPSHOTS") or CLAUDE_DIR / "animus" / "limit-snapshots.jsonl").expanduser()
CALIB = SNAPS.with_name("limit-calibration.jsonl")
WINDOW_LEN = {"5h": dt.timedelta(hours=5), "week": dt.timedelta(days=7)}
ECO_FILE = Path(os.environ.get("CLAUDE_ECOSYSTEM_FILE") or CLAUDE_DIR / "ecosystem.json").expanduser()
SCRIPT = Path(__file__).resolve()
SELF = "animus-limits"
WARN_AT = 0.8
try:
    PLUGIN_VERSION = json.loads((SCRIPT.parent.parent / ".claude-plugin" / "plugin.json")
                                .read_text(encoding="utf-8")).get("version", "?")
except (OSError, ValueError):
    PLUGIN_VERSION = "?"

# List price per 1M tokens (input, output) by model family: only the RATIOS matter (output vs input,
# one model vs another); everything is shown in weighted tokens. Edit if the ratios change.
PRICES = {"opus": (5.0, 25.0), "fable": (5.0, 25.0), "sonnet": (3.0, 15.0), "haiku": (1.0, 5.0)}
DEFAULT_PRICE = (3.0, 15.0)
CACHE_WRITE_5M, CACHE_WRITE_1H, CACHE_READ = 1.25, 2.0, 0.1
NO_JOURNAL = "(no journal)"

for _s in (sys.stdin, sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass


# ---------- helpers ----------

def parse_ts(s):
    if not s:
        return None
    try:
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d if d.tzinfo else d.astimezone()
    except ValueError:
        return None


def family(model):
    m = (model or "").lower()
    return next((f for f in PRICES if f in m), "other")


def cost_of(model, u):
    pin, pout = PRICES.get(family(model), DEFAULT_PRICE)
    cc = u.get("cache_creation") or {}
    w1h = cc.get("ephemeral_1h_input_tokens")
    w5m = cc.get("ephemeral_5m_input_tokens")
    total_w = u.get("cache_creation_input_tokens") or 0
    if w1h is None and w5m is None:
        w5m, w1h = total_w, 0
    units = ((u.get("input_tokens") or 0)
             + (w5m or 0) * CACHE_WRITE_5M + (w1h or 0) * CACHE_WRITE_1H
             + (u.get("cache_read_input_tokens") or 0) * CACHE_READ) * pin \
        + (u.get("output_tokens") or 0) * pout
    return units / 1e6


def token_mix(u):
    """[input, cache write 5m, cache write 1h, cache read, output] of one response."""
    cc = u.get("cache_creation") or {}
    w1h, w5m = cc.get("ephemeral_1h_input_tokens"), cc.get("ephemeral_5m_input_tokens")
    if w1h is None and w5m is None:
        w5m, w1h = u.get("cache_creation_input_tokens") or 0, 0
    return [u.get("input_tokens") or 0, w5m or 0, w1h or 0, u.get("cache_read_input_tokens") or 0,
            u.get("output_tokens") or 0]


def wt(cost):
    """Internal cost (API list-price units) -> weighted tokens: 1 = one fresh Opus input token,
    cache read 0.1, cache write 1.25 / 2, output 5; other models scaled by their price vs Opus."""
    return cost * 1e6 / PRICES["opus"][0]


def amount(cost):
    """Human-readable weighted tokens, e.g. '12.3M wt'."""
    n = wt(cost)
    return (f"{n / 1e9:.2f}B" if n >= 1e9 else f"{n / 1e6:.1f}M" if n >= 1e6 else
            f"{n / 1e3:.0f}K" if n >= 1e3 else f"{n:.0f}") + " wt"


_root_cache = {}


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
    if cwd in _root_cache:
        return _root_cache[cwd]
    p = Path(cwd)
    s = str(p).replace("\\", "/").lower()
    res = None
    if "scratch-workspaces" in s or not p.exists():
        res = JOURNAL_GLOBAL
    else:
        for base in (Path.home(), Path(tempfile.gettempdir())):
            try:
                if p.resolve() == base.resolve():
                    res = JOURNAL_GLOBAL
            except OSError:
                pass
    if res is None:
        try:
            top = subprocess.run(["git", "-C", str(p), "rev-parse", "--show-toplevel"],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5).stdout.strip()
        except Exception:
            top = ""
        res = Path(top or p) / ".journal"
    _root_cache[cwd] = res
    return res


_entry_cache = {}
ENTRY_RE = re.compile(r"^## (\d{4}-\d{2}-\d{2} \d{2}:\d{2})\s+(.*?)\s+—\s+(.*)$")


def journal_entries(jdir):
    """[(aware datetime, first tag, title)] sorted by time."""
    key = str(jdir)
    if key in _entry_cache:
        return _entry_cache[key]
    out = []
    for log in sorted((jdir / "log").glob("*.md")) if (jdir / "log").is_dir() else []:
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            m = ENTRY_RE.match(line)
            if not m:
                continue
            when = dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M").astimezone()
            tags = re.findall(r"#([^\s#]+)", m.group(2))
            out.append((when, tags[0] if tags else "untagged", m.group(3)))
    out.sort()
    _entry_cache[key] = out
    return out


def project_name(cwd):
    j = journal_dir(cwd)
    return "~/journal" if j == JOURNAL_GLOBAL else j.parent.name


# ---------- transcripts ----------

def transcript_files():
    root = CLAUDE_DIR / "projects"
    if not root.is_dir():
        return []
    return list(root.glob("*/*.jsonl")) + list(root.glob("*/*/subagents/*.jsonl"))


def responses(since=None):
    """One dict per model response: ts, session, cwd, model, cost. Deduplicated by message id."""
    seen, out, cwd_of = set(), [], {}
    for f in transcript_files():
        try:
            if since and dt.datetime.fromtimestamp(f.stat().st_mtime, dt.timezone.utc) < since:
                continue
            fh = open(f, encoding="utf-8", errors="replace")
        except OSError:
            continue
        sub = f.parent.name == "subagents"
        session = f.parent.parent.name if sub else f.stem
        with fh:
            for line in fh:
                if '"usage"' not in line and '"cwd"' not in line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if d.get("cwd"):
                    cwd_of.setdefault(session, d["cwd"])
                if d.get("type") != "assistant":
                    continue
                msg = d.get("message") or {}
                u, mid = msg.get("usage"), msg.get("id") or d.get("uuid")
                ts = parse_ts(d.get("timestamp"))
                if not u or not mid or mid in seen or not ts or (since and ts < since):
                    continue
                seen.add(mid)
                out.append({"ts": ts, "session": session, "cwd": d.get("cwd"),
                            "model": msg.get("model") or "", "cost": cost_of(msg.get("model"), u),
                            "tok": sum((u.get(k) or 0) for k in ("input_tokens", "cache_creation_input_tokens",
                                                                 "cache_read_input_tokens", "output_tokens")),
                            "out": u.get("output_tokens") or 0, "mix": token_mix(u)})
    for r in out:
        r["cwd"] = r["cwd"] or cwd_of.get(r["session"], "")
    return out


def attribute(resps):
    """Add 'task' and 'project' to each response: the journal entry written after it in its session."""
    by_session = {}
    for r in resps:
        by_session.setdefault(r["session"], []).append(r)
    for rs in by_session.values():
        rs.sort(key=lambda r: r["ts"])
        first = next((r["cwd"] for r in rs if r["cwd"]), "")
        # Every folder the session worked in, not just the first: a session that starts in a parent
        # folder and moves into a project (cd) records its journal entries in that project.
        cwds = list(dict.fromkeys(r["cwd"] for r in rs if r["cwd"])) or [""]
        jdirs = {}
        for c in cwds:
            j = journal_dir(c) if c else JOURNAL_GLOBAL
            jdirs.setdefault(_resolved(j), (j, c))
        start, end = rs[0]["ts"], rs[-1]["ts"] + dt.timedelta(minutes=30)
        entries = sorted((e[0], e[1], c) for j, c in jdirs.values() for e in journal_entries(j)
                         if start - dt.timedelta(minutes=1) <= e[0] <= end)
        for r in rs:
            nxt = next((e for e in entries if e[0] >= r["ts"] - dt.timedelta(minutes=1)), None)
            e = nxt or (entries[-1] if entries else None)
            src = (e[2] if e and e[2] else "") or r["cwd"] or first
            proj = project_name(src) if src else "?"
            r["project"] = proj
            r["task"] = e[1] if e else f"{NO_JOURNAL} {proj}"
    return resps


def _resolved(p):
    try:
        return str(Path(p).resolve()).lower()
    except OSError:
        return str(p).lower()


def window(days):
    return dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)


# ---------- config ----------

def load_cfg():
    try:
        c = json.loads(CFG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        c = {}
    c.setdefault("limits", {})
    return c


def save_cfg(c):
    CFG.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(CFG.parent), prefix=".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(c, ensure_ascii=False, indent=2) + "\n")
    os.replace(tmp, CFG)


def eco_register():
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

def group(resps, by):
    key = {"task": lambda r: r["task"], "project": lambda r: r["project"],
           "day": lambda r: r["ts"].astimezone().strftime("%Y-%m-%d"),
           "model": lambda r: family(r["model"])}[by]
    g = {}
    for r in resps:
        k = key(r)
        cost, n, sessions, tok, out = g.get(k, (0.0, 0, set(), 0, 0))
        sessions.add(r["session"])
        g[k] = (cost + r["cost"], n + 1, sessions, tok + r.get("tok", 0), out + r.get("out", 0))
    return g


def tokens(n):
    return f"{n / 1e6:.1f}M" if n >= 1e6 else (f"{n / 1e3:.0f}K" if n >= 1e3 else str(n))


def cmd_report(a):
    rs = attribute(responses(window(a.days)))
    total = sum(r["cost"] for r in rs)
    week = week_limit()
    head = (f"{total / week:.0%} of a weekly limit (limit ~{amount(week)}, calibrated)" if week
            else f"{amount(total)}")
    print(f"last {a.days} days: {head}, {len(rs)} responses, "
          f"{len({r['session'] for r in rs})} sessions, {tokens(sum(r['tok'] for r in rs))} tokens raw "
          f"({tokens(sum(r['out'] for r in rs))} output; raw counts cache reads fully, weighted counts them 0.1)")
    if not rs:
        return
    g = sorted(group(rs, a.by).items(), key=lambda kv: (kv[0] if a.by == "day" else -kv[1][0]))
    w = max(len(k) for k, _ in g[:a.top]) if a.by != "day" else 10
    wk = (lambda c: f"{c / week:>6.1%}  ") if week else (lambda c: "")
    print(f"{a.by:<{w}}  {'  week  ' if week else ''}{'weighted':>11}  {'share':>5}  {'sessions':>8}  "
          f"{'tokens':>7}  {'output':>7}")
    for k, (cost, n, sess, tok, out) in g[:a.top]:
        print(f"{k:<{w}}  {wk(cost)}{amount(cost):>11}  {cost / total:>5.0%}  {len(sess):>8}  {tokens(tok):>7}  "
              f"{tokens(out):>7}")
    if len(g) > a.top:
        rest = sum(v[0] for _, v in g[a.top:])
        print(f"{f'(+{len(g) - a.top} more)':<{w}}  {wk(rest)}{amount(rest):>11}  {rest / total:>5.0%}")


def parse_limit(s):
    s = s.strip()
    if s.endswith("%"):
        return {"share": float(s[:-1]) / 100}
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([kKmMbB]?)", s)
    if m:
        n = float(m.group(1)) * {"": 1, "k": 1e3, "m": 1e6, "b": 1e9}[m.group(2).lower()]
        return {"usd": n * PRICES["opus"][0] / 1e6}  # stored in internal cost units (old "$" limits keep working)
    raise SystemExit("limit must look like 30% (share of your total) or 50M (weighted tokens)")


def cmd_set(a):
    c = load_cfg()
    old = c["limits"].get(a.key)
    c["limits"][a.key] = dict(parse_limit(a.limit), days=a.days)
    save_cfg(c)
    was = ""
    if old:  # one limit per key: a new one replaces the old
        prev = f"{old['share']:.0%}" if "share" in old else amount(old["usd"])
        was = f" (replaced the previous limit {prev} per {old.get('days', 7)} days)"
    print(f"limit {a.key}: {a.limit} per {a.days} days{was}")


def cmd_unset(a):
    c = load_cfg()
    print("removed" if c["limits"].pop(a.key, None) is not None else "no such limit")
    save_cfg(c)


def limit_status(c, rs_cache):
    """[(key, used, cap, ratio, days)] for every configured limit."""
    out = []
    for key, lim in c["limits"].items():
        days = int(lim.get("days", 7))
        if days not in rs_cache:
            rs_cache[days] = attribute(responses(window(days)))
        rs = rs_cache[days]
        total = sum(r["cost"] for r in rs) or 1e-9
        used = sum(r["cost"] for r in rs if key in (r["task"], r["project"]))
        cap = lim["share"] * total if "share" in lim else lim["usd"]
        out.append((key, used, cap, used / cap if cap else 0, days, lim))
    return out


def cmd_check(a):
    c = load_cfg()
    eco_register()
    if not c["limits"]:
        print("no limits set (`set KEY 30%`)" if a.verbose else "", end="")
        return
    warn = (a.at / 100) if a.at else WARN_AT
    for key, used, cap, ratio, days, lim in limit_status(c, {}):
        if ratio >= warn or a.verbose:
            mark = "OVER" if ratio >= 1 else ("near" if ratio >= warn else "ok")
            what = (f"{lim['share']:.0%} of all your spend; this key is {used / (cap / lim['share']):.0%} of it"
                    if "share" in lim and cap else (f"{lim['share']:.0%} of total" if "share" in lim
                                                    else amount(lim["usd"])))
            extra = ("; nothing attributed to it yet: spend reaches a task only via a journal entry with that "
                     "first tag, written during the session or <= 30 min after it") if used == 0 else ""
            print(f"[limits] {mark}: {key} used {amount(used)} of {amount(cap)} ({ratio:.0%}; limit {what}, {days}d{extra})")


def cmd_estimate(a):
    terms = [t.lower().lstrip("#") for t in a.terms]
    rs = attribute(responses(window(a.days)))
    match = [r for r in rs if all(t in r["task"].lower() or t in r["project"].lower() for t in terms)]
    if not match:
        print("no past sessions for that task")
        return
    per = {}
    for r in match:
        cost, n, models = per.get(r["session"], (0.0, 0, {}))
        models[family(r["model"])] = models.get(family(r["model"]), 0) + r["cost"]
        per[r["session"]] = (cost + r["cost"], n + 1, models)
    costs = sorted(v[0] for v in per.values())
    reqs = [v[1] for v in per.values()]
    mix = {}
    for v in per.values():
        for m, x in v[2].items():
            mix[m] = mix.get(m, 0) + x
    tot = sum(mix.values())
    week = sum(r["cost"] for r in rs if r["ts"] >= window(7)) or 1e-9
    print(f"{len(per)} past sessions of '{' '.join(a.terms)}' in {a.days} days")
    print(f"per session: median {amount(statistics.median(costs))}, max {amount(costs[-1])}, "
          f"median {int(statistics.median(reqs))} responses")
    print("models: " + ", ".join(f"{m} {x / tot:.0%}" for m, x in sorted(mix.items(), key=lambda kv: -kv[1])))
    print(f"a median session = {statistics.median(costs) / week:.0%} of your last 7 days of spend")
    print("cheaper option: sonnet costs ~60% of opus per token; haiku ~20%.")



# ---------- plan-limit calibration ----------

def _utc(v):
    """ISO string or epoch seconds -> aware UTC datetime (None if unreadable)."""
    try:
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return dt.datetime.fromtimestamp(v, dt.timezone.utc)
        d = parse_ts(str(v))
        return d.astimezone(dt.timezone.utc) if d else None
    except (ValueError, OSError, OverflowError):
        return None


def _iso(d):
    return d.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def period_key(resets_at):
    """One window instance: reset time rounded to 10 min (readings jitter by a second or so)."""
    d = _utc(resets_at)
    return int(round(d.timestamp() / 600)) if d else None


def _read_jsonl(f):
    out = []
    try:
        with open(f, encoding="utf-8") as fh:
            for line in fh:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if isinstance(d, dict):
                    out.append(d)
    except OSError:
        pass
    return out


def _append_jsonl(f, rows):
    f.parent.mkdir(parents=True, exist_ok=True)
    with open(f, "a", encoding="utf-8", newline="\n") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def add_snapshot(window, pct, resets_at, source, t=None, model=None, only_if_changed=False):
    """Append one reading. With only_if_changed, skip it when the last reading of this window
    (same reset time) had the same %. Returns True when written."""
    r_at = _utc(resets_at)
    if window not in WINDOW_LEN or r_at is None:
        return False
    try:
        pct = round(float(pct), 2)
    except (TypeError, ValueError):
        return False
    if not 0 <= pct <= 100:
        return False
    row = {"t": _iso(_utc(t) if t else dt.datetime.now(dt.timezone.utc)), "window": window, "pct": pct,
           "resets_at": _iso(r_at), "source": source}
    if model:
        row["model"] = model
    if only_if_changed:
        state = SNAPS.with_name("limit-snapshots.last.json")
        try:
            last = json.loads(state.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            last = {}
        key = f"{window}|{period_key(row['resets_at'])}"
        if last.get(window) == [key, pct]:
            return False
        last[window] = [key, pct]
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(json.dumps(last), encoding="utf-8")
    _append_jsonl(SNAPS, [row])
    return True


def cmd_snapshot(a):
    ok = add_snapshot(a.window, a.pct, a.resets_at, a.source)
    if not ok:
        sys.exit("[limits] snapshot not recorded: need --window 5h|week, --pct 0..100 and a valid --resets-at")
    print(f"[limits] snapshot: {a.window} {a.pct}% (resets {a.resets_at}) -> {SNAPS}")


def cmd_statusline(_):
    """statusLine command. Never fails, prints one short line."""
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        data = {}
    parts = []
    try:
        rl = data.get("rate_limits") or {}
        model = ((data.get("model") or {}).get("id")) if isinstance(data.get("model"), dict) else None
        for key, win in (("five_hour", "5h"), ("seven_day", "week")):
            w = rl.get(key) or {}
            pct, r_at = w.get("used_percentage"), w.get("resets_at")
            if pct is None or r_at is None:
                continue
            add_snapshot(win, pct, r_at, "statusline", model=model, only_if_changed=True)
            parts.append(f"{win} {float(pct):.0f}%")
        cw = data.get("context_window") or {}
        if isinstance(cw, dict) and cw.get("used_percentage") is not None:
            parts.append(f"ctx {float(cw['used_percentage']):.0f}%")
    except Exception:
        pass
    print(" · ".join(parts) if parts else "animus")


LAUNCHER = """#!/usr/bin/env python3
# animus statusLine launcher: finds the current animus limits.py via ~/.claude/ecosystem.json, so the
# setting survives plugin updates. Written by `limits.py install-statusline`.
import json, os, runpy, shlex, sys
from pathlib import Path
home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
eco = Path(os.environ.get("CLAUDE_ECOSYSTEM_FILE") or home / "ecosystem.json")
try:
    cmd = json.loads(eco.read_text(encoding="utf-8"))["plugins"]["animus-limits"]["cmd"]
    script = [p for p in shlex.split(cmd, posix=False)][-1].strip('"')
    sys.argv = [script, "statusline"]
    runpy.run_path(script, run_name="__main__")
except SystemExit:
    pass
except Exception:
    print("animus")
"""


def cmd_install_statusline(a):
    eco_register()
    f = CLAUDE_DIR / "animus" / "statusline.py"
    f.parent.mkdir(parents=True, exist_ok=True)
    with open(f, "w", encoding="utf-8", newline="\n") as fh:  # Path.write_text(newline=) needs 3.10
        fh.write(LAUNCHER)
    setting = {"statusLine": {"type": "command", "command": f'"{Path(sys.executable).as_posix()}" "{f.as_posix()}"'}}
    print(f"[limits] launcher written -> {f}")
    print("[limits] add this to ~/.claude/settings.json (or check it is there):")
    print(json.dumps(setting, indent=2))


def _mix_since(resps, start, end):
    """Token mix per model family over [start, end]: {family: [in, w5m, w1h, read, out]}, plus cost units."""
    mix, cost = {}, 0.0
    for r in resps:
        if start <= r["ts"] <= end:
            m = mix.setdefault(family(r["model"]), [0, 0, 0, 0, 0])
            for i, v in enumerate(r["mix"]):
                m[i] += v
            cost += r["cost"]
    return mix, cost


def calibrate_new():
    """Add a calibration row for every snapshot that has none yet (while its transcripts still exist)."""
    snaps = _read_jsonl(SNAPS)
    done = {(c.get("t"), c.get("window")) for c in _read_jsonl(CALIB)}
    todo = [s for s in snaps if (s.get("t"), s.get("window")) not in done and s.get("window") in WINDOW_LEN]
    if not todo:
        return 0
    starts = [_utc(s["resets_at"]) - WINDOW_LEN[s["window"]] for s in todo if _utc(s.get("resets_at"))]
    if not starts:
        return 0
    resps = responses(min(starts))
    rows = []
    for s in todo:
        t, r_at = _utc(s.get("t")), _utc(s.get("resets_at"))
        if not t or not r_at:
            continue
        mix, cost = _mix_since(resps, r_at - WINDOW_LEN[s["window"]], t)
        rows.append({"t": s["t"], "window": s["window"], "pct": s["pct"], "resets_at": s["resets_at"],
                     "cost": round(cost, 4), "mix": mix, "version": PLUGIN_VERSION})
    _append_jsonl(CALIB, rows)
    return len(rows)


def periods(window):
    """One estimate per window instance (same reset time): the reading with the highest %, the most precise."""
    best = {}
    for c in _read_jsonl(CALIB):
        if c.get("window") != window or not c.get("pct") or c["pct"] < 1 or not c.get("cost"):
            continue
        k = period_key(c.get("resets_at"))
        if k not in best or c["pct"] > best[k]["pct"]:
            best[k] = c
    return [best[k] for k in sorted(best, key=lambda k: k or 0)]


def limit_size(c):
    return 100.0 * c["cost"] / c["pct"]


def week_limit():
    """Weekly limit in internal cost units: median of the last 4 periods with >= 5% used, or None."""
    try:
        ps = [limit_size(c) for c in periods("week") if c["pct"] >= 5][-4:]
    except Exception:
        return None
    return statistics.median(ps) if ps else None


def _fit(rows):
    """Ridge on increments: dpct ~ w . [in, write, read, out] in input-price-weighted units, weakly shrunk
    toward the API ratios (1, 1.25, 0.1, 5). Fresh input is too rare in Claude Code to be identified,
    so weights are expressed per fresh-input token implied by cache writes (w_write / 1.25).
    Returns ([input, write, read, out] in those units, n) or (None, n)."""
    rows = sorted(rows, key=lambda c: c["t"])
    X, y = [], []
    for a, b in zip(rows, rows[1:]):
        if a["window"] != b["window"] or period_key(a["resets_at"]) != period_key(b["resets_at"]):
            continue
        dp = b["pct"] - a["pct"]
        if dp < 2:
            continue

        def feats(c):
            f = [0.0, 0.0, 0.0, 0.0]
            for fam, m in (c.get("mix") or {}).items():
                pin = PRICES.get(fam, DEFAULT_PRICE)[0] / 1e6
                f[0] += m[0] * pin
                f[1] += (m[1] + m[2]) * pin
                f[2] += m[3] * pin
                f[3] += m[4] * pin
            return f
        fa, fb = feats(a), feats(b)
        X.append([q - p for p, q in zip(fa, fb)])
        y.append(dp)
    if len(X) < 20:
        return None, len(X)
    prior = [1.0, CACHE_WRITE_5M, CACHE_READ, PRICES["opus"][1] / PRICES["opus"][0]]
    s = sum(y) / max(sum(sum(p * x for p, x in zip(prior, r)) for r in X), 1e-12)
    w0 = [s * p for p in prior]
    A = [[sum(r[i] * r[j] for r in X) for j in range(4)] for i in range(4)]
    lam = [1e-3 * max(A[i][i], 1e-12) + 1e-9 for i in range(4)]
    A = [[A[i][j] + (lam[i] if i == j else 0) for j in range(4)] for i in range(4)]
    bvec = [sum(r[i] * yy for r, yy in zip(X, y)) + lam[i] * w0[i] for i in range(4)]
    for i in range(4):  # Gauss-Jordan
        piv = max(range(i, 4), key=lambda k: abs(A[k][i]))
        A[i], A[piv], bvec[i], bvec[piv] = A[piv], A[i], bvec[piv], bvec[i]
        for k in range(4):
            if k != i and A[i][i]:
                f = A[k][i] / A[i][i]
                A[k] = [x - f * z for x, z in zip(A[k], A[i])]
                bvec[k] -= f * bvec[i]
    w = [bvec[i] / A[i][i] for i in range(4)]
    base = w[1] / CACHE_WRITE_5M
    return ([x / base for x in w] if base > 0 else None), len(X)


def cmd_calibrate(a):
    n = calibrate_new()
    snaps = _read_jsonl(SNAPS)
    if not snaps:
        print(f"[limits] no snapshots yet ({SNAPS}). They come from the statusLine (install-statusline) "
              "or from `snapshot` with the numbers of the plan's usage card.")
        return
    print(f"{len(snaps)} snapshots, {n} newly calibrated. Limit size per period in weighted tokens "
          "(one estimate per period, from its highest reading; raw = all tokens as counted):")
    for win in ("week", "5h"):
        ps = periods(win)
        if not ps:
            continue
        print(f"{win:<5} {'period starts':<17} {'used':>6} {'spent':>11} {'limit':>11} {'limit raw':>10}  model mix")
        for c in ps[-a.top:]:
            start = _utc(c["resets_at"]) - WINDOW_LEN[win]
            fams = sorted((c.get("mix") or {}).items(), key=lambda kv: -sum(kv[1]))
            mix = ", ".join(f for f, _ in fams[:2]) or "-"
            low = " (low %, rough)" if c["pct"] < 5 else ""
            raw = sum(sum(m) for m in (c.get("mix") or {}).values()) * 100.0 / c["pct"]
            print(f"{'':<5} {start.astimezone().strftime('%Y-%m-%d %H:%M'):<17} {c['pct']:>5.1f}% "
                  f"{amount(c['cost']):>11} {amount(limit_size(c)):>11} {tokens(raw):>10}  {mix}{low}")
    print("Caveats: % in the usage card also counts claude.ai chat, which transcripts don't see, so the real "
          "limit is at least this; weights are API price ratios until --fit has enough data.")
    if a.fit:
        ratios, k = _fit(_read_jsonl(CALIB))
        if ratios is None:
            print(f"[limits] --fit: {k} usable increments (>= 2% each, within one period); need 20.")
        else:
            print(f"[limits] fitted weights per fresh input token, scaled so a cache write is 1.25 ({k} increments; "
                  f"API ratios in brackets): cache read {ratios[2]:.3f} [0.1], output {ratios[3]:.2f} [5], "
                  f"uncached input {ratios[0]:.2f} [1] (rough: little data)")


def cmd_where(_):
    print(CFG)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="limits.py", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("report")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--by", choices=("task", "project", "day", "model"), default="task")
    p.add_argument("--top", type=int, default=12)
    p.set_defaults(fn=cmd_report)
    p = sub.add_parser("snapshot")
    p.add_argument("--window", required=True, choices=tuple(WINDOW_LEN))
    p.add_argument("--pct", required=True, type=float)
    p.add_argument("--resets-at", required=True)
    p.add_argument("--source", default="manual")
    p.set_defaults(fn=cmd_snapshot)
    sub.add_parser("statusline").set_defaults(fn=cmd_statusline)
    p = sub.add_parser("install-statusline")
    p.set_defaults(fn=cmd_install_statusline)
    p = sub.add_parser("calibrate")
    p.add_argument("--fit", action="store_true")
    p.add_argument("--top", type=int, default=12)
    p.set_defaults(fn=cmd_calibrate)
    p = sub.add_parser("set")
    p.add_argument("key")
    p.add_argument("limit")
    p.add_argument("--days", type=int, default=7)
    p.set_defaults(fn=cmd_set)
    p = sub.add_parser("unset")
    p.add_argument("key")
    p.set_defaults(fn=cmd_unset)
    p = sub.add_parser("check")
    p.add_argument("--verbose", action="store_true")
    p.add_argument("--at", type=int, help="warn from this percent of a limit (default 80)")
    p.set_defaults(fn=cmd_check)
    p = sub.add_parser("estimate")
    p.add_argument("terms", nargs="+")
    p.add_argument("--days", type=int, default=60)
    p.set_defaults(fn=cmd_estimate)
    sub.add_parser("where").set_defaults(fn=cmd_where)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
