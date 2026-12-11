#!/usr/bin/env python3
"""animus-coach: where Claude Code work burns the plan limit for avoidable reasons, with numbers.

Reads Claude Code transcripts (~/.claude/projects/**.jsonl) and turns them into facts; Claude writes
the advice from them (the /coach skill), the script only counts. Two hooks give a hint in the moment,
and `tips` gives up to three one-line tips for /brief.

Facts (`scan`), each with its cost in weighted tokens (wt, see limits.py) and % of the weekly limit
once calibrated:
  context    turns run with the context past 50% of the window; auto-compactions
  pause      breaks longer than the cache TTL in the middle of a task: the next turn re-writes the
             whole context to the cache (x1.25, or x2 for the 1-hour cache) instead of reading it (x0.1)
  big        huge tool outputs: they stay in the context and are re-read on every later turn
  rereads    the same file read 3+ times in one session
  models     Opus share, and Opus spend in subagents (Sonnet does most subagent work for 60% of the price)
  prompts    prompts followed by an interruption, a rejected tool call or a correction ("нет, не то"):
             the costliest rounds, with the prompt and what followed

Commands:
  scan [--days N] [--top N]      facts as JSON
  tips [--days N] [--n 3]        up to N one-line tips (for /brief); silent when nothing is worth saying
  hook-prompt                    UserPromptSubmit hook: the user is back after the cache expired
  hook-tool                      PostToolUse hook: a tool output was huge
  mute TYPE | unmute TYPE        silence one kind of hint (pause, big, context, rereads, models, prompts, brief)
  status                         muted types and hints shown today

Rules for hints in the moment: at most one per turn, COACH_PER_DAY (2) a day shown to the user, every
kind can be muted, every hint carries a number, none when the prompt says it is urgent.
Config/state: ~/.claude/animus/coach.json. Standard library only, Python 3.9+. No network.
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

_RAW_STDIN = None
if __name__ == "__main__" and sys.argv[1:2] == ["hook-tool"]:
    # runs after every tool call: leave before any import when the output cannot be big
    _RAW_STDIN = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    if len(_RAW_STDIN) < int(os.environ.get("COACH_BIG_CHARS") or 40_000):
        sys.exit(0)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import limits as L  # noqa: E402  (same folder: prices, wt, weekly limit, transcript list)

CLAUDE_DIR = L.CLAUDE_DIR
STATE = Path(os.environ.get("ANIMUS_COACH_FILE") or CLAUDE_DIR / "animus" / "coach.json").expanduser()
ECO_FILE = L.ECO_FILE
SCRIPT = Path(__file__).resolve()
SELF = "animus-coach"
TYPES = ("pause", "big", "context", "rereads", "models", "prompts", "brief")
PER_DAY = int(os.environ.get("COACH_PER_DAY") or 2)
BIG_CHARS = int(os.environ.get("COACH_BIG_CHARS") or 40_000)      # ~10k+ tokens
PAUSE_MIN_CTX = int(os.environ.get("COACH_PAUSE_MIN_CTX") or 80_000)
HANDOFF_CTX = 25_000            # a fresh session after a handoff starts with roughly this much context
CHARS_PER_TOKEN = 3.5
URGENT_RE = re.compile(r"(?i)\b(срочно|быстрее|быстро|скорее|горит|urgent|asap|quick(ly)?|hurry)\b")
CORRECTION_RE = re.compile(
    r"(?i)^\s*(нет[,.!\s]|не то\b|не так\b|не это\b|не надо\b|стоп\b|подожди\b|я же (сказал|просил)|"
    r"переделай|опять не|снова не|ты не понял|не понял[ао]?\b|no[,.!\s]|nope\b|wrong\b|that'?s not\b|stop\b|"
    r"i said\b|not what i)")
NOT_CORRECTION_RE = re.compile(r"(?i)продолж|дальше|давай|continue|go on|keep going")  # «Нет, продолжаем» answers a question
REJECT_MARK = "doesn't want to proceed"
INTERRUPT_MARK = "[Request interrupted by user"

for _s in (sys.stdin, sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass


# ---------- units ----------

def pin_ratio(model):
    """Input price of the model relative to Opus (1 wt = one fresh Opus input token)."""
    return L.PRICES.get(L.family(model), L.DEFAULT_PRICE)[0] / L.PRICES["opus"][0]


def tok_cost(tokens, mult, model):
    """Internal cost units (as in limits.py) of `tokens` input tokens at multiplier `mult`."""
    return tokens * mult * pin_ratio(model) * L.PRICES["opus"][0] / 1e6


_WEEK = []


def week_pct(cost):
    if not _WEEK:
        _WEEK.append(L.week_limit())
    lim = _WEEK[0]
    return round(100.0 * cost / lim, 2) if lim else None


def money(cost):
    """'1.2M wt (3.4% of the week)' — never dollars."""
    p = week_pct(cost)
    return L.amount(cost) + (f" ({p:.1f}% of the week)" if p is not None else "")


def num(cost):
    return {"wt": round(L.wt(cost)), "week_pct": week_pct(cost)}


# ---------- transcripts ----------

def _text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text")
    return ""


def _result_text(c):
    v = c.get("content")
    if isinstance(v, list):
        return "\n".join(x.get("text", "") for x in v if isinstance(x, dict))
    return v if isinstance(v, str) else json.dumps(v) if v is not None else ""


def is_prompt(text):
    t = text.lstrip()
    return bool(t) and not t.startswith(("<", "Base directory for this skill", "Caveat:", "[Image")) \
        and not t.startswith(INTERRUPT_MARK)


def ttl_of(u):
    cc = u.get("cache_creation") or {}
    return 3600 if (cc.get("ephemeral_1h_input_tokens") or 0) > 0 else 300


def ctx_of(u):
    return sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))


def write_mult(u):
    return L.CACHE_WRITE_1H if ttl_of(u) == 3600 else L.CACHE_WRITE_5M


def parse_session(f, since=None):
    """Ordered events of one transcript: resp / prompt / interrupt / reject / result / read / compact."""
    ev, seen, cwd = [], set(), ""
    tool_names = {}
    try:
        fh = open(f, encoding="utf-8", errors="replace")
    except OSError:
        return ev, cwd
    with fh:
        for line in fh:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if not isinstance(d, dict):
                continue
            cwd = cwd or d.get("cwd") or ""
            ts = L.parse_ts(d.get("timestamp"))
            if since and ts and ts < since:
                continue
            t = d.get("type")
            if t == "system" and d.get("subtype") == "compact_boundary":
                ev.append({"k": "compact", "ts": ts, "pre": (d.get("compactMetadata") or {}).get("preTokens") or 0})
                continue
            msg = d.get("message") or {}
            if t == "assistant":
                for c in msg.get("content") or []:
                    if isinstance(c, dict) and c.get("type") == "tool_use":
                        tool_names[c.get("id")] = c.get("name") or "?"
                        if c.get("name") == "Read" and isinstance(c.get("input"), dict):
                            ev.append({"k": "read", "ts": ts, "path": str(c["input"].get("file_path") or "")})
                u, mid = msg.get("usage"), msg.get("id") or d.get("uuid")
                if isinstance(u, dict) and mid and mid not in seen and ts:
                    seen.add(mid)
                    model = msg.get("model") or ""
                    if model == "<synthetic>":
                        continue
                    ev.append({"k": "resp", "ts": ts, "model": model, "cost": L.cost_of(model, u), "ctx": ctx_of(u),
                               "write": int(u.get("cache_creation_input_tokens") or 0), "ttl": ttl_of(u),
                               "wmult": write_mult(u)})
            elif t == "user" and not d.get("isMeta"):
                content = msg.get("content")
                if isinstance(content, list):
                    for c in content:
                        if isinstance(c, dict) and c.get("type") == "tool_result":
                            txt = _result_text(c)
                            if REJECT_MARK in txt:
                                ev.append({"k": "reject", "ts": ts, "text": ""})
                            else:
                                ev.append({"k": "result", "ts": ts, "chars": len(txt),
                                           "tool": tool_names.get(c.get("tool_use_id"), "?")})
                text = _text(content)
                if INTERRUPT_MARK in text:
                    ev.append({"k": "interrupt", "ts": ts, "text": ""})
                elif is_prompt(text) and not d.get("toolUseResult"):
                    ev.append({"k": "prompt", "ts": ts, "text": text.strip()})
    return ev, cwd


def sessions(days):
    since = L.window(days)
    out = []
    for f in L.transcript_files():
        try:
            if dt.datetime.fromtimestamp(f.stat().st_mtime, dt.timezone.utc) < since:
                continue
        except OSError:
            continue
        sub = f.parent.name == "subagents"
        ev, cwd = parse_session(f, since)
        if ev:
            out.append({"file": f, "sub": sub, "ev": ev, "cwd": cwd,
                        "session": f.parent.parent.name if sub else f.stem})
    return out


# ---------- facts ----------

def clip(s, n):
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def context_window(peak, cwd, model):
    try:
        import relay
        return relay.context_window(peak, cwd, model)[0]
    except Exception:
        return 1_000_000 if peak > 200_000 else 200_000


def scan(days=7, top=5):
    ss = sessions(days)
    total = 0.0
    f_ctx = {"turns": 0, "turns_total": 0, "saving": 0.0, "sessions": 0, "compactions": 0, "compact_pre": []}
    f_pause = {"count": 0, "extra": 0.0, "saving": 0.0, "longest_min": 0, "ttl_1h": 0}
    f_big = {"count": 0, "tokens": 0, "cost": 0.0, "by_tool": {}}
    f_reread = {"files": [], "cost": 0.0}
    f_models = {"by_family": {}, "sub_opus": 0.0}
    misses = []
    for s in ss:
        ev = s["ev"]
        resps = [e for e in ev if e["k"] == "resp"]
        for r in resps:
            total += r["cost"]
            fam = L.family(r["model"])
            f_models["by_family"][fam] = f_models["by_family"].get(fam, 0.0) + r["cost"]
            if s["sub"] and fam in ("opus", "fable"):
                f_models["sub_opus"] += r["cost"]
        if s["sub"] or not resps:
            continue
        # context: turns past 50% of the window; what a handoff at 50% would have saved (cache reads above ~25k)
        peak = max(r["ctx"] for r in resps)
        win = context_window(peak, s["cwd"], resps[-1]["model"])
        heavy = [r for r in resps if r["ctx"] > win * 0.5]
        f_ctx["turns_total"] += len(resps)
        if heavy:
            f_ctx["sessions"] += 1
            f_ctx["turns"] += len(heavy)
            f_ctx["saving"] += sum(tok_cost(r["ctx"] - HANDOFF_CTX, L.CACHE_READ, r["model"]) for r in heavy)
        for e in ev:
            if e["k"] == "compact":
                f_ctx["compactions"] += 1
                f_ctx["compact_pre"].append(e["pre"])
        # pause: a gap longer than the cache TTL, then a turn that re-wrote most of the context
        for a, b in zip(resps, resps[1:]):
            gap = (b["ts"] - a["ts"]).total_seconds()
            if gap > a["ttl"] and b["write"] >= 0.5 * b["ctx"] and b["ctx"] >= 30_000:
                f_pause["count"] += 1
                f_pause["ttl_1h"] += a["ttl"] == 3600
                f_pause["extra"] += tok_cost(b["write"], b["wmult"] - L.CACHE_READ, b["model"])
                f_pause["saving"] += tok_cost(max(b["write"] - HANDOFF_CTX, 0), b["wmult"], b["model"])
                f_pause["longest_min"] = max(f_pause["longest_min"], int(gap // 60))
        # big outputs: each later turn (until a compaction) re-reads them
        for i, e in enumerate(ev):
            if e["k"] == "result" and e["chars"] >= BIG_CHARS:
                toks = int(e["chars"] / CHARS_PER_TOKEN)
                later = 0
                for x in ev[i + 1:]:
                    if x["k"] == "compact":
                        break
                    later += x["k"] == "resp"
                model = resps[-1]["model"]
                c = tok_cost(toks, L.CACHE_WRITE_5M, model) + tok_cost(toks * later, L.CACHE_READ, model)
                f_big["count"] += 1
                f_big["tokens"] += toks
                f_big["cost"] += c
                bt = f_big["by_tool"].setdefault(e["tool"], {"count": 0, "tokens": 0})
                bt["count"] += 1
                bt["tokens"] += toks
        # re-reads of one file
        counts = {}
        for e in ev:
            if e["k"] == "read" and e["path"]:
                counts[e["path"]] = counts.get(e["path"], 0) + 1
        sizes = {}
        reads = iter([e for e in ev if e["k"] == "read"])
        for e in ev:  # pair each Read with its result size, in order
            if e["k"] == "result" and e["tool"] == "Read":
                r = next(reads, None)
                if r:
                    sizes[r["path"]] = max(sizes.get(r["path"], 0), e["chars"])
        for p, n in counts.items():
            if n >= 3:
                toks = int(sizes.get(p, 0) / CHARS_PER_TOKEN)
                c = tok_cost(toks * (n - 1), L.CACHE_WRITE_5M, resps[-1]["model"])
                f_reread["files"].append({"file": Path(p).name, "reads": n, "tokens_each": toks, "cost": c})
                f_reread["cost"] += c
        # prompts that ended in an interruption, a rejection or a correction
        hum = [(i, e) for i, e in enumerate(ev) if e["k"] in ("prompt", "interrupt", "reject")]
        for (i, p), (j, nxt) in zip(hum, hum[1:]):
            if p["k"] != "prompt":
                continue
            why = nxt["k"] if nxt["k"] != "prompt" else (
                "correction" if CORRECTION_RE.match(nxt["text"]) and not NOT_CORRECTION_RE.search(nxt["text"][:80])
                else None)
            if not why:
                continue
            spent = sum(x["cost"] for x in ev[i + 1:j] if x["k"] == "resp")
            if spent <= 0:
                continue
            after = ""
            for x in ev[j:]:  # what the user said right after
                if x["k"] == "prompt":
                    after = x["text"]
                    break
            misses.append({"when": p["ts"].astimezone().strftime("%Y-%m-%d %H:%M"), "project": project(s["cwd"]),
                           "prompt": clip(p["text"], 400), "then": why, "next_prompt": clip(after, 200),
                           "cost": spent})
    misses.sort(key=lambda m: m["cost"], reverse=True)
    f_reread["files"].sort(key=lambda x: x["cost"], reverse=True)
    out = {
        "days": days, "sessions": sum(1 for s in ss if not s["sub"]), "total": num(total),
        "week_limit_known": _WEEK[0] is not None if _WEEK else L.week_limit() is not None,
        "context": {"sessions_past_50pct": f_ctx["sessions"], "turns_past_50pct": f_ctx["turns"],
                    "turns_total": f_ctx["turns_total"], "handoff_at_50pct_would_save": num(f_ctx["saving"]),
                    "auto_compactions": f_ctx["compactions"],
                    "avg_tokens_before_compaction": int(sum(f_ctx["compact_pre"]) / len(f_ctx["compact_pre"]))
                    if f_ctx["compact_pre"] else 0},
        "pause": {"count": f_pause["count"], "with_1h_cache": f_pause["ttl_1h"], "longest_min": f_pause["longest_min"],
                  "extra_vs_warm_cache": num(f_pause["extra"]), "handoff_before_break_would_save": num(f_pause["saving"])},
        "big": {"count": f_big["count"], "tokens": f_big["tokens"], "cost_incl_rereads": num(f_big["cost"]),
                "by_tool": f_big["by_tool"], "threshold_chars": BIG_CHARS},
        "rereads": {"files": [dict(x, cost=num(x["cost"])) for x in f_reread["files"][:top]],
                    "cost": num(f_reread["cost"])},
        "models": {"share": {k: round(v / total, 3) for k, v in f_models["by_family"].items()} if total else {},
                   "opus_in_subagents": num(f_models["sub_opus"]),
                   "sonnet_for_subagents_would_save": num(f_models["sub_opus"] * (1 - 3 / 5))},
        "prompts": {"misses": len(misses), "cost": num(sum(m["cost"] for m in misses)),
                    "worst": [dict(m, cost=num(m["cost"])) for m in misses[:top]]},
    }
    out["_raw"] = {"context": f_ctx["saving"], "pause": f_pause["saving"], "big": f_big["cost"],
                   "rereads": f_reread["cost"], "models": f_models["sub_opus"] * 0.4,
                   "prompts": sum(m["cost"] for m in misses)}
    return out


def project(cwd):
    try:
        return L.project_name(cwd) if cwd else "?"
    except Exception:
        return "?"


# ---------- tips (for /brief) ----------

def dur(mins):
    return f"{mins} min" if mins < 90 else (f"{mins // 60} h" if mins < 2880 else f"{mins // 1440} d")


def tips(facts, n=3, muted=()):
    raw = facts["_raw"]
    lines = []
    c, p, b, r, m, q = (facts[k] for k in ("context", "pause", "big", "rereads", "models", "prompts"))
    if raw["pause"] > 0:
        lines.append(("pause", raw["pause"],
                      f"{p['count']} break(s) longer than the cache life (longest {dur(p['longest_min'])}): "
                      f"saving a handoff and clearing before a break would have saved {money(raw['pause'])}"))
    if raw["context"] > 0:
        lines.append(("context", raw["context"],
                      f"{c['turns_past_50pct']} turns ran with the context past 50% in {c['sessions_past_50pct']} "
                      f"session(s): handing over at 50% would have saved {money(raw['context'])}"))
    if raw["big"] > 0:
        tool = max(b["by_tool"].items(), key=lambda kv: kv[1]["tokens"])[0] if b["by_tool"] else "?"
        lines.append(("big", raw["big"],
                      f"{b['count']} huge tool output(s), mostly {tool}, cost {money(raw['big'])} with re-reads: "
                      f"read in parts or filter (grep/head)"))
    if raw["rereads"] > 0 and r["files"]:
        lines.append(("rereads", raw["rereads"],
                      f"files read 3+ times in one session (e.g. {r['files'][0]['file']} ×{r['files'][0]['reads']}): "
                      f"{money(raw['rereads'])}"))
    if raw["models"] > 0:
        lines.append(("models", raw["models"],
                      f"subagents ran on Opus: Sonnet for them would have saved {money(raw['models'])}"))
    if raw["prompts"] > 0:
        lines.append(("prompts", raw["prompts"],
                      f"{q['misses']} round(s) ended in «нет, не то» / an interruption: {money(raw['prompts'])} — "
                      f"/coach shows which prompts and how to word them"))
    floor = (_WEEK[0] or 0) * 0.005 if _WEEK and _WEEK[0] else 1.0  # under 0.5% of the week (or 200K wt): not worth it
    lines = [x for x in lines if x[0] not in muted and x[1] >= floor]
    lines.sort(key=lambda x: x[1], reverse=True)
    return [f"{t}: {s}" for t, _, s in lines[:n]]


# ---------- state ----------

def load_state():
    try:
        s = json.loads(STATE.read_text(encoding="utf-8"))
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(s):
    cutoff = (dt.datetime.now() - dt.timedelta(days=30)).timestamp()
    s["shown"] = [x for x in s.get("shown", []) if x.get("t", 0) > cutoff]
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(s, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def shown_today(s):
    today = dt.date.today().isoformat()
    return [x for x in s.get("shown", []) if dt.date.fromtimestamp(x.get("t", 0)).isoformat() == today
            and x.get("user")]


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


# ---------- hooks ----------

def tail_records(path, nbytes=4_000_000):
    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - nbytes))
            data = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return []
    lines = data.splitlines()
    if size > nbytes:
        lines = lines[1:]  # the first one is cut
    out = []
    for line in lines:
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if isinstance(d, dict):
            out.append(d)
    return out


def last_turn(path):
    """(timestamp, context tokens, model, ttl seconds, cache-write multiplier) of the last main-chain reply."""
    for d in reversed(tail_records(path)):
        if d.get("type") != "assistant" or d.get("isSidechain"):
            continue
        msg = d.get("message") or {}
        u = msg.get("usage")
        ts = L.parse_ts(d.get("timestamp"))
        if isinstance(u, dict) and ts and ctx_of(u) and msg.get("model") != "<synthetic>":
            return ts, ctx_of(u), msg.get("model") or "", ttl_of(u), write_mult(u)
    return None


def _emit(event, text):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}},
                     ensure_ascii=False))


def _may_tell_user(st, kind, sid):
    """A user-visible hint: not muted, under the daily cap, once per session per kind."""
    if kind in st.get("muted", []):
        return False
    if len(shown_today(st)) >= PER_DAY:
        return False
    return not any(x.get("kind") == kind and x.get("sid") == sid for x in st.get("shown", []))


def _record(st, kind, sid, user):
    st.setdefault("shown", []).append({"t": dt.datetime.now().timestamp(), "kind": kind, "sid": sid, "user": user})
    save_state(st)


def cmd_hook_prompt(_):
    try:
        data = json.loads(sys.stdin.read() or "{}")
        register()
        tr, sid, prompt = data.get("transcript_path"), data.get("session_id") or "", data.get("prompt") or ""
        if not tr or URGENT_RE.search(prompt):
            return
        st = load_state()
        if "pause" in st.get("muted", []):
            return
        lt = last_turn(tr)
        if not lt:
            return
        ts, ctx, model, ttl, wmult = lt
        gap = (dt.datetime.now(dt.timezone.utc) - ts).total_seconds()
        if gap <= ttl or ctx < PAUSE_MIN_CTX:
            return
        if not _may_tell_user(st, "pause", sid):
            return
        cost_now = tok_cost(ctx, wmult, model)
        saving = tok_cost(max(ctx - HANDOFF_CTX, 0), wmult, model)
        _record(st, "pause", sid, True)
    except Exception:
        return  # a hint must never break a turn
    ttl_s = "1 hour" if ttl == 3600 else "5 minutes"
    _emit("UserPromptSubmit",
          f"[coach] The user is back after {int(gap // 60)} min. The prompt cache lives {ttl_s}, so this turn "
          f"re-writes the whole context (~{ctx // 1000}k tokens) to the cache: ≈ {money(cost_now)}, about "
          f"{wmult / L.CACHE_READ:.0f}× a warm turn. First answer the user's message as usual. Then, at the very end "
          f"of your reply, add ONE short line in the user's language: before a break longer than {ttl_s}, save a "
          f"handoff and clear the session (relay) — the restart then costs ~{HANDOFF_CTX // 1000}k instead of "
          f"~{ctx // 1000}k, saving ≈ {money(saving)}. Say it once, no lecture; to switch these hints off: "
          f"`coach.py mute pause`.")


def cmd_hook_tool(_):
    try:
        data = json.loads((_RAW_STDIN if _RAW_STDIN is not None else sys.stdin.read()) or "{}")
        resp = data.get("tool_response")
        chars = len(resp) if isinstance(resp, str) else len(json.dumps(resp, ensure_ascii=False))
        if chars < BIG_CHARS:
            return
        st = load_state()
        if "big" in st.get("muted", []):
            return
        sid, tool = data.get("session_id") or "", data.get("tool_name") or "a tool"
        toks = int(chars / CHARS_PER_TOKEN)
        lt = last_turn(data.get("transcript_path")) if data.get("transcript_path") else None
        model = lt[2] if lt else "opus"
        per_turn = tok_cost(toks, L.CACHE_READ, model)
        tell = _may_tell_user(st, "big", sid)
        _record(st, "big", sid, tell)
    except Exception:
        return
    user = ("If this is the first such output in this session, add ONE short line for the user at the end of your "
            "turn, in their language, with the number above." if tell else "Say nothing about it to the user.")
    _emit("PostToolUse",
          f"[coach] That {tool} output was ~{toks // 1000}k tokens. It now stays in the context and is re-read on "
          f"every later turn (≈ {money(per_turn)} per turn until the session is cleared or compacted). From now on, "
          f"read large files in parts (offset/limit), filter command output (grep, head, tail, --quiet) or hand "
          f"bulk reading to a subagent that returns only the conclusion. {user}")


# ---------- commands ----------

def cmd_scan(a):
    register()
    f = scan(a.days, a.top)
    f.pop("_raw", None)
    print(json.dumps(f, ensure_ascii=False, indent=1, default=str))


def cmd_tips(a):
    register()
    st = load_state()
    muted = st.get("muted", [])
    if "brief" in muted:
        return
    for line in tips(scan(a.days, 1), a.n, muted):
        print(line)


def cmd_mute(a):
    st = load_state()
    m = set(st.get("muted", []))
    (m.add if a.cmd == "mute" else m.discard)(a.type)
    st["muted"] = sorted(m)
    save_state(st)
    print(f"[coach] muted: {', '.join(st['muted']) or 'nothing'}")


def cmd_status(_):
    st = load_state()
    print(f"[coach] muted: {', '.join(st.get('muted', [])) or 'nothing'}")
    print(f"[coach] hints shown to the user today: {len(shown_today(st))} of {PER_DAY}")
    print(f"[coach] state: {STATE}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="coach.py", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("scan")
    p.add_argument("--days", type=float, default=7)
    p.add_argument("--top", type=int, default=5)
    p.set_defaults(fn=cmd_scan)
    p = sub.add_parser("tips")
    p.add_argument("--days", type=float, default=7)
    p.add_argument("--n", type=int, default=3)
    p.set_defaults(fn=cmd_tips)
    sub.add_parser("hook-prompt").set_defaults(fn=cmd_hook_prompt)
    sub.add_parser("hook-tool").set_defaults(fn=cmd_hook_tool)
    for name in ("mute", "unmute"):
        p = sub.add_parser(name)
        p.add_argument("type", choices=TYPES)
        p.set_defaults(fn=cmd_mute)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
