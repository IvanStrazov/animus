# Animus Lite

**Memory of you and your work for Claude Code, in plain Markdown.** Six skills and nothing else: Claude keeps a few small notes next to your projects with its own file tools.

| Skill | What it does | Say |
|---|---|---|
| journal | A project journal on a budget: what was done, decided, next | `/journal`, "write this to the journal" |
| relay | Hand work over to a fresh session without losing the thread | `/relay`, "hand this over to a new session" |
| brief | One status brief across your projects | `/brief`, "what was I doing" |
| review | Prepare work for a second opinion from an outside reviewer, triage the answer | `/review`, "prepare this for review" |
| portrait | A compact portrait of you, from sources you allow | `/portrait`, "what do you know about me" |
| coach | Tips on spending less of your limit and wording prompts better | `/coach`, "what am I doing wrong" |

Russian trigger phrases work too («запиши в журнал», «передай в новую сессию», «что по проектам»…).

## Where things live
- In each project, a `.journal` folder: a short snapshot of the project, an index with one line per entry, a log of entries by month, and folders for handoffs and review packages. Git is told to ignore it, so it is never committed.
- A `journal` folder in your home folder, for work outside any project, and the portrait in its `portrait` subfolder.

Everything stays on your machine. The skills tell Claude to keep anything confidential out of these notes, to mark guesses as guesses, and to read as little as possible: a session start costs about 800 tokens at most.

## Lite and full
Lite is instructions only, so Claude keeps the budgets itself and acts when you ask. The full Animus plugin (see the homepage) adds small local programs that keep the budgets automatically, load the journal when a session starts, offer a handoff when the context fills up, count token spend per task and calibrate plan limits, and give coach tips counted from a week of your sessions. The journal, handoff and review notes have the same format in both, so you can switch either way. Install one of the two, not both.

## Privacy and support
The plugin collects nothing and sends nothing anywhere: see the privacy policy next to this file. Questions and bugs go to the issues of this repository.

## License
MIT
