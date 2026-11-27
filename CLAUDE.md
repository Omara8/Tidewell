# Tidewell: rules for anyone (human or agent) changing this repository

Tidewell is a desktop app where Claude produces instrumental background tracks. A Producer agent steers six specialist
agents (Concept, Structure, Arranger, Critic, Fixer, Reviser); scripts only do mechanical work.

## Map

| Area | Files |
| --- | --- |
| One-command launch | `run.py` |
| Engine entry, server, CLI | `engine/tidewell/__main__.py`, `engine.py`, `server.py` (JSON lines over stdin/stdout) |
| Harness (the Producer loop) | `engine/tidewell/producer.py`, `engine/tidewell/agents/` (backend, sessions, runner) |
| Agent prompts | `engine/tidewell/prompts/*.md` (one per agent + `shared.md`) |
| Genres | `engine/tidewell/genres/*.md` (one card per genre; the first heading is the genre's name) |
| Instruments | `engine/tidewell/render/instruments.py` (catalog), soundfont in `engine/assets/soundfonts/` |
| Rendering | `engine/tidewell/render/` (arrangement, synthesis, pipeline: mix, master, export) |
| Desktop app | `app/src-tauri/` (Rust + Tauri 2 shell), `app/ui/` (plain HTML, CSS, JavaScript) |
| Artwork | `art/` (logo, icon source, animated README banner); app icons in `app/src-tauri/icons/` are made from `art/tidewell-icon.svg` |
| Developer tools | `engine/tools/` (list soundfont presets, preview an instrument, measure a track) |
| Tests and recorded productions | `engine/tests/`, `engine/tests/replays/` |

## Rules

1. **No Node.js, npm or any JavaScript build step.** The UI is plain files loaded by Tauri. The Rust shell builds with `cargo`.
2. **Agents make every musical decision; scripts stay mechanical.** Scripts may run calls, check contracts (bars add up, notes parse, parts exist), expand agreed repeats, render, mix with the agents' levels, master and export. They never choose notes, instruments, structure or levels.
3. **Steer, never restart.** Each agent keeps its session (Producer, Concept, Structure, Arranger, Critic, Reviser per track; Fixer per section). Fixes go back into the same session.
4. **No cut, cap or skip without the maintainer's permission.** Never limit how many items, lines, issues, files or results are shown, sent or processed. Report everything.
5. **Full names, no abbreviations** in code: `instrument`, `section_name`, `decisions`, never `inst`, `sec`, `D`.
6. **No static paths and no single-OS assumptions.** Everything must run on Windows, macOS and Linux; build paths from `pathlib` and the helpers in `engine/tidewell/paths.py`.
7. **Never assume, check.** Before changing or explaining code, read the current code. For a sound, check it exists in the soundfont (`engine/tools/list_soundfont_presets.py`). For audio changes, measure before and after (`engine/tools/measure_track.py`).
8. **Flag before fixing.** When you find a problem outside the task, describe it with a proposal and wait for the maintainer's decision.
9. **Keep the docs true.** `README.md` is for people who use Tidewell: plain words, no internals. `DEVELOPING.md` is for contributors. Any change to how Tidewell is run, what it supports or how it behaves updates the right one in the same change.
10. **Tests pass before handing over.** From `engine`: `python -X utf8 -m pytest tests -q -rs --tb=line -p no:cacheprovider`.

## Agents in `.claude/agents/`

| Agent | Use it for |
| --- | --- |
| `tidewell-launcher` | `run.py` and first-run setup on Windows, macOS and Linux |
| `tidewell-instrument-curator` | Adding or changing instruments in the catalog |
| `tidewell-genre-author` | Writing or editing genre cards |
| `tidewell-desktop-app` | The Tauri shell, the UI screens and the engine protocol |
| `tidewell-harness` | The Producer loop, agent prompts, sessions, replays |
| `tidewell-audio-engineer` | Rendering, textures, mixing, mastering, export quality |
| `tidewell-release` | Version bump, tests, README, packaging a release |
| `tidewell-reviewer` | Read-only review of a change against these rules |
