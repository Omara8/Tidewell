"""The Windows freeze guard (every compiled library loads at start-up), the sfizz library player and the checked
sfizz downloads."""

import ast
import os
import sys
from pathlib import Path

import numpy
import pytest

from tidewell import native_libraries, sound_libraries
from tidewell.render import sfizz_player

PACKAGE = Path(native_libraries.__file__).parent


def _imports_inside_functions() -> set[str]:
    """Third-party modules imported inside a function anywhere in the engine (top-level imports load at start-up)."""
    found = set()
    for path in PACKAGE.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for function in ast.walk(tree):
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(function):
                if isinstance(node, ast.Import):
                    found.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    found.add(node.module)
    return {name for name in found if name.split(".")[0] not in sys.stdlib_module_names and name.split(".")[0] != "tidewell"}


def test_every_library_imported_during_a_track_is_loaded_at_start_up():
    listed = set(native_libraries.PRELOADED_MODULES) | set(native_libraries.SEPARATELY_LOADED)
    unlisted = {name for name in _imports_inside_functions() if not any(name == item or name.startswith(item + ".") for item in listed)}
    assert not unlisted, f"Add these to native_libraries.PRELOADED_MODULES: {sorted(unlisted)}"


def test_preload_loads_every_listed_module(tmp_path):
    missing = native_libraries.preload({"library_folder": str(tmp_path)})
    assert not set(missing) & set(native_libraries.PRELOADED_MODULES)
    for name in native_libraries.PRELOADED_MODULES:
        assert name in sys.modules


def test_detaching_standard_input_leaves_python_reading_its_own_input():
    before = sys.stdin
    native_libraries.detach_standard_input()
    assert sys.stdin is before


def test_note_events_release_a_note_before_the_same_pitch_plays_again():
    events = sfizz_player.note_events([(0.0, 0.5, 60, 100), (0.5, 1.0, 60, 90), (0.25, 0.25, 64, 200)], 1000)
    assert events[0] == (0, 1, 60, 100)
    at_half = [event for event in events if event[0] == 500]
    assert at_half == [(500, 0, 60, 0), (500, 1, 60, 90)]
    zero_length = [event for event in events if event[2] == 64]
    assert zero_length == [(250, 1, 64, 127), (251, 0, 64, 0)]  # a zero-length note still sounds; velocity capped


def test_a_sfizz_download_that_does_not_match_its_checksum_is_refused(tmp_path, monkeypatch):
    def fake_download(url, target):
        Path(target).write_bytes(b"not the real file")

    monkeypatch.setattr(sound_libraries.urllib.request, "urlretrieve", fake_download)
    target = tmp_path / "sfizz.zip"
    with pytest.raises(sound_libraries.LibraryError, match="doesn't match"):
        sound_libraries._download_checked("windows", target)
    assert not target.exists()

    import hashlib

    monkeypatch.setitem(sound_libraries.SFIZZ_DOWNLOADS, "windows", ("x.zip", hashlib.sha256(b"not the real file").hexdigest()))
    sound_libraries._download_checked("windows", target)
    assert target.read_bytes() == b"not the real file"


def test_every_sfizz_download_is_pinned():
    for kind in ("windows", "macos", "source"):
        name, digest = sound_libraries.SFIZZ_DOWNLOADS[kind]
        assert sound_libraries.SFIZZ_VERSION in name and len(digest) == 64


SFIZZ_LIBRARY = os.environ.get("TIDEWELL_TEST_SFIZZ_LIBRARY", "")
SFIZZ_PROGRAM = os.environ.get("TIDEWELL_TEST_SFZ", "")


@pytest.mark.skipif(not (SFIZZ_LIBRARY and SFIZZ_PROGRAM), reason="set TIDEWELL_TEST_SFIZZ_LIBRARY and TIDEWELL_TEST_SFZ to play a real SFZ program")
def test_the_sfizz_library_plays_float_audio_of_the_exact_length():
    notes = [(0.1 * index, 0.1 * index + 0.4, 60 + index % 12, 100) for index in range(20)]  # middle C up: most SFZ programs cover it
    audio = sfizz_player.render(Path(SFIZZ_LIBRARY), SFIZZ_PROGRAM, notes, 48000, 48000 * 4)
    assert audio.shape == (48000 * 4, 2) and audio.dtype == numpy.float32
    assert numpy.abs(audio).max() > 0.001
