"""Renders a short phrase with one catalog instrument so you can hear it before using it in a track.

    python tools/preview_instrument.py cello
    python tools/preview_instrument.py koto --notes "D4 0 1 80\\nF4 1 1 70\\nA4 2 2 75" --tempo 70
    python tools/preview_instrument.py drum_kit --notes "36 0 0.5 90\\n38 1 0.5 80"

Writes preview-<instrument>.wav in the current folder (dry, no effects, normalised to -1 dBFS).
Run from the engine folder with the engine's Python.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402
import soundfile  # noqa: E402

from tidewell import notes as notation  # noqa: E402
from tidewell import paths  # noqa: E402
from tidewell.render import instruments  # noqa: E402
from tidewell.render.arrangement import PartTimeline, TimedEvent  # noqa: E402
from tidewell.render.synthesis import render_soundfont, render_texture  # noqa: E402

DEFAULT_PHRASE = "C4 0 1 80\nE4 1 1 72\nG4 2 1 76\nC5 3 3 82\nG4 6 1 66\nE4 7 1 62\nC4 8 4 70"
DEFAULT_SWELLS = "swell 0 8 90\nswell 6 8 70"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("instrument", help="catalog id, e.g. cello, koto, drum_kit, seashore")
    parser.add_argument("--notes", help="note lines in Tidewell notation (use \\n between lines)")
    parser.add_argument("--tempo", type=float, default=80.0)
    arguments = parser.parse_args()

    catalog = instruments.catalog({"instrument_sounds": "builtin"})
    if arguments.instrument not in catalog:
        print(f"Unknown instrument '{arguments.instrument}'. Known: {', '.join(catalog)}")
        return 1
    instrument = catalog[arguments.instrument]
    text = (arguments.notes or (DEFAULT_SWELLS if instrument.kind == "texture" else DEFAULT_PHRASE)).replace("\\n", "\n")
    seconds_per_beat = 60.0 / arguments.tempo
    events = notation.parse(text)
    timeline = PartTimeline(instrument.identifier)
    for event in events:
        timeline.events.append(TimedEvent(event.pitch, event.start * seconds_per_beat, (event.start + event.length) * seconds_per_beat, event.velocity, event.kind))
    sample_rate = 44100
    end = max(event.end_seconds for event in timeline.events) + 3.0
    total = int(end * sample_rate)
    if instrument.kind == "texture":
        audio = render_texture(timeline, instrument, sample_rate, total, seed=1)
    else:
        audio = render_soundfont(timeline, instrument, sample_rate, total, paths.default_soundfont())
    peak = float(np.max(np.abs(audio))) or 1.0
    audio = audio / peak * 10 ** (-1 / 20)
    output = Path(f"preview-{instrument.identifier}.wav")
    soundfile.write(str(output), audio, sample_rate, subtype="PCM_24")
    print(f"Wrote {output.resolve()} ({end:.1f} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
