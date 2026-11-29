"""0.6.4: rain and ocean waves are real recordings (CC0), and Realistic counts only real recordings and synths."""

import hashlib

import numpy as np

from tidewell import licenses
from tidewell.render import instruments, synthesis
from tidewell.render.arrangement import PartTimeline, TimedEvent

RATE = 48000
CATALOG = instruments.catalog({})
SHIPPED = {
    "rain.flac": "f96be83ff23713d3000cbe0ca8d0edb1188916971d4d152e71dbf4a69a843ea8",
    "ocean_waves.flac": "85051fc7af7d3e3d36899188bc06d0aad1882d8f2aa0ef626a147a16b14936fd",
}


def test_shipped_recordings_and_their_licence():
    for name, digest in SHIPPED.items():
        assert hashlib.sha256((synthesis.RECORDINGS_FOLDER / name).read_bytes()).hexdigest() == digest
    licence = (synthesis.RECORDINGS_FOLDER / "LICENSE.txt").read_text(encoding="utf-8")
    assert "freesound.org/people/idomusics/sounds/518863" in licence and "freesound.org/people/felix.blume/sounds/328313" in licence
    assert "CC0" in licence


def test_real_means_recordings_and_synths_only():
    settings = {}
    assert instruments.is_real(CATALOG["rain"], settings) and instruments.is_real(CATALOG["ocean_waves"], settings)
    assert not instruments.is_real(CATALOG["vinyl"], settings)  # made in code to imitate a record
    assert instruments.is_real(CATALOG["martin_acoustic_guitar"], settings) and instruments.is_real(CATALOG["tidewell_warm_pad"], settings)
    assert not instruments.is_real(CATALOG["grand_piano"], settings)
    realistic = instruments.catalog(settings, None, "realistic")
    assert "rain" in realistic and "ocean_waves" in realistic and "vinyl" not in realistic


def _timeline(spans):
    return PartTimeline("rain", [TimedEvent(None, start, end, velocity, "note") for start, end, velocity in spans])


def _level(audio, start, end):
    piece = audio[int(start * RATE):int(end * RATE)]
    return float(np.sqrt(np.mean(piece ** 2)))


def test_a_recording_plays_only_while_its_part_does_and_never_gaps():
    seconds = 150  # longer than the 54 s rain recording: the bed is joined from several stretches
    audio = synthesis.render_texture(_timeline([(5.0, 140.0, 100)]), CATALOG["rain"], RATE, seconds * RATE, seed=3)
    assert audio.shape == (seconds * RATE, 2) and np.isfinite(audio).all()
    assert _level(audio, 0.0, 2.0) < 1e-4 and _level(audio, 145.0, 150.0) < 1e-4  # silent outside the part
    windows = [_level(audio, second, second + 1) for second in range(10, 135)]
    assert min(windows) > 0.25 * float(np.median(windows))  # no dropouts at the joins


def test_velocity_sets_the_level_and_the_seed_changes_the_joins():
    loud = synthesis.render_texture(_timeline([(0.0, 20.0, 120)]), CATALOG["ocean_waves"], RATE, 20 * RATE, seed=1)
    both = synthesis.render_texture(_timeline([(0.0, 10.0, 120), (10.0, 20.0, 40)]), CATALOG["ocean_waves"], RATE, 20 * RATE, seed=1)
    assert _level(both, 13.0, 18.0) < 0.6 * _level(loud, 13.0, 18.0)  # render_texture normalises peaks, so compare shapes
    other = synthesis.render_texture(_timeline([(0.0, 20.0, 120)]), CATALOG["ocean_waves"], RATE, 20 * RATE, seed=2)
    assert not np.allclose(loud, other)


def test_rights_sheet_names_the_recordings():
    record = licenses.record_for_sound({"kind": "texture", "instrument": "rain", "display": "Rain"}, {})
    assert record["tier"] == "free" and record["license"] == "CC0 1.0" and "idomusics" in record["source"]
    record = licenses.record_for_sound({"kind": "texture", "instrument": "ocean_waves"}, {})
    assert "Félix Blume" in record["source"]
    assert licenses.record_for_sound({"kind": "texture", "instrument": "vinyl"}, {})["source"].startswith("Made by Tidewell")
