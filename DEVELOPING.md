# Developing Tidewell

Everything a contributor or a fork needs. Using Tidewell is covered in the [README](README.md).

## Repository layout

```
tidewell/
├── engine/                 Python engine (all agent work, rendering, SQLite)
│   ├── tidewell/           the package (python -m tidewell …)
│   │   ├── agents/         Claude Code backend, replay backend, session runner
│   │   ├── prompts/        one system prompt per agent + shared rules
│   │   ├── genres/         genre cards; add a genre by adding a card (its first heading is its name, its "- Group:" line its group)
│   │   ├── render/         instrument catalog, expansion with feel and articulations, expression (pedal, level, bend,
│   │   │                   vibrato), FluidSynth, the sfizz library player, guitar amp, textures, the mix (one room,
│   │   │                   channel strips, sidechain, mix bus), master, measurements, reference analysis, export,
│   │   │                   synths made in code (synths.py), real rooms (rooms.py), player rules and Performer findings
│   │   │                   (performance.py), the realism check (realism.py)
│   │   ├── libraries.py    the optional libraries: licences, tiers, instruments and what each replaces
│   │   ├── licenses.py     every source's licence record and the rights sheet
│   │   ├── library_manifests/  exact files (and sizes) each library instrument needs, pinned to a commit
│   │   ├── library_mappings/   SFZ files Tidewell writes itself for samples that come without one (VCSL percussion)
│   │   ├── sound_libraries.py  downloads, folder rules, own libraries, the sfizz player
│   │   ├── sfz.py          reads SFZ programs (includes, defines, default_path) to list their samples
│   │   ├── timing.py       meters, tempo range, swing, feel and pocket, band drift, the tempo map (rubato,
│   │   │                   ritardando), quarter-tone pitch bends
│   │   ├── native_libraries.py  loads every compiled library at start-up (the Windows freeze guard)
│   │   └── producer.py     the harness: the Producer's steering loop
│   ├── assets/soundfonts/  GeneralUser GS 2.0.3 (free to use and bundle, see its license file)
│   ├── assets/sfz/         realistic sounds built into Tidewell (Martin HD28 steel-string guitar, CC0)
│   ├── assets/rooms/       Voxengo IM Reverbs, the pack's own zip, unaltered (38 real rooms)
│   ├── assets/recordings/  real CC0 recordings of rain and ocean waves (Freesound), with their LICENSE.txt
│   ├── tools/              developer tools (below)
│   └── tests/              pytest suite + recorded productions (tests/replays)
├── app/
│   ├── ui/                 plain HTML, CSS and JavaScript (no build step), Material 3 components: chips,
│   │                       menus, dropdown menus over hidden selects, snackbar, stepper, tabs, switch
│   └── src-tauri/          Rust + Tauri 2 shell: starts the engine, relays JSON lines
├── art/                    logo, app icon source, animated README banner, social preview
├── run.py                  one-command setup and launch
├── CLAUDE.md               project rules for people and agents
└── LICENSE                 GPL-3.0
```

Node.js is never used anywhere in the project.

## What `run.py` does

