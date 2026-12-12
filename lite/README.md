# Animus Lite

**Memory of you and your work for Claude Code, in plain Markdown.** Six skills, no scripts, no hooks, no network: Claude keeps a few small files next to your projects with its own file tools.

| Skill | What it does | Say |
|---|---|---|
| journal | A project journal on a token budget: what was done, decided, next | `/journal`, "write this to the journal" |
| relay | Hand work over to a fresh session without losing the thread | `/relay`, "hand this over to a new session" |
| brief | One status brief across your projects | `/brief`, "what was I doing" |
| review | Send work to another model for review, triage the answer | `/review`, "give this to another model to check" |
| portrait | A compact portrait of you, from sources you allow | `/portrait`, "what do you know about me" |
| coach | Tips on spending less of your limit and wording prompts better | `/coach`, "what am I doing wrong" |

Russian trigger phrases work too («запиши в журнал», «передай в новую сессию», «что по проектам»…).

## Install
In Claude Code:

```
/plugin install animus-lite --marketplace IvanStrazov/animus
```

On versions before 2.1.275, add the marketplace first with `/plugin marketplace add IvanStrazov/animus`, then run `/plugin install animus-lite@animus`.

## Where things live
- `<project>/.journal/`: `STATE.md` (a snapshot, at most 40 lines), `INDEX.md` (one line per entry), `log/YYYY-MM.md` (entries), `relay/` (handoffs), `review/` (review packages). It has its own `.gitignore`, so it is never committed.
- `~/journal/` for work outside any project.
- `~/.claude/portrait/portrait.md` for the portrait.

Everything stays on your machine. The skills tell Claude to keep secrets out of these files, to mark guesses as guesses, and to read as little as possible: a session start costs about 800 tokens at most.

## Lite vs full
Lite is instructions only, so Claude keeps the budgets itself and acts when you ask. The full [Animus](https://github.com/IvanStrazov/animus) plugin adds small local scripts and hooks: budgets enforced in code, the journal loaded at session start, a handoff offered when the context fills up and loaded after `/clear`, token spend per task with plan-limit calibration (`limits`), and coach tips counted from a week of your sessions. The files are the same, so you can switch either way. Install one of the two, not both.

## Privacy and support
Nothing is collected or sent anywhere by the plugin: see [PRIVACY.md](PRIVACY.md). Questions and bugs: [GitHub issues](https://github.com/IvanStrazov/animus/issues).

## License
MIT
