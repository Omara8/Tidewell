<p align="center"><img src="art/tidewell-hero.svg" alt="Tidewell: Claude produces the music. Every track is yours." width="100%"></p>

<p align="center"><b>Free and open source</b> · Windows · macOS · Linux · 86 genres · <a href="#your-music-is-yours">Every track you make is yours</a></p>

# Tidewell

Tidewell makes full instrumental tracks in any style: sleep music, lo-fi for studying, metal for a workout video, a boss
fight for your game, Arabic pop, a waltz. You say what you're making and pick a length; Claude produces the track like a
real producer would. It writes the parts, listens back, fixes what sounds off, and hands you a finished, mastered track
to keep.

No vocals, no stock loops, no subscription to Tidewell itself. It runs on your own computer with your own Claude plan.

## What you get

- **Any genre, any energy.** 86 genres from ambient and lo-fi to nu metal, techno, trap, big band, flamenco, Arabic classical and film trailers, in any time signature (3/4, 6/8, 7/8…), with swing, key changes and maqam quarter tones.
- **Full tracks at the length you ask for**, from a minute to as long as you need, mastered to YouTube loudness.
- **A producer, not a random generator.** A team of Claude agents shapes the idea, writes each section, reviews it and fixes it before anything plays.
- **Played, not programmed.** The agents write how every note is played: sustain pedal, phrasing, strums, ghost notes, flams and rolls, with bends, slides and vibrato only where the style is built on them. A Performer plays every section as the session players would, and a realism check listens to every part before the mix. Every player has a feel (laid back, on top, loose), the band breathes together, and tempo can push, pull and slow into the ending.
- **Mixed like a record.** One shared room (38 real recorded rooms and halls built in), EQ, compression, tape warmth, width and sidechain per instrument, and a Mixer agent that listens to the measured mix after every render and fixes what's off.
- **Aim for a sound you love.** Give a reference track (any song or screen recording) and Tidewell measures its tempo, key, busyness, tone, width and dynamics for the agents to aim for.
- **Say it your way.** Describe what you're making ("a head banger like Linkin Park", "rain for studying") and Claude suggests genres, instruments and length.
- **Standard or realistic sound.** The built-in sounds always work; Realistic uses real instruments only. Download free libraries (orchestra, pianos, guitars, drums, synths, body percussion…) only for the instruments you want, or use plugins you own.
- **You choose the license.** Free, Free with credit or Paid: limit a track to sounds you can sell with no credit, and every track gets a rights sheet that says what you may do with it and quotes every sound's licence.
- **Watch it being made**, and send notes to the agents while they work ("keep the bass lower").
- **Change what you don't like, in your own words.** Pin notes to the whole track, a section or a time ("it gets boring here") or be exact ("bar 34, bass, drop the ghost note"); the Listener shows you exactly what it will change before anything is rewritten.
- **Everything you need to publish:** WAV, FLAC or MP3 at 44.1 or 48 kHz, MIDI, and a separate audio file for each instrument, all named after your track.
- **Every track is yours** to use, publish and monetize. See [Your music is yours](#your-music-is-yours).

## What you need

Tidewell runs from its source code for now, so the first time you set up a few free tools. It takes about 15 minutes
and needs about 4 GB of free disk space (most of it for building the app window once).

| | What it's for | Needed on |
| --- | --- | --- |
| A Claude plan with **Claude Code**, signed in | Claude produces every track on your own plan; no API key needed | Every computer |
| **Python** 3.11 or newer (3.13 recommended) | Runs Tidewell's sound engine | Every computer |
| **Rust** | Builds the Tidewell window the first time you open it | Every computer |
| Visual Studio C++ Build Tools | Lets Rust build on Windows | Windows 10 or 11 |
| Xcode command line tools and **Homebrew** | Let Rust build on a Mac, and install FluidSynth (the built-in instruments' player) | macOS (Apple Silicon or Intel) |
| WebKitGTK and FluidSynth | The window's web view and the built-in instruments' player | Linux |

## Before you start (one time)

Do the steps for your computer, in order. Each ends with a check you can run in a new terminal window.

### Windows

1. **Claude Code:** install it from [code.claude.com](https://code.claude.com/docs/en/overview), then run `claude` once in a terminal and sign in. Check: `claude --version`.
2. **Python:** download Python 3.13 from [python.org](https://www.python.org/downloads/) and run the installer. Tick **Add python.exe to PATH** on its first screen. Check: `py --version`.
3. **Rust:** download `rustup-init.exe` from [rustup.rs](https://rustup.rs) and run it. When it says the Visual Studio C++ Build Tools are missing, let it install them (it opens the Visual Studio Installer: keep **Desktop development with C++** ticked and press Install). Then press Enter for the default Rust install. Check, in a new terminal: `cargo --version`.

### macOS (Apple Silicon or Intel)

1. **Claude Code:** install it from [code.claude.com](https://code.claude.com/docs/en/overview), then run `claude` once in Terminal and sign in. Check: `claude --version`.
2. **Xcode command line tools:** run `xcode-select --install` and click Install. Check: `xcode-select -p`.
3. **Homebrew:** install it from [brew.sh](https://brew.sh) (one command), and run the two lines it prints at the end so `brew` works. Check: `brew --version`. On an Apple Silicon Mac, `which brew` should print `/opt/homebrew/bin/brew` (the Intel Homebrew in `/usr/local` can't be used there).
4. **Python:** `brew install python@3.13`, or the installer from [python.org](https://www.python.org/downloads/). Check: `python3 --version`, and on an Apple Silicon Mac `python3 -c "import platform; print(platform.machine())"` should print `arm64`.
5. **Rust:** run `curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh` and press Enter for the default install. Check, in a new Terminal window: `cargo --version`.
6. **Apple Silicon Macs, for realistic sounds:** nothing to do now. The sfizz player (which plays realistic instruments) has no ready-made Apple Silicon build, so on the first run `run.py` offers to install `cmake` with Homebrew and builds it once (about 2 minutes). If you skip it, Tidewell still opens and its standard sounds work.

### Linux (Debian or Ubuntu; other distributions use their own package names)

1. **Claude Code:** install it from [code.claude.com](https://code.claude.com/docs/en/overview), then run `claude` once and sign in. Check: `claude --version`.
2. **System packages** (Python, the window's web view, FluidSynth and build tools):

   ```
   sudo apt install python3 python3-venv libwebkit2gtk-4.1-dev librsvg2-dev libayatana-appindicator3-dev libfluidsynth3 build-essential pkg-config cmake
   ```

   Check: `python3 --version` (3.11 or newer).
3. **Rust:** run `curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh` and press Enter for the default install. Check, in a new terminal: `cargo --version`.

Other distributions: see [Tauri's prerequisites](https://v2.tauri.app/start/prerequisites/) for the web view packages,
and install FluidSynth (`fluidsynth-libs` on Fedora, `fluidsynth` on Arch).

## Install and open

1. **Download Tidewell:** the green **Code** button on GitHub › **Download ZIP**, then unzip it. Or `git clone` the repository.
2. **Open a terminal in the Tidewell folder** (Windows: open the folder in File Explorer, click the address bar, type `cmd` and press Enter. macOS: right-click the folder in Finder › **Services** › **New Terminal at Folder**).
3. **Run Tidewell:**

| Your computer | Command | If that command isn't found |
| --- | --- | --- |
| Windows | `py run.py` | `python run.py` |
| macOS | `python3 run.py` | `python run.py` |
| Linux | `python3 run.py` | `python run.py` |

The first run sets everything up and builds the window, which takes 5 to 10 minutes. After that, the same command opens
Tidewell in a few seconds. If a tool is missing, `run.py` stops and tells you exactly which one and how to get it.

### What Tidewell sets up on the first run

Nothing is installed into your system without telling you, and everything stays inside the Tidewell folder unless noted.

| What | Where | Why |
| --- | --- | --- |
| Tidewell's own Python environment and its packages (audio maths, effects, loudness, MP3, WAV and MIDI writers) | `engine/.venv` inside the Tidewell folder | So Tidewell never touches your system Python |
| FluidSynth, the synthesiser that plays the built-in instruments | Windows: downloaded into the Tidewell folder. macOS: asks first, then installs it with Homebrew. Linux: tells you the package to install | Turns the written notes into sound |
| The desktop window's building blocks (Rust crates) | Rust's own cache and the Tidewell folder | Builds the app window once |
| Your tracks, library and settings | A **Tidewell** folder in your home folder | Where your music lives (you can choose another folder in Settings) |

The built-in instrument sounds come with Tidewell, including one realistic sound that needs no download: a Martin HD28
steel-string acoustic guitar (CC0, 3 MB). The sfizz player it needs is fetched the first time it plays (on an Apple
Silicon Mac, `run.py` builds it during setup). Realistic sound
libraries are optional: nothing is downloaded until you pick instruments in **Settings › Sound libraries**, and they go
into a folder you choose (see below).

## Making a track

**New track.** It starts blank: only **Free only** is picked. **Generate** stays off until you've filled in what a track
needs (a length, Standard or Realistic sound, at least one genre); the bar at the bottom says what's still missing.

1. **License** (at the top): **Free only** (sell the track anywhere, no credit needed), **Free + credit** (also sounds that ask to be credited; Tidewell writes the credit lines for you) or **Free + credit + Paid** (your own paid plugins and libraries too, under your licence for them). Everything below only offers sounds this choice allows.
2. **What are you making?** A mood, a use, a style or an artist, in your own words, then **Suggest settings**: Claude proposes genres, instruments and a length, which you can use or ignore. The track itself is always original. Optionally add a **Reference track** (WAV, FLAC, MP3, M4A or a screen recording): Tidewell measures it and the agents aim for its tempo, key and sound, never its melodies.
3. **Length and sound:** the length range, and **Standard** (every sound, including the small General MIDI set) or **Realistic** (real instruments only: real recordings and real synths, never General MIDI).
4. **Sound sources:** where the track's sounds may come from: **All** (the default), **Built in**, each downloaded library, your own libraries and each of your plugin sounds. Pick any to narrow it; clear every pick to go back to All. Suggest settings and the producer only use what you pick.
5. **Genres:** pick one or several (search them, or **Show all 86 genres**).
6. **Instruments** (optional): search, or **Browse all**; real instruments say **Real**. Once you pick some, choose **Use these, add others if needed** or **Only these**. On a Realistic track, picks that aren't real make **Generate** ask first (**Go back** or **Generate anyway**); the producer then uses the closest real instrument or leaves them out.
7. **Export:** one line from Settings (e.g. WAV + MP3 320 · 48 kHz · 24-bit); **Change** sets the files, sample rate and bit depth for this track only.

Press **Generate**. **Reset all** (top right) clears every choice; **Undo** in the message at the bottom brings them back.

**Producing.** The well fills up as the track comes together, and the steps (Concept, Structure, Sections, Audio,
Ready) tick off one by one; **Activity** (closed until you open it) lists everything the agents did, newest first.
When every section is accepted, the **Performer** plays each one as the session players would (breaths in wind lines,
notes inside each instrument's range, velocities that follow the phrase). While the audio is built, the **realism
check** listens to every part for notes that make no sound and pads that don't sit steady, and the Fixer corrects what
it heard (1 round, set in Settings). Then the **Mixer** listens to the measured mix and adjusts it (up to 3 rounds). At
the top you see which agent is working, for how long and what it's doing. Type a note there to steer the agents.
While the audio is built, you see which sound each part plays. If something goes wrong, a red panel tells you where it
stopped and what to do.

**How the agents play.** Drums are in every track whose genre is played with drums, unless you write "no drums".
Bends, slides and vibrato are rare and only where the style is built on them (a blues solo, a pedal steel, an 808
slide); acoustic and nylon guitars never hold a bend, and pads keep a steady level. Some tracks get a quiet **small
sounds** layer: a few claps, snaps or body hits that answer the groove. Each genre card lists the genre's real line-up.
Guitars that go through Tidewell's amp get one of two amps, picked by the producer for each part: **classic** (darker
and smoother) or **real cabinet** (one of four recorded guitar speaker cabinets; brighter and more aggressive). Rhythm
guitars can be recorded twice and put hard left and right, as in rock and metal records. The Mixer can switch them
after listening; that part is then played again.

**Stop and Resume.** Press **Stop** any time. A stopped track, or one that failed or was cut off when Tidewell closed,
can be picked up later with **Resume** (on the track's page or in the Library). Finished sections stay, and every agent
remembers what it already did.

**Your track.** When it's done, Tidewell opens the track so you can listen first. If you were working in another
window, a notification tells you it's ready. Claude suggests a name; keep it or rename it right away, or any time later
(the files are renamed too). On the track's page:

- the waveform is colored by section, with a chip per section; the chip playing shows a small play icon. Click a section's chip to pick it and play it from its start; click the chip again to clear it. Clicking the waveform only moves the playhead;
- under the name: genre, length, key, time signature and tempo, the **Version** menu, the license tag and the status. Click the name (or the pencil) to rename;
- **Rights:** every sound the track used, with its tier, licence, the exact licence sentence and where it was checked. The same list is in "*Your track* - rights.txt" next to the files;
- **Open files** opens the track's folder; **Files** lists the WAV, FLAC, MP3, MIDI, stems, the **Rights sheet** and the **Credits** file (when a sound asks to be credited);
- **Notes for the producer:** write what you hear and pin it to the **Whole track**, a section (its chip) or **a time** (type it, e.g. 1:03, or **Use the playing position**), then **Send to the Listener** (it replies in **Plain words** or **Musical detail**). It shows **Here's what I'll change**: your notes once at the top, then each change with its section, bars, time and instrument. Answer its question if it has one, drop anything you don't want, then **Proceed**, **Edit notes** or **Cancel**;
- **Render again** plays and mixes the track again from its notes with Tidewell's latest sounds and fixes. Nothing is replaced: each render gets its own folder (v1, v1-render2, v1-render3, …), and the **Version** menu lists every version and render with **Show files** and **Restore**;
- **⋮** has **Use as template** (start a new track with the same settings) and **Rename**.

**Library.** All your tracks in one place. Search, filter by the genres your tracks use, and click a row to open it.
Each row's **⋮** has **Resume** (for an unfinished track), **Rename**, **Use as template** (press **Generate** without
changes for a similar track, or tweak a few settings first) and **Delete…**, which deletes the track with every version,
render and file of it from your computer (it asks first and says how much room that frees).

**Settings.** Six tabs, and every change saves as you make it: **Claude**, **Agents** (one model for all agents, or
**Choose per agent**), **Producer** (review rounds before Tidewell asks you, realism check rounds, Mixer rounds, past
tracks the producer reads), **Notifications**, **Sound and export** (default files, sample rate, loudness, **Save stems** (one file per part, off by
default: they take most of a track's space; it applies to tracks made from then on, and tracks already made keep
their stems), where tracks are saved: it shows how much room your tracks take, and picking another folder offers to move every track there and
remove them from the old one, or to save only new tracks there) and **Sound libraries** (your plugins, downloadable libraries, your own libraries and what's built in).

### Sound libraries (optional)

**Your plugins** (top of Settings › Sound libraries). Instruments you own: VST3, and AU on a Mac. Tidewell never ships,
installs or shares them. It scans the standard plugin folders (`C:\Program Files\Common Files\VST3` on Windows;
`/Library/Audio/Plug-Ins/VST3` and `Components`, and the same under your home folder, on a Mac) plus any folder you add
with **Add folder…**. For each plugin found:

- its **tier** (Free, Free with credit or Paid; untagged plugins count as Paid),
- **Real instrument**: switch it on for a sampled instrument of real players; only then can Realistic tracks use it,
- a description for the agents (what it is, e.g. "orchestral strings library"),
- optional **presets** (`.vstpreset` files you saved from the plugin): each preset is its own sound, with its own description. Without a preset the plugin plays its default sound.

Plugin support works the same way for every VST3 or AU instrument, but it has not been tested with specific paid
libraries yet.

**Downloadable libraries.** Real instruments recorded by real players, played by the free [sfizz](https://sfz.tools/sfizz/) player.

1. Press **Browse…** and pick a folder for them (or type its path and press **Use this folder**). Pick one outside the Tidewell folder, and preferably not on your system drive (C: on Windows): libraries can take a few GB. Tidewell never picks one for you.
2. Search, or filter by instrument family, tier and **Downloaded** / **Not downloaded**. Each library has one button: **Download** (or **Download all N**), or **Remove** once it's downloaded. **Show the instruments** lists them, each with its own **Download** or **Remove**. To pick from several libraries at once, press **Select several**, tick the instruments (or **Select all**) and press **Download N selected**. They download one after another; you can cancel and resume.
3. The first download also fetches sfizz (Windows and Intel Macs), or builds it on Linux (needs `cmake` and a C++ compiler, about two minutes; you can also install your distribution's `sfizz` package). On an Apple Silicon Mac, `run.py` already built it during setup.

Every library's licence was read in its own repository at the exact version Tidewell downloads; the rights sheet
quotes it.

| Library | What's in it | Size | Tier |
| --- | --- | --- | --- |
| VS Chamber Orchestra 2 CE (Versilian Studios) | 25 orchestral instruments: string sections, solo violin, contrabass, harp, brass, woodwinds, upright piano, organ, timpani, mallets, bells | 1.1 GB | Free (CC0) |
| Arabic percussion (from the Versilian Community Sample Library) | Darbuka, frame drum, finger cymbals | 11 MB | Free (CC0) |
| Virtuosity Drums · Big Rusty Drums | Acoustic kit (jazz, pop, funk) · big rock kit | 443 MB · 193 MB | Free (CC0) |
| Splendid Grand Piano · Osiris Piano | Steinway grand · Osiris piano | 77 MB · 483 MB | Free (public domain · CC0) |
| Black And Green Guitars | Gretsch and Hofner electric guitars, clean or through Tidewell's crunch and high-gain amp, including palm-muted chugs | 508 MB | Free (CC0) |
| Shinyguitar | Archtop guitar recorded acoustically with a microphone (fingerpicking, chords; chill and jazz) | 230 MB | Free (CC0) |
| Black And Blue Basses · Meatbass · Karoryfer x bigcat cello · Bear Sax · jSteelDrum | Electric bass, double bass, cello, baritone sax, steel drum | 471 MB · 128 MB · 124 MB · 133 MB · 39 MB | Free (CC0 · Unlicense) |
| jRhodes3d · Emilyguitar · Weresax | Rhodes Mark I electric piano · flatwound electric guitar through Tidewell's clean amp (jazz, soul) · alto sax | 38 MB · 125 MB · 202 MB | Free (music made with them is CC0) |
| Erhu · Hungarian zither | Chinese two-string fiddle · zither strummed over G drones | 28 MB · 178 MB | Free (CC0) |
| FreePats synths (13 libraries) | Synth pads (choir, sweep, new-age, bowed), synth strings, leads (square, fifths, calliope, bass and lead), basses (80s FM, DX7) | 68 MB together | Free (CC0) |
| Caveman Cosmonaut (Karoryfer) | Analog synth: 13 programs (pads, basses, leads, keys) | 107 MB | Free (CC0) |
| Cowsynth (Karoryfer) | Sampled synth: 16 programs (pads, plucks, organs) | 15 MB | Free (CC0) |
| Body percussion | Claps, snaps, chest and thigh hits, mouth clicks, for the small-sounds layer | 62 MB | Free (CC0) |
| Salamander Grand Piano v3 · Naked Drums · MTG Solo Saxophones | Yamaha grand, multi-mic drum kit, soprano to baritone saxes | 748 MB · 359 MB · 111 MB | Free with credit (CC BY) |
| Greg Sullivan's E-Pianos · G-Town Church mandolin | Wurlitzer EP200, Yamaha CP80, Hohner Pianet T · mandolin | 21 MB · 10 MB | Free with credit (CC BY 3.0 · CC Sampling Plus) |

**Your own libraries:** press **Add library** and pick any folder of SFZ instruments you have, give it a name, a tier
and (if its license asks) a credit line. You are responsible for what its license allows.

**Built in, no download:**

- Martin HD28 steel-string acoustic guitar (Discord SFZ GM bank, by Jeff Learman), Free (CC0): a real recording, used only when nothing better is installed;
- 10 Tidewell synths made in code (warm, glass and string-machine pads, a dark drone, analog and sub basses, soft and square leads, FM keys, a pluck): real synths, so Realistic tracks may use them;
- 38 real rooms and halls (Voxengo IM Reverbs by Aleksey Vaneev, 6.9 MB, royalty-free for any purpose): the producer places the track in one, chosen by its measured decay time. Tidewell ships the pack's own zip unaltered, as its licence asks;
- real recordings of rain ("Rain.wav" by idomusics) and ocean waves (Félix Blume, Punta Allen, Mexico), both CC0 from Freesound: Realistic tracks may use them. A track longer than a recording gets it joined from different stretches with smooth crossfades;
- vinyl crackle made in code, for Standard tracks only (it imitates a record, so it isn't real);
- the General MIDI set (GeneralUser GS): every instrument, small and fast, for Standard tracks.

## What's included

- **86 genres in 11 groups:** calm and ambient, chill and lo-fi, rock and metal, electronic, hip-hop, pop, funk and soul, jazz, blues and country, Latin and world (including Arabic pop and Arabic classical), classical, film and games, and functional music (workout, corporate, kids, comedy). Each genre card lists its real line-up.
- **288 built-in sounds:** all 128 General MIDI instruments, 133 variation sounds, 13 drum kits, 10 synths made in code, the Martin acoustic guitar, real recordings of rain and ocean waves, and vinyl crackle made in code, plus 38 real rooms.
- **39 optional libraries** (above), downloaded instrument by instrument.
- **Your own plugins:** any VST3 or AU instrument you own, with its tier, Real switch and presets.

### Free plugins that work well with Tidewell

Tidewell plays 64-bit **VST3** (and AU on macOS) instruments. These are free, and their makers allow you to sell music
made with them. Set their tier to **Free** in Settings once installed; switch **Real instrument** on only for sampled
instruments of real players (not for synths).

| Plugin | What it is | License | Get it |
| --- | --- | --- | --- |
| Surge XT | Huge hybrid synth: pads, leads, basses, FX | GPL-3.0; its FAQ says the music you make with it is yours to sell | [surge-synthesizer.github.io](https://surge-synthesizer.github.io/) |
| Vital (Basic, free) | Wavetable synth for EDM, pop and film sounds | Free plan; music made with it may be used commercially | [vital.audio](https://vital.audio/) |
| Odin 2 | Analog-style synth: warm basses, leads, pads | GPL-3.0 | [thewavewarden.com/odin2](https://thewavewarden.com/odin2) |
| Dexed | Yamaha DX7 FM synth: 80s electric pianos, bells, basses | GPL-3.0 | [asb2m10.github.io/dexed](https://asb2m10.github.io/dexed/) |
| Splice INSTRUMENT (formerly Spitfire LABS) | Free sampled instruments: soft pianos, strings, choirs and more | Royalty free; commercial recordings are allowed | [splice.com/instrument](https://splice.com/instrument) |

Always check a plugin's own license page before you sell music made with it; licenses can change.

## Your music is yours

Tidewell is free and open source, and it always will be. Nothing you make with it belongs to this project.

Every track gets one of three tiers, the strictest among the sounds it used:

| Tier | What you may do with the track |
| --- | --- |
| **Free** | Use it, publish it, monetize it (YouTube, streams, stores, games, client work) with no credit, fee or permission needed |
| **Free with credit** | The same, but credit the sounds that ask for it. The rights sheet and "*Your track* - credits.txt" have the exact lines to paste where you publish it |
| **Paid** | It uses a sound you hold your own licence for (a paid plugin or library): you may use it as that licence allows |

| What | Its licence |
| --- | --- |
| The built-in instrument sounds (GeneralUser GS 2.0.3) | *"full use in music production, including the ability to make profit from musical recordings"* (see `engine/assets/soundfonts/GeneralUser-GS-LICENSE.txt`). Free |
| Tidewell's own synths and vinyl crackle | Made in code; no conditions. Free |
| The rain and ocean recordings | "Rain.wav" by idomusics and "Waves from the sea on the beach in Punta Allen" by Félix Blume, both CC0 on Freesound: *"You can copy, modify, distribute and perform the sound, even for commercial purposes"* (see `engine/assets/recordings/LICENSE.txt`). Free |
| The real rooms (Voxengo IM Reverbs) | *"royalty-free for any purpose, including commercial usage"* (the pack's `license.txt`). Free |
| Downloadable libraries | Each one's own licence, quoted on the rights sheet: CC0, public domain or Unlicense (Free), CC BY (Free with credit) |
| Your own plugins and libraries | Their licences apply. You choose their tier; untagged plugins count as Paid |

Tracks made before 0.6.0 may show **Non-commercial**: that tier is no longer offered. Pick **Free only** on New track to
keep a track sellable with no strings attached.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| `'py' is not recognized` or `python3: command not found` | Use `python run.py` instead. If that fails too, install Python from [python.org](https://www.python.org/downloads/) and tick **Add python.exe to PATH** on Windows |
| "Claude Code not ready" in the sidebar | Install Claude Code, run `claude` once in a terminal to sign in, then press **Check again** in Settings |
| "FluidSynth … could not be loaded" | Run the same command with `--setup` added (for example `py run.py --setup`) to set it up again |
| `cargo` not found | Install Rust from [rustup.rs](https://rustup.rs), open a new terminal, and run Tidewell again |
| Linux: the window won't build | Install WebKitGTK 4.1 (`run.py` prints the exact package for your system) |
| A track failed | Open **Details for troubleshooting** in the red panel and include that text if you report an issue |
| "Realistic sounds need the sfizz player" | Open **Settings › Sound libraries** and download any instrument; sfizz comes with it. On Linux, install `cmake` and a C++ compiler, or your distribution's `sfizz` package. On Apple Silicon Macs, run `brew install cmake` and `xcode-select --install`, then `python3 run.py --setup` to build it |
| Mac: "This Python is an Intel build running through Rosetta" | Install an Apple Silicon Python (`brew install python@3.13` from Apple Silicon Homebrew, or python.org's macOS installer) and run `python3 run.py` with it. `run.py` remakes Tidewell's Python environment by itself |
| Mac: "The Homebrew found is the Intel one" | Install Apple Silicon Homebrew from [brew.sh](https://brew.sh) (it goes in `/opt/homebrew`), run the two lines it prints, then run Tidewell again |
| Mac: a plugin says "Can't load" in Settings | It's Intel-only. Get the Universal or Apple Silicon version from its maker; Tidewell can't load Intel-only plugins on Apple Silicon |
| A library download stopped | Press **Download** again: finished files are kept and it picks up where it stopped |

## Uninstall

Delete the Tidewell folder. Your tracks stay in the **Tidewell** folder in your home folder, and any sound libraries
stay in the folder you picked for them, until you delete those too.

## Contributing

Ideas, bug reports and pull requests are welcome. [DEVELOPING.md](DEVELOPING.md) explains how Tidewell is built, how to
run its tests and how to add genres and instruments.

## License

Tidewell's code is GPL-3.0-or-later (see [LICENSE](LICENSE)): free to use, study, change and share, and changed
versions you share must stay open too. The music you make is yours, whatever license the code has.
