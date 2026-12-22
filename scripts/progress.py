#!/usr/bin/env python3
"""progress: a colored, self-refreshing progress page for long jobs (stdlib only).

The agent sets the page up once, opens it in a side panel or browser, and stops
paying tokens for progress: the page reloads itself every 3 seconds.

State lives in ./.progress/ of the current folder (the project root, git-ignored):
  progress.json  the bars: what to count and the target
  progress.html  the page; it reloads itself while a watcher runs
  state.json     last computed numbers, for `status`

  add NAME --total N --lines FILE            count lines of FILE (jsonl, csv, txt)
  add NAME --total N --glob "out/*.png"      count files
  add NAME --log FILE --regex "(\\d+)/(\\d+)"  last match in a log: done[/total]
  add NAME --total-bytes N --size FILE       a download's size
  add NAME --total N                         manual: the job calls `set`
      options: --label TEXT, --title TEXT, --stale MIN (default 10), --lang en|ru
  set NAME DONE [--total N]
  fail NAME [MESSAGE]                        mark a bar as failed
  watch [--interval 3] [--max-hours 24]      run in background; ends when every bar ends
  status                                     one short line per bar
  clear [NAME]

PROGRESS_LANG sets the default language (en, ru); --lang on add stores it for the page.
"""

from __future__ import annotations

import argparse
import glob as globmod
import html
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

D = Path.cwd() / ".progress"
CFG, PAGE, STATE = D / "progress.json", D / "progress.html", D / "state.json"

TEXT = {
    "en": {"s": "s", "min": "min", "h": "h", "mb": "MB", "mbps": "MB/s", "permin": "/min",
           "run": "running", "done": "done ✓", "stale": "looks stuck", "fail": "failed",
           "elapsed": "elapsed {}", "left": "~{} left", "quiet": "no change for {}",
           "title": "Progress", "empty": "No jobs yet.", "ended": "Watching has ended.",
           "updated": "Updated {}, the page refreshes itself.", "none": "no jobs", "failmsg": "error"},
    "ru": {"s": "с", "min": "мин", "h": "ч", "mb": "МБ", "mbps": "МБ/с", "permin": "/мин",
           "run": "идёт", "done": "готово ✓", "stale": "похоже, зависло", "fail": "ошибка",
           "elapsed": "прошло {}", "left": "осталось ~{}", "quiet": "без изменений {}",
           "title": "Прогресс", "empty": "Пока нет задач.", "ended": "Наблюдение закончено.",
           "updated": "Обновлено {}, страница обновляется сама.", "none": "нет задач", "failmsg": "ошибка"},
}
COLORS = {"run": "linear-gradient(90deg,#3b82f6,#8b5cf6)", "done": "linear-gradient(90deg,#10b981,#22c55e)",
          "stale": "linear-gradient(90deg,#f59e0b,#f97316)", "fail": "linear-gradient(90deg,#ef4444,#dc2626)"}


def load(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save(p: Path, obj) -> None:
    D.mkdir(exist_ok=True)
    gi = D / ".gitignore"
    if not gi.exists():
        gi.write_text("*\n", encoding="utf-8")
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def cfg() -> dict:
    return load(CFG, {"title": "", "bars": {}})


def tr() -> dict:
    lang = cfg().get("lang") or os.environ.get("PROGRESS_LANG", "en")
    return TEXT.get(lang, TEXT["en"])


# ---------- measuring ----------

def count_lines(p: str) -> int:
    try:
        with open(p, "rb") as f:
            return sum(chunk.count(b"\n") for chunk in iter(lambda: f.read(1 << 20), b""))
    except OSError:
        return 0


def tail_text(p: str, nbytes: int = 65536) -> str:
    try:
        with open(p, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - nbytes))
            return f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def mtime(p: str | None) -> float | None:
    try:
        return os.path.getmtime(p) if p else None
    except OSError:
        return None


def measure(b: dict) -> tuple[float, float, float | None]:
    """-> (done, total, last change time of the source or None)."""
    total = float(b.get("total") or 0)
    kind = b["kind"]
    if kind == "lines":
        return count_lines(b["src"]), total, mtime(b["src"])
    if kind == "glob":
        files = globmod.glob(b["src"], recursive=True)
        mt = max((mtime(f) or 0 for f in files), default=0) or None
        return len(files), total, mt
    if kind == "size":
        try:
            return os.path.getsize(b["src"]), total, mtime(b["src"])
        except OSError:
            return 0, total, None
    if kind == "log":
        ms = list(re.finditer(b["regex"], tail_text(b["src"])))
        done = float(b.get("done") or 0)
        if ms:
            g = ms[-1].groups() or (ms[-1].group(0),)
            done = float(g[0].replace(",", ""))
            if len(g) > 1 and g[1]:
                total = float(g[1].replace(",", ""))
        return done, total, mtime(b["src"])
    return float(b.get("done") or 0), total, b.get("updated")


