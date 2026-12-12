# Privacy Policy — Animus Lite

*Last updated: 2026-12-12*

Animus Lite is a set of instructions (skills) for Claude Code. It has no server, no account, no analytics and no network access of its own. The author receives no data from you.

## What it stores, and where
Claude keeps a few Markdown files on your own computer:
- `<project>/.journal/`: the project journal, session handoffs and review packages. It ships its own `.gitignore`, so it is not committed to git.
- `~/journal/`: the same for work outside any project.
- `~/.claude/portrait/`: the portrait of you, only if you ask for one. On first use you choose which sources it may read and whether sensitive topics are left out (the default), kept separate or included.

You can read, edit or delete any of these files at any time.

## What leaves your computer
- When Claude reads these files during a session, their content is sent to the AI model you use with Claude Code, like any other text in your conversation. That provider's own privacy terms apply.
- The `review` skill writes a package for you to give to another AI model yourself. Nothing is sent anywhere unless you do it.

The skills tell Claude to keep secrets (passwords, keys, tokens) out of all these files.

## Contact
Questions or concerns: open an issue at https://github.com/IvanStrazov/animus/issues
