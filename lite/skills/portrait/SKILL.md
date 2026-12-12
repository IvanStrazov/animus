---
name: portrait
description: Build and update a compact portrait of the user (who they are, projects, how they work with AI, interests, preferences) from what they allow — Claude's memory, their journals, and sources they name. Use on /portrait, "what do you know about me", "update my portrait", or in Russian — «что ты обо мне знаешь», «обнови портрет», «опиши меня», «какой я пользователь».
---

# Portrait (lite)

The portrait is one Markdown note, `portrait`, in the `portrait` subfolder of the `journal` folder in the user's home folder: at most 80 lines, rewritten on each update. The user's choices are kept at its top, in a `## Choices` section. It is a local note: it reaches the model only when a session reads it. Say so if the user asks about privacy.

## 1. First run: ask, then remember
If there is no portrait yet, ask the user once, leading with a default they can accept with "ok" ("sensitive topics: leave out; sources: Claude's memory and the journals only — ok?"), and write the answers to `## Choices`:
- **Sensitive topics** (health, mental state, substances, sex life, religion, politics, finances, legal trouble): `include` (part of the portrait), `separate` (kept in a second note, `private`, in the same folder, at most 40 lines, shown only on request) or `exclude` (never written).
- **Sources.** By default: Claude's memory and the journals' `STATE` and `INDEX` notes. Anything else (project folders, a public profile, documents) only if the user names it.
The user can change either at any time; on removal, also drop the facts that came only from that source or topic.

## 2. Collect
Read only the approved sources, cheaply: listings and short reads, never whole repositories or long logs. When telling the user what was read, name exactly these sources.

## 3. Merge and save
Read the current portrait, merge the new material in (add new facts, update changed ones, drop stale ones), and rewrite the whole note:

```markdown
# Portrait — updated YYYY-MM-DD
## Choices
## Who
## Projects
## Work style with AI
## Interests outside work
## Communication & preferences
## Unknown / to confirm
```

Keep these section names in English, even when the content is in another language. Projects: name — what, status, last seen date.

Rules: facts the user showed or said, not flattery or diagnosis. Mark guesses with "(guess)", or put them under "Unknown / to confirm". Nothing confidential, no contact details, no other people's private details. Follow the sensitive-topics choice strictly.

## 4. Show it
Answer "what do you know about me" from the portrait in a few lines, in the user's language, and offer to correct anything.

The full Animus plugin also reads the user's own past sessions, keeps every limit automatically, and can show a short digest of the portrait when each session starts.
