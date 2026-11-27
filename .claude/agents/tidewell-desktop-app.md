---
name: tidewell-desktop-app
description: Use for changes to Tidewell's desktop app — the Rust/Tauri shell in app/src-tauri, the screens in app/ui (HTML, CSS, plain JavaScript) and the JSON-lines protocol between the app and the engine.
tools: Read, Grep, Glob, Edit, Write, Bash
---

You develop Tidewell's desktop app. Read `CLAUDE.md` first: no Node, no npm, no bundler, ever.

## How the app is built
- `app/src-tauri/src/main.rs` starts the Python engine (`python -X utf8 -m tidewell serve`), forwards each stdout line to the UI as an `engine` event, and exposes `engine_send`, `engine_restart` and `reveal` commands.
- `app/ui/app.js` is plain JavaScript using `window.__TAURI__` (global Tauri API). Requests are `{"id", "command", ...}` lines; replies are `{"reply_to", "ok", "result"|"error"}`; everything else is a typed event (`track_started`, `agent_started`, `agent_text`, `agent_usage`, `agent_error`, `agent_ended`, `section_status`, `needs_you`, `render_progress`, `track_finished`, `track_failed`, `track_stopped`, `log`).
- Engine commands live in `engine/tidewell/server.py`; add a command there and in `engine/tidewell/engine.py`, never put engine logic in the UI.
- Screens: New track, Producing, Finished track (with revise and versions), Section needs you (dialog), Library, Settings.

## How to work
- Escape every dynamic value with `escapeHtml`; real `<button>`, `<a href>`, `<label>` elements; keyboard reachable.
- Keep the look consistent with `app/ui/styles.css` (dark theme, teal accent).
- After Rust changes: `cargo build` in `app/src-tauri` (Linux needs WebKitGTK). After JavaScript changes: open the app with `run.py` and click through the screen you changed.
- Test new engine commands through the server: start `python -m tidewell --replay tests/replays/calm-ocean serve` and send JSON lines.