| Step | What happens |
| --- | --- |
| Python | Needs Python 3.11 or newer (3.13 recommended); creates `engine/.venv` and installs `engine/requirements.txt` (again only when that file changes) |
| FluidSynth | Windows: downloads FluidSynth 2.6.1 into `engine/vendor/fluidsynth`. macOS: offers to run `brew install fluid-synth`. Linux: tells you the package to install |
| Rust | Checks for `cargo`; if missing, tells you how to install it from [rustup.rs](https://rustup.rs) (Windows: the MSVC toolchain with the Visual Studio C++ Build Tools; macOS: also `xcode-select --install`) |
| WebView | Windows and macOS have it built in; Linux: checks for WebKitGTK 4.1 and tells you what to install |
| Claude Code | Warns if `claude` is not installed |
| Launch | Builds the Tauri app with `cargo` and opens it, passing `TIDEWELL_PYTHON` and `TIDEWELL_ENGINE_DIR` |

Options: `--setup` (set up and build without opening), `--release` (optimised build), `--yes` (answer yes to install questions).

## IntelliJ run configurations

Open the repository root as a project (with the Python and Rust plugins). Run `run.py` once first so `engine/.venv` exists, then use it as the project interpreter.

| Configuration | Type | Settings |
| --- | --- | --- |
| Tidewell app | Python | Script `run.py` in the repository root, working directory the repository root (any Python 3.11+; it uses `engine/.venv` itself) |
| Engine: produce from the command line | Python, module `tidewell` | Working directory `engine`; parameters `produce --min 3 --max 5 --genre Ambient --vibe "calm ocean"`; interpreter `engine/.venv` |
| Engine: replay the calm ocean track | Python, module `tidewell` | Working directory `engine`; parameters `--replay tests/replays/calm-ocean produce --min 3 --max 5 --genre Ambient --vibe "calm ocean" --seed 9` (no Claude calls) |
| Engine tests | Shell Script | Working directory `engine`; see below |

## Tests

Windows (PowerShell), from the `engine` folder (`cd <repository>\engine` first, because the engine's Python lives in `engine\.venv`):

```
.\.venv\Scripts\python.exe -X utf8 -m pytest tests -q -rs --tb=line -p no:cacheprovider 2>&1 | Out-File -Encoding utf8 test-results.txt; notepad test-results.txt
```

macOS and Linux, from `engine`: `.venv/bin/python -m pytest tests -q`.

A recorded production renders a real track with no Claude calls: it plays back agent replies stored in `tests/replays`.
The track is added to your Library like any other. From `engine` on Windows:

```
.\.venv\Scripts\python.exe -X utf8 -m tidewell --replay tests\replays\calm-ocean produce --min 3 --max 5 --genre Ambient --vibe "calm ocean" --seed 9
```

The recorded replies were written in chat, because Claude Code was not signed in on the machine that built them.
Every other step (harness, checks, rendering, mastering) is the real engine.
The replays were recorded before 0.6.0: a replay with no Performer reply answers "played as written"
(`ReplayBackend.LATER_AGENTS`), and `tests/conftest.py` turns the realism check off for tests, since the replays hold
no Fixer replies for it (`tests/test_060_players.py` runs it with the Fixer faked).

## Environment variables (all optional)

| Variable | Default | Use |
| --- | --- | --- |
| `TIDEWELL_PYTHON` | `python` (Windows) / `python3` (Mac) | Python that runs the engine; point it at the venv |
| `TIDEWELL_ENGINE_DIR` | the repo's `engine` folder | where `python -m tidewell serve` runs |
| `TIDEWELL_ENGINE_CMD` | none | a full command line that replaces `<python> -m tidewell serve` |
| `TIDEWELL_HOME` | `~/Tidewell` | database, agent workspace and default Tracks folder |
| `TIDEWELL_FLUIDSYNTH_BIN` | found automatically under `engine/vendor/fluidsynth` | Windows folder holding the FluidSynth DLL, if you keep it somewhere else |

## How a track is made

1. The engine picks the exact length inside the listener's range and asks the Producer for its first action. The request keeps the license choice (`free`, `credit`, `any`), the sound quality (`standard`, `realistic`), the New track sound sources (`sources`: ids from `instruments.source_of`; empty means all) and the export choices. Every catalog the agents see goes through `instruments.catalog(settings, license_filter, quality, sources)`: Realistic keeps only `instruments.is_real` sounds: recordings of real instruments and sounds (SFZ libraries, the Martin, the recorded textures rain and ocean waves, and plugins the listener switched to Real) plus Tidewell's synths; never General MIDI and never sounds made in code to imitate something real (vinyl crackle).
2. Producer → Concept (title, key, meter, tempo 20-300, swing, humanize, band drift, rubato, ritardando, parts with their feel, pocket and mix (EQ, compression, saturation, width, sends, sidechain), the room (`room.space` names one of the 38 real rooms in `render/rooms.py`, chosen by the measured decay time the brief lists; `size` and `decay_seconds` only shape the algorithmic room and are dropped when a real one is named, `producer._fit_room`), the master, motif; a drum part whenever the genre card's Drums line names drums unless the listener wrote "no drums" (`producer.genre_wants_drums`); an optional sparing `small sounds` part; honouring the listener's picked instruments, inspiration and reference track, and only from the catalog the license allows) → Structure (sections that fill the exact budget in quarter-note beats, so sections may change meter or key; a repeat is either copied with its variation or marked `rewrite` so the Arranger plays it again as a variation; either way it keeps its source's bars and meter).
3. For every unique section and every rewritten repeat: Arranger writes it (notes, articulations and expression lines; see `notes.py`) (one session for the whole track, so later sections develop earlier ones) → Critic reviews (one session for the whole track) → Fixer patches (one session per section) → Critic again, until accepted. After the round limit in Settings (default 10) the app asks the listener: accept, guide, or regenerate. Every stored part passes `producer._playing_problems`, which adds the 0.6.0 rules in `render/performance.py`: no held bends (and no push past half a semitone) on acoustic plucked instruments, and a pad's level moves at most 30 inside a section except in the first and last.
3b. The Performer (`prompts/performer.md`, `producer._perform`) plays every unique section once before the render, in one session: `performance.performer_findings` measures the written notes (a wind or brass line with no breath for 16 beats, chords on a one-note instrument, more than double stops on a solo string, notes outside the range hint, 8 notes in a row at one velocity, more than 4 drum hits at once) and the Performer returns only the parts it changed; they pass the same checks, and a part that fails keeps its accepted notes.
4. The engine expands repeats in each section's meter on the track's tempo map, places every note with its part's feel (lean, pocket per drum piece, looseness, band drift, chord roll) and its articulations, picks each part's sound (on a Realistic track a part whose sound isn't real is swapped for a real one that `replaces` it; the Concept check already keeps unreal sounds out of new Realistic tracks, so only a track from before 0.6.0 can still report a fallback in `render_sounds`), plays every part (FluidSynth + GeneralUser GS, sfizz for SFZ libraries with Tidewell's guitar amp where asked (`synthesis.guitar_amp`: per part `"guitar": {"amp": "classic" | "cabinet", "cabinet": 1-4, "takes": 1 | 2}`; classic is drive and filters, cabinet a boost pedal, two tube-like stages, a tone stack and one of the four recorded "Direct Cabinet" impulse responses in the Voxengo pack, falling back to classic without it; two takes play the part again with `pipeline.second_take` (±12 ms, ±6 velocity) and put the takes hard left and right; a Mixer change to `guitar` plays that part again before mixing), the listener's VST3/AU plugins with their `.vstpreset` loaded, Tidewell's synths (`render/synths.py`: polyBLEP oscillators, a biquad low-pass updated every 512 samples, FM keys, Karplus-Strong pluck) or textures (rain and ocean waves are real CC0 recordings in `engine/assets/recordings`, laid end to end from random stretches with 3 s equal-power crossfades and faded in and out with the part's notes; vinyl is made in code); quarter-tone notes on their own channel or pass with a fixed pitch bend), then the realism check (`render/realism.py`) listens to the played parts: notes that make no sound (quieter than −60 dB from the part's peak for half or more of a part's notes in a section) and pads whose held level swings more than 9 dB inside a section. `producer._listen_for_realism` sends each section's findings to its Fixer (source "Realism check") and the heard parts are played again, up to the realism rounds in Settings (default 1, 0 turns it off). It mixes (`render/mixing.py`: each part's channel strip, sidechains, one shared room (a real room recording through pedalboard's `Convolution`, or the algorithmic reverb) and one tempo-synced delay, then the mix bus), masters to −14 LUFS with a −1 dBFS ceiling, then lets the Mixer agent listen: `render/measure.py` measures the mix (loudness, dynamics, tonal balance, width, low-end width, hiss, clipping, each part's loudness and position, crowding, section loudness) and the Mixer (`prompts/mixer.md`) changes mix settings only; the parts are mixed again from the audio already played, up to the Mixer rounds in Settings (default 3). Then it and writes the chosen WAV/FLAC/MP3 at 44.1 or 48 kHz, MIDI (with time signatures and bent companion tracks for quarter tones; each part names the General MIDI program closest to the sound it really played (`instruments.midi_program`: its own for General MIDI, the sound a library instrument replaces, the closest one for Tidewell's synths, else its family's; plugins stay at 0) and library drum kits go on the drum channel (`instruments.midi_drums`)), one stem per part when `save_stems` is on (off by default) and the waveform (`waveform.json`), all named after the track. A track's tier is the strictest of its sounds' tiers (`free`, `credit`, `license` = Paid; `noncommercial` survives only as a label on tracks made before 0.6.0); a "credit" library adds `<track> - credits.txt`, and every track gets `<track> - rights.txt` (`licenses.rights_text`): each sound's tier, licence, the file read at the pinned commit, the exact clause and the date it was checked (`licenses.CHECKED`). `get_track` adds the same records as `files.rights` for the track page.
A reference track (New track, `analyze_reference`, `render/reference.py`) is measured once (tempo by onset autocorrelation, key by harmonic pitch salience against the Krumhansl-Kessler profiles, busyness, and the same mix measurements); the Concept agent and the Mixer aim for it. Files soundfile can't read (M4A, AAC, MP4, screen recordings) are decoded with PyAV.

5. Revisions keep the same sessions: the Reviser turns feedback into per-section instructions and only those sections are rewritten. The Listener (`prompts/listener.md`, `listen_to_notes`) turns the listener's pinned notes into a plan of standalone changes (section, bars, time, part, plain and detailed wording) and questions; `revise_with_plan` sends the kept changes and the answers to the Reviser.
7. Render again (`render_again`) plays a finished track's current version again from its saved notes, with the Mixer's rounds; the notes don't change. Nothing is replaced: a version's first render is written to `v<n>`, the next ones to `v<n>-render<m>`, and every render is kept in the version's `renders` column (`producer.render_history`), with `current_render` the one in use. `restore_version` takes an optional `render` to switch back to an earlier one; renaming a track renames every render's files.

Bends: every SFZ program sets its own pitch-bend range (`bend_up`/`bend_down`; Emilyguitar and Meatbass bend ±12 semitones, Weresax ±5, the Black And Green guitars only up). `sfz.bend_range` reads the range most of the program's regions inherit and `timing.pitch_wheel` scales every bend, slide, vibrato and quarter tone to it; a direction the instrument can't bend stays at 0, and on an up-only wheel a quarter tone down is the semitone below bent up. FluidSynth and plugins use the General MIDI ±2 semitones. Vibrato (`render/expression.py`) starts after a short delay, grows in and drifts in speed and depth; `instruments.VIBRATO_LIMITS` caps its depth per family and the producer sends back vibrato, bends and slides on instruments that can't play them.

6. Resume (`resume_track`) rebuilds a stopped, failed or cut-off track (status `stopped`, `failed`, `producing` or `rendering`, see `RESUMABLE_STATUSES` in `producer.py`) from the database: concept, structure, notes, each section's status, review rounds and the Critic's open points, the newest Fixer generation and, for a revision, the Reviser's last instructions. The Producer is told it is resuming and every agent continues in its earlier session.

Each agent call is `claude -p --output-format json --model <model> --tools "" --system-prompt-file <prompt> --session-id/--resume <id>`,
with the message on stdin, run inside an empty `agent-workspace` folder so no project files leak in. The signed-in
subscription is used; no API key. "What are you making?" suggestions (`prompts/inspiration.md`) and Listener plans use
short sessions of their own; a reply naming things Tidewell doesn't have is corrected in the same session.

The app talks to the engine over JSON lines (`engine/tidewell/server.py`): one request per line on stdin, a reply and
typed events (`track_started`, `agent_started`, `agent_text`, `render_sounds`, `render_progress` with `part`/`parts`,
`track_finished` with `license_tag` and `sounds`, `track_failed` with `detail`, `library_progress`, `library_done`, …)
on stdout. The engine's stderr reaches the app as `engine-log` and shows in the error panel's details. The app reads
both pipes byte by byte and decodes them leniently, so a line that isn't UTF-8 (FluidSynth's Windows warnings) can
never stop a reader and freeze the engine on a full pipe.

On Windows, a DLL's start-up code asks about the program's standard input, and Windows holds that question while
another thread waits to read the same pipe: a library loading for the first time in the middle of a track would
freeze the engine at 0% CPU. `native_libraries.py` runs when `serve` starts, before any other thread: it points the
process's standard input handle at NUL (Python keeps reading the app's pipe through its own copy) and loads every
compiled library the renderer uses. `tests/test_native_libraries.py` fails when the engine imports a library inside
a function without listing it there.

### Sound libraries

Licences: each library in `libraries.py` names its licence file (`license_file`) and, where the standard text isn't
enough, the exact `clause`; `licenses.py` holds the standard clause per licence and the built-in sources (GeneralUser
GS, the Martin guitar, Tidewell's own sounds, the Voxengo rooms). Read the licence file at the pinned commit before
adding a library, and quote it.

Plugins (`render/instruments.py`): the standard folders (`standard_plugin_folders`) and `settings.plugin_folders` are
scanned at most every 20 s (`_PLUGIN_SCANS`); `is_instrument_bundle` skips effects. Settings keep per plugin id its
tier (`plugin_tags`), Real switch (`plugin_real`), description (`plugin_descriptions`) and presets (`plugin_presets`:
`{name, path, description, range}`), each preset one sound with id `<plugin id>__<preset slug>`. Engine commands:
`plugin_overview`, `save_plugin`, `set_plugin_folders`.

Track files: `engine.delete_track` removes a track's own folders (only folders named `<id:04d>-…`, the parents of its version and render folders) and every row about it (`Database.TRACK_TABLES`); `engine.move_tracks` moves those folders to a new save folder, rewrites every stored path inside them (`_rebase_track_files`: `versions.folder`, `files`, `renders`), saves the new `save_folder` and removes the old one when it is left empty. A folder name already in the new place is skipped and reported. Both refuse while a production is running (delete: only for the track being made). Events: `track_deleted`, `tracks_moving`.

Rooms: `engine/assets/rooms/IMreverbs.zip` is Voxengo's own zip, unaltered (its licence allows sharing only complete
and unaltered copies; `tests/test_060_sounds_and_rights.py` checks its SHA-256). It unpacks into `<Tidewell home>/rooms`
on first use. Library sizes count each file once per library (`sound_libraries.overview`: `bytes`, `missing_bytes`),
since a library's programs often share recordings.

`tools/ab_test.py` plays the same three requests (chill acoustic, lo-fi with a beat, orchestral) on two Tidewell
folders in fresh data folders, with your Claude, library and plugin settings, and collects the WAVs side by side.

`libraries.py` lists each library (license, tag, credit line, the raw-file URL pinned to a commit) and its
instruments (SFZ program, what standard sounds it `replaces`, an optional guitar `amp`). The files each instrument needs
are in `library_manifests/`, generated by `tools/build_library_manifests.py`, which clones each repository at its
pinned commit without checking it out, reads the programs with `sfz.py`, and fails if any file is missing. Run it again
after changing an instrument or a commit. Only add libraries after reading their LICENSE file: CC0, public domain and
Unlicense are tagged `free`, CC BY `credit` with its attribution line. Downloads fetch six files at a time from
`raw.githubusercontent.com`, skip finished files, and verify each file's size.

sfizz 1.2.3 plays SFZ programs as a library called with ctypes (`render/sfizz_player.py`): notes go in with
sample-exact timing, audio comes back in 32-bit float, and the render stops at the track's length (the `sfizz_render`
program writes 16-bit files and decides on its own when a sound has faded). One synth per part and tuning group,
since a pitch bend moves every sounding note. `sfizz.dll` comes from the official Windows download and
`libsfizz.dylib` from the official macOS one on Intel Macs, each checked against its pinned SHA-256; on Linux and
Apple Silicon (sfizz's macOS build is Intel-only, and an Intel library can't load into an ARM Python) the library
is built from the checked release source with at most four compile jobs (unlimited jobs run out of memory).
sfizz goes into the library folder's `sfizz` folder, or into Tidewell's own folder when no library folder is picked.
On an Apple Silicon Mac, `run.py` builds it during setup (`prepare_sfizz` → `sound_libraries.prepare_at_setup`),
offering `brew install cmake` first, so the first realistic track doesn't wait; a failed or skipped build never stops
Tidewell from opening.

**Apple Silicon.** Every part must be ARM: `run.py` (`check_mac_processor`) stops when Python is an Intel build under
Rosetta (`sysctl hw.optional.arm64` says the Mac is ARM while `platform.machine()` says `x86_64`) or when the only
Homebrew is the Intel one in `/usr/local`, remakes an `engine/.venv` an Intel Python made, and looks for FluidSynth in
`/opt/homebrew` only. Plugins are checked by their Mach-O header (`render/instruments.mac_architectures`): an
Intel-only VST3 or AU is kept out of the catalog and listed in Settings with `unusable` set. `tests/test_launcher_mac.py`
simulates the Mac for all of this.

Small realistic sounds can ship inside Tidewell instead (`engine/assets/sfz/`, `render/instruments.builtin_sfz_instruments`):
they are always in the catalog, `BUILTIN_STAND_INS` maps the standard sound each one plays on a Realistic track, and
`BUILTIN_FALLBACKS` the standard sound a part falls back to when sfizz can't be had (offline). Today that is the Martin
HD28 steel-string guitar (3 MB, CC0, from the Discord SFZ GM bank). A library whose own programs don't fit can ship a
Tidewell program in `library_mappings/` (`mapping_files`): Shinyguitar's `Programs/tidewell-shinyguitar-acoustic.sfz`
loads only its microphone samples, so the manifest holds 230 MB instead of the whole library.

## Developing with Claude Code

`CLAUDE.md` holds the project rules (no Node, agents decide the music, no silent limits, full names, every OS). Claude
Code loads it and the agents in `.claude/agents/` when you open the repository:

| Agent | Use it for |
| --- | --- |
| `tidewell-launcher` | `run.py` and first-run setup on every OS |
| `tidewell-instrument-curator` | Adding or changing instruments |
| `tidewell-genre-author` | Writing or editing genre cards |
| `tidewell-desktop-app` | The Tauri shell, the UI screens, the engine protocol |
| `tidewell-harness` | The Producer loop, agent prompts, sessions, replays |
| `tidewell-audio-engineer` | Rendering, textures, mixing, mastering |
| `tidewell-release` | Version bump, tests, README, packaging |
| `tidewell-reviewer` | Read-only review of a change against the rules |

Ask for one by name ("use tidewell-instrument-curator to add the fiddle"), or let Claude Code pick it from its description.

## Developer tools

Run from `engine` with the engine's Python:

| Tool | What it does |
| --- | --- |
| `python tools/list_soundfont_presets.py --search <words>` | Every preset in the soundfont, marked if already in the catalog (`--missing` for the rest) |
| `python tools/preview_instrument.py <instrument>` | Renders a short phrase with one instrument to `preview-<instrument>.wav` |
| `python tools/measure_track.py <track version folder> --plot out.png` | Length, peak, loudness, per-stem level and brightness, spectrogram |
| `python tools/build_library_manifests.py [--only vsco2,meatbass]` | Rebuilds the sound library file lists from the pinned commits (needs git) |

## Artwork

Everything is in `art/` as SVG, with text outlined so it looks the same everywhere, under GPL-3.0 like the code.

| File | Use |
| --- | --- |
| `tidewell-hero.svg` | Animated README banner |
| `tidewell-mark.svg`, `tidewell-mark-animated.svg` | The logo: a well seen from above, holding a night sky, a crescent moon and three tide bands that double as a waveform |
| `tidewell-icon.svg` | The app icon source; `app/src-tauri/icons/` holds the PNG, ICO and ICNS made from it |
| `tidewell-wordmark-on-dark.svg`, `tidewell-wordmark-on-light.svg` | Logo with the name, for dark and light backgrounds |
| `tidewell-social-preview.png` | 1280×640 image for the repository's social preview (GitHub › Settings › General › Social preview) |

## Not built yet

- Packaged installers (.dmg, .msi) need the engine bundled with Nuitka; until then Tidewell runs from source.
- Live events are per agent step (started, text, usage, error, ended), not token streaming.
- No oud: neither the bundled soundfont nor any free library that allows selling music has one. Listeners can add their own SFZ oud as one of their libraries.
- Tempo changes inside a track (meter and key may change per section; tempo is one per track).
- Plugin support (presets, Real switch) has been tested with stand-in plugin folders only, not yet with specific paid libraries.
