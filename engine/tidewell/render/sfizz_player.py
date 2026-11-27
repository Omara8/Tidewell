"""Plays SFZ instruments through the sfizz library (sfizz.dll, libsfizz.dylib or libsfizz.so) called directly with
ctypes, so the audio stays in 32-bit float from the samples to the mix. (The sfizz_render program writes 16-bit
files and decides on its own when a sound has faded; here Tidewell renders exactly the track's length.)"""

from __future__ import annotations

import ctypes
import sys
import threading
from pathlib import Path

import numpy as np

BLOCK_FRAMES = 1024
VOICES = 256  # the most notes sounding at once; a big drum kit with long cymbals needs plenty
RESAMPLING_QUALITY = 2  # sfizz's default for offline rendering
PROCESS_FREEWHEELING = 1  # sfizz_process_mode_t: wait for every sample to load instead of skipping it

_libraries: dict[str, ctypes.CDLL] = {}
_libraries_lock = threading.Lock()


class SfizzError(RuntimeError):
    pass


def load_library(path: Path) -> ctypes.CDLL:
    """Loads the sfizz library once per path and declares the C functions Tidewell calls."""
    key = str(path)
    with _libraries_lock:
        if key in _libraries:
            return _libraries[key]
        library = ctypes.CDLL(key)
        synth = ctypes.c_void_p
        signatures = {
            "sfizz_create_synth": ([], synth),
            "sfizz_free": ([synth], None),
            "sfizz_load_file": ([synth, ctypes.c_char_p], ctypes.c_bool),
            "sfizz_get_num_regions": ([synth], ctypes.c_int),
            "sfizz_set_samples_per_block": ([synth, ctypes.c_int], None),
            "sfizz_set_sample_rate": ([synth, ctypes.c_float], None),
            "sfizz_set_sample_quality": ([synth, ctypes.c_int, ctypes.c_int], None),
            "sfizz_set_num_voices": ([synth, ctypes.c_int], None),
            "sfizz_enable_freewheeling": ([synth], None),
            "sfizz_send_note_on": ([synth, ctypes.c_int, ctypes.c_int, ctypes.c_int], None),
            "sfizz_send_note_off": ([synth, ctypes.c_int, ctypes.c_int, ctypes.c_int], None),
            "sfizz_send_pitch_wheel": ([synth, ctypes.c_int, ctypes.c_int], None),
            "sfizz_send_cc": ([synth, ctypes.c_int, ctypes.c_int, ctypes.c_int], None),
            "sfizz_render_block": ([synth, ctypes.POINTER(ctypes.POINTER(ctypes.c_float)), ctypes.c_int, ctypes.c_int], None),
        }
        for name, (arguments, result) in signatures.items():
            function = getattr(library, name)
            function.argtypes = arguments
            function.restype = result
        _libraries[key] = library
        return library


def path_argument(path: str) -> bytes:
    """The SFZ path as sfizz expects it. On Windows sfizz (built as C++17 with MSVC) reads a char path in the system's
    ANSI code page, so a folder name outside it (Arabic on an English Windows, say) is passed as its short 8.3 name."""
    if sys.platform != "win32":
        return str(path).encode("utf-8")
    try:
        return str(path).encode("mbcs", "strict")
    except UnicodeEncodeError:
        buffer = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.kernel32.GetShortPathNameW(str(path), buffer, len(buffer)):
            return buffer.value.encode("mbcs", "replace")
        raise SfizzError(f"sfizz can't open files under {path}: move the sound libraries to a folder whose name uses only English letters")


def note_events(notes: list[tuple[float, float, int, int]], sample_rate: int) -> list[tuple[int, int, int, int]]:
    """(start seconds, end seconds, pitch, velocity) notes as (sample, kind, pitch, velocity) events, kind 0 = off and
    1 = on, sorted so a note that ends where the same pitch starts again is released before the new one plays."""
    events = []
    for start, end, pitch, velocity in notes:
        on = max(0, int(round(start * sample_rate)))
        off = max(on + 1, int(round(end * sample_rate)))
        events.append((on, 1, pitch, max(1, min(127, velocity))))
        events.append((off, 0, pitch, 0))
    events.sort(key=lambda event: (event[0], event[1]))
    return events


def render(library_path: Path, sfz_path: str, notes: list[tuple[float, float, int, int]], sample_rate: int,
           total_samples: int, pitch_bend: int = 0, controls: list[tuple[int, str, int, int]] | None = None) -> np.ndarray:
    """Plays the notes on one SFZ program and returns (total_samples, 2) float32 audio. controls are
    (sample, "cc", number, value) and (sample, "bend", 0, pitch wheel value) changes: sustain pedal, bends, vibrato."""
    library = load_library(library_path)
    synth = library.sfizz_create_synth()
    if not synth:
        raise SfizzError("sfizz could not start")
    try:
        library.sfizz_set_samples_per_block(synth, BLOCK_FRAMES)
        library.sfizz_set_sample_rate(synth, float(sample_rate))
        library.sfizz_set_sample_quality(synth, PROCESS_FREEWHEELING, RESAMPLING_QUALITY)
        library.sfizz_set_num_voices(synth, VOICES)
        library.sfizz_enable_freewheeling(synth)
        if not library.sfizz_load_file(synth, path_argument(sfz_path)) or library.sfizz_get_num_regions(synth) <= 0:
            raise SfizzError(f"sfizz could not load {sfz_path}")
        if pitch_bend:
            library.sfizz_send_pitch_wheel(synth, 0, int(pitch_bend))

        output = np.zeros((total_samples, 2), dtype=np.float32)
        left = np.zeros(BLOCK_FRAMES, dtype=np.float32)
        right = np.zeros(BLOCK_FRAMES, dtype=np.float32)
        float_pointer = ctypes.POINTER(ctypes.c_float)
        channels = (float_pointer * 2)(left.ctypes.data_as(float_pointer), right.ctypes.data_as(float_pointer))
        # kind 0 = note off, 1 = controller or bend, 2 = note on: at the same sample, releases come first, ons last
        events = [(sample, 2 if kind else 0, pitch, velocity) for sample, kind, pitch, velocity in note_events(notes, sample_rate)]
        events += [(sample, 1, (kind, number), value) for sample, kind, number, value in controls or []]
        events.sort(key=lambda event: (event[0], event[1]))
        next_event = 0
        for block_start in range(0, total_samples, BLOCK_FRAMES):
            block_end = block_start + BLOCK_FRAMES
            while next_event < len(events) and events[next_event][0] < block_end:
                sample, kind, target, value = events[next_event]
                delay = max(0, sample - block_start)
                if kind == 2:
                    library.sfizz_send_note_on(synth, delay, target, value)
                elif kind == 0:
                    library.sfizz_send_note_off(synth, delay, target, 0)
                elif target[0] == "cc":
                    library.sfizz_send_cc(synth, delay, target[1], value)
                else:
                    library.sfizz_send_pitch_wheel(synth, delay, value)
                next_event += 1
            library.sfizz_render_block(synth, channels, 2, BLOCK_FRAMES)
            frames = min(BLOCK_FRAMES, total_samples - block_start)
            output[block_start:block_start + frames, 0] = left[:frames]
            output[block_start:block_start + frames, 1] = right[:frames]
        return output
    finally:
        library.sfizz_free(synth)
