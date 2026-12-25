---
name: relay
description: Hand the current work over to a fresh Claude Code session without losing the thread — when the context has grown too big, before a restart, or to continue tomorrow; and pick a waiting handoff up in the new session. Use on /relay, when the `[relay]` Stop hook reports the context is filling up, "save the context and restart", "hand this over to a new session", "continue from the handoff", when the start-of-session context shows a `[relay] handoff waiting` line, when the user wants to close, end or delete the session ("we're done", "can I delete this session?"), or in Russian — «передай в новую сессию», «сохрани контекст», «обнови сессию», «сохрани и очисти», «продолжим завтра», «подхвати передачу», «заканчиваем», «можно удалять сессию?».
---

# Relay

`R` = `python3 "<plugin root>/scripts/relay.py"`, where the plugin root is two levels above this skill's base directory (`python` if `python3` is missing). On Windows, `python3`/`python` may be Microsoft Store stubs: then use the interpreter and script path from this plugin's `cmd` in `~/.claude/ecosystem.json` (or a start-of-session line), and write paths with forward slashes so a trailing `\` does not eat the closing quote. The start-of-session line, when present, shows the exact command.

## Context filling up (Stop hook)
A Stop hook (`R stop`) checks the context after each turn. When it passes 50% (and again at 80%), it asks you once to offer a handoff. If its window is only an estimate, it first asks you to check it with the app's context tool (desktop: `mcp__ccd_session_mgmt__get_usage`) and store it with `R window N --model M`; then use the app's %, and skip the offer silently if that is below the threshold. Then ask ONE question with buttons — `AskUserQuestion`, or the app's next-step box where the host has one — in the user's language, with the current %: save the context and continue in a fresh session? Options: yes first (e.g. «Да, сохраняем») and no («Нет, продолжаем»).
- Yes: do "Handing over" below right away, then continue in this same session after a clear: if you have a tool that clears this session (in the Claude desktop app, `mcp__ccd_session_mgmt__clear_session` with `session_id: "self"`; the yes button is the user's request for it), call it as your last action and end with one line in the user's language: after the clear, send any short message (e.g. «го») to continue. Without such a tool, tell the user to type `/clear` and then «го». Skip step 4 of "Handing over" (the new-session line) in this case.
- No: carry on, and don't bring it up again until the hook does.
Don't offer a handoff by yourself on top of this.

## Save and clear (plain `/relay`)
When the user types `/relay` with nothing else, or asks to refresh, restart or clear the session while keeping the context («обнови сессию», «сохрани и очисти», «перезапусти сессию», "refresh the session"), that is the request for both steps: do "Handing over" below, then clear and continue exactly as in "Yes" above. No confirmation round, no questions about what to save. Use the new-session line (step 4) only when the user asks for a new or later session («продолжим завтра», "in a new session") or there is no way to clear this one.

## Handing over (old session)
1. `R gather` — git state, STATE.md, recent journal entries. Do not re-read files you already know.
2. Write the handoff from this conversation and those facts, then save it in one call:
```bash
R save --title "Short title of the work" <<'EOF'
# Short title of the work
Goal: what we are trying to achieve, in one or two lines
Where we are: the current state, honestly (what works, what does not)
Done this session: files, commits, results
Decisions: X because Y (only ones the next session must not reopen)
User approvals: what the user allowed and its scope (e.g. "may restart the server", "no purchases")
Open questions: what is undecided, who decides
Pending choice: ONLY if your last question to the user is unanswered: the question, then every option in full with its pros and cons, as you showed them, and which one you recommended
Next step: the exact first action, with file/command (with a pending choice: "ask the pending choice", then what follows each answer)
Key files: path — why it matters
Gotchas: traps already hit, things that look right but are not
Do not redo: checks or searches already done, with their result
EOF
```
   Facts only, ≤ 120 lines. No secrets — not even part of one (a token prefix, the first characters of a key, a masked password): name the file or env var they live in instead. Mark guesses as "hypothesis".
   `/relay` typed instead of an answer does not answer your question: never turn your recommendation into the Next step or a decision. Without a pending choice, leave that line out.
   A saved handoff is never edited by hand: to correct it, `R save` a new one (the newest one is what `take` picks up). Never cat/edit/delete files under `.journal/relay/`.
3. If animus-journal is installed and the session did real work, record it in the same turn without asking (a handoff means the work matters).
4. Tell the user, in their language, the line the script printed for the new session, and that the next session in this project will see the handoff automatically.

## Before closing or deleting a session
When the user wants to end, close or delete the session, or asks whether it is safe to: run `R check` first (in the session's working folder), before any git commands of your own. It checks every git repo there and below for uncommitted, untracked, unpushed or stashed work, and, in a temporary session folder, files that live in no repo and would be deleted with the session.
- `NOT SAFE` (exit 1): list the ✗ lines in the user's language and offer to fix them (commit, push, move the files to a kept folder). Never commit, push or move anything without the user's yes. Run `R check` again after fixing.
- `SAFE` with `!` lines (a kept folder: nothing is lost by closing, but there is no copy elsewhere): say it is safe to close and list the `!` lines once; offer commit/push only if the user wants a copy, and accept "no" (e.g. pushes need review) without repeating it.
- `SAFE`: say so; mention the `·` notes (no journal entry, no handoff) only if the work continues.

## Picking up (new session)
When the context starts with `[relay] Continuing after /clear` followed by a handoff: it is already taken, don't run `take`. When the context shows `[relay] handoff waiting`, or the user asks to continue: run `R take` (it prints the newest handoff and marks it taken).
Then, before any other tool call, **recap and wait**: in 2–4 short plain lines say where the work stopped and what you are about to do, ask whether to go ahead, and start only on the user's yes, within the approvals the handoff lists. «Го», «давай», "go" as the first message only means "pick up the handoff": it is not that yes, even if the step was approved earlier. If the user's message asks for something specific, do that first.
**A choice left to the user stays theirs.** If the handoff has a `Pending choice:`, or its Next step waits for the user's decision, show the question and all its options again in full (with buttons where the host has them) and stop until they pick. The pick is also the yes to go on: don't ask twice.
User approvals carried in a handoff apply only in the scope written there.

`R show [file]` prints a handoff without taking it (use it when the user wants to see one); `R drop <file>` deletes a test or mistaken handoff. `save` refuses a body without a `Next step:` line. `R list` shows waiting and taken handoffs; `R take <file>` reopens a specific one. A taken handoff is not "waiting" any more (`check` will say so): to continue it in a later session, tell the user to ask for it and use `R list` + `R take <file>`, or save a fresh handoff at the end of this session.
