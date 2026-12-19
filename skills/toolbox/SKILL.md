---
name: toolbox
description: Machine-wide catalog of the tools, CLIs and models already installed on this computer (speech-to-text, TTS, translation, media, local LLMs…), so every session knows what exists, where it lives and how to run it. Use proactively, without being asked — right after installing or downloading a tool or model worth reusing, and before installing anything (check the catalog first) — and on /toolbox, "what tools do we have", "remember that we installed X", "do we have something for Y", or in Russian — «что у нас установлено», «какие инструменты есть», «запомни, что поставили», «есть ли у нас что-то для X», «добавь в каталог инструментов».
---

# Toolbox

One catalog for the whole machine, not per project: `~/.claude/toolbox/tools/<name>.md`, one card per tool. All reads and writes go through the script; never Read/Edit the cards directly.

`T` below = the `cmd:` in the `[toolbox]` line injected at session start (an interpreter + `toolbox.py` path). Paste it as is in front of the subcommand; don't put it in a shell variable. If the line is missing, take the `animus-toolbox` `cmd` from `~/.claude/ecosystem.json`; failing that, the script is `scripts/toolbox.py` in this plugin's root.

## Before installing anything
The session-start list already shows every catalogued tool by category. When a task needs a capability (transcribe audio, speak text, translate, convert video, run a local model…), look there first, then `T find <word>` and `T show NAME` for the exact run command and paths. Use what exists; install something new only when nothing fits or the user asks, and say which existing tool you considered.

## Recording (one Bash call, without being asked)
Right after a tool or model is installed and verified to work, record it. Catalogue things worth reusing in later sessions: CLIs, apps, Python environments built for a purpose, downloaded models, cloned tools. Skip throwaway project dependencies (a library added to one project's requirements). A PostToolUse hook reminds you after install/download commands; it is a hint, not an order.

```bash
T add faster-whisper --category stt --summary "Speech-to-text, large-v3 on CUDA, ~1x realtime" \
  --run "C:/venvs/stt/Scripts/python.exe C:/tools/stt/transcribe.py FILE --lang ru" \
  --path "C:/venvs/stt" --path "C:/Users/me/.cache/huggingface/hub/models--Systran--faster-whisper-large-v3" \
  --project voice-bot --body <<'EOF'
Install: pip install faster-whisper in C:/venvs/stt (Python 3.12), CUDA 12 + cuDNN 9 needed.
Models: large-v3 (3 GB), small (500 MB).
Gotcha: first run downloads the model; set HF_HUB_OFFLINE=1 afterwards.
EOF
```
- `NAME`: the tool's own name, lowercase. Categories, short and reused: `stt`, `tts`, `translate`, `llm`, `image`, `video`, `audio`, `media`, `ml`, `dev`, `cli`, `net`, `hardware`, `other` (see `T list`).
- `--summary` ≤ 120 chars: what it does and the key detail (model, GPU, language). This is what every session sees.
- `--run`: the exact command that works, with absolute paths. `--path` (repeatable): install dir, venv, model files — `check` verifies them.
- Notes (`--body`, from stdin, ≤ 30 lines): how it was installed, models and sizes, flags that matter, gotchas. No logs, no secrets or tokens.
- `add` on an existing name updates only the fields given (paths and projects are appended; `--body` replaces the notes). Update the card when you learn something (a new model, a better command, a gotcha).
- Write summaries and notes in the user's language.

## Other commands
- `T list [--category C]` — the whole catalog, one line per tool.
- `T check [NAME]` — do paths and the run command still exist? Marks missing cards `(missing?)`; `add` clears the mark. Run it when a catalogued tool fails to start, or when the user asks.
- `T remove NAME` — the tool was uninstalled: the card moves to `tools/.removed/` (never deleted). Only when the user says it is gone or confirms after `check`.
- `T scan` — candidates found on this machine: top-level pip packages of every Python and venv under home, pipx/uv tools, npm -g, ollama models, the Hugging Face cache, winget/brew. `✓` = already catalogued. Use it to fill an empty catalog: show the user the uncatalogued candidates that look like real tools, grouped, and catalogue the ones they confirm — with summaries and run commands you verify (`--help`, `--version`), not guesses. It can take a minute.
- To find what was installed in earlier sessions, the journal helps: `J find <word> --everywhere` (tts, whisper, voice, install…).
