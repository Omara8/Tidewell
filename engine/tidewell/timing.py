"""Meter, tempo and feel: everything about where notes fall in time.

Notes are always written in quarter-note beats, whatever the meter, so a bar of 6/8 holds 3 beats and a bar of
7/8 holds 3.5. The concept sets the track's meter; a section may change it (and the key) for itself.
"""

from __future__ import annotations

import math
import random

TEMPO_RANGE = (20.0, 300.0)
SWING_RANGE = (50.0, 75.0)  # percent of the beat pair the first note takes: 50 is straight, 66.7 is a triplet shuffle
HUMANIZE_RANGE = (0.0, 100.0)
DEFAULT_METER = "4/4"
ALLOWED_DENOMINATORS = (2, 4, 8, 16)


def parse_meter(text: str | None) -> tuple[int, int]:
    """'7/8' -> (7, 8). Raises ValueError with a readable reason."""
    value = (text or DEFAULT_METER).strip()
    try:
        numerator_text, denominator_text = value.split("/")
        numerator, denominator = int(numerator_text), int(denominator_text)
    except ValueError as error:
        raise ValueError(f"meter '{value}' must look like 4/4, 3/4, 6/8 or 7/8") from error
    if denominator not in ALLOWED_DENOMINATORS:
        raise ValueError(f"meter '{value}': the bottom number must be 2, 4, 8 or 16")
    if not 1 <= numerator <= 32:
        raise ValueError(f"meter '{value}': the top number must be 1-32")
    return numerator, denominator


def beats_per_bar(meter: str | None) -> float:
    """Quarter-note beats in one bar of this meter."""
    numerator, denominator = parse_meter(meter)
    return numerator * 4 / denominator


def section_meter(section: dict, concept: dict | None) -> str:
    return section.get("meter") or (concept or {}).get("meter") or DEFAULT_METER


def section_beats(section: dict, concept: dict | None) -> float:
    return section["bars"] * beats_per_bar(section_meter(section, concept))


def budget(length_seconds: float, tempo: float, meter: str | None) -> tuple[int, float]:
    """Bars of the track's meter that fill the length, and the tempo nudged so they fill it exactly."""
    per_bar = beats_per_bar(meter)
    bars = max(1, round(length_seconds * tempo / (60.0 * per_bar)))
    return bars, bars * per_bar * 60.0 / length_seconds


