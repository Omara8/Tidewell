"""Lists every preset in the bundled soundfont and marks the ones already in Tidewell's instrument catalog.

    python tools/list_soundfont_presets.py             # everything
    python tools/list_soundfont_presets.py --missing   # only presets not in the catalog yet
    python tools/list_soundfont_presets.py --search oud lute

Run from the engine folder with the engine's Python.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tidewell import paths  # noqa: E402
from tidewell.render import instruments  # noqa: E402
from tidewell.render.synthesis import _prepare_fluidsynth_library  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--missing", action="store_true", help="only presets not in the catalog")
    parser.add_argument("--search", nargs="*", default=[], help="words to look for in preset names")
    arguments = parser.parse_args()

    _prepare_fluidsynth_library()
    import fluidsynth

    synth = fluidsynth.Synth()
    soundfont = synth.sfload(str(paths.default_soundfont()))
    in_catalog = {
        (128 if instrument.kind == "drums" else instrument.bank, instrument.program): instrument.identifier
        for instrument in instruments.SOUNDFONT_INSTRUMENTS
    }
    words = [word.lower() for word in arguments.search]
    print(f"{'bank':>4} {'program':>7}  {'preset':28} catalog id")
    for bank in range(0, 129):
        for program in range(128):
            name = synth.sfpreset_name(soundfont, bank, program)
            if not name:
                continue
            identifier = in_catalog.get((bank, program), "")
            if arguments.missing and identifier:
                continue
            if words and not any(word in name.lower() for word in words):
                continue
            print(f"{bank:>4} {program:>7}  {name:28} {identifier}")
    synth.delete()
    return 0


if __name__ == "__main__":
    sys.exit(main())