# ---------- formatting ----------

def human_time(sec: float, t: dict) -> str:
    sec = max(0, int(sec))
    if sec < 60:
        return f"{sec} {t['s']}"
    if sec < 3600:
        return f"{sec // 60} {t['min']}"
    return f"{sec // 3600} {t['h']} {sec % 3600 // 60} {t['min']}"


def num(x: float, kind: str, t: dict) -> str:
    if kind == "size":
        return f"{x / 1e6:,.0f} {t['mb']}".replace(",", " ")
    return f"{x:,.0f}".replace(",", " ")


def compute(hist: dict) -> list[dict]:
    c, t, now, rows = cfg(), tr(), time.time(), []
    for name, b in c["bars"].items():
        done, total, mt = measure(b)
        h = hist.setdefault(name, [])
        if not h or h[-1][1] != done:
            h.append((now, done))
        h[:] = [x for x in h if now - x[0] < 900] or h[-1:]
        frac = min(done / total, 1.0) if total > 0 else 0.0
        status = "run"
        if b.get("failed"):
            status = "fail"
        elif total > 0 and done >= total:
            status = "done"
        elif mt and now - mt > 60 * float(b.get("stale", 10)):
            status = "stale"
        eta, speed = "", ""
        if len(h) >= 2 and h[-1][1] > h[0][1]:
            rate = (h[-1][1] - h[0][1]) / max(h[-1][0] - h[0][0], 1e-6)
            if b["kind"] == "size":
                speed = f"{rate / 1e6:.1f} {t['mbps']}"
            else:
                speed = f"{rate * 60:,.0f}{t['permin']}".replace(",", " ")
            if status == "run" and total > done:
                eta = human_time((total - done) / rate, t)
        rows.append({"name": name, "label": b.get("label") or name, "done": done, "total": total,
                     "frac": frac, "status": status, "eta": eta, "speed": speed,
                     "elapsed": human_time(now - b.get("started", now), t), "kind": b["kind"],
                     "msg": b.get("failed") or "", "quiet": human_time(now - mt, t) if mt else ""})
    return rows


def render(rows: list[dict], title: str, final: bool) -> str:
    t, cards = tr(), []
    for r in rows:
        tot = num(r["total"], r["kind"], t) if r["total"] else "?"
        bits = [f"{num(r['done'], r['kind'], t)} / {tot}", t["elapsed"].format(r["elapsed"])]
        if r["speed"]:
            bits.append(r["speed"])
        if r["eta"]:
            bits.append(t["left"].format(r["eta"]))
        if r["status"] == "stale":
            bits.append(t["quiet"].format(r["quiet"]))
        if r["msg"]:
            bits.append(str(r["msg"]))
        anim = " anim" if r["status"] == "run" and not final else ""
        cards.append(f"""<div class="card">
 <div class="top"><span class="lbl">{html.escape(r['label'])}</span>
  <span class="badge {r['status']}">{t[r['status']]}</span><span class="pct">{r['frac']:.0%}</span></div>
 <div class="bar"><div class="fill{anim}" style="width:{r['frac'] * 100:.1f}%;background:{COLORS[r['status']]}"></div></div>
 <div class="meta">{html.escape(' · '.join(bits))}</div></div>""")
    refresh = "" if final else '<meta http-equiv="refresh" content="3">'
    foot = t["ended"] if final else t["updated"].format(f"{datetime.now():%H:%M:%S}")
    head = html.escape(title or t["title"])
    lang = "ru" if t is TEXT["ru"] else "en"
    return f"""<!doctype html><html lang="{lang}"><head><meta charset="utf-8">{refresh}
<title>{head}</title><style>
body{{font-family:"Segoe UI",system-ui,sans-serif;margin:14px 16px;background:#0f172a;color:#e2e8f0}}
h1{{font-size:16px;margin:0 0 10px;font-weight:600}}
.card{{background:#1e293b;border-radius:10px;padding:8px 12px;margin-bottom:6px}}
.top{{display:flex;align-items:center;gap:8px;margin-bottom:5px}}
.lbl{{font-size:14px;font-weight:600;flex:1}}
.pct{{font-size:14px;font-weight:700;font-variant-numeric:tabular-nums}}
.badge{{font-size:11px;padding:1px 7px;border-radius:99px;background:#334155}}
.badge.done{{background:#065f46}}.badge.stale{{background:#92400e}}.badge.fail{{background:#991b1b}}.badge.run{{background:#3730a3}}
.bar{{height:8px;background:#334155;border-radius:4px;overflow:hidden}}
.fill{{height:100%;border-radius:4px;transition:width .6s}}
.fill.anim{{animation:glow 2s linear infinite}}
@keyframes glow{{50%{{filter:brightness(1.25)}}}}
.meta{{margin-top:4px;font-size:12px;color:#94a3b8;font-variant-numeric:tabular-nums}}
.foot{{font-size:12px;color:#64748b;margin-top:6px}}
</style></head><body><h1>{head}</h1>
{''.join(cards) or '<p>' + t['empty'] + '</p>'}<div class="foot">{foot}</div></body></html>"""


