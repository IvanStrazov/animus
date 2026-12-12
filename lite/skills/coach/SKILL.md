---
name: coach
description: Tips on working with Claude Code more economically and on wording prompts better, from the current session — habits that burn the plan limit (long contexts, breaks that cool the cache, huge tool outputs, repeated reads, the strongest model for mechanical work) and prompts in this conversation that led to «нет, не то», interruptions or rework, with a better wording for each. Use on /coach, "how can I spend fewer tokens", "what am I doing wrong", "how should I write prompts", or in Russian — «как экономить лимит», «что я делаю не так», «как лучше формулировать», «разбери мои промпты».
---

# Coach (lite)

Advice from what you can see in **this conversation** only. There is no script that counts tokens, so give **no numbers you did not measure**: name the habit and the effect in plain words ("every later turn re-reads that output"), never an invented amount or percentage.

## 1. Habits (at most 3 tips, biggest effect first)
Check this session for:
- **Long context.** The conversation has grown long or was auto-compacted. Every turn re-reads the whole context. Tip: hand over to a fresh session (the `relay` skill) at about half the window, instead of riding to compaction.
- **Breaks.** The prompt cache lives about 5 minutes (1 hour on some hosts). After a longer break, the next turn writes the whole context to the cache again, which costs about ten times a warm turn. Tip: before a long break, save a handoff and start fresh afterwards.
- **Huge outputs.** Whole large files or long command output entered the context. They stay and are re-read on every later turn. Tip: read in parts, filter output, or let a subagent read and return only the conclusion.
- **Repeated reads.** The same file was read again and again. Tip: ask for the part you need.
- **Model choice.** The strongest model did mechanical work (bulk edits, searches, formatting). Tip: a lighter model or a subagent on one, for that part.

Each tip is one line: what happened here → what to do instead → why it saves.

## 2. Prompts (3–5 at most)
Look for the user's messages in this conversation that were followed by a correction («нет, не то», "that's not what I meant"), an interruption, a rejected step, or a redo. Skip short answers to your own questions («Да», «Продолжай»): there the miss was yours, not the prompt's; say so in one line if they dominate.
For each: the original (short quote) → a better wording → why (what was missing: the goal, the scope, what "done" means, what not to touch, an example). Keep the user's voice and language, and don't make prompts longer than they need to be.

## 3. Close
One question: which tip to try first. Don't change any settings yourself.

The full Animus plugin counts all of this from the user's own sessions over a week, gives every tip in weighted tokens and % of the weekly limit, and hints in the moment when a break or a huge output happens.
