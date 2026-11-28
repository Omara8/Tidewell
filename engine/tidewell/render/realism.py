"""0.6.0: the realism check listens to every played part before the mix and reports what a listener would hear as
wrong, so the Fixer can correct the notes and the parts are played again.

It hears two things in the audio itself:
- silent notes: a note was written but the instrument made (almost) no sound, usually because the note is outside
  the range the instrument was recorded in;
- unsteady pads: a pad's level jumps around inside a section instead of holding steady.
"""

from __future__ import annotations

import numpy as np

from .. import timing
from . import instruments as instrument_catalog
from .performance import is_pad

SILENT_DB = -60.0  # a note quieter than this (relative to the part's loudest moment) made no real sound
SILENT_SHARE = 0.5  # a section is reported when at least this share of a part's notes in it are silent
PAD_SWING_DB = 9.0  # a pad whose held level moves more than this inside one section isn't steady
WINDOW_SECONDS = 0.5


def _decibels(value: float) -> float:
    return 20.0 * float(np.log10(max(value, 1e-12)))


def _rms(audio: np.ndarray, start: int, end: int) -> float:
    piece = audio[max(0, start):max(start + 1, end)]
    return float(np.sqrt(np.mean(np.square(piece)))) if piece.size else 0.0


def _bars(times: dict, sections_by_name: dict, start_seconds: float, end_seconds: float) -> str:
    """The bars a stretch of time covers, counted inside the section (bar 1 is the section's first bar)."""
    span = max(1e-6, times["end_seconds"] - times["start_seconds"])
    bars = sections_by_name[times["name"]]["bars"]
    first = int((start_seconds - times["start_seconds"]) / span * bars) + 1
    last = int((min(end_seconds, times["end_seconds"]) - times["start_seconds"] - 1e-6) / span * bars) + 1
    first, last = max(1, min(bars, first)), max(1, min(bars, last))
    return f"{first}" if first == last else f"{first}-{last}"


def findings(parts: dict[str, np.ndarray], timelines: dict, playing: dict, sections: list[dict], section_times: list[dict],
             sample_rate: int, settings: dict | None = None) -> list[dict]:
    """What the realism check heard, one entry per part and section: {section, part, bars, problem, suggestion}.
    A section that repeats another reports under the section it copies, since that is where its notes live."""
    by_name = {section["name"]: section for section in sections}
    found: list[dict] = []
    for part, audio in parts.items():
        instrument = playing.get(part)
        timeline = timelines.get(part)
        if instrument is None or timeline is None or instrument.kind == "texture" or not len(audio):
            continue
        mono = np.abs(audio).mean(axis=1) if audio.ndim > 1 else np.abs(audio)
        loudest = float(mono.max()) if mono.size else 0.0
        if loudest <= 0:
            continue
        label = instrument_catalog.short_label(instrument)
        for times in section_times:
            source = timing.copied_from(by_name[times["name"]]) or times["name"]
            notes = [event for event in timeline.events
                     if event.pitch is not None and times["start_seconds"] <= event.start_seconds < times["end_seconds"]]
            if notes:
                silent = [event for event in notes
                          if _decibels(_rms(mono, int(event.start_seconds * sample_rate), int(min(event.end_seconds, event.start_seconds + 0.3) * sample_rate)) / loudest) < SILENT_DB]
                if len(silent) >= max(1, SILENT_SHARE * len(notes)):
                    low, high = min(event.pitch for event in silent), max(event.pitch for event in silent)
                    found.append({
                        "section": source, "part": part,
                        "bars": _bars(times, by_name, silent[0].start_seconds, silent[-1].end_seconds),
                        "problem": f"{len(silent)} of {len(notes)} notes made no sound on the {label} (MIDI {low}-{high}): they are probably outside the range it was recorded in",
                        "suggestion": f"move them into the {label}'s range ({instrument.range_hint.split(';')[0].strip() or 'see the catalog'}) or give them to another part",
                    })
            if is_pad(instrument) and notes and times is not section_times[0] and times is not section_times[-1]:
                window = int(WINDOW_SECONDS * sample_rate)
                levels = []
                for start in range(int(times["start_seconds"] * sample_rate), int(times["end_seconds"] * sample_rate) - window, window):
                    seconds = start / sample_rate
                    if any(event.start_seconds <= seconds and event.end_seconds >= seconds + WINDOW_SECONDS for event in notes):
                        level = _rms(mono, start, start + window)
                        if level > 0:
                            levels.append(_decibels(level / loudest))
                if len(levels) >= 4 and max(levels) - min(levels) > PAD_SWING_DB:
                    found.append({
                        "section": source, "part": part, "bars": _bars(times, by_name, times["start_seconds"], times["end_seconds"]),
                        "problem": f"the pad's held level swings by {max(levels) - min(levels):.0f} dB inside the section: it should sit steady under the music",
                        "suggestion": "even out its velocities and level lines so the held chords stay at one level",
                    })
    # A repeated section is heard again under the section it copies: report each problem once.
    unique, seen = [], set()
    for item in found:
        key = (item["section"], item["part"], item["problem"])
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique
