---
name: journal
description: Minimal project journal on a token budget — record what a session did and the project's current state in plain Markdown next to the project, and look up past work on a task by its tag. Use proactively, without being asked, right after a milestone (commit, push, release, a verified fix, a decision) and at wrap-up of substantive work; at the start of work in a project that has a `.journal/` folder; and on /journal, "write this to the journal", "what did we do on X", or in Russian — «запиши в журнал», «занеси в журнал», «что мы делали по X», «когда мы это чинили».
---

# Journal (lite)

A journal is a folder of small Markdown files that you keep with your own file tools (Read, Write, Edit, Glob, Grep). There is no script: **the budgets below are yours to keep**, so read as little as possible and never load whole logs.

## Where
- In a project: `<project root>/.journal/` (the git root, else the working folder).
- With no project (home folder, temp folder, a throwaway workspace): `~/journal/`.
- Layout:
  - `STATE.md`: the project's current snapshot, at most 40 lines, overwritten.
  - `INDEX.md`: one line per entry, `YYYY-MM-DD | #tag1 #tag2 | Title`.
  - `log/YYYY-MM.md`: the entries of that month, each a `## ` section.
  - `.gitignore` holding a single `*`, so the journal is never committed. Create it together with the folder.
- The format is the same as the full Animus plugin's journal, so either can read the other's files.

## Starting work
In a project with a `.journal/` folder, read `STATE.md` and only the **last 5 lines** of `INDEX.md` (read the end of the file, not all of it). That is the whole start-up cost, about 800 tokens at most. Don't open `log/` unless asked.

## Looking something up
"What did we do on X": search `INDEX.md` for the tag or word, then search `log/` for the matching `## ` headings and read only those sections (the 3 newest by default). Quote the stored text as it is; if the user doubts it, say it is the stored text rather than re-reading the log.

## Recording
Record on your own after a milestone and at wrap-up, only for real work: files changed, something set up, a problem solved or diagnosed, a decision made. Skip quick questions and explanations. Write in the user's language; the field labels stay in English.

Append one section to `log/YYYY-MM.md` (the current month):

```markdown
## 2026-12-12 14:05 #task-slug #area — Short result-oriented title
Goal: ...
Done: ... (files, commits)
Decided: X because Y
Dead ends: ...
Next: ...
```

and the matching line `2026-12-12 | #task-slug #area | Short result-oriented title` to `INDEX.md`.

- Use the current local date and time; if you don't know the time, check it before writing.
- At most 20 lines, facts only: no logs, no code, no retelling of the conversation. Omit empty fields.
- 1–3 lowercase kebab-case tags; reuse existing ones (search `INDEX.md`). The first tag is the task slug, the key for lookups. In `~/journal/` it names the topic.
- Later records in the same session on the same task: edit the newest section and its index line instead of adding a near-duplicate. A different task gets its own section.
- There is no delete: entries are history. Older entries are never rewritten; add a correcting entry instead.
- Never write secrets, not even part of one: name the file or variable that holds them.

When the picture changed, overwrite `STATE.md` (at most 40 lines): a `# <project> — state` heading, then `Goal:`, `Done:`, `In progress:`, `Open questions:`, `Next steps:`, `Key files: path — role`. It is a snapshot, not history: keep `Goal:`, drop finished items. If the goal is not known, ask instead of inventing one.

The full Animus plugin enforces these budgets in code, loads the journal at session start by itself and reminds you to record. This lite version relies on you.
