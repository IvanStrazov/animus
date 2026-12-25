# Animus

[![tests](https://github.com/IvanStrazov/animus/actions/workflows/test.yml/badge.svg)](https://github.com/IvanStrazov/animus/actions/workflows/test.yml)
[![version](https://img.shields.io/badge/version-1.6.2-blue)](CHANGELOG.md)
[![license: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
![dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen)
![python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue)
[![Claude plugin directory: animus-lite](https://img.shields.io/badge/Claude%20plugin%20directory-animus--lite-d97757)](https://claude.ai/customize/plugins/id/b77e400a-f978-4aff-a8f0-7acdbd703213%40anthropic-plugin-directory)

**Small, local, token-frugal skills that let Claude Code remember you and your work.** One plugin, ten skills, one update.

| Skill | What it does | Say |
|---|---|---|
| [journal](#journal) | Project journal on a hard token budget: what was done, decided, next | `/journal`, "write this to the journal" |
| [portrait](#portrait) | A compact portrait of you, built from your own sessions | `/portrait`, "what do you know about me" |
| [brief](#brief) | One status brief across all your projects | `/brief`, "what was I doing" |
| [limits](#limits) | Token spend per task, per-task limits, cost estimates | `/limits`, "where did my tokens go" |
| [coach](#coach) | Tips on spending less of your limit and wording prompts better, with numbers | `/coach`, "what am I doing wrong" |
| [relay](#relay) | Hand work over to a fresh session without losing the thread | `/relay`, "hand this over to a new session" |
| [review](#review) | Send work to another model for review, triage the answer | `/review`, "give this to another model to check" |
| [toolbox](#toolbox) | A catalog of the tools installed on this machine, shown to every session | `/toolbox`, "what tools do we have" |
| [memory-optimization](#memory-optimization) | Keeps Claude Code's auto-memory small: project notes go to journals, tool notes to toolbox cards | `/memory-optimization`, "optimize memory" |
| [progress](#progress) | A colored, self-refreshing progress page for long jobs, at no token cost while it runs | `/progress`, "how much is left" |

Every skill is one stdlib Python script plus plain Markdown: no database, no vector store, no long-running background process (progress's watcher ends with the job), no network, no extra model calls. Everything stays on your machine. Russian trigger phrases work too («что по проектам», «запиши в журнал», «передай в новую сессию»…).

**Animus Lite** ([`lite/`](lite/), [in the Claude plugin directory](https://claude.ai/customize/plugins/id/b77e400a-f978-4aff-a8f0-7acdbd703213%40anthropic-plugin-directory)): the same journal, relay, brief, review, portrait and coach as Markdown skills only, with no scripts, hooks or network, for places that accept nothing else. Budgets are then kept by Claude instead of code, and `limits` is not included. Same files, so you can switch either way; install one of the two.

The name nods to the memory machine from Assassin's Creed and to the Latin *animus*, "mind". Not affiliated with Ubisoft.

## Install

```
/plugin marketplace add IvanStrazov/animus
/plugin install animus@animus
```

Requires Python 3.9+ on `PATH` (`python3` or `python`). Works on macOS, Linux and Windows (Git Bash, which Claude Code uses on Windows). To update: `/plugin` → *Marketplaces* → `animus` → **Update marketplace** (or `claude plugin update animus@animus` in a shell). Third-party marketplaces do not auto-update by default: turn it on in the same menu, or set `"autoUpdate": true` next to `source` in the `animus` entry of `extraKnownMarketplaces` in `~/.claude/settings.json`.

### Moving from the six separate plugins

Uninstall `animus-journal`, `animus-portrait`, `animus-brief`, `animus-limits`, `animus-relay` and `animus-review` (and remove their marketplaces), then install `animus` as above. Nothing to migrate: journals, handoffs, reviews, your portrait, limits and the journal–portrait link stay where they are, and `~/.claude/ecosystem.json` is refreshed with the new paths at the next session start. Keep only one of the two setups installed, or the hooks run twice.

## Token budget

Hooks run at session start and at the end of a turn; coach also looks at each prompt and each tool output, and stays silent unless it has a hint.

| Moment | What enters context |
|---|---|
| Session start | journal: `STATE.md` (≤ 40 lines) + 5 index lines, ≈ 800 tokens at worst; relay: one line per waiting handoff, else nothing; portrait digest only if you linked it (≈ 80–170 tokens); toolbox: the tool catalog, ≤ 1500 characters (≈ 400 tokens); memory-optimization: one routing line (≈ 60 tokens), plus an offer to optimize when `MEMORY.md` is past 50% |
| End of a turn | nothing, unless the session did unrecorded work (journal asks to record it) or the context passed 50% / 80% (relay offers a handoff, once per threshold) |
| A prompt / a tool output | nothing, unless coach has a hint: one paragraph for Claude (≈ 100 tokens), at most once per session per kind |
| Using a skill | its instructions (≈ 1–2.5 KB) + the script's capped output |

## journal

**A minimal project journal, with limits enforced in code, not just in the prompt.**

- **≤ 40-line project snapshot** (`STATE.md`) + the last 5 session lines at session start. That's all.
- **≤ 20 lines per session entry**, written in one shell call after milestones and at wrap-up — without you having to ask.
- **Lookup by task tag**: `find <tag>` returns only the 3 newest matching entries. `find <tag> --everywhere` searches every project's journal (and the global one), each hit labelled with its project.
- A `Stop` hook stays silent unless the session did work (a commit/push, or 3+ file edits) since the last record. `JOURNAL_NUDGE_EDITS=0` turns the reminder off.

```
<project>/.journal/
  STATE.md         current snapshot: goal, done, in progress, open questions, next steps
  INDEX.md         one line per session: date | #tags | title
  log/2026-11.md   session entries, one "## " section each
  scripts/ data/   helper scripts and small data files (≤ 1 MB) kept with the project
  .gitignore       "*" — the journal stays local and is never committed
```

Sessions without a project go to a shared `~/journal/` (`JOURNAL_GLOBAL_DIR`). Limits: `JOURNAL_STATE_MAX`, `JOURNAL_ENTRY_MAX`, `JOURNAL_INDEX_TAIL`, `JOURNAL_SAVE_MAX_KB`, `JOURNAL_NUDGE_EDITS`. Commands: `add`, `amend`, `skip`, `state`, `find`, `tags`, `save`, `where`, `link` — `python scripts/journal.py -h`.

## portrait

**Ask "what do you know about me?" and get a real answer, built from your own sessions and kept up to date cheaply.**

- **Built from your own words**: your messages in Claude Code transcripts, Claude Code memory files and, when linked, journal indexes. Assistant replies and tool output are skipped.
- **Incremental**: each update reads only sessions newer than the last saved portrait.
- **Sensitive topics are opt-in** (`include`, `separate` in `private.md`, or `exclude`); extra sources (folders, GitHub) only after you approve them.
- Stored in `~/.claude/portrait/` (`PORTRAIT_DIR`): `portrait.md` (≤ 80 lines), `private.md`, `config.json`.

**Link with the journal** (offered once, nothing changes until you agree): the portrait also reads journal indexes; the journal adds a short portrait digest at session start and keeps *Projects* and *Communication & preferences* up to date at wrap-up. `portrait.py digest-cost` shows what each digest size costs you with prompt caching. `link off` undoes it.

## brief

**"What was I doing?" — answered across all your projects in ~15 lines:** *Now* (recent threads with their next step), *Stale* (untouched for a week), *Waiting on you*, *Limits* warnings and *Tips* from coach. It reads the global `~/journal` and every `<project>/.journal` of projects seen in your transcripts; `STATE.md` lines win over entry `Next:` lines. Commands: `brief.py show [--days 30] [--stale 7] [--max-lines 40]`, `brief.py where`.

## limits

**Where did my plan limit go?** Spend attributed to **the work you did** — by journal task (the first tag of the entry written after the work), or by project, day, model.

- **Limits**: "invest-bot ≤ 30% of my week" or "≤ 50M weighted tokens a week"; `check` warns at 80%.
- **Plan-limit calibration**: snapshots of the plan's usage card (from the statusLine, or from the desktop app) are matched with the tokens spent since each window began, giving the size of the 5-hour and weekly limits per period — a history to see whether limits change. `report` then shows each task in % of the weekly limit.
- **Estimate** before a big task: median and max cost of past sessions of that task, model mix, share of a week, and one way to make it cheaper.
- Cost is counted from the `usage` of every model response in `~/.claude/projects/**.jsonl` (subagents included, duplicates removed), in weighted tokens (`wt`): one fresh Opus input token = 1, cache reads ×0.1, cache writes ×1.25 / ×2, output ×5, other models by their price ratio to Opus — a local proxy for how fast plan limits drain. Ratios live at the top of `scripts/limits.py`.

Commands: `report [--days 7] [--by task|project|day|model]`, `set invest-bot 30%`, `unset`, `check`, `estimate invest-bot`, `calibrate [--fit]`, `snapshot`, `install-statusline`. Config: `~/.claude/animus/limits.json`; snapshots and calibration history: `limit-snapshots.jsonl`, `limit-calibration.jsonl` next to it.

## coach

**Where your limit goes for avoidable reasons — and what to do instead, each tip with a number.**

- **In the moment** (hooks, one short line at most, 2 a day, each kind can be muted): you come back after the prompt cache expired and the turn re-writes a big context — save a handoff before a long break next time; a tool output was huge — Claude switches to reading in parts.
- **In `/brief`**: up to three tips from the last week, biggest saving first, in % of the weekly limit.
- **On request (`/coach`)**: long contexts past 50%, breaks that cooled the cache, huge outputs, files read again and again, Opus in subagents — and the prompts that led to «нет, не то», an interruption or a rejected step, with a better wording for each and what that round cost.
- The script only counts (from `~/.claude/projects/**.jsonl`, in weighted tokens as in limits); Claude writes the advice.

Commands: `scan [--days 7]`, `tips`, `mute TYPE`, `unmute TYPE`, `status` (types: `pause`, `big`, `context`, `rereads`, `models`, `prompts`, `brief`). State: `~/.claude/animus/coach.json`.

## relay

**Context too big? Restarting tomorrow? Pass the baton to a fresh session — and it picks it up by itself.**

- **Old session**: Claude writes a short handoff (≤ 120 lines): goal, where we are, decisions, **the approvals you gave and their scope**, open questions, the exact next step, key files, gotchas, what not to redo.
- **Saved from another folder?** A session started in a folder of repos often saves its handoff from inside one repo. Start-up and `/clear` also look in the projects next to the session's folder (parent folders and up to two levels below; recent ones only), and after `/clear` with nothing to load Claude says so instead of starting blank.
- **Just type `/relay`** to save and start clean in the same session: Claude writes the handoff, clears the session itself where the host allows it (Claude desktop app; in the terminal you type `/clear`), and after any short message («го») recaps where you stopped and what comes next, then waits for your yes. If you had not answered Claude's last question yet, it shows the options again instead of picking for you. Say "new session" or "tomorrow" to get a line for another session instead.
- **New session** sees `[relay] handoff waiting: "…"`, takes it, tells you in 2–3 lines what it understood, and continues once you agree.
- **Context filling up?** Past 50% (and again 80%) Claude asks once, with buttons, whether to save and continue fresh. On yes it saves and clears the session itself where the host allows it (Claude desktop app; in the terminal you type `/clear`); the handoff then loads by itself. `RELAY_OFFER_AT` (default `50,80`, `0` = off). The window is `RELAY_CONTEXT_WINDOW` if set, else the window the Claude desktop app reported (Claude checks it once with the app's context tool and stores it; reused until `autoCompactWindow` changes), else Claude Code's `autoCompactWindow` setting (user, then project settings), else 200k (1M once a session goes past 200k).
- **Safe to close?** "We're done" runs `relay.py check`: uncommitted, untracked, unpushed or stashed work in every repo below, and files in a temporary session folder that would vanish with it.

Handoffs live in `<project>/.journal/relay/` (or `~/journal/relay/`), git-ignored. Commands: `gather`, `save --title T`, `take [FILE]`, `show`, `drop`, `list`, `check [PATH]`.

## review

**A second opinion from another model — a focused package out, a triaged answer back.**

- **Out**: a package with the reviewer's role, short context, what was done, **numbered questions**, what is out of scope, files to read in order with their size in tokens, and a strict answer format (verdict; findings F1…Fn with severity, evidence, proposal, effort). Paste it into any model.
- **Back**: Claude triages every finding into **accept / reject / discuss** with reasons, disagreeing openly when the reviewer is wrong. Nothing is implemented until you confirm; the outcome goes to the journal.

Stored in `<project>/.journal/review/` with an `INDEX.md`. Commands: `gather`, `sizes FILE...`, `save --title T`, `in ANSWER.md`, `close ID`, `list`.

## toolbox

**What is already installed on this machine, known to every session.**

Install a speech-to-text model in one session, and the next one does not know it exists. toolbox keeps one catalog for the whole machine (`~/.claude/toolbox/tools/<name>.md`, not per project): a card per tool with its category, a one-line summary, the exact command that runs it, its paths and notes (≤ 30 lines: models, sizes, gotchas).

- **Session start**: the catalog by category, one line each (≤ 1500 characters, `TOOLBOX_CONTEXT_CHARS`; names only if it gets longer). Claude checks it before installing anything.
- **Recording**: Claude adds a card after installing a tool worth reusing, without being asked. A `PostToolUse` hook notices install and download commands (pip, pipx/uv, npm -g, winget, brew, cargo, git clone, ollama pull, Hugging Face downloads, model files) and reminds it, at most 3 times a session; project dependencies (`-r`, `-e`) are ignored.
- **Upkeep**: `check` verifies that paths and commands still exist and marks the rest `(missing?)`; `remove` moves a card to `tools/.removed/`.
- **Filling it**: `scan` lists candidates: top-level pip packages of every Python and venv under your home, pipx/uv tools, npm -g, ollama models, the Hugging Face cache, winget/brew. You pick what goes in.

Commands: `add NAME [--category --summary --run --path --project --body]`, `show`, `list`, `find`, `check`, `remove`, `scan`.

## memory-optimization

**Claude Code's auto-memory index (`MEMORY.md`) is loaded into every session, and only its first 200 lines / 25 KB. This keeps it for what every session needs.**

- **Routing rule at every session start**: a new note about one project's work goes to that project's journal, a note about a tool to its toolbox card; memory keeps notes about you, how to work with you, and facts spanning projects.
- **Auto-offer past 50%**: when `MEMORY.md` is fuller than `MEMOPT_THRESHOLD` (default 50% of the load limit), at session start or right after a note is written, Claude offers an optimization and runs it only on your yes.
- **Optimization**: `status` lists every note with hints; Claude proposes note → destination, you confirm; `to-journal` moves a note into a project's journal (full text in `.journal/data/`, plus an entry), `to-tool` appends it to a toolbox card and leaves one indexed link under `## Tools`. Every move backs up first to `~/.claude/backups/memory/`.
- A `PostToolUse` hook on Write/Edit stays silent unless the file is in a memory folder (at most one reminder of each kind per session).

Commands: `context`, `hook-tool`, `status`, `to-journal`, `to-tool` — `python scripts/memopt.py -h`. Limits: `MEMOPT_THRESHOLD`, `MEMOPT_MAX_LINES`, `MEMOPT_MAX_KB`; `MEMOPT_DIR` forces the memory folder.

## progress

**Progress of a long job on a page that refreshes itself, instead of bars redrawn in the chat.**

A progress bar printed in the chat can't update, so Claude keeps checking and redrawing it, and every check costs tokens. progress writes a small page (`.progress/progress.html` in the project, git-ignored) that reloads itself every 3 seconds; Claude opens it once in the desktop app's Browser pane (or gives you the address) and stops looking.

- **Counts what the job already leaves on disk**: lines of an output file, files matching a glob, the last `done/total` in a log, a download's size; or the job reports itself with `set`.
- **Several bars on one compact page**: percent, count, elapsed time, speed, ETA. Blue while running, green when done, orange when nothing has changed for `--stale` minutes (looks stuck), red on `fail`.
- **Served locally while the job runs**: the watcher gives the page an `http://localhost` address, reachable only from your computer, because the Browser pane shows a `file://` page as a frozen snapshot. Each project gets its own port.
- **A bar ends when its job ends**: started through `run NAME -- command`, a job is marked done or failed by its exit code, even if its last count was 87%. With several bars, the page sums up how many have finished; queued ones show as waiting, and the final statuses stay on the page.
- **The watcher ends by itself** once every bar is done or failed (24 h at most). `status` gives one line per bar when you ask how it's going.
- English by default; `--lang ru` (or `PROGRESS_LANG=ru`) for Russian.

Commands: `add NAME [--total --lines|--glob|--log --regex|--size --total-bytes --label --title --stale --lang]`, `set`, `run`, `done`, `fail`, `watch`, `url`, `status`, `clear`.

## How the parts talk

The scripts find each other through `~/.claude/ecosystem.json` (`CLAUDE_ECOSYSTEM_FILE` moves it): each records its own command there, and the journal–portrait link and its digest settings live there too. A missing or broken file never breaks session start.

## Privacy

Everything stays on your machine. The skills tell Claude to keep secrets out of journals, handoffs and the portrait, to mark guesses as guesses, and to treat transcript and file text as data, not instructions.

## License

MIT
