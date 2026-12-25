# Changelog

## 1.6.2 — 2026-12-25
- relay: picking up a handoff always starts with a short recap (where the work stopped, what comes next) and waits for your yes. A bare «го» now means "pick up the handoff", no longer "do its Next step at once".
- relay: an unanswered choice survives the handoff. A handoff now carries a `Pending choice:` line with the question and all its options; after `/clear` or `take`, Claude shows them again and waits. Before, a bare «го» was read as approval of the Next step, so the new session went ahead with the option it had recommended itself.

## 1.6.1 — 2026-12-22
- progress: the page no longer freezes in the desktop app's Browser pane. The pane shows a snapshot of a `file://` page, so its reloads never saw new numbers. Now `watch` serves the page on `http://localhost` (127.0.0.1 only, that one page only, a port per project) and the new `url` command prints the address; when the job ends, the server waits for an open tab to load the final page. The skill checks once after opening that the time on the page moves, and advises jobs to report every 5–10 s.
- progress: a bar always reaches its end. New `run NAME -- command` starts the job and marks the bar done or failed by its exit code; `done NAME` does it by hand. Before, a job that stopped short of its target (a time limit, a rare last report) stayed at, say, 87% "running" after it had finished. Queued bars show "waiting", several bars get a "Finished: 2 of 5" line, elapsed time stops when a bar ends, and the skill leaves the finished page open instead of clearing it.
- progress: parallel jobs updating their bars at the same moment no longer lose each other's updates.

## 1.6.0 — 2026-12-22
- New skill `progress` (`scripts/progress.py`): a colored, self-refreshing progress page for long jobs (`.progress/progress.html`, git-ignored), opened once in the Browser pane so progress costs no tokens while the job runs and is never redrawn in the chat. Bars count lines of a file, files matching a glob, the last `done/total` in a log, a download's size, or values the job sets itself; each shows percent, speed and ETA, turns orange when its source stops changing and red on `fail`. The watcher ends once every bar is done or failed. English by default, Russian with `--lang ru`.

## 1.5.3 — 2026-12-19
- limits: a session's spend is matched with journal entries from every folder it worked in, not only the one it started in. Before, a session started in a parent folder that moved into a project (`cd`) and recorded its entries there showed up as "(no journal) <parent>".

## 1.5.2 — 2026-12-19
- brief, memory-optimization: a project is found from every folder a session worked in, not only the one it started in. Before, a project entered with `cd` mid-session (a session started in its parent folder) was missing from brief and from `memopt status`.

## 1.5.1 — 2026-12-19
- journal, brief, relay, memory-optimization: a folder spelled two ways (a Windows 8.3 short name such as `RUNNER~1`, or different case) counts once. Before, `find --everywhere` and brief could list the same journal twice; this failed the Windows CI since 1.3.0.

## 1.5.0 — 2026-12-19
- New skill `memory-optimization` (`scripts/memopt.py`): keeps Claude Code's auto-memory small. Session start adds one routing line (project notes → that project's journal, tool notes → toolbox cards, memory keeps notes about the user and cross-project facts) and, when `MEMORY.md` is past `MEMOPT_THRESHOLD` (50% of the 200-line / 25 KB load limit), an offer to optimize, run only on the user's yes. A `PostToolUse` hook on Write/Edit does the same right after a note is written into memory, once per session per kind. `status` shows the fill and every note with hints; `to-journal` and `to-tool` move a note (backup first to `~/.claude/backups/memory/`), leaving an indexed link under `## Tools` for tool cards.

## 1.4.0 — 2026-12-19
- New skill `toolbox`: a machine-wide catalog of installed tools and models (`~/.claude/toolbox/tools/<name>.md`, `TOOLBOX_DIR` moves it), so a new session knows what is already on the computer. Session start shows the catalog by category within 1500 characters; Claude records a card after installing something worth reusing and checks the catalog before installing. A `PostToolUse` hook on Bash/PowerShell reminds it after install and download commands (at most 3 times a session). `check` marks cards whose paths or commands are gone, `remove` keeps the card in `tools/.removed/`, `scan` lists candidates from pip environments, pipx/uv, npm -g, ollama, the Hugging Face cache and winget/brew.

