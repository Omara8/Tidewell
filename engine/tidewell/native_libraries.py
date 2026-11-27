"""Keeps the engine from freezing on Windows when a compiled library loads in the middle of a track.

When Windows loads a DLL, the DLL's start-up code asks about the program's standard input. While another thread
is waiting to read that input (the engine's main thread waits on the app's pipe for the next command), Windows
holds the question until the read finishes, which can be never: the production thread stops at 0% CPU inside the
import (py-spy showed it stuck loading SciPy). Two guards, both run once when `serve` starts, before any other
thread exists:

1. Standard input is handed to NUL for every later DLL, while Python keeps reading the app's pipe through its own
   copy of the handle. This covers libraries loaded later too (a VST3 plugin, sfizz after its first download).
2. Every compiled library the renderer uses is loaded now, on the main thread, so none loads for the first time
   during a track.
"""

from __future__ import annotations

import importlib
import os
import sys

# Every third-party module the engine imports inside a function (the renderer imports them where they are used).
# tests/test_native_libraries.py fails when a new one appears without being listed here.
PRELOADED_MODULES = (
    "numpy",
    "scipy.signal",
    "scipy.linalg",
    "scipy.interpolate",
    "pedalboard",
    "soundfile",
    "pretty_midi",
    "mido",
    "pyloudnorm",
    "lameenc",
    "av",
)
# Loaded through their own loaders below, which find their DLLs first.
SEPARATELY_LOADED = ("fluidsynth",)

_kept_open: list[int] = []


def detach_standard_input() -> None:
    """Windows only: points the process's standard input handle at NUL. Python's sys.stdin keeps the pipe."""
    if sys.platform != "win32":
        return
    import ctypes
    import msvcrt
    from ctypes import wintypes

    standard_input = 0xFFFFFFF6  # STD_INPUT_HANDLE, (DWORD)-10
    null = os.open(os.devnull, os.O_RDONLY)
    _kept_open.append(null)  # the handle must stay valid for as long as Windows hands it out
    set_standard_handle = ctypes.windll.kernel32.SetStdHandle
    set_standard_handle.argtypes = [wintypes.DWORD, wintypes.HANDLE]
    set_standard_handle.restype = wintypes.BOOL
    set_standard_handle(standard_input, msvcrt.get_osfhandle(null))


def preload(settings: dict) -> list[str]:
    """Loads every compiled library now. Returns the ones that couldn't load (they report their own error later,
    when a track needs them, with the fix to apply)."""
    missing = []
    for name in PRELOADED_MODULES:
        try:
            importlib.import_module(name)
        except Exception:  # noqa: BLE001 - a missing optional library must not stop the engine starting
            missing.append(name)
    from .render import synthesis

    try:
        synthesis.load_fluidsynth()
    except Exception:  # noqa: BLE001
        missing.append("fluidsynth")
    from . import sound_libraries
    from .render import sfizz_player

    sfizz = sound_libraries.sfizz_path(settings)
    if sfizz:
        try:
            sfizz_player.load_library(sfizz)
        except Exception:  # noqa: BLE001
            missing.append("sfizz")
    return missing
