"""User settings with their defaults. Stored in the database's settings table."""

from __future__ import annotations

import copy

from . import paths

AGENT_NAMES = ["producer", "concept", "structure", "arranger", "critic", "fixer", "reviser", "mixer"]

DEFAULT_SETTINGS: dict = {
    "models": {agent: "opus" for agent in AGENT_NAMES},
    "critic_fixer_rounds": 10,
    "mixer_rounds": 3,  # after each render the Mixer agent may adjust the mix this many times
    "past_tracks_read": "all",  # all | same_genre | none
    "instrument_sounds": "builtin",  # builtin | plugins
    "plugin_folder": "",
    "default_format": "wav",  # wav | mp3
    "loudness_lufs": -14.0,
    "save_folder": "",  # empty = <Tidewell home>/Tracks
    "claude_command": "",  # empty = find `claude` on PATH
    "sample_rate": 48000,  # 44100 | 48000
    "notify_when_ready": True,  # a system notification when a track is ready and Tidewell is in the background
    "library_folder": "",  # where optional sound libraries and the sfizz player go; the listener picks it, never a default
    "own_libraries": [],  # [{"name", "folder", "tag"}]: SFZ folders the listener added, with the license tag they chose
    "plugin_tags": {},  # plugin id -> license tag the listener chose (untagged plugins count as "license")
    "export_formats": ["wav", "mp3"],  # any of wav, flac, mp3
    "mp3_bitrate": 320,
    "bit_depth": 24,  # 16 | 24 for WAV and FLAC
}


def merged(stored: dict | None) -> dict:
    """Defaults overlaid with whatever the user saved."""
    result = copy.deepcopy(DEFAULT_SETTINGS)
    for key, value in (stored or {}).items():
        if key == "models" and isinstance(value, dict):
            result["models"].update(value)
        else:
            result[key] = value
    return result


def save_folder(settings: dict):
    from pathlib import Path

    configured = settings.get("save_folder") or ""
    folder = Path(configured).expanduser() if configured else paths.default_tracks_folder()
    folder.mkdir(parents=True, exist_ok=True)
    return folder
