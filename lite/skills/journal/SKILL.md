---
name: journal
description: Minimal project journal on a small context budget — record what a session did and the project's current state in plain Markdown next to the project, and look up past work on a task by its tag. Use proactively, without being asked, right after a milestone (commit, push, release, a verified fix, a decision) and at wrap-up of substantive work; at the start of work in a project that has a `.journal` folder; and on /journal, "write this to the journal", "what did we do on X", or in Russian — «запиши в журнал», «занеси в журнал», «что мы делали по X», «когда мы это чинили».
---

# Journal (lite)

A journal is a folder of small Markdown notes that you keep with your own file tools (read, write, edit, search). Nothing does this for you: **the budgets below are yours to keep**, so read as little as possible and never load whole logs.

## Where
- In a project: a `.journal` folder at the project root (the git root, else the working folder).
- With no project (the home folder, a temporary folder, a throwaway workspace): a `journal` folder in the home folder.
- Contents. All are Markdown files; names are given here without the extension.
  - `STATE`: the project's current snapshot, at most 40 lines, overwritten.
  - `INDEX`: one line per entry, `YYYY-MM-DD | #tag1 #tag2 | Title`.
  - `log/YYYY-MM`: the entries of that month, each a `## ` section.
- When you create a project's `.journal` folder, make git ignore it: put git's ignore file in it, holding a single `*`.
- The full Animus plugin keeps the same notes in the same format, so either can read the other's.

## Starting work
In a project with a `.journal` folder, read `STATE` and only the **last 5 lines** of `INDEX` (read the end, not the whole note). That is the whole start-up cost, about 800 tokens at most. Don't open `log/` unless asked.

## Looking something up
"What did we do on X": search `INDEX` for the tag or word, then search `log/` for the matching `## ` headings and read only those sections (the 3 newest by default). Quote the stored text as it is; if the user doubts it, say it is the stored text rather than re-reading the log.

## Recording
Record on your own after a milestone and at wrap-up, only for real work: something changed, set up, solved or diagnosed, or a decision made. Skip quick questions and explanations. Write in the user's language; the field labels stay in English.

Append one section to the current month's `log/YYYY-MM`:

```markdown
## 2026-12-12 14:05 #task-slug #area — Short result-oriented title
Goal: ...
Done: ... (what changed, commits)
Decided: X because Y
Dead ends: ...
Next: ...
```

and the matching line `2026-12-12 | #task-slug #area | Short result-oriented title` to `INDEX`.

- Use the current local date and time; if you don't know the time, check it before writing.
- At most 20 lines, facts only: no logs, no code, no retelling of the conversation. Omit empty fields.
- 1–3 lowercase kebab-case tags; reuse existing ones (search `INDEX`). The first tag is the task slug, the handle for lookups. In the home `journal` folder it names the topic.
- Later records in the same session on the same task: edit the newest section and its index line instead of adding a near-duplicate. A different task gets its own section.
- There is no delete: entries are history. Older entries are never rewritten; add a correcting entry instead.
- Never write anything confidential, not even part of it: say where it is kept instead.

When the picture changed, overwrite `STATE` (at most 40 lines): a `# <project> — state` heading, then `Goal:`, `Done:`, `In progress:`, `Open questions:`, `Next steps:`, `Key places: path — role`. It is a snapshot, not history: keep `Goal:`, drop finished items. If the goal is not known, ask instead of inventing one.

The full Animus plugin keeps these budgets automatically, loads the journal when a session starts and reminds you to record. This lite version relies on you.
