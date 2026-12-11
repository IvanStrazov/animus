---
name: coach
description: Tips on working with Claude Code more cheaply and on wording prompts better, from the user's own sessions — where the plan limit went for avoidable reasons (long contexts, cold cache after breaks, huge tool outputs, repeated reads, Opus in subagents) and which prompts led to «нет, не то», interruptions or rework, with a better wording for each. Every tip carries a number. Use on /coach, "how can I spend fewer tokens", "how do I use Claude Code better", "what am I doing wrong", "how should I write prompts", or in Russian — «как экономить лимит», «что я делаю не так», «дай советы по работе с Claude», «как лучше формулировать», «разбери мои промпты». Also handles a `[coach]` hint from a hook.
---

# Coach

`C` = `python3 "<plugin root>/scripts/coach.py"`, where the plugin root is two levels above this skill's base directory. Use `python` if `python3` is missing. On Windows, `python3`/`python` may be Microsoft Store stubs: then use the interpreter and script path from this plugin's `cmd` in `~/.claude/ecosystem.json` (key `animus-coach`), with forward slashes in paths. The script reads the transcripts itself; never read transcripts yourself for this. **Numbers come only from the script**: never estimate or compute token amounts yourself.

Units: weighted tokens (`wt`: 1 = one fresh Opus input token; cache read 0.1, cache write 1.25 or 2, output 5) and, once limits are calibrated (`limits` skill), % of the weekly limit. Never dollars: the user pays a flat subscription. Explain `wt` in one line the first time.

## On request (/coach)
1. Run `C scan` (`--days N`, default 7; `--top N`, default 5). It prints JSON facts.
2. **Habits** — at most 3 tips, biggest saving first, each one line: what happened (with its count) → what to do instead → saving in % of the week (or wt). Skip anything under ~0.5% of the week. What the facts mean:
   - `context`: turns with the context past 50% of the window; `handoff_at_50pct_would_save` = cache reads above a fresh session's ~25k. Tip: hand over at 50% (relay) instead of riding to auto-compaction.
   - `pause`: breaks longer than the cache life (5 min, or 1 h on some hosts), then a turn that re-wrote the whole context. Tip: before a long break, save a handoff and clear; or finish the thought before stepping away.
   - `big`: huge tool outputs (re-read every later turn). Tip: read in parts, filter, or let a subagent read and return a conclusion.
   - `rereads`: the same file read 3+ times in a session. Tip: ask for the part you need, or keep notes in the handoff.
   - `models`: Opus spend in subagents. Tip: Sonnet/Haiku for mechanical subagent work (`model` on the Agent call).
3. **Prompts** — from `prompts.worst` (prompt → what followed: `correction`, `interrupt`, `reject`, and the user's next message; cost of the round): pick the 3–5 where a different wording would really have helped. Skip button answers and one-word replies to Claude's questions («Да», «Продолжай»): the miss there was Claude's, not the prompt's — say so in one line if they dominate. For each: the original (short quote) → a better wording → why (what was missing: goal, scope, what "done" means, what not to touch, an example) → the round's cost. Keep the user's voice and language; do not make prompts longer than they need to be.
4. End with one question: which tip to try first, or whether to mute some kind of hint. Do not change settings or hooks on your own.

## Hints in the moment (hooks)
A `[coach]` line in your context comes from a hook: `pause` (the user came back after the cache expired) or `big` (a tool output was huge). Do what it says: answer the user's actual message first, then at most ONE short line for the user, in their language, with the number it gives. Never more than one hint per turn; none during urgent work or a voice conversation. A `big` hint is mainly for you: change how you read from now on.

## Settings
`C mute <type>` / `C unmute <type>` (types: `pause`, `big`, `context`, `rereads`, `models`, `prompts`, `brief` = the tips block in /brief). `C status` shows what is muted and how many hints the user saw today (cap: 2 a day, `COACH_PER_DAY`). State: `~/.claude/animus/coach.json`. `C tips` prints the 3 tips /brief shows.
