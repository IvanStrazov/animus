---
name: progress
description: Show the progress of any long job (more than ~2 minutes — downloads, model runs, labelling, scraping, training, batch processing, background scripts) as a colored, self-refreshing page in a side panel or browser, with speed, ETA and a "looks stuck" warning, at near-zero token cost. Load it before starting such a job, and on /progress, "show progress", "how much is left", "progress bar", or in Russian — «покажи прогресс», «сколько осталось», «прогресс-бар», «как там идёт». Never draw progress bars in the chat.
---

# Progress

`P` = `python3 "<plugin root>/scripts/progress.py"`, where the plugin root is two levels above this skill's base directory (`python` if `python3` is missing). On Windows, `python3`/`python` may be Microsoft Store stubs: then use the `animus-progress` `cmd` from `~/.claude/ecosystem.json`, with forward slashes in paths. Paste the command as is in front of the subcommand; don't put it into a shell variable.
Run it from the project root: it keeps its files in `./.progress/` (git-ignored by itself).

## Rules
- **Never draw a progress bar in the chat**: the chat can't refresh, the page can.
- Open the page **once**, then leave it alone: no polling, no screenshots, no re-reading. It reloads itself every 3 s. Progress should cost no tokens.
- Before the run, say the estimated time and cost.
- Label each bar in the user's language, in plain words ("Labelling news", not `fetch_v2`); pass `--lang ru` on `add` when the user writes in Russian.

## Steps
1. Pick what to count — something the job already leaves on disk:
   - lines of an output file: `--lines out.jsonl`; files in a folder: `--glob "out/*.png"`;
   - a log line like `123/4000`: `--log run.log --regex "(\d+)/(\d+)"` (groups: done, optional total);
   - a download's size: `--size file.zip --total-bytes N`;
   - nothing fits: the job itself calls `P set NAME DONE`.
2. One bar per stage; several bars on one page are fine:
   `P add news --total 5000 --lines data/out.jsonl --label "Labelling news" --title "invest-bot: labelling"`
3. Start `P watch` **in the background** (`run_in_background`). It ends by itself once every bar is done or failed (24 h at most). Don't wait on it.
4. Open the page once, the `file://` URL `add` printed: in the desktop app, `preview_start` / `navigate` in the Browser pane (the page must sit inside the project folder for the pane to show it); elsewhere, tell the user the path.
5. When the user asks how it's going: `P status` (one line per bar) and answer in one sentence.
6. Job crashed: `P fail NAME "what happened"` (the bar turns red). Finished: `P clear`.

Colors: blue→violet running, green done, orange when the source hasn't changed for `--stale` minutes (default 10), red failed.
