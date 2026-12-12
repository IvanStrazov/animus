---
name: relay
description: Hand the current work over to a fresh Claude Code session without losing the thread — when the context has grown too big, before a long break or a restart, or to continue tomorrow; and pick a waiting handoff up in the new session. Use on /relay, "save the context and restart", "hand this over to a new session", "continue from the handoff", at the start of a session in a project whose `.journal/relay/` holds a handoff, when the user wants to end the session ("we're done"), or in Russian — «передай в новую сессию», «сохрани контекст», «продолжим завтра», «подхвати передачу», «заканчиваем».
---

# Relay (lite)

A handoff is one short Markdown file that the next session reads instead of the whole conversation. You write and read it with your own file tools; there is no script.

## Where
`<project root>/.journal/relay/`, or `~/journal/relay/` with no project. Taken handoffs move to `relay/taken/`. If `.journal/` is new, give it a `.gitignore` holding a single `*`, so nothing here is committed. Same layout as the full Animus plugin.

## Handing over (old session)
1. Collect what the next session needs from this conversation and, if they exist, the git state and `.journal/STATE.md`. Don't re-read files you already know.
2. Write `relay/YYYY-MM-DD-HHMM-short-slug.md` (current local time; never overwrite an existing file, add `~2` instead):

```markdown
# Short title of the work
Goal: what we are trying to achieve, in one or two lines
Where we are: the current state, honestly (what works, what does not)
Done this session: files, commits, results
Decisions: X because Y (only ones the next session must not reopen)
User approvals: what the user allowed and its scope
Open questions: what is undecided, who decides
Next step: the exact first action, with the file or command
Key files: path — why it matters
Gotchas: traps already hit
Do not redo: checks already done, with their result
```

   Facts only, at most 120 lines, always with a `Next step:` line. No secrets, not even part of one: name the file or variable they live in. Mark guesses as "hypothesis". To correct a saved handoff, write a new one: the newest is the one taken.
3. If the session did real work and the `journal` skill is available, record it too.
4. Tell the user, in their language: in the new session, open this project and say «продолжи с передачи» / "continue from the handoff". Where the host can clear the session (`/clear`), they can also clear it and say «го» right here.

## Taking it (new session)
When the user asks to continue from a handoff, or their first message is only a go-ahead («го», «продолжай», "continue") and `relay/` holds one: read the newest `relay/*.md`, move it to `relay/taken/`, say in one or two lines what you are continuing, then do its Next step within the approvals it lists. If several are waiting, list their titles and ask which one. If none is waiting, say so and don't guess the task.

## Before ending a session
When the user wants to end or delete the session, first check the working folder and the git repositories below it for uncommitted, untracked or unpushed work and for stashes. Report what would be lost, and offer a handoff if the work continues.

The full Animus plugin also offers a handoff by itself when the context passes 50% and 80%, and loads it automatically after `/clear`. This lite version does it only when asked.
