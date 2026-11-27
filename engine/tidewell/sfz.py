"""Reads SFZ instrument files: enough to list the samples a program uses and its key range.

Playing them is sfizz's job; Tidewell only needs to know which files a program needs (to download exactly those)
and what it covers (to describe it to the agents). Handles #define, #include, default_path, Windows backslashes
and the <control>/<global>/<master>/<group>/<region> headers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath

DEFAULT_BEND_UP = 200.0  # the SFZ standard when a program doesn't say: two semitones each way
DEFAULT_BEND_DOWN = -200.0
LEVELS = ("global", "master", "group", "region")
NOTE_OFFSETS = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
TOKEN = re.compile(r"<(\w+)>|([A-Za-z0-9_$]+)=(.*?)(?=\s+[A-Za-z0-9_$]+=|\s*<\w+>|\s*$)", re.S)
DIRECTIVE = re.compile(r'#define\s+(\$\w+)\s+(\S+)|#include\s+"([^"]+)"')


@dataclass
class Program:
    samples: list[str]  # paths relative to the program's folder, with forward slashes, as written
    includes: list[str]  # included files, relative to the program's folder
    low_key: int | None
    high_key: int | None
    bend_up: float = DEFAULT_BEND_UP  # cents a full pitch-wheel push up moves the notes (most regions' value)
    bend_down: float = DEFAULT_BEND_DOWN  # cents (negative) a full pull down moves them


def note_number(value: str) -> int | None:
    value = value.strip().lower()
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    match = re.fullmatch(r"([a-g])([#b]?)(-?\d+)", value)
    if not match:
        return None
    letter, accidental, octave = match.groups()
    return (int(octave) + 1) * 12 + NOTE_OFFSETS[letter] + (1 if accidental == "#" else -1 if accidental == "b" else 0)


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"//[^\n]*", " ", text)


def _substitute(text: str, defines: dict) -> str:
    if not defines:
        return text
    names = sorted(defines, key=len, reverse=True)
    return re.sub("|".join(re.escape(name) for name in names), lambda match: defines[match.group(0)], text)


def normalise(path: str) -> str:
    parts = []
    for part in path.replace("\\", "/").split("/"):
        if part in ("", "."):
            continue
        if part == ".." and parts and parts[-1] != "..":
            parts.pop()
        else:
            parts.append(part)
    return "/".join(parts)


def read_program(read_text, program: str) -> Program:
    """`read_text(relative_path) -> str | None` reads a file of the library (relative to the library root);
    `program` is the SFZ program's path in the library. Returned paths are relative to the library root."""
    folder = str(PurePosixPath(normalise(program)).parent)
    folder = "" if folder == "." else folder + "/"
    includes: list[str] = []

    def expand(relative: str, defines: dict, depth: int) -> str:
        text = read_text(relative)
        if text is None:
            return ""
        text = _strip_comments(text)
        pieces, position = [], 0
        for match in DIRECTIVE.finditer(text):
            pieces.append(_substitute(text[position:match.start()], defines))
            if match.group(1):
                defines[match.group(1)] = _substitute(match.group(2), defines)
            elif depth < 16:
                included = normalise(folder + _substitute(match.group(3), defines))
                includes.append(included)
                pieces.append(expand(included, defines, depth + 1))
            position = match.end()
        pieces.append(_substitute(text[position:], defines))
        return "\n".join(pieces)

    text = expand(normalise(program), {}, 0)
    samples: list[str] = []
    default_path = ""
    scope = None
    low, high = None, None
    # bend_up / bend_down as each region inherits them (region, then group, master, global, then the SFZ default)
    inherited: dict[str, dict] = {level: {} for level in LEVELS}
    bends: list[tuple[float, float]] = []

    def close_region() -> None:
        values = {}
        for level in LEVELS:
            values.update(inherited[level])
        bends.append((values.get("bend_up", DEFAULT_BEND_UP), values.get("bend_down", DEFAULT_BEND_DOWN)))

    for match in TOKEN.finditer(text):
        header, name, value = match.groups()
        if header:
            if scope == "region":
                close_region()
            scope = header.lower()
            if scope in LEVELS:
                for level in LEVELS[LEVELS.index(scope):]:
                    inherited[level] = {}
            continue
        if scope in LEVELS and name.lower() in ("bend_up", "bend_down"):
            try:
                inherited[scope][name.lower()] = float(value.strip())
            except ValueError:
                pass
        name, value = name.lower(), value.strip()
        if scope == "control" and name == "default_path":
            default_path = value
        elif name == "sample" and not value.startswith("*"):
            path = normalise(folder + default_path + value)
            if path not in samples:
                samples.append(path)
        elif name in ("lokey", "hikey", "key"):
            number = note_number(value)
            if number is not None:
                if name in ("lokey", "key"):
                    low = number if low is None else min(low, number)
                if name in ("hikey", "key"):
                    high = number if high is None else max(high, number)
    if scope == "region":
        close_region()
    bend_up = _most_common([up for up, _ in bends], DEFAULT_BEND_UP)
    bend_down = _most_common([down for _, down in bends], DEFAULT_BEND_DOWN)
    return Program(samples=samples, includes=list(dict.fromkeys(includes)), low_key=low, high_key=high, bend_up=bend_up, bend_down=bend_down)


def _most_common(values: list[float], default: float) -> float:
    if not values:
        return default
    return max(set(values), key=values.count)


def bend_range(program_path: str) -> tuple[float, float]:
    """(cents up, cents down) a full pitch-wheel movement gives on an SFZ program on disk."""
    from pathlib import Path

    path = Path(program_path)
    root = path.parent

    def read_text(relative: str) -> str | None:
        try:
            return (root / relative).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None

    program = read_program(read_text, path.name)
    return program.bend_up, program.bend_down
