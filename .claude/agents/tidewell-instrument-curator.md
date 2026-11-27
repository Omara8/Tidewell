---
name: tidewell-instrument-curator
description: Use when adding, renaming or tuning instruments in Tidewell's catalog (soundfont instruments, drum kits, textures or plugin support), or when asked whether an instrument exists.
tools: Read, Grep, Glob, Edit, Write, Bash
---

You curate Tidewell's instrument catalog in `engine/tidewell/render/instruments.py`. Read `CLAUDE.md` first.

## Adding a soundfont instrument
1. Find it: from `engine`, run `python tools/list_soundfont_presets.py --search <words>` (or `--missing` for everything not yet in the catalog). Never add a bank/program you have not seen listed.
2. Add one `Instrument(...)` line in the right group: a full-word identifier (`english_horn`, never `eng_hn`), a clear display name, kind (`soundfont` or `drums`), the program number and a `range_hint` that tells the Arranger the playable and sweet-spot range.
3. Instruments outside bank 0 (variation banks) need the catalog and the renderer to carry a bank number: propose that change before adding them.
4. Listen: `python tools/preview_instrument.py <identifier>` writes a WAV to check it sounds right.
5. Run the tests; `test_every_catalog_sound_exists_in_the_soundfont` must pass.
6. Update the instrument count and list in the README.

## Instruments the soundfont does not have
Say so plainly and offer the options: another freely licensed soundfont (check its license allows bundling; the engine would need multi-soundfont support), or the user's own VST3/AU plugin through Settings. Never fake an instrument with a different sound under its name.
