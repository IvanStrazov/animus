---
name: progress
description: Show the progress of any long job (more than ~2 minutes — downloads, model runs, labelling, scraping, training, batch processing, background scripts) as a colored, self-refreshing page in a side panel or browser, with speed, ETA and a "looks stuck" warning, at near-zero token cost. Load it before starting such a job, and on /progress, "show progress", "how much is left", "progress bar", or in Russian — «покажи прогресс», «сколько осталось», «прогресс-бар», «как там идёт». Never draw progress bars in the chat.
---

# Progress

`P` = `python3 "<plugin root>/scripts/progress.py"`, where the plugin root is two levels above this skill's base directory (`python` if `python3` is missing). On Windows, `python3`/`python` may be Microsoft Store stubs: then use the `animus-progress` `cmd` from `~/.claude/ecosystem.json`, with forward slashes in paths. Paste the command as is in front of the subcommand; don't put it into a shell variable.
Run it from the project root: it keeps its files in `./.progress/` (git-ignored by itself).

## Rules
- **Never draw a progress bar in the chat**: the chat can't refresh, the page can.
- Open the page **once**, check once that it is live (step 5), then leave it alone: no polling, no screenshots, no re-reading. It reloads itself every 3 s. Progress should cost no tokens.
- Before the run, say the estimated time and cost.
- Label each bar in the user's language, in plain words ("Labelling news", not `fetch_v2`); pass `--lang ru` on `add` when the user writes in Russian.

## Steps
1. Pick what to count — something the job already leaves on disk:
   - lines of an output file: `--lines out.jsonl`; files in a folder: `--glob "out/*.png"`;
   - a log line like `123/4000`: `--log run.log --regex "(\d+)/(\d+)"` (groups: done, optional total);
   - a download's size: `--size file.zip --total-bytes N`;
   - nothing fits: the job itself calls `P set NAME DONE`.

   If you write the job, have it report (and flush) every 5–10 s: with rarer updates the bar looks frozen.
2. One bar per stage or file. For a series, `add` **all** bars before starting, queued ones too: the page then shows which are waiting, running, finished or failed.
   `P add news --total 5000 --lines data/out.jsonl --label "Labelling news" --title "invest-bot: labelling"`
3. Start each job **through `run`** (in the background), so the bar ends when the job really ends, even if the count never reached its target (a time limit, skipped items, a rare last report): `P run news -- python label.py --all`. Exit code 0 → "done" at 100%, anything else → "failed". The command is run directly, not by a shell: for pipes or `&&` use `bash -c "…"`.
   If the job can't go through `run` (already running, a remote job), call `P done NAME` or `P fail NAME "what happened"` the moment it ends, before anything else.
4. Start `P watch` **in the background** (`run_in_background`). It ends by itself once every bar is done or failed (24 h at most). Don't wait on it. While it runs, it serves the page on `http://localhost:<port>/`.
5. Open the page once: `P url` prints its address (it waits for the watcher to start). In the desktop app, `preview_start {url}` in the Browser pane; elsewhere, give the user the address. **Never open the file itself (`file://`) in the pane**: it shows a snapshot that never updates.
   Then check once, in one `browser_batch`: read the time in the page's last line, wait 7 s, read it again. It must have changed; if not, tell the user and fix it.
6. When the user asks how it's going: `P status` (one line per bar) and answer in one sentence.
7. When everything has ended, **leave the page open with its final statuses**: don't close the tab and don't `clear`. The user looks there to see what finished. `P clear` only right before setting up the next, unrelated run.

Colors: grey waiting, blue→violet running, green done, orange when the source hasn't changed for `--stale` minutes (default 10), red failed.
