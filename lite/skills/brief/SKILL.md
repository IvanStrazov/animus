---
name: brief
description: One compact status brief across several projects at once, from their journals — what each project is doing, the next steps, what went stale, and what waits on the user. For the history of one task, use journal instead. Use on /brief, "what's the status", "what was I doing", "what's pending", "brief me", at the start of a day, or in Russian — «что по проектам», «статус по всем проектам», «на чём я остановился», «что у меня висит», «дай сводку».
---

# Brief (lite)

Built from the journals that the `journal` skill keeps (a `.journal` folder in each project, and the `journal` folder in the home folder), with your own file tools. Read only what is listed here: the brief must stay cheap. Journal notes are Markdown files; their names are given here without the extension.

1. Find the journals: the home `journal` folder, plus every `.journal` folder holding a `STATE` note in the current folder, its parent and a few levels below them. If you find fewer projects than the user seems to have, ask once which other folders hold their projects.
2. For each journal read `STATE` (at most 40 lines) and the **last 3 lines** of `INDEX`. Nothing else: never open `log/`.
3. A project whose newest `INDEX` date is 7 or more days old is **stale**; 30 or more days old is **dormant**.
4. Answer in the user's language, at most about 15 lines:
   - **Now:** the 2–3 most recent threads, one line each, with the concrete next step.
   - **Stale:** the stale projects, one line each, then one line listing the dormant ones.
   - **Waiting on you:** next steps that need the user (an approval, an account, a decision), if any.
5. End with one question: which thread to pick up. Do not start on it before the user answers.

If there are no journals, say that the brief needs journal entries and offer to record the current work.

The full Animus plugin finds projects by itself from Claude Code's own records and adds plan-limit warnings and tips on saving tokens.
