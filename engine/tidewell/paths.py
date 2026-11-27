"""Where Tidewell keeps its data. Nothing here is tied to one machine or OS."""

from __future__ import annotations

import os
from pathlib import Path

ENGINE_ROOT = Path(__file__).resolve().parent
ASSETS_ROOT = ENGINE_ROOT.parent / "assets"
PROMPTS_ROOT = ENGINE_ROOT / "prompts"
GENRES_ROOT = ENGINE_ROOT / "genres"


def tidewell_home() -> Path:
    """Data folder: TIDEWELL_HOME if set, else a Tidewell folder in the user's home."""
    configured = os.environ.get("TIDEWELL_HOME")
    home = Path(configured).expanduser() if configured else Path.home() / "Tidewell"
    home.mkdir(parents=True, exist_ok=True)
    return home


def database_path() -> Path:
    return tidewell_home() / "tidewell.db"


def default_tracks_folder() -> Path:
    return tidewell_home() / "Tracks"


def agent_workspace() -> Path:
    """An empty folder the AI tool runs in, so no project files or instructions leak into agent calls."""
    folder = tidewell_home() / "agent-workspace"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def default_soundfont() -> Path:
    return ASSETS_ROOT / "soundfonts" / "GeneralUser-GS.sf2"


def builtin_sfz(relative: str) -> Path:
    """An SFZ program Tidewell ships itself (small realistic sounds that need no download)."""
    return ASSETS_ROOT / "sfz" / relative
