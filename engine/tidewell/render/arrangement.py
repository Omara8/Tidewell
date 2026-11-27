"""Expands the agreed structure into one timeline per part: repeats are copied from their source with the
Producer-agreed variation (muted parts, volume changes, transposition), each section in its own meter, with the
concept's swing and humanizing applied. Purely mechanical."""

from __future__ import annotations

from dataclasses import dataclass, field

from .. import notes as notation
from .. import timing


@dataclass
class TimedEvent:
    pitch: int | None
    start_seconds: float
    end_seconds: float
    velocity: int
    kind: str
    cents: int = 0


@dataclass
class TimedControl:
    """An expression line in seconds: pedal, level (values from, to), bend (semitones from, to) or vibrato (depth in
    cents, speed per second)."""

    kind: str
    start_seconds: float
    end_seconds: float
    values: tuple[float, ...] = ()


# How articulations change a note (a player's habits, in seconds and velocity steps)
STACCATO_SHARE = 0.45  # a staccato note sounds for this share of its written length
MUTE_SHARE = 0.35  # a palm-muted note is shorter still, and a little softer
MUTE_VELOCITY = -10
LEGATO_OVERLAP_SECONDS = 0.035  # a legato note rings into the next one
ACCENT_VELOCITY = 14
GHOST_VELOCITY = 34  # a ghost note is never louder than this
FLAM_GRACE_SECONDS = 0.028  # the grace hit before a flam's main hit
FLAM_GRACE_SHARE = 0.55
ROLL_HIT_BEATS = 1 / 8  # a roll is 32nd notes...
ROLL_FASTEST_SECONDS = 0.045  # ...but never faster than a drummer's hands
STRUM_STEP_SECONDS = 0.014  # time between strings in a strum or between notes of a rolled chord
SLIDE_LONGEST_SECONDS = 0.09


@dataclass
class GainSegment:
    start_seconds: float
    end_seconds: float
    gain_db: float


@dataclass
class PartTimeline:
    name: str
    events: list[TimedEvent] = field(default_factory=list)
    gains: list[GainSegment] = field(default_factory=list)
    controls: list[TimedControl] = field(default_factory=list)
    exact: bool = False  # a machine-exact part (a drum machine, an arpeggiator): every hit identical on purpose


def expand(sections: list[dict], notes_by_section: dict[str, dict[str, str]], tempo: float, part_names: list[str], concept: dict | None = None, seed: str = "") -> dict[str, PartTimeline]:
    """concept supplies the meter (sections may override it), `swing` (50-75, with `swing_grid` 8th or 16th),
    `humanize` (0-100) and `band_drift` (0-100); each part may have a `feel` (behind_ms, looseness, chord_spread_ms)
    and a drum part a `pocket` (ms per kit piece). Parts can opt out with `"humanize": false` (a drum machine)."""
    concept = concept or {}
    seconds_per_beat = 60.0 / tempo
    clock = timing.tempo_map(sections, tempo, concept, seed)
    timelines = {name: PartTimeline(name) for name in part_names}
    for part in concept.get("parts", []):
        if part.get("name") in timelines and part.get("humanize") is False:
            timelines[part["name"]].exact = True
    by_name = {section["name"]: section for section in sections}
    swing_amount = concept.get("swing")
    swing_grid = concept.get("swing_grid", "8th")
    humanize_amount = concept.get("humanize", 0)
    exact_parts = {part["name"] for part in concept.get("parts", []) if part.get("humanize") is False}
    humanizers = {name: timing.Humanizer(0 if name in exact_parts else humanize_amount, f"{seed}:{name}") for name in part_names}
    part_settings = {part["name"]: part for part in concept.get("parts", [])}
    feels = {name: timing.Feel(part_settings.get(name, {}), concept, f"{seed}:{name}:feel") for name in part_names}
    beat_offset = 0.0
    for section in sections:
        source_name = timing.copied_from(section) or section["name"]
        source = by_name[source_name]
        variation = (section.get("variation") or {}) if section.get("repeat_of") else {}
        dropped = set(variation.get("drop_parts") or [])
        # a rewritten repeat is written in its own key by the Arranger; only a copy is transposed
        transpose = int(variation.get("transpose") or 0) if timing.copied_from(section) else 0
        volume_changes = variation.get("volume_db") or {}
        beats = timing.section_beats(section, concept)
        swings = timing.parse_meter(timing.section_meter(section, concept))[1] in (2, 4)  # compound meters (6/8, 12/8) already swing
        section_start = clock.seconds(beat_offset)
        section_end = clock.seconds(beat_offset + beats)
        playing = [part for part in section.get("parts", []) if part in source.get("parts", []) and part not in dropped]
        for part in playing:
            text = notes_by_section.get(source_name, {}).get(part)
            if not text or part not in timelines:
                continue
            humanizer = humanizers[part]
            events, controls = notation.parse_all(text)

            def to_seconds(beat: float) -> float:
                if swings and swing_amount:
                    beat = timing.swing(beat, swing_amount, swing_grid)
                return clock.seconds(beat_offset + beat)

            for control in controls:
                start = to_seconds(control.start)
                timelines[part].controls.append(TimedControl(control.kind, start, max(start + 0.01, to_seconds(control.start + control.length)), control.values))
            timelines[part].events.extend(_play(events, humanizer, feels[part], to_seconds, transpose, seconds_per_beat, timelines[part]))
            change = float(volume_changes.get(part, 0.0) or 0.0)
            if change:
                timelines[part].gains.append(GainSegment(section_start, section_end, change))
        beat_offset += beats
    for timeline in timelines.values():
        timeline.events.sort(key=lambda event: (event.start_seconds, event.pitch or 0))
    return timelines


