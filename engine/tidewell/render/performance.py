"""0.6.0: what a real player of each instrument can and would play, checked on the written notes.

Two kinds of finding:
- rules (`rule_problems`): written notes a player of that instrument never plays. The part is sent back at once,
  like a piano bend: a held bend on an acoustic guitar, a pad whose level jumps around inside a section.
- performer findings (`performer_findings`): things a player would change (a wind line with no breath, a chord on
  a one-note instrument, notes outside the instrument's range, a run of identical velocities, more drum hits at
  once than a drummer has limbs). They go to the Performer agent, which decides what to change.
"""

from __future__ import annotations

import re

from . import instruments as instrument_catalog
from .instruments import Instrument

# Plucked acoustic instruments: their strings can be pushed a little, but never bent and held like an electric.
ACOUSTIC_PLUCKED = {
    "nylon_guitar", "steel_guitar", "twelve_string_guitar", "martin_acoustic_guitar", "shinyguitar_acoustic",
    "ukulele", "mandolin", "gtown_mandolin",
}
# One note at a time (a chord needs several players).
ONE_NOTE_FAMILIES = {"Reeds", "Brass", "Flutes and pipes"}
# Families whose players breathe: a phrase needs a gap now and then.
BREATHING_FAMILIES = {"Reeds", "Brass", "Flutes and pipes"}
BREATH_BEATS = 16.0  # the longest a wind or brass line runs without a gap before a player has to breathe
SAME_VELOCITY_RUN = 8  # this many notes in a row at one velocity sound programmed
DRUM_LIMBS = 4  # two hands and two feet
PAD_LEVEL_MOVE = 30  # inside a section a pad's level moves at most this much (a gentle breath, never a pump)

NOTE_NAMES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def is_acoustic_plucked(instrument: Instrument) -> bool:
    return instrument.identifier in ACOUSTIC_PLUCKED


def is_pad(instrument: Instrument) -> bool:
    return instrument_catalog.family(instrument) == "Synth pads" or "pad" in instrument.identifier


def _midi(name: str) -> int | None:
    match = re.fullmatch(r"([A-G])([#b]?)(-?\d)", name.strip())
    if not match:
        return None
    letter, accidental, octave = match.groups()
    return 12 * (int(octave) + 1) + NOTE_NAMES[letter] + (1 if accidental == "#" else -1 if accidental == "b" else 0)


def playable_range(instrument: Instrument) -> tuple[int, int] | None:
    """The lowest and highest MIDI note from the instrument's range hint ("E2-B5; ..."), or None when it has none."""
    match = re.match(r"\s*([A-G][#b]?-?\d)\s*-\s*([A-G][#b]?-?\d)", instrument.range_hint or "")
    if not match:
        return None
    low, high = _midi(match.group(1)), _midi(match.group(2))
    return (low, high) if low is not None and high is not None and low <= high else None


def _beat(value: float) -> str:
    return f"{value:g}"


def rule_problems(instrument: Instrument, events: list, controls: list, fade_allowed: bool = False) -> list[str]:
    """Written notes a player of this instrument never plays (sent back to the agent that wrote them)."""
    name = instrument_catalog.short_label(instrument)
    problems = []
    if is_acoustic_plucked(instrument):
        for control in controls:
            if control.kind == "bend" and abs(control.values[1]) > 0.01:
                problems.append(f"a {name} can't bend a note and hold it (bend at beat {_beat(control.start)} ends at "
                                f"{control.values[1]:g}): take it out, or end it at 0 for a quick push that comes back")
            elif control.kind == "bend" and max(abs(control.values[0]), abs(control.values[1])) > 0.5:
                problems.append(f"a {name} only pushes a string a little (bend at beat {_beat(control.start)} goes beyond "
                                f"half a semitone): keep it within 0.5 or take it out")
    if is_pad(instrument) and not fade_allowed:
        for control in controls:
            if control.kind == "level" and abs(control.values[0] - control.values[1]) > PAD_LEVEL_MOVE:
                problems.append(f"a pad holds a steady level: the level line at beat {_beat(control.start)} moves from "
                                f"{control.values[0]:g} to {control.values[1]:g} (keep moves inside a section within "
                                f"{PAD_LEVEL_MOVE}; fade in or out only in the track's first or last section)")
    return problems


def performer_findings(instrument: Instrument, events: list, controls: list, beats_per_bar: float) -> list[str]:
    """What a player of this instrument would change, in plain words with bars, for the Performer agent."""
    family = instrument_catalog.family(instrument)
    bar = lambda beat: int(beat // beats_per_bar) + 1  # noqa: E731 - a one-line conversion
    findings = []
    pitched = [event for event in events if event.pitch is not None]
    limits = playable_range(instrument)
    if limits and instrument.kind != "drums" and family != "Drum kits":
        outside = sorted({bar(event.start) for event in pitched if not limits[0] <= event.pitch <= limits[1]})
        if outside:
            findings.append(f"notes outside the {instrument_catalog.short_label(instrument)}'s range "
                            f"({instrument.range_hint.split(';')[0].strip()}) in bars {', '.join(map(str, outside))}: they may not sound at all")
    starts: dict[float, int] = {}
    for event in pitched:
        starts[round(event.start, 3)] = starts.get(round(event.start, 3), 0) + 1
    if family in ONE_NOTE_FAMILIES:
        chords = sorted({bar(start) for start, count in starts.items() if count > 1})
        if chords:
            findings.append(f"chords on a one-note instrument in bars {', '.join(map(str, chords))}: one player plays one note at a time")
    if family == "Solo strings":
        chords = sorted({bar(start) for start, count in starts.items() if count > 2})
        if chords:
            findings.append(f"more than two notes at once on a solo string instrument in bars {', '.join(map(str, chords))}: double stops at most")
    if family in ("Drum kits",) or instrument.kind == "drums" or (instrument.kind == "sfz" and instrument.drums):
        crowded = sorted({bar(start) for start, count in starts.items() if count > DRUM_LIMBS})
        if crowded:
            findings.append(f"more than {DRUM_LIMBS} drum hits at once in bars {', '.join(map(str, crowded))}: a drummer has two hands and two feet")
    if family in BREATHING_FAMILIES and pitched:
        ordered = sorted(pitched, key=lambda event: event.start)
        phrase_start, phrase_end = ordered[0].start, ordered[0].start + ordered[0].length
        for event in ordered[1:]:
            if event.start - phrase_end >= 0.25:
                phrase_start = event.start
            phrase_end = max(phrase_end, event.start + event.length)
            if phrase_end - phrase_start > BREATH_BEATS:
                findings.append(f"a line with no breath from bar {bar(phrase_start)} to bar {bar(phrase_end)}: a player needs a short gap to breathe")
                phrase_start = phrase_end  # report each breathless stretch once
    run, longest_at = 1, None
    ordered = sorted(pitched, key=lambda event: event.start)
    for previous, event in zip(ordered, ordered[1:]):
        run = run + 1 if event.velocity == previous.velocity else 1
        if run == SAME_VELOCITY_RUN and longest_at is None:
            longest_at = bar(event.start)
    if longest_at is not None:
        findings.append(f"{SAME_VELOCITY_RUN} or more notes in a row at one velocity around bar {longest_at}: a player never hits them all the same")
    return findings
