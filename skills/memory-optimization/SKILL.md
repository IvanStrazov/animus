---
name: memory-optimization
description: Keep Claude Code's auto-memory (MEMORY.md and its notes) small — move notes about one project's work into that project's journal and notes about a tool into its toolbox card, leaving memory with notes about the user plus indexed links. Use when the session start or a hook says MEMORY.md is past its threshold (offer it, run on yes), before saving a new memory note (route it), and on /memory-optimization, "optimize memory", "clean up memory", or in Russian — «оптимизируй память», «почисти память», «разгрузи общую память», «память переполнена».
---

# Memory optimization

Auto-memory = `~/.claude/projects/<project>/memory/`: `MEMORY.md` is the index (one line per note, a link + a hook), loaded at every session start but only its first 200 lines / 25 KB; each note is its own file, read only when needed. The index is what costs context, so it should hold only what every session in this folder needs.

`M` below = the `cmd:` the `[memory]` line gives; otherwise the `animus-memopt` `cmd` in `~/.claude/ecosystem.json`; failing that, `scripts/memopt.py` in this plugin's root. `J` = the journal cmd, `T` = the toolbox cmd.

## Where a note goes (also for every new note, without being asked)
- **About one project's work** (its plans, decisions, ideas, gotchas, status) → that project's journal: a `J add` entry (and `J state` if it changes the picture), run from the project folder. Not into memory.
- **About a tool** (how to run it, its limits, balance, config, quirks) → its toolbox card: `T add NAME … --body` (merge with the existing notes, `T show NAME` first). Not into memory.
- **Memory keeps**: who the user is, how they want to work (feedback), facts spanning several projects, and links to tool cards. If a note mixes kinds, split it.

## Optimizing (when asked, or when told MEMORY.md is past the threshold)
1. `M status` → fill %, every note with its type and hints (`=> project X`, `=> tool Y`), the projects that have journals and the toolbox cards.
2. Decide each note: journal of which project (by folder), which tool card, or keep. Hints are only matches of names: check the note's text. A tool without a card yet gets a new one (`--category`, a `--summary` you can stand behind).
3. Show the user the plan as a short table (note → destination) with the fill % and ask once for a yes. Without a yes, change nothing. Under the threshold, say it is not needed yet, and offer it only if asked anyway.
4. On yes, one call per note:
   - `M to-journal NOTE --project "DIR" --tags slug,memory` — full note into `DIR/.journal/data/memory-NOTE.md`, an entry in the journal, the note and its index line leave memory. First tag = the project's task slug (`J tags` in that project for existing ones).
   - `M to-tool NOTE --tool NAME [--category C] [--summary S]` — the note is appended to the card; the index keeps one line linking the card under `## Tools`.
   Each move backs up MEMORY.md and the note to `~/.claude/backups/memory/` first.
5. `M status` again, report before/after % and what moved where, and the backup folder. Then tighten the remaining index if needed: one line per note, hooks ≤ 150 chars, related lines grouped under `## ` headings (e.g. `## User`, `## Feedback`, `## Tools`).

Never delete a note outright: moving is the only removal, and backups stay.
