"""Real rooms for the reverb: Voxengo's IM Reverbs pack (38 recordings of real spaces and classic reverbs).

Licence (Free tier): "Permission is granted to anyone to use these impulse files royalty-free for any purpose,
including commercial usage." Copies may be shared only complete, unaltered and free of charge with the copyright
notice intact, so Tidewell ships the pack's own zip untouched (assets/rooms/IMreverbs.zip) and unpacks it into its
data folder on first use. https://www.voxengo.com/impulses/

When the pack isn't there, the room falls back to Tidewell's built-in algorithmic reverb.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

from .. import paths

PACK = paths.ASSETS_ROOT / "rooms" / "IMreverbs.zip"
SOURCE = "https://www.voxengo.com/impulses/"


def _folder() -> Path:
    return paths.tidewell_home() / "rooms"


def room_name(path: Path) -> str:
    """A recording's name as the agents write it: lower case words joined by spaces ("nice drum room")."""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", path.stem.lower())).strip()


def available() -> dict[str, Path]:
    """name -> recording, unpacking the shipped pack the first time. Empty when the pack isn't shipped."""
    folder = _folder()
    if not any(folder.glob("*.wav")) and PACK.exists():
        folder.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(PACK) as bundle:
            for member in bundle.namelist():
                if member.lower().endswith(".wav") and not member.startswith("__MACOSX"):
                    target = folder / Path(member).name
                    target.write_bytes(bundle.read(member))
    return {room_name(path): path for path in sorted(folder.glob("*.wav"))}


def find(name: str | None) -> Path | None:
    if not name:
        return None
    rooms = available()
    wanted = room_name(Path(str(name)))
    return rooms.get(wanted) or next((path for key, path in rooms.items() if wanted and wanted in key), None)


_DECAYS: dict[str, float] = {}


def decay_seconds(path: Path) -> float:
    """How long the recording takes to die away by 60 dB, measured from the file (Schroeder backward integration,
    the -5 to -25 dB slope extended to 60 dB)."""
    import numpy as np
    import soundfile

    key = str(path)
    if key not in _DECAYS:
        data, rate = soundfile.read(path, always_2d=True)
        energy = np.cumsum((data.mean(axis=1) ** 2)[::-1])[::-1]
        level = 10 * np.log10(energy / max(energy[0], 1e-20) + 1e-20)
        start, end = int(np.argmax(level < -5)), int(np.argmax(level < -25))
        _DECAYS[key] = round((end - start) / rate * 3, 2) if end > start else 0.0
    return _DECAYS[key]


def catalog_text() -> str:
    """The rooms the Concept agent and the Mixer may pick, one per line, with each one's measured decay time.
    Recordings shorter than a tenth of a second are speaker cabinets, not rooms, and say so."""
    lines = []
    for name, path in available().items():
        decay = decay_seconds(path)
        what = "a guitar speaker cabinet, not a room" if decay < 0.1 else f"decays in about {decay:.1f} s"
        lines.append(f'- "{name}": {what}')
    return "\n".join(lines)
