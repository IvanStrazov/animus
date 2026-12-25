---
name: relay
description: Hand the current work over to a fresh Claude Code session without losing the thread — when the context has grown too big, before a long break or a restart, or to continue tomorrow; and pick a waiting handoff up in the new session. Use on /relay, "save the context and restart", "hand this over to a new session", "continue from the handoff", at the start of a session in a project whose `.journal/relay` folder holds a handoff, when the user wants to end the session ("we're done"), or in Russian — «передай в новую сессию», «сохрани контекст», «продолжим завтра», «подхвати передачу», «заканчиваем».
---

# Relay (lite)

A handoff is one short Markdown note that the next session reads instead of the whole conversation. You write and read it with your own file tools.

## Where
The `relay` folder inside the project's `.journal` folder (or inside the `journal` folder in the home folder, with no project). Taken handoffs move to `relay/taken`. If the `.journal` folder is new, make git ignore it: put git's ignore file in it, holding a single `*`. Same layout as the full Animus plugin.

## Handing over (old session)
1. Collect what the next session needs from this conversation and, if they exist, the git state and the journal's `STATE` note. Don't re-read what you already know.
2. Write a new Markdown note in `relay/`, named `YYYY-MM-DD-HHMM-short-slug` (current local time; never overwrite one, add `~2` instead):

```markdown
# Short title of the work
Goal: what we are trying to achieve, in one or two lines
Where we are: the current state, honestly (what works, what does not)
Done this session: what changed, commits, results
Decisions: X because Y (only ones the next session must not reopen)
User approvals: what the user allowed and its scope
Open questions: what is undecided, who decides
Pending choice: only if your last question to the user is unanswered: the question, every option in full with pros and cons, which one you recommended
Next step: the exact first action (with a pending choice: ask it)
Key places: path — why it matters
Gotchas: traps already hit
Do not redo: checks already done, with their result
```

   Facts only, at most 120 lines, always with a `Next step:` line. Nothing confidential, not even part of it: say where it is kept instead. Mark guesses as "hypothesis". To correct a saved handoff, write a new one: the newest is the one taken.
3. If the session did real work and the `journal` skill is available, record it too.
4. Tell the user, in their language: in the new session, open this project and say «продолжи с передачи» / "continue from the handoff". If they can clear this session instead, they can clear it and say «го» right here.

## Taking it (new session)
When the user asks to continue from a handoff, or their first message is only a go-ahead («го», «продолжай», "continue") and `relay/` holds one: read the newest note there, move it to `relay/taken`, say in 2–4 short lines where the work stopped and what you are about to do (its Next step), and wait for the user's yes: the go-ahead only means "pick up the handoff". Then work within the approvals it lists. If it has a pending choice, or that step waits for the user's decision, show all the options again in full and wait for the pick: a go-ahead is not an answer, so never take the recommended one yourself. If several are waiting, list their titles and ask which one. If none is waiting, say so and don't guess the task.

## Before ending a session
When the user wants to end or delete the session, first look at the working folder and the git repositories below it for uncommitted, untracked or unpushed work and for stashes. Report what would be lost, and offer a handoff if the work continues.

The full Animus plugin also offers a handoff by itself when the context passes 50% and 80%, and picks it up by itself after a clear. This lite version does it only when asked.
