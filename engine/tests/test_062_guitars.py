"""0.6.2: two guitar amp models (classic and a real recorded cabinet), double-tracked takes, and a distorted
palm-muted guitar for heavy chugs."""

import json

import numpy as np
import pytest

from tidewell import libraries
from tidewell.producer import _guitar_problems, _merged_mix
from tidewell.render import rooms, synthesis
from tidewell.render.pipeline import render_track

RATE = 48000


def _di_guitar(seconds=2.0):
    """A plucked, decaying string-like test tone with harmonics, standing in for a clean DI guitar."""
    time = np.arange(int(RATE * seconds)) / RATE
    tone = sum(np.sin(2 * np.pi * 92.5 * harmonic * time) / harmonic for harmonic in range(1, 100)) * np.exp(-time * 1.5)
    return (np.stack([tone, tone], axis=1) * 0.3).astype(np.float32)


def _share_above(audio, hertz):
    spectrum = np.abs(np.fft.rfft(audio.mean(axis=1)))
    frequencies = np.fft.rfftfreq(audio.shape[0], 1 / RATE)
    return float(np.sum(spectrum[frequencies >= hertz] ** 2) / np.sum(spectrum ** 2))


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("TIDEWELL_HOME", str(tmp_path / "home"))
    return tmp_path


def test_cabinet_amp_uses_a_real_cabinet_and_is_brighter_than_classic(home):
    di = _di_guitar()
    classic = synthesis.guitar_amp(di, RATE, "high_gain", "classic")
    cabinet = synthesis.guitar_amp(di, RATE, "high_gain", "cabinet", 2)
    assert classic.shape == cabinet.shape == di.shape
    assert np.isfinite(cabinet).all() and np.abs(cabinet).max() > 0.01
    assert _share_above(cabinet, 6000) > 5 * _share_above(classic, 6000)  # about 10 dB more above 6 kHz
    assert not np.allclose(cabinet, synthesis.guitar_amp(di, RATE, "high_gain", "cabinet", 3))  # each cabinet differs


def test_cabinet_amp_falls_back_to_classic_without_the_room_pack(home, monkeypatch):
    monkeypatch.setattr(rooms, "find", lambda name: None)
    di = _di_guitar(1.0)
    assert np.allclose(synthesis.guitar_amp(di, RATE, "crunch", "cabinet"), synthesis.guitar_amp(di, RATE, "crunch", "classic"))


def test_every_drive_works_through_the_cabinet(home):
    for drive in ("clean", "crunch", "high_gain"):
        assert np.isfinite(synthesis.guitar_amp(_di_guitar(0.5), RATE, drive, "cabinet", 4)).all()


def test_guitar_settings_are_checked():
    assert _guitar_problems({"name": "walls", "instrument": "hofner_guitar_high_gain", "guitar": {"amp": "cabinet", "cabinet": 2, "takes": 2}}) == []
    assert _guitar_problems({"name": "lead", "instrument": "distortion_guitar", "guitar": {"amp": "classic"}}) == []
    assert _guitar_problems({"name": "keys", "instrument": "grand_piano", "guitar": {"takes": 2}})
    problems = _guitar_problems({"name": "walls", "instrument": "hofner_guitar_high_gain", "guitar": {"amp": "tube", "cabinet": 7, "takes": 3, "tone": 1}})
    assert len(problems) == 4


def test_the_mixer_can_change_a_guitar(home):
    concept = {"parts": [{"name": "walls", "instrument": "hofner_guitar_high_gain", "guitar": {"amp": "classic"}, "mix": {}}]}
    updated = _merged_mix(concept, {"parts": {"walls": {"guitar": {"amp": "cabinet", "takes": 2}, "volume_db": -6}}})
    assert updated["parts"][0]["guitar"] == {"amp": "cabinet", "takes": 2}
    assert updated["parts"][0]["mix"]["volume_db"] == -6


def test_heavy_chugs_have_a_distorted_palm_muted_guitar():
    item = next(item for library in libraries.LIBRARIES for item in library.instruments if item.identifier == "hofner_guitar_muted_high_gain")
    assert item.amp == "high_gain" and item.family == "Guitars" and item.sfz.endswith("08-black_staccato.sfz")
    manifest = libraries.manifest("black_and_green_guitars")
    assert manifest["instruments"]["hofner_guitar_muted_high_gain"] == manifest["instruments"]["hofner_guitar_muted"]


def test_two_takes_go_left_and_right_and_a_mixer_change_plays_the_part_again(tmp_path, monkeypatch):
    import tidewell.render.mixing as mixing_module
    import tidewell.render.pipeline as pipeline_module

    concept = {"title": "takes", "meter": "4/4", "parts": [{"name": "rhythm", "instrument": "clean_guitar", "guitar": {"takes": 2}, "mix": {"pan": 0}}]}
    sections = [{"name": "A", "bars": 2, "parts": ["rhythm"]}]
    notes = {"A": {"rhythm": "E2 0 1 90\nE2 1 1 90\nG2 2 1 90\nA2 3 1 90\nE2 4 4 90"}}
    played = []
    original = pipeline_module.render_soundfont
    monkeypatch.setattr(pipeline_module, "render_soundfont", lambda *arguments, **keywords: played.append(1) or original(*arguments, **keywords))
    stems_by_round = []
    original_mix = mixing_module.mix

    def keep_parts(parts_audio, *arguments, **keywords):
        stems_by_round.append({name: audio.copy() for name, audio in parts_audio.items()})
        return original_mix(parts_audio, *arguments, **keywords)

    monkeypatch.setattr(mixing_module, "mix", keep_parts)

    def review(measurements, mix_round):
        return _merged_mix(concept, {"parts": {"rhythm": {"guitar": {"takes": 1}}}}) if mix_round == 1 else None

    render_track(concept=concept, sections=sections, notes_by_section=notes, tempo=120.0, length_seconds=4.0,
                 settings={"export_formats": ["wav"], "sample_rate": RATE, "bit_depth": 24}, output_folder=tmp_path,
                 review_mix=review, mix_rounds=2)
    assert len(played) == 3  # two takes, then one take again after the Mixer's change
    first = stems_by_round[0]["rhythm"]
    assert not np.allclose(first[:, 0], first[:, 1])  # the two takes differ, one left and one right
    again = stems_by_round[-1]["rhythm"]
    assert np.allclose(again[:, 0], again[:, 1], atol=1e-4)  # one take again: the same in both channels


# ---------- 0.6.3: Save stems, off by default ----------

def test_stems_are_saved_only_when_switched_on(tmp_path):
    from tidewell.settings import DEFAULT_SETTINGS

    assert DEFAULT_SETTINGS["save_stems"] is False
    concept = {"title": "stems", "meter": "4/4", "parts": [{"name": "keys", "instrument": "grand_piano"}]}
    sections = [{"name": "A", "bars": 1, "parts": ["keys"]}]
    notes = {"A": {"keys": "C4 0 4 80"}}
    for switched_on in (False, True):
        folder = tmp_path / str(switched_on)
        files = render_track(concept=concept, sections=sections, notes_by_section=notes, tempo=120.0, length_seconds=2.0,
                             settings={"export_formats": ["wav"], "save_stems": switched_on}, output_folder=folder, title="Stems")
        assert len(files["stems"]) == (1 if switched_on else 0)
        assert (folder / "Stems stems").is_dir() == switched_on  # no empty stems folder when they're off
