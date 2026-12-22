#!/usr/bin/env python3
"""progress: a colored, self-refreshing progress page for long jobs (stdlib only).

The agent sets the page up once, opens it in a side panel or browser, and stops
paying tokens for progress: the page reloads itself every 3 seconds.

State lives in ./.progress/ of the current folder (the project root, git-ignored):
  progress.json  the bars: what to count and the target
  progress.html  the page; it reloads itself while a watcher runs
  state.json     last computed numbers, for `status`
  server.json    the running watcher's local address, for `url`

  add NAME --total N --lines FILE            count lines of FILE (jsonl, csv, txt)
  add NAME --total N --glob "out/*.png"      count files
  add NAME --log FILE --regex "(\\d+)/(\\d+)"  last match in a log: done[/total]
  add NAME --total-bytes N --size FILE       a download's size
  add NAME --total N                         manual: the job calls `set`
      options: --label TEXT, --title TEXT, --stale MIN (default 10), --lang en|ru
  set NAME DONE [--total N]
  run NAME -- COMMAND ...                    run the job; its exit code ends the bar (done / failed)
  done NAME                                  mark a bar as finished, whatever its count says
  fail NAME [MESSAGE]                        mark a bar as failed
  watch [--interval 3] [--max-hours 24]      run in background; ends when every bar ends;
                                             serves the page on http://localhost meanwhile
  url                                        the running watcher's page address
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
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zlib
from contextlib import contextmanager
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer

D = Path.cwd() / ".progress"
CFG, PAGE, STATE = D / "progress.json", D / "progress.html", D / "state.json"
SERVER = D / "server.json"

TEXT = {
    "en": {"s": "s", "min": "min", "h": "h", "mb": "MB", "mbps": "MB/s", "permin": "/min",
           "run": "running", "wait": "waiting", "exit": "exit code {}", "sum": "Finished: {} of {}", "sumfail": "failed: {}", "done": "done ✓", "stale": "looks stuck", "fail": "failed",
           "elapsed": "elapsed {}", "left": "~{} left", "quiet": "no change for {}",
           "title": "Progress", "empty": "No jobs yet.", "ended": "Watching has ended.",
           "updated": "Updated {}, the page refreshes itself.", "none": "no jobs", "failmsg": "error"},
    "ru": {"s": "с", "min": "мин", "h": "ч", "mb": "МБ", "mbps": "МБ/с", "permin": "/мин",
           "run": "идёт", "wait": "ждёт", "exit": "код выхода {}", "sum": "Закончено: {} из {}", "sumfail": "с ошибкой: {}", "done": "готово ✓", "stale": "похоже, зависло", "fail": "ошибка",
           "elapsed": "прошло {}", "left": "осталось ~{}", "quiet": "без изменений {}",
           "title": "Прогресс", "empty": "Пока нет задач.", "ended": "Наблюдение закончено.",
           "updated": "Обновлено {}, страница обновляется сама.", "none": "нет задач", "failmsg": "ошибка"},
}
COLORS = {"wait": "#475569", "run": "linear-gradient(90deg,#3b82f6,#8b5cf6)", "done": "linear-gradient(90deg,#10b981,#22c55e)",
          "stale": "linear-gradient(90deg,#f59e0b,#f97316)", "fail": "linear-gradient(90deg,#ef4444,#dc2626)"}


def load(p: Path, default):
    for _ in range(50):
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except PermissionError:  # Windows: another process is replacing the file right now
            time.sleep(0.02)
        except (OSError, ValueError):
            break
    return default


def replace(p: Path, text: str) -> None:
    tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    for i in range(50):
        try:
            os.replace(tmp, p)
            return
        except PermissionError:  # Windows: someone is reading the old file right now
            if i == 49:
                tmp.unlink()
                raise
            time.sleep(0.02)


@contextmanager
def editing():
    """Read, change and save the bars under a lock: parallel jobs must not lose each other's updates."""
    D.mkdir(exist_ok=True)
    lock, end = D / "lock", time.time() + 5
    while True:
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL))
            break
        except (FileExistsError, PermissionError):
            if time.time() > end:  # left behind by a killed process
                break
            time.sleep(0.02)
    try:
        c = cfg()
        yield c
        save(CFG, c)
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


