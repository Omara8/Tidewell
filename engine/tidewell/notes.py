"""Compact note notation the agents write, one event per line.

    <pitch> <start> <length> <velocity>

pitch     C4, F#3, Bb2 (middle C = C4 = MIDI 60), a MIDI number 0-127, or `swell` for texture parts.
          A trailing - or + lowers or raises it a quarter tone (50 cents) for maqam notes: E4- is E half-flat,
          Bb3- is B half-flat, F4+ is F half-sharp.
start     quarter-note beat inside the section, counted from 0 (4 per bar in 4/4, 3 in 3/4 and 6/8, 3.5 in 7/8)
length    in quarter-note beats; start and length may be fractions such as 1/3 or 2/3 for triplets
velocity  1-127 (for a swell: its intensity)

A note line may end with one or more articulations: staccato, legato, accent, ghost, mute (palm mute), slide
(slide into the note from the part's previous note, up to 2 semitones away), flam, roll (a drum roll over the
note's length), down / up (strum or roll the chord it belongs to, low to high or high to low).

Expression lines shape a part the way a player does (start and length in beats, like notes):

    pedal <start> <length>                       sustain pedal held down (piano, electric piano, harp, vibes)
    level <start> <length> <from> <to>           the part's volume moving from one level to another (0-127):
                                                 a swell, a fade, a phrase that breathes
    bend <start> <length> <from> <to>            pitch bend in semitones (-2 to 2): bend up into a note, fall off it
    vibrato <start> <length> <depth> [<speed>]   vibrato, depth in cents (5-100), speed per second (default 5.5)

A bend or vibrato moves every note sounding in the part at that moment, as on a real instrument's string.
Blank lines and lines starting with `#` or `//` are ignored. Several notes on the same start make a chord.
This module only reads the notation; whether the music is good is the Critic's job.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

NOTE_OFFSETS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
PITCH_PATTERN = re.compile(r"^([A-Ga-g])([#b]?)(-?\d)([+-]?)$")
NUMBER_PATTERN = re.compile(r"^(\d+)([+-]?)$")
QUARTER_TONE_CENTS = 50
ARTICULATIONS = ("staccato", "legato", "accent", "ghost", "mute", "slide", "flam", "roll", "down", "up")
# expression keyword -> (smallest, largest) number of values after the keyword
CONTROL_KINDS = {"pedal": (2, 2), "level": (4, 4), "bend": (4, 4), "vibrato": (3, 4)}
BEND_RANGE_SEMITONES = 2.0


@dataclass(frozen=True)
class NoteEvent:
    pitch: int | None  # None for a texture swell
    start: float
    length: float
    velocity: int
    kind: str = "note"  # note | swell
    cents: int = 0  # -50 or +50 for a quarter-tone note, otherwise 0
    articulations: tuple[str, ...] = ()


@dataclass(frozen=True)
class ControlEvent:
    """An expression line: pedal, level, bend or vibrato, over a stretch of beats."""

    kind: str
    start: float
    length: float
    values: tuple[float, ...] = ()


class NotationError(ValueError):
    pass


def pitch_and_cents(token: str) -> tuple[int, int]:
    """'E4-' -> (64, -50); 'C4' -> (60, 0); '64+' -> (64, 50)."""
    number = NUMBER_PATTERN.match(token)
    if number:
        value, marker = int(number.group(1)), number.group(2)
    else:
        match = PITCH_PATTERN.match(token)
        if not match:
            raise NotationError(f"'{token}' is not a pitch (use names like C4, F#3, Bb2, E4- for a quarter tone, or MIDI numbers)")
        letter, accidental, octave, marker = match.groups()
        value = (int(octave) + 1) * 12 + NOTE_OFFSETS[letter.upper()]
        if accidental == "#":
            value += 1
        elif accidental == "b":
            value -= 1
    if not 0 <= value <= 127:
        raise NotationError(f"pitch '{token}' is outside MIDI range 0-127")
    cents = {"-": -QUARTER_TONE_CENTS, "+": QUARTER_TONE_CENTS}.get(marker, 0)
    return value, cents


def pitch_to_midi(token: str) -> int:
    return pitch_and_cents(token)[0]


def midi_to_name(value: int) -> str:
    names = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
    return f"{names[value % 12]}{value // 12 - 1}"


def _number(token: str) -> float:
    """A decimal (0.5) or a fraction (1/3, 4/3) so triplets can be written exactly."""
    if "/" in token:
        numerator, denominator = token.split("/", 1)
        return float(numerator) / float(denominator)
    return float(token)


def parse_all(text: str) -> tuple[list[NoteEvent], list[ControlEvent]]:
    """Every note and every expression line of one part in one section."""
    events: list[NoteEvent] = []
    controls: list[ControlEvent] = []
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        tokens = line.split()
        keyword = tokens[0].lower()
        if keyword in CONTROL_KINDS:
            controls.append(_parse_control(keyword, tokens[1:], line, line_number))
            continue
        if len(tokens) < 4:
            raise NotationError(f"line {line_number}: expected 'pitch start length velocity' (and optional articulations), got '{line}'")
        pitch_token, start_token, length_token, velocity_token = tokens[:4]
        articulations = tuple(token.lower() for token in tokens[4:])
        unknown = [token for token in articulations if token not in ARTICULATIONS]
        if unknown:
            raise NotationError(f"line {line_number}: '{' '.join(unknown)}' is not an articulation (use {', '.join(ARTICULATIONS)}) in '{line}'")
        try:
            start = _number(start_token)
            length = _number(length_token)
            velocity = int(round(float(velocity_token)))
        except ValueError as error:
            raise NotationError(f"line {line_number}: '{line}' has a value that is not a number") from error
        if start < 0 or length <= 0:
            raise NotationError(f"line {line_number}: start must be 0 or more and length above 0 in '{line}'")
        if not 1 <= velocity <= 127:
            raise NotationError(f"line {line_number}: velocity must be 1-127 in '{line}'")
        if pitch_token.lower() == "swell":
            if articulations:
                raise NotationError(f"line {line_number}: a texture swell takes no articulations in '{line}'")
            events.append(NoteEvent(None, start, length, velocity, "swell"))
        else:
            try:
                pitch, cents = pitch_and_cents(pitch_token)
            except NotationError as error:
                raise NotationError(f"line {line_number}: {error}") from error
            events.append(NoteEvent(pitch, start, length, velocity, cents=cents, articulations=articulations))
    return events, controls


def _parse_control(keyword: str, values: list[str], line: str, line_number: int) -> ControlEvent:
    smallest, largest = CONTROL_KINDS[keyword]
    if not smallest <= len(values) <= largest:
        shapes = {"pedal": "pedal <start> <length>", "level": "level <start> <length> <from> <to>",
                  "bend": "bend <start> <length> <from> <to>", "vibrato": "vibrato <start> <length> <depth> [<speed>]"}
        raise NotationError(f"line {line_number}: write it as '{shapes[keyword]}', got '{line}'")
    try:
        numbers = [_number(value) for value in values]
    except ValueError as error:
        raise NotationError(f"line {line_number}: '{line}' has a value that is not a number") from error
    start, length, rest = numbers[0], numbers[1], tuple(numbers[2:])
    if start < 0 or length <= 0:
        raise NotationError(f"line {line_number}: start must be 0 or more and length above 0 in '{line}'")
    if keyword == "level" and not all(0 <= value <= 127 for value in rest):
        raise NotationError(f"line {line_number}: levels go from 0 to 127 in '{line}'")
    if keyword == "bend" and not all(-BEND_RANGE_SEMITONES <= value <= BEND_RANGE_SEMITONES for value in rest):
        raise NotationError(f"line {line_number}: a bend goes from -2 to 2 semitones in '{line}'")
    if keyword == "vibrato":
        if not 5 <= rest[0] <= 100:
            raise NotationError(f"line {line_number}: vibrato depth is 5-100 cents in '{line}'")
        if len(rest) > 1 and not 1 <= rest[1] <= 12:
            raise NotationError(f"line {line_number}: vibrato speed is 1-12 per second in '{line}'")
    return ControlEvent(keyword, start, length, rest)


def parse(text: str) -> list[NoteEvent]:
    """The notes and swells of one part in one section (expression lines are read by parse_controls)."""
    return parse_all(text)[0]


def parse_controls(text: str) -> list[ControlEvent]:
    return parse_all(text)[1]


def check_fits(events: list[NoteEvent], section_beats: float, controls: list[ControlEvent] | None = None) -> list[str]:
    """Mechanical contract only: every event and expression line must start inside its section."""
    problems = []
    for event in events:
        if event.start >= section_beats:
            label = "swell" if event.kind == "swell" else midi_to_name(event.pitch)
            problems.append(f"{label} starts at beat {event.start}, past the section end (beat {section_beats})")
    for control in controls or []:
        if control.start >= section_beats:
            problems.append(f"{control.kind} starts at beat {control.start}, past the section end (beat {section_beats})")
    return problems


def format_events(events: list[NoteEvent]) -> str:
    lines = []
    for event in events:
        pitch = "swell" if event.kind == "swell" else midi_to_name(event.pitch) + {-QUARTER_TONE_CENTS: "-", QUARTER_TONE_CENTS: "+"}.get(event.cents, "")
        lines.append(" ".join([pitch, f"{event.start:g}", f"{event.length:g}", str(event.velocity), *event.articulations]))
    return "\n".join(lines)


def format_controls(controls: list[ControlEvent]) -> str:
    return "\n".join(" ".join([control.kind, f"{control.start:g}", f"{control.length:g}", *(f"{value:g}" for value in control.values)]) for control in controls)
