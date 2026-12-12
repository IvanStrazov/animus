---
name: portrait
description: Build and update a compact portrait of the user (who they are, projects, how they work with AI, interests, preferences) from what they allow — Claude's memory, their journals, and sources they name. Use on /portrait, "what do you know about me", "update my portrait", or in Russian — «что ты обо мне знаешь», «обнови портрет», «опиши меня», «какой я пользователь».
---

# Portrait (lite)

The portrait is one Markdown file, `~/.claude/portrait/portrait.md`, at most 80 lines, rewritten on each update. Settings live in the same folder in `settings.md`. It is a local file: it reaches the model only when a session reads it. Say so if the user asks about privacy. `portrait.md` is the same file the full Animus plugin keeps.

## 1. First run: ask, then remember
If `settings.md` does not exist, ask the user once, leading with a default they can accept with "ok" ("sensitive topics: leave out; sources: memory and journals only — ok?"), then write the answers to `settings.md`:
- **Sensitive topics** (health, mental state, substances, sex life, religion, politics, finances, legal trouble): `include` (part of the portrait), `separate` (kept in `private.md`, at most 40 lines, shown only on request) or `exclude` (never written).
- **Sources.** By default: Claude's memory files and the journals' `STATE.md` and `INDEX.md`. Anything else (project folders, a GitHub profile, documents) only if the user names it.
The user can change either at any time; on removal, also drop the facts that came only from that source or topic.

## 2. Collect
Read only the approved sources, cheaply: listings and short reads, never whole repositories or long logs. When telling the user what was read, name exactly these sources.

## 3. Merge and save
Read the current portrait, merge the new material in (add new facts, update changed ones, drop stale ones), and rewrite the whole file:

```markdown
# Portrait — updated YYYY-MM-DD
## Who
## Projects
## Work style with AI
## Interests outside work
## Communication & preferences
## Unknown / to confirm
```

Keep these section names in English, even when the content is in another language. Projects: name — what, status, last seen date.

Rules: facts the user showed or said, not flattery or diagnosis. Mark guesses with "(guess)", or put them under "Unknown / to confirm". No secrets, contact details or other people's private data. Follow the sensitive-topics setting strictly.

## 4. Show it
Answer "what do you know about me" from the portrait in a few lines, in the user's language, and offer to correct anything.

The full Animus plugin also reads the user's own past sessions, keeps every limit in code, and can show a short digest of the portrait at the start of each session.