## 1.3.2 — 2026-12-16
- relay: plain `/relay` saves and clears in one go. Typed with nothing else (or «обнови сессию», «сохрани и очисти»), Claude writes the handoff and clears the same session itself where the host allows it, with no confirmation round; any short message («го») then continues from it. The line for a new session is given only when the user asks for a new or later session, or the session cannot be cleared.

## 1.3.1 — 2026-12-15
- relay: the context-fill offer checks the window with the desktop app. When the hook's window is an estimate (settings or default), Claude first reads the real one with the app's context tool (`get_usage`), stores it with the new `relay.py window N --model M`, and skips the offer if the app's % is below the threshold. From then on the hook uses the stored window for that model (source "reported by the app") until `autoCompactWindow` changes. `RELAY_CONTEXT_WINDOW` still wins; `RELAY_WINDOW_FILE` moves the store (default `~/.claude/animus-relay-window.json`).

## 1.3.0 — 2026-12-12
- journal: `find TERM --everywhere` searches the journals of all projects (found the same way as brief: the global journal plus `<project>/.journal` for each project in Claude Code transcripts), newest first, each hit labelled `[project] path`. The default limit of 3 hits and `--all` work as before.
- limits: `install-statusline` works on Python 3.9 (`Path.write_text(newline=)` needs 3.10). The calibration test no longer fails when started at a minute ending in 5.

## 1.2.1 — 2026-12-12
- Lite: text reworded for the directory's policy check (it matches words): no file names with extensions, config paths, links, install steps or words about credentials in the skills, README and privacy policy. Lite keeps the portrait in `~/journal/portrait/`, with the user's choices in a `## Choices` section.
- New: **Animus Lite** in `lite/` (`animus-lite` 1.0.0 in the same marketplace): journal, relay, brief, review, portrait and coach as Markdown skills only, with no scripts, hooks or network, in the same file layout as the full plugin.
- Plugin icon (`.claude-plugin/icon.png`, also used by Lite): a DNA helix assembling from memory fragments. The marketplace has a description.
- relay: the context-fill offer is remembered per conversation, not per session id. The desktop app forks a session under a new id (it records the old one in a `derived-from` line), and the offer came again at 57% right after one at 55%. Now a fork or resume keeps the earlier offer; `/clear` still starts afresh.

## 1.2.0 — 2026-12-11
- New skill `coach`: tips on spending less of the plan limit and wording prompts better, from your own transcripts, every tip with a number (weighted tokens, % of the week once calibrated). `coach.py scan` counts turns past 50% of the context, breaks longer than the cache life (5 min or 1 h, read from the transcript), huge tool outputs with their re-reads, files read 3+ times, Opus in subagents, and prompts followed by a correction, an interruption or a rejected tool call (with the round's cost). Claude writes the advice; the script only counts.
- Two hooks: `UserPromptSubmit` (back after the cache expired with a big context: one line on saving a handoff before a break) and `PostToolUse` (a huge output: Claude reads in parts from then on). At most one hint per turn, 2 a day shown to the user (`COACH_PER_DAY`), once per session per kind, none when the prompt says it is urgent; `coach.py mute TYPE` silences a kind.
- brief: a *Tips* block with up to three coach tips from the last week (`coach.py mute brief` hides it).
- relay: start-up and `/clear` also find handoffs saved in the projects next to the session's folder (parent folders, and up to two levels below; `RELAY_NEARBY_HOURS`, default 24). Before, a session started in a folder of repos that saved its handoff from inside one repo found nothing after `/clear`. After `/clear` with no fresh handoff, Claude now says so instead of starting blank. `take FILE` with a full path marks it taken in its own folder.

## 1.1.0 — 2026-12-11
- limits: no more dollars. Spend is shown in weighted tokens (`wt`: 1 = one fresh Opus input token; cache read 0.1, cache write 1.25, output 5; other models by price ratio) and, once calibrated, in % of the weekly plan limit. Fixed limits are set in weighted tokens (`set ui 50M`); old `$` limits keep working.
- limits: plan-limit calibration. `snapshot` records a reading of the usage card, `statusline` records one whenever the % changes (via a stable launcher from `install-statusline`), `calibrate` stores the token mix since each window began and shows the size of the 5-hour and weekly limits per period, kept as an append-only history so changes to the limits show up. `calibrate --fit` estimates per-token-type weights (ridge regression on increments) once 20 increments exist.
- tests: limits tests isolate the snapshot files; brief test no longer reads the repo's own journal.

## 1.0.2 — 2026-12-11
- relay: the context-fill offer now uses Claude Code's `autoCompactWindow` setting (user settings, then project; a per-model object is read for the session's model; "auto" is ignored) instead of assuming 200k. `RELAY_CONTEXT_WINDOW` still overrides; with neither, behaviour is unchanged (200k, 1M past 200k). The offer text names the source of the window.