def swing(position: float, amount: float | None, grid: str = "8th") -> float:
    """Moves an off-beat position later for a swing feel. `position` is in quarter-note beats.
    amount 50 = straight; 66.7 = triplet shuffle; 75 = hard dotted swing. grid '8th' swings eighths, '16th' sixteenths."""
    if not amount or amount <= 50:
        return position
    pair = 1.0 if grid == "8th" else 0.5
    pair_start = (position // pair) * pair
    inside = position - pair_start
    first = amount / 100 * pair
    half = pair / 2
    if inside <= half:
        moved = inside / half * first
    else:
        moved = first + (inside - half) / half * (pair - first)
    return pair_start + moved


class Humanizer:
    """Small, repeatable timing and loudness differences so parts don't sound machine-perfect.
    amount 0 = exact; 100 = loose (up to ±25 ms and ±14 velocity). Seeded per track and part, so a re-render sounds the same."""

    def __init__(self, amount: float, seed: str):
        self.amount = max(0.0, min(100.0, float(amount or 0)))
        self.random = random.Random(seed)

    def timing_seconds(self) -> float:
        if not self.amount:
            return 0.0
        return self.random.gauss(0.0, 0.025 * self.amount / 100 / 2.5)

    def velocity(self, velocity: int) -> int:
        if not self.amount:
            return velocity
        change = self.random.gauss(0.0, 14 * self.amount / 100 / 2.5)
        return int(max(1, min(127, round(velocity + change))))


def pitch_bend_for_cents(cents: int, bend_range_semitones: float = 2.0) -> int:
    """MIDI pitch bend value (-8192..8191) for a detune in cents, with the standard ±2 semitone bend range."""
    return int(max(-8192, min(8191, round(cents / (bend_range_semitones * 100) * 8192))))


def pitch_wheel(cents: float, bend_up: float = 200.0, bend_down: float = -200.0) -> int:
    """The pitch-wheel value (-8192..8191) that moves an instrument by `cents`, for its own bend range: bend_up is
    how many cents a full push up gives, bend_down how many a full pull down gives (negative for a normal wheel).
    Each SFZ program sets its own range (some guitars and basses bend a full octave), so the same written bend needs
    a different wheel value on each. A bend the instrument can't make in that direction stays at 0."""
    if cents > 0:
        return int(min(8191, round(cents / bend_up * 8192))) if bend_up > 0 else 0
    if cents < 0:
        return int(max(-8192, round(cents / -bend_down * 8192))) if bend_down < 0 else 0
    return 0


def copied_from(section: dict) -> str | None:
    """The source a section is copied from, or None when its notes are written: a unique section, or a repeat the
    Structure asked to be rewritten as a variation of its source (`"variation": {"rewrite": true}`)."""
    source = section.get("repeat_of")
    if not source:
        return None
    return None if (section.get("variation") or {}).get("rewrite") else source


# ---------------- feel: where each part sits against the beat ----------------
FEEL_BEHIND_RANGE = (-30.0, 40.0)  # ms: negative pushes ahead of the beat, positive lays back behind it
POCKET_RANGE = (-30.0, 40.0)
CHORD_SPREAD_RANGE = (0.0, 60.0)
LOOSENESS_MILLISECONDS = 15.0  # looseness 100 = notes wander by about this much (one standard deviation)
DRIFT_MILLISECONDS = 12.0  # band_drift 100 = the whole band breathes ahead and behind by about this much

# General MIDI drum notes by kit piece, for a drum part's pocket
DRUM_PIECES = {
    "kick": {35, 36},
    "snare": {37, 38, 39, 40},
    "hihat": {42, 44, 46},
    "toms": {41, 43, 45, 47, 48, 50},
    "cymbals": {49, 51, 52, 53, 55, 57, 59},
}


def drum_piece(pitch: int) -> str:
    return next((piece for piece, pitches in DRUM_PIECES.items() if pitch in pitches), "percussion")


class Feel:
    """Where one part plays against the beat, the way a player does: a steady lean ahead or behind, a per-drum
    pocket (a laid-back snare, pushed hi-hats), notes that wander with the part's looseness, the whole band breathing
    together (band drift), and chords rolled from the lowest note up. Repeatable: seeded per track and part."""

    def __init__(self, part: dict, concept: dict, seed: str):
        feel = part.get("feel") or {}
        humanize = 0 if part.get("humanize") is False else float(concept.get("humanize") or 0)
        self.behind = _clamp(float(feel.get("behind_ms") or 0.0), FEEL_BEHIND_RANGE) / 1000.0
        looseness = feel.get("looseness")
        self.looseness = 0.0 if part.get("humanize") is False else max(0.0, min(100.0, float(humanize if looseness is None else looseness)))
        self.chord_spread = _clamp(float(feel.get("chord_spread_ms") or 0.0), CHORD_SPREAD_RANGE) / 1000.0
        self.pocket = {piece: _clamp(float(value), POCKET_RANGE) / 1000.0 for piece, value in (part.get("pocket") or {}).items() if piece in DRUM_PIECES or piece == "percussion"}
        self.random = random.Random(seed)
        self.drift = BandDrift(concept, seed.split(":", 1)[0])

    def offset(self, seconds: float, pitch: int | None) -> float:
        """How far from the written time this note sounds, in seconds."""
        shift = self.behind + self.drift.at(seconds)
        if pitch is not None and self.pocket:
            shift += self.pocket.get(drum_piece(pitch), 0.0)
        if self.looseness:
            shift += self.random.gauss(0.0, LOOSENESS_MILLISECONDS / 1000.0 * self.looseness / 100.0)
        return shift

    def chord_offsets(self, count: int) -> list[float]:
        """A chord rolled from its lowest note up: each note a little after the one below it, never perfectly even."""
        if count < 2 or not self.chord_spread:
            return [0.0] * count
        spread = self.chord_spread * self.random.uniform(0.6, 1.0)
        steps = [self.random.uniform(0.7, 1.3) for _ in range(count - 1)]
        total = sum(steps)
        offsets, position = [0.0], 0.0
        for step in steps:
            position += spread * step / total
            offsets.append(position)
        return offsets


class BandDrift:
    """The whole band speeding up and settling back a few milliseconds over several seconds, together: a slow
    blend of waves with periods of 3 to 13 seconds. The same for every part of a track."""

    def __init__(self, concept: dict, seed: str):
        amount = max(0.0, min(100.0, float(concept.get("band_drift") or 0.0)))
        self.depth = DRIFT_MILLISECONDS / 1000.0 * amount / 100.0
        generator = random.Random(f"{seed}:band-drift")
        self.waves = [(generator.uniform(3.0, 13.0), generator.uniform(0, 2 * math.pi)) for _ in range(3)]

    def at(self, seconds: float) -> float:
        if not self.depth:
            return 0.0
        return self.depth * sum(math.sin(2 * math.pi * seconds / period + phase) for period, phase in self.waves) / len(self.waves) * 1.6


def _clamp(value: float, limits: tuple[float, float]) -> float:
    return max(limits[0], min(limits[1], value))


# ---------------- breathing tempo ----------------
RUBATO_DEPTH = 0.04  # rubato 100 = the tempo leans up to about 4% faster or slower, over phrases
RITARDANDO_RANGE = (0, 8)  # bars at the end that slow down
RITARDANDO_SLOWEST = 0.72  # the last beat of a ritardando is played at this share of the tempo
TEMPO_MAP_STEP_BEATS = 1 / 64


class TempoMap:
    """Where each beat falls in seconds. Without rubato or a ritardando it is plain arithmetic (beat × 60 / tempo).
    With them the tempo breathes: rubato pushes and pulls over phrases of 2 to 8 bars (it averages out, so the length
    barely changes), and a ritardando slows the last bars into the ending, the way players do without a click."""

    def __init__(self, tempo: float, concept: dict | None, total_beats: float, beats_per_bar_at_end: float = 4.0, seed: str = ""):
        concept = concept or {}
        self.tempo = float(tempo)
        self.rubato = max(0.0, min(100.0, float(concept.get("rubato") or 0.0))) / 100.0 * RUBATO_DEPTH
        bars = int(max(RITARDANDO_RANGE[0], min(RITARDANDO_RANGE[1], int(concept.get("ritardando_bars") or 0))))
        self.ritardando_beats = min(total_beats, bars * beats_per_bar_at_end)
        self.total_beats = float(total_beats)
        self.plain = not self.rubato and not self.ritardando_beats
        if self.plain:
            return
        generator = random.Random(f"{seed}:tempo")
        bar = beats_per_bar_at_end
        self.waves = [(generator.uniform(2, 8) * bar, generator.uniform(0, 2 * math.pi)) for _ in range(2)]
        count = int(math.ceil((self.total_beats + 64) / TEMPO_MAP_STEP_BEATS)) + 1
        self.beats = [index * TEMPO_MAP_STEP_BEATS for index in range(count)]
        seconds, total = [0.0], 0.0
        for beat in self.beats[:-1]:
            total += TEMPO_MAP_STEP_BEATS * 60.0 / self.tempo_at(beat + TEMPO_MAP_STEP_BEATS / 2)
            seconds.append(total)
        self.seconds_at_beat = seconds

    def tempo_at(self, beat: float) -> float:
        factor = 1.0
        if self.rubato:
            factor += self.rubato * sum(math.sin(2 * math.pi * beat / period + phase) for period, phase in self.waves) / len(self.waves)
        start = self.total_beats - self.ritardando_beats
        if self.ritardando_beats and beat > start:
            progress = min(1.0, (beat - start) / self.ritardando_beats)
            factor *= 1.0 - (1.0 - RITARDANDO_SLOWEST) * (progress ** 1.6)  # eases in, then leans into the end
        return self.tempo * factor

    def seconds(self, beat: float) -> float:
        if self.plain:
            return beat * 60.0 / self.tempo
        position = beat / TEMPO_MAP_STEP_BEATS
        index = int(position)
        if index >= len(self.seconds_at_beat) - 1:
            return self.seconds_at_beat[-1] + (beat - self.beats[-1]) * 60.0 / self.tempo
        fraction = position - index
        return self.seconds_at_beat[index] + (self.seconds_at_beat[index + 1] - self.seconds_at_beat[index]) * fraction

    def changes(self, step_beats: float = 1.0) -> list[tuple[float, float]]:
        """(seconds, beats per minute) once per beat, for the MIDI file's tempo track."""
        if self.plain:
            return [(0.0, self.tempo)]
        result = []
        beat = 0.0
        while beat <= self.total_beats:
            result.append((self.seconds(beat), self.tempo_at(beat + step_beats / 2)))
            beat += step_beats
        return result


def tempo_map(sections: list[dict], tempo: float, concept: dict | None, seed: str = "") -> TempoMap:
    """The track's tempo map from its sections (their meters give the total beats and the last bar's length)."""
    total = sum(section_beats(section, concept) for section in sections) if sections else 0.0
    last = beats_per_bar(section_meter(sections[-1], concept)) if sections else 4.0
    return TempoMap(tempo, concept, total, last, seed or (concept or {}).get("title", ""))