def save(p: Path, obj) -> None:
    D.mkdir(exist_ok=True)
    gi = D / ".gitignore"
    if not gi.exists():
        gi.write_text("*\n", encoding="utf-8")
    replace(p, json.dumps(obj, ensure_ascii=False, indent=1))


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
        elif b.get("finished"):
            status, frac = "done", 1.0
        elif total > 0 and done >= total and not b.get("run"):  # under `run`, the exit code decides
            status = "done"
        elif not done and not b.get("live") and (b["kind"] == "manual" or not mt):
            status = "wait"
            h[:] = [(now, done)]  # time spent in the queue must not count into the speed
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
        ended = b.get("ended") or (mt if status == "done" else None) or now
        rows.append({"name": name, "label": b.get("label") or name, "done": done, "total": total,
                     "frac": frac, "status": status, "eta": eta, "speed": speed,
                     "elapsed": human_time(ended - b.get("started", now), t), "kind": b["kind"],
                     "msg": b.get("failed") or "", "quiet": human_time(now - mt, t) if mt else ""})
    return rows


def render(rows: list[dict], title: str, final: bool) -> str:
    t, cards = tr(), []
    for r in rows:
        tot = num(r["total"], r["kind"], t) if r["total"] else "?"
        short = r["status"] == "done" and r["done"] < r["total"]  # ended before its target: don't show "262 / 300"
        bits = [num(r["done"], r["kind"], t) + ("" if short else f" / {tot}")]
        if r["status"] != "wait":
            bits.append(t["elapsed"].format(r["elapsed"]))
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
    head, summary = html.escape(title or t["title"]), ""
    if len(rows) > 1:
        states = [r["status"] for r in rows]
        summary = t["sum"].format(states.count("done"), len(rows))
        if "fail" in states:
            summary += " · " + t["sumfail"].format(states.count("fail"))
        summary = f'<div class="sum">{summary}</div>'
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
.sum{{font-size:13px;margin:-4px 0 8px;color:#cbd5e1}}
.foot{{font-size:12px;color:#64748b;margin-top:6px}}
</style></head><body><h1>{head}</h1>{summary}
{''.join(cards) or '<p>' + t['empty'] + '</p>'}<div class="foot">{foot}</div></body></html>"""


def write_page(rows: list[dict], final: bool = False) -> str:
    D.mkdir(exist_ok=True)
    text = render(rows, cfg().get("title", ""), final)
    replace(PAGE, text)
    save(STATE, {"at": time.time(), "rows": rows})
    return text


# ---------- serving ----------
# The desktop app's Browser pane shows a snapshot of a file:// page, so its reloads never
# see new numbers. Over http they do. Only this one page is served, from memory.

class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR would let two projects share one port.
    allow_reuse_address = os.name != "nt"
    page = ""
    final = False
    last_hit = 0.0     # when a browser last asked for the page
    final_hit = 0.0    # when it first got the final one

    def server_bind(self) -> None:
        TCPServer.server_bind(self)  # HTTPServer's own also looks up the host name, which can take seconds
        self.server_name, self.server_port = self.server_address[:2]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        srv = self.server
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        if host not in ("localhost", "127.0.0.1") or self.path.split("?")[0] not in ("/", "/progress.html"):
            self.send_error(404)
            return
        final, body = srv.final, srv.page.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)
        if self.headers.get("X-Progress-Check"):  # our own `url`, not a viewer
            return
        srv.last_hit = time.time()
        if final and not srv.final_hit:
            srv.final_hit = srv.last_hit

    def log_message(self, *_args) -> None:
        pass


def start_server(text: str) -> Server | None:
    """Same port for the same project when it is free, any free port otherwise."""
    for port in (20000 + zlib.crc32(str(D).encode("utf-8")) % 20000, 0):
        try:
            srv = Server(("127.0.0.1", port), Handler)
        except OSError:
            continue
        srv.page = text
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        save(SERVER, {"port": srv.server_address[1], "pid": os.getpid()})
        return srv
    return None


def stop_server(srv: Server) -> None:
    """Let an open tab load the final page first, or its next reload would hit a dead address."""
    end = time.time() + 75  # a hidden tab may reload only once a minute
    while srv.last_hit > time.time() - 90 and time.time() < end:
        if srv.final_hit and time.time() - srv.final_hit > 4:  # one more cycle for a second tab
            break
        time.sleep(0.2)
    if load(SERVER, {}).get("pid") == os.getpid():
        SERVER.unlink()
    srv.shutdown()
    srv.server_close()


# ---------- commands ----------

def cmd_add(a) -> None:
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
    with editing() as c:
        if a.title:
            c["title"] = a.title
        if a.lang:
            c["lang"] = a.lang
        c["bars"][a.name] = b
    write_page(compute({}))
    print(f"ok: {a.name}. Start `watch` in the background, then `url` prints the page address. File: {PAGE}")


def cmd_set(a) -> None:
    with editing() as c:
        b = c["bars"].setdefault(a.name, {"kind": "manual", "started": time.time(), "label": a.name})
        b.update(done=a.done, updated=time.time(), live=True)
        if a.total is not None:
            b["total"] = a.total


def finish(name: str, failed: str | None = None) -> None:
    with editing() as c:
        if name not in c["bars"]:
            sys.exit(f"no bar named {name}")
        b = c["bars"][name]
        b["ended"] = time.time()
        b.pop("failed", None)
        b.pop("finished", None)
        b.update({"failed": failed} if failed else {"finished": True})


def cmd_done(a) -> None:
    finish(a.name)


def cmd_fail(a) -> None:
    finish(a.name, a.message or tr()["failmsg"])


def cmd_run(a) -> None:
    command = a.command[1:] if a.command[:1] == ["--"] else a.command
    if not command:
        sys.exit("usage: run NAME -- COMMAND ...")
    with editing() as c:
        if a.name not in c["bars"]:
            sys.exit(f"no bar named {a.name}: `add` it first")
        b = c["bars"][a.name]
        for k in ("failed", "finished", "ended"):
            b.pop(k, None)
        b.update(run=True, live=True, started=time.time())
    try:
        code = subprocess.call([shutil.which(command[0]) or command[0], *command[1:]])
    except KeyboardInterrupt:
        code = 130
    except OSError as e:
        finish(a.name, str(e))
        sys.exit(str(e))
    finish(a.name, tr()["exit"].format(code) if code else None)
    sys.exit(code)


def cmd_watch(a) -> None:
    hist: dict = {}
    end = time.time() + a.max_hours * 3600
    streak = 0
    srv = start_server(write_page(compute(hist)))
    if srv:
        print(f"Page: http://localhost:{srv.server_address[1]}/", flush=True)
    while time.time() < end and CFG.exists():
        rows = compute(hist)
        text = write_page(rows)
        if srv:
            srv.page = text
        streak = streak + 1 if rows and all(r["status"] in ("done", "fail") for r in rows) else 0
        if streak >= 2:
            break
        time.sleep(a.interval)
    text = write_page(compute(hist), final=True)
    if srv:
        srv.page, srv.final = text, True
        stop_server(srv)


def cmd_url(_a) -> None:
    end = time.time() + 10  # the watcher may still be starting
    while True:
        port = load(SERVER, {}).get("port")
        if port:
            req = urllib.request.Request(f"http://127.0.0.1:{port}/", headers={"X-Progress-Check": "1"})
            try:
                urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=2).close()
                print(f"http://localhost:{port}/")
                return
            except OSError:
                pass
        if time.time() > end:
            sys.exit(f"no running watcher: start `watch` in the background first. File: {PAGE}")
        time.sleep(0.2)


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
        with editing() as c:
            c["bars"].pop(a.name, None)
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
    s = sp.add_parser("run")
    s.add_argument("name")
    s.add_argument("command", nargs=argparse.REMAINDER)
    s.set_defaults(f=cmd_run)
    s = sp.add_parser("done")
    s.add_argument("name")
    s.set_defaults(f=cmd_done)
    s = sp.add_parser("fail")
    s.add_argument("name")
    s.add_argument("message", nargs="?")
    s.set_defaults(f=cmd_fail)
    s = sp.add_parser("watch")
    s.add_argument("--interval", type=float, default=3)
    s.add_argument("--max-hours", type=float, default=24)
    s.set_defaults(f=cmd_watch)
    sp.add_parser("url").set_defaults(f=cmd_url)
    sp.add_parser("status").set_defaults(f=cmd_status)
    s = sp.add_parser("clear")
    s.add_argument("name", nargs="?")
    s.set_defaults(f=cmd_clear)
    a = p.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