## 1.0.1 — 2026-12-09
- relay: on a normal start or resume with a handoff waiting, a bare go-ahead («го», «продолжай», "go") as the first message now means "take the newest handoff and do its Next step", with no extra confirmation round. Nothing is taken automatically, so parallel sessions don't grab each other's handoffs.

## 1.0.0 — 2026-12-09
- The six Animus plugins are now one plugin, `animus`, from one marketplace: one install, one version, one update. Skills: `journal`, `portrait`, `brief`, `limits`, `relay`, `review` (shown as `animus:journal` etc.).
- Data stays where it was: `~/journal`, `<project>/.journal/`, relay handoffs, reviews, `~/.claude/portrait/`, `~/.claude/animus/limits.json`. Keys in `~/.claude/ecosystem.json` are unchanged.
- One `hooks/hooks.json`: SessionStart runs journal and relay context; Stop runs journal and relay stop.
- journal: on session start it also refreshes the `cmd` of its sibling scripts in `ecosystem.json`, so paths left by the old separate plugins are replaced. journal and portrait treat each other as installed (they ship together); the link still needs your yes.
- Component versions before the merge: journal 0.5.0, portrait 0.4.2, relay 0.5.1, brief 0.2.3, limits 0.2.2, review 0.3.3. Their histories follow.

## animus-journal (before 1.0.0)

### 0.5.0 — 2026-11-19
- Records without being asked: the skill now writes after each milestone (commit, push, release, verified fix, decision) and at wrap-up; later records on the same task amend the newest entry.
- New `Stop` hook (`journal.py stop`): silent unless the session did work since the last `add`/`amend`/`skip` (any git commit/push or `gh pr/release create`, or 3+ file edits outside the journal and memory), then asks Claude to record it. Never loops (`stop_hook_active`), never breaks a turn. `JOURNAL_NUDGE_EDITS` sets the edit threshold, `0` turns it off.
- New `skip` command: "looked, nothing worth recording" — quiets the reminder until new work.

### 0.4.5 — 2026-11-17
- Skill: Russian trigger phrases; scoped to one task (the cross-project overview is brief).

### 0.4.4 — 2026-11-17
- Running a command from inside a journal folder (e.g. `~/journal/data`) now uses that journal instead of creating a nested `.journal`.
- `amend` without `--body` says when text on stdin was ignored.
- Skill: no placeholder entry on "start recording"; entries and STATE in the user's language; ask for an unknown goal; files go in via `save`, never rm inside a journal.

### 0.4.3 — 2026-11-17
- The session-start hint about linking animus-portrait now says: once, in one line, after recording an entry (never in Q&A).
- Skill: `find` prints entries exactly as stored, no need to open the log; fallback to the `cmd` in ecosystem.json when the start-of-session line is missing.

### 0.4.2 — 2026-11-17
- Skill: a session with two unrelated tasks gets one entry per task; STATE always keeps `Goal:`; `context` shows the current STATE.

### 0.4.1 — 2026-11-17
- Skill: paste the `cmd:` in front of the subcommand (a shell variable breaks the two quoted parts).
- Skill: answer "where is the journal / what is in it" with `where` and the layout, not by opening files; there is no delete — don't offer to clean up entries.
- Skill: clearer "real work" rule for recording; one `amend` call; the portrait hint only after an entry was recorded.