def write_page(rows: list[dict], final: bool = False) -> None:
    D.mkdir(exist_ok=True)
    tmp = PAGE.with_suffix(".tmp")
    tmp.write_text(render(rows, cfg().get("title", ""), final), encoding="utf-8")
    os.replace(tmp, PAGE)
    save(STATE, {"at": time.time(), "rows": rows})


# ---------- commands ----------

def cmd_add(a) -> None:
    c = cfg()
    if a.title:
        c["title"] = a.title
    if a.lang:
        c["lang"] = a.lang
    b = {"label": a.label, "stale": a.stale, "started": time.time()}
    if a.lines:
        b.update(kind="lines", src=a.lines)
    elif a.glob:
        b.update(kind="glob", src=a.glob)
    elif a.size:
        b.update(kind="size", src=a.size)
    elif a.log:
        if not a.regex:
            sys.exit("--log needs --regex with a (done) or (done)/(total) group")
        b.update(kind="log", src=a.log, regex=a.regex)
    else:
        b.update(kind="manual", done=0, updated=time.time())
    b["total"] = a.total_bytes if a.size else a.total
    c["bars"][a.name] = b
    save(CFG, c)
    write_page(compute({}))
    print(f"ok: {a.name}. Page: {PAGE.as_uri()}")


def cmd_set(a) -> None:
    c = cfg()
    b = c["bars"].setdefault(a.name, {"kind": "manual", "started": time.time(), "label": a.name})
    b["done"], b["updated"] = a.done, time.time()
    if a.total is not None:
        b["total"] = a.total
    save(CFG, c)


def cmd_fail(a) -> None:
    c = cfg()
    if a.name not in c["bars"]:
        sys.exit(f"no bar named {a.name}")
    c["bars"][a.name]["failed"] = a.message or tr()["failmsg"]
    save(CFG, c)


def cmd_watch(a) -> None:
    hist: dict = {}
    end = time.time() + a.max_hours * 3600
    streak = 0
    while time.time() < end and CFG.exists():
        rows = compute(hist)
        write_page(rows)
        streak = streak + 1 if rows and all(r["status"] in ("done", "fail") for r in rows) else 0
        if streak >= 2:
            break
        time.sleep(a.interval)
    write_page(compute(hist), final=True)


def cmd_status(_a) -> None:
    t, rows, st = tr(), compute({}), load(STATE, None)
    if st and time.time() - st.get("at", 0) < 30:  # a live watcher knows the speed: borrow its ETA
        old = {r["name"]: r for r in st.get("rows", [])}
        for r in rows:
            if r["status"] == "run" and r["name"] in old:
                r["eta"], r["speed"] = old[r["name"]]["eta"], old[r["name"]]["speed"]
    if not rows:
        print(t["none"])
    for r in rows:
        tot = num(r["total"], r["kind"], t) if r["total"] else "?"
        extra = ", " + t["left"].format(r["eta"]) if r["eta"] else ""
        print(f"{r['label']}: {r['frac']:.0%} ({num(r['done'], r['kind'], t)}/{tot}), {t[r['status']]}{extra}")


def cmd_clear(a) -> None:
    if a.name:
        c = cfg()
        c["bars"].pop(a.name, None)
        save(CFG, c)
    else:
        for p in (CFG, STATE):
            if p.exists():
                p.unlink()
    write_page(compute({}), final=not a.name)


def main() -> None:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = p.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("add")
    s.add_argument("name")
    s.add_argument("--total", type=float)
    s.add_argument("--total-bytes", type=float)
    g = s.add_mutually_exclusive_group()
    for opt in ("--lines", "--glob", "--size", "--log"):
        g.add_argument(opt)
    s.add_argument("--regex")
    s.add_argument("--label")
    s.add_argument("--title")
    s.add_argument("--lang", choices=sorted(TEXT))
    s.add_argument("--stale", type=float, default=10)
    s.set_defaults(f=cmd_add)
    s = sp.add_parser("set")
    s.add_argument("name")
    s.add_argument("done", type=float)
    s.add_argument("--total", type=float)
    s.set_defaults(f=cmd_set)
    s = sp.add_parser("fail")
    s.add_argument("name")
    s.add_argument("message", nargs="?")
    s.set_defaults(f=cmd_fail)
    s = sp.add_parser("watch")
    s.add_argument("--interval", type=float, default=3)
    s.add_argument("--max-hours", type=float, default=24)
    s.set_defaults(f=cmd_watch)
    sp.add_parser("status").set_defaults(f=cmd_status)
    s = sp.add_parser("clear")
    s.add_argument("name", nargs="?")
    s.set_defaults(f=cmd_clear)
    a = p.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