def _play(events: list, humanizer: timing.Humanizer, feel: timing.Feel, to_seconds, transpose: int, seconds_per_beat: float, timeline: PartTimeline) -> list[TimedEvent]:
    """Turns one section's written notes into timed events: placed with the part's feel, each articulation played
    the way a player would, chords rolled with the part's chord spread."""
    played: list[TimedEvent] = []
    strums: dict[tuple[float, str], list[TimedEvent]] = {}
    chords: dict[float, list[TimedEvent]] = {}
    previous_pitch = None
    for event in sorted(events, key=lambda item: (item.start, item.pitch or 0)):
        pitch = event.pitch
        if pitch is not None and transpose:
            pitch = min(127, max(0, pitch + transpose))
        shift = feel.offset(to_seconds(event.start), pitch) if event.kind == "note" else 0.0
        start = max(0.0, to_seconds(event.start) + shift)
        end = max(start + 0.005, to_seconds(event.start + event.length) + shift)
        velocity = humanizer.velocity(event.velocity) if event.kind == "note" else event.velocity
        articulations = set(event.articulations)
        if "staccato" in articulations:
            end = start + max(0.02, (end - start) * STACCATO_SHARE)
        if "mute" in articulations:
            end = start + max(0.02, (end - start) * MUTE_SHARE)
            velocity += MUTE_VELOCITY
        if "legato" in articulations:
            end += LEGATO_OVERLAP_SECONDS
        if "accent" in articulations:
            velocity += ACCENT_VELOCITY
        if "ghost" in articulations:
            velocity = min(velocity, GHOST_VELOCITY)
        velocity = max(1, min(127, velocity))
        if "slide" in articulations and pitch is not None and previous_pitch is not None and previous_pitch != pitch:
            distance = max(-notation.BEND_RANGE_SEMITONES, min(notation.BEND_RANGE_SEMITONES, previous_pitch - pitch))
            slide_end = start + min(SLIDE_LONGEST_SECONDS, (end - start) / 3)
            timeline.controls.append(TimedControl("bend", start, slide_end, (distance, 0.0)))
        if "flam" in articulations and pitch is not None:
            grace = max(0.0, start - FLAM_GRACE_SECONDS)
            played.append(TimedEvent(pitch, grace, grace + 0.03, max(1, int(velocity * FLAM_GRACE_SHARE)), event.kind, event.cents))
        if "roll" in articulations and pitch is not None:
            step = max(ROLL_FASTEST_SECONDS, ROLL_HIT_BEATS * seconds_per_beat)
            hit, index = start, 0
            while hit < end - step / 2:
                # a roll breathes: alternating hands, a little louder towards its end
                level = velocity * (0.72 + 0.28 * (hit - start) / max(end - start, 0.001)) * (1.0 if index % 2 == 0 else 0.9)
                played.append(TimedEvent(pitch, hit, hit + step * 0.9, max(1, min(127, int(level))), event.kind, event.cents))
                hit += step
                index += 1
            previous_pitch = pitch
            continue
        timed = TimedEvent(pitch, start, end, velocity, event.kind, event.cents)
        direction = "down" if "down" in articulations else "up" if "up" in articulations else ""
        if direction and pitch is not None:
            strums.setdefault((event.start, direction), []).append(timed)
        elif pitch is not None and "flam" not in articulations:
            chords.setdefault(event.start, []).append(timed)
        played.append(timed)
        if pitch is not None:
            previous_pitch = pitch
    # a strum or rolled chord: strings one after another, low to high (down) or high to low (up)
    for (_, direction), chord in strums.items():
        ordered = sorted(chord, key=lambda item: item.pitch, reverse=direction == "up")
        for index, note in enumerate(ordered):
            offset = index * STRUM_STEP_SECONDS
            note.start_seconds += offset
            note.end_seconds = max(note.end_seconds, note.start_seconds + 0.02)
    # any other chord: rolled from its lowest note up by the part's chord spread (0 = all at once)
    for chord in chords.values():
        for note, offset in zip(sorted(chord, key=lambda item: item.pitch), feel.chord_offsets(len(chord))):
            note.start_seconds += offset
            note.end_seconds = max(note.end_seconds, note.start_seconds + 0.02)
    return played


def section_times(sections: list[dict], tempo: float, concept: dict | None = None, seed: str = "") -> list[dict]:
    """Where each section starts and ends, in seconds and in bars counted from 1, for the player and the Listener
    (following the track's tempo map, so a ritardando or rubato moves the sections with the music)."""
    clock = timing.tempo_map(sections, tempo, concept, seed)
    beat, bar = 0.0, 1
    times = []
    for section in sections:
        beats = timing.section_beats(section, concept)
        times.append({"name": section["name"], "start_seconds": clock.seconds(beat), "end_seconds": clock.seconds(beat + beats),
                      "first_bar": bar, "last_bar": bar + section["bars"] - 1, "meter": timing.section_meter(section, concept)})
        beat += beats
        bar += section["bars"]
    return times