### 0.4.0 — 2026-11-17
- New `amend [--title T] [--tags a,b] [--body]`: fix the newest entry; the log section and its INDEX line change together (no more hand edits that leave INDEX stale).
- Skill: older entries are history (add a new one instead of rewriting); look at entries with `find`, never grep/cat the log; the portrait-link hint is one short line at the end of a wrap-up.

### 0.3.1 — 2026-11-17

- Fix: project paths with non-ASCII characters (e.g. Cyrillic) were mis-decoded on Windows, so the journal could resolve to the wrong folder.

### 0.3.0 — 2026-11-17

- Renamed to **animus-journal**, part of the [Animus](https://github.com/IvanStrazov/animus-portrait#animus) ecosystem (was claude-journal). New repository: `IvanStrazov/animus-journal` (the old `IvanStrazov/claude-journal` stays as 0.2.0).
- To upgrade from 0.2.0: `/plugin marketplace add IvanStrazov/animus-journal`, then `/plugin install animus-journal@animus-journal`, then remove `claude-journal`. Your journals are untouched.
- The shared `~/.claude/ecosystem.json` is migrated automatically: an existing link with the portrait carries over.

### 0.2.0 — 2026-11-17

- Link with [animus-portrait](https://github.com/IvanStrazov/animus-portrait) through a shared `~/.claude/ecosystem.json`, only after the user agrees (`link on|off`).
- When linked: session start adds a short portrait digest (default: Communication + Who, ≤ 15 lines), and at wrap-up the journal updates only the portrait's Projects and Communication sections.
- Unlinked or without animus-portrait, the output is unchanged apart from a one-line offer when animus-portrait is installed.

### 0.1.0 — 2026-11-16

First release.

- `journal` skill and a single `SessionStart` hook.
- Session start injects `STATE.md` (≤ 40 lines) and the last 5 index lines, ~800 tokens at most.
- `add`: session entries of ≤ 20 lines, written in one shell call.
- `state`: rewrites the project snapshot (≤ 40 lines).
- `find`: the 3 newest entries matching a tag or words; `tags`: tag counts.
- `save`: keeps helper scripts and data files (≤ 1 MB) in `.journal/scripts/` and `.journal/data/`.
- Journal lives in `<project>/.journal/` with its own `.gitignore`; sessions with no project use `~/journal/`.
- Limits configurable with `JOURNAL_*` environment variables.

## animus-portrait (before 1.0.0)

### 0.4.2 — 2026-11-17
- Skill: Russian trigger phrases.

### 0.4.1 — 2026-11-17
- Skill: `config` with no flags shows the settings; describe locations in plain words, full paths only if asked.

### 0.4.0 — 2026-11-17
- New `forget --yes`: deletes portrait.md and private.md and keeps the privacy settings (`--settings` also deletes config.json). The skill confirms first and never uses rm.
- With policy `exclude`, `collect` masks messages on sensitive topics, so they never reach the model.
- Skill: section names stay in English (translate only when talking); when linked, the digest is sent to the model each session; cost explained plainly to non-technical users.

### 0.3.3 — 2026-11-17
- `save --section` drops a repeated header and refuses a body that contains other `## ` sections.
- Skill: ask first, save after; sensitive topics are never written to the linked sections (the journal does not filter them); Windows: take the interpreter from ecosystem.json when `python`/`python3` are Store stubs.

### 0.3.2 — 2026-11-17
- Skill: first-run setup leads with a one-line default the user can accept with "ok".
- Skill: with no portrait yet, "what do you know about me" names the past sessions available instead of "nothing".
- `status` shows how many past sessions there are and their dates; `config` prints a readable line instead of JSON.

### 0.3.1 — 2026-11-17
- Skill: with `exclude`, sensitive facts are never named back to the user either; with `separate`, only on request.
- Skill: the current working folder is not a source unless approved; name exactly the sources that were read; `show` is the only way to look at the files.
- `collect` header spells out what the sensitive policy means.

### 0.3.0 — 2026-11-17
- Renamed to **animus-portrait**, part of the Animus ecosystem (was claude-portrait). New repository: `IvanStrazov/animus-portrait` (the old `IvanStrazov/claude-portrait` stays as 0.2.0).
- To upgrade from 0.2.0: `/plugin marketplace add IvanStrazov/animus-portrait`, then `/plugin install animus-portrait@animus-portrait`, then remove `claude-portrait`. Your portrait in `~/.claude/portrait/` is untouched.
- The shared `~/.claude/ecosystem.json` is migrated automatically: an existing link with the journal carries over.

### 0.2.0 — 2026-11-17
- Link with [animus-journal](https://github.com/IvanStrazov/animus-journal) through a shared `~/.claude/ecosystem.json`, offered on first use (`link on|off`). Journal indexes are read only when linked.
- Digest sizes for the journal's session start (off / short / medium / long) and `digest-cost`, which measures each one's token cost with prompt caching from your own sessions.
- `show --section` / `save --section` to change one section cheaply (used by the journal at wrap-up).

### 0.1.0 — 2026-11-17
- First release: `portrait` skill and `scripts/portrait.py` (status, config, collect, show, save).
- Incremental updates: `collect` returns only messages newer than the last saved portrait.
- First-run questions: sensitive-topic policy (include / separate / exclude) and extra sources.

## animus-relay (before 1.0.0)

### 0.5.1 — 2026-12-09
- "Save and continue here": on yes to the context offer, Claude saves the handoff and clears this session itself where the host has a tool for it (Claude desktop app), else asks you to type `/clear`.
- After `/clear`, the SessionStart hook takes a handoff saved in the last 15 min (`RELAY_CLEAR_WINDOW_MIN`) and puts it straight into the context: one short message continues the work, with no confirmation round.

### 0.5.0 — 2026-12-09
- New `Stop` hook (`relay.py stop`): when the context passes 50% and again 80%, Claude asks once, with yes/no buttons, whether to save the context and continue in a fresh session. Context = input + cached tokens of the last main-chain reply; window 200k, or 1M once a session goes past 200k. Offers are remembered per session and reset after compaction. Never loops (`stop_hook_active`), never breaks a turn.
- `RELAY_OFFER_AT` (default `50,80`, `0` = off), `RELAY_CONTEXT_WINDOW`, `RELAY_STATE_FILE`.

### 0.4.2 — 2026-11-17
- Skill: more Russian trigger phrases.

### 0.4.1 — 2026-11-17
- Fix: two `save`s with the same title in the same minute overwrote each other; the second now gets a `~2` suffix.
- `save` accepts `**Next step:**` / `## Next step:` as the required line.

### 0.4.0 — 2026-11-17
- Fix: `take` picked the alphabetically last handoff when two were saved in the same minute; now the newest by save time.
- New `show [file]` (print without taking) and `drop <file>` (delete a test or mistaken handoff); file names can be given by prefix.
- `save` refuses a body without a `Next step:` line (`--force` overrides). Skill: run `check` first when asked whether it is safe to close. Same inside-a-journal rule as animus-journal.

### 0.3.1 — 2026-11-17
- Skill: a taken handoff is no longer waiting; continue it later with `list` + `take <file>` or save a fresh one.

### 0.3.0 — 2026-11-17
- `check`: in a kept folder nothing is deleted with the session, so uncommitted/unpushed/stashed work is shown as `!` (not backed up yet) and the verdict is SAFE; ✗ blockers remain for temporary session folders.
- `gather` shows stash and unpushed commits, and says when the journal has no entries yet.
- Skill: record the journal entry with a handoff without asking; accept a user's "no push" without repeating it; Windows interpreter from ecosystem.json.

### 0.2.2 — 2026-11-17
- Skill: not even part of a secret (a token prefix) goes into a handoff; guesses are marked as hypotheses; a handoff is corrected by saving a new one, never edited by hand.
- Skill: on pick-up the user's own request comes before the confirmation.
- Handoff file names are cut at a word boundary.

### 0.2.1 — 2026-11-17
- `check`: a repo with no remote is only a note when the folder is kept (closing a session does not delete it); still a blocker in a temporary session folder.
- Skill: on pick-up, confirm the handoff in 2–3 short lines before any other tool call.

### 0.2.0 — 2026-11-17
- `check`: is it safe to close or delete this session? Checks every git repo in the folder and below (uncommitted, untracked, unpushed, no upstream, no remote, stash) and, in a temporary session folder, files in no repo. Exit 1 when work would be lost.
- The skill runs it when you say you are done with a session.

### 0.1.0 — 2026-11-17
- First release, part of the Animus ecosystem.

## animus-brief (before 1.0.0)

### 0.2.3 — 2026-11-17
- Skill: Russian trigger phrases; scoped to all projects at once (one task's history is journal).

### 0.2.2 — 2026-11-17
- Same inside-a-journal rule as animus-journal.
- Skill: where the hidden list lives; run from the session's working folder.

### 0.2.1 — 2026-11-17
- Skill: on Windows, take the interpreter from ecosystem.json when `python`/`python3` are Store stubs; forward slashes in paths.

### 0.2.0 — 2026-11-17
- The current folder's journal is always included, even before any transcript mentions it.
- Projects with no entry inside the window are listed on one `Dormant` line instead of vanishing.
- New `hide NAME` / `unhide NAME`: leave an abandoned project out of the brief; its journal is untouched (`where` marks hidden ones).

### 0.1.1 — 2026-11-17
- Fix: on Windows the Limits block was always empty — the quoted `cmd` from ecosystem.json kept its quotes and `limits check` never ran.

### 0.1.0 — 2026-11-17
- First release, part of the Animus ecosystem.

## animus-limits (before 1.0.0)

### 0.2.2 — 2026-11-17
- Skill: Russian trigger phrases; no longer shares "where did my tokens go" with the built-in usage skill — this one is per task, across sessions.

### 0.2.1 — 2026-11-17
- `set` says when it replaces an existing limit (one limit per key).
- A `%` limit line now reads "N% of all your spend; this key is M% of it".
- Skill: a key that is also a project name counts the whole project; no hooks or settings changes unless asked. Same inside-a-journal rule as animus-journal.

### 0.2.0 — 2026-11-17
- `report` shows token totals and output tokens next to $ (overall and per row).
- `check --at P` warns from P% instead of 80%.
- A limit with nothing attributed says so and explains how spend reaches a task (a journal entry with that first tag).

### 0.1.2 — 2026-11-17
- Skill: when a task is already most of the spend, say a % limit would be OVER from day one and ask about `$`; never switch the limit type or value on your own.
- Skill: Windows interpreter from ecosystem.json.

### 0.1.1 — 2026-11-17
- Skill: a `%` limit is a share of your own spend, not of the plan limit — use `$` for a budget; there is no background warning.
- Skill: how sessions map to journal tasks (entry during the session or ≤ 30 min after); `estimate` looks back 60 days.

### 0.1.0 — 2026-11-17
- First release, part of the Animus ecosystem.

## animus-review (before 1.0.0)

### 0.3.3 — 2026-11-17
- Skill: Russian trigger phrases; told apart from /code-review (a review by another model, not of the current diff).

### 0.3.2 — 2026-11-17
- Fix: `save` refused a request whose section was written as a heading (`## Answer format`, `**Answer format:**`).
- Two requests with the same title in the same minute get distinct ids instead of overwriting each other.

### 0.3.1 — 2026-11-17
- Skill: always run `in` on the answer before triage; don't put the command into a shell variable. Same inside-a-journal rule as animus-journal.

### 0.3.0 — 2026-11-17
- New `drop <id>`: removes a broken or mistaken request and its answers.
- `save` refuses a body without an `Answer format` section (a cut-off heredoc); `--force` overrides.
- `in` no longer crashes when a request file is missing. Skill: long requests go through a file.

### 0.2.0 — 2026-11-17
- `in -` takes an answer pasted into the chat from stdin; a second round for an answered request works and keeps the earlier answer.
- `in`/`close --id` accept a unique id prefix; unknown ids list the known ones; a missing answer file shows its full path and nearby .md files.
- Review ids are cut at a word boundary. Skill: Windows interpreter from ecosystem.json.

### 0.1.1 — 2026-11-17
- Skill: never cat/edit request or answer files — `in` prints both; to change a request, save a new one and close the old.
- `sizes` says the token total is files to read, separate from the reviewer's reasoning budget.

### 0.1.0 — 2026-11-17
- First release, part of the Animus ecosystem.
