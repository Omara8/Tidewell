"""0.6.0: the three licence tiers, licence records, rights sheets, and the new free sounds."""

from __future__ import annotations

import numpy as np
import pytest

from tidewell import libraries, licenses
from tidewell.render import instruments, rooms, synths
from tidewell.render.arrangement import PartTimeline, TimedEvent


def test_three_tiers_only():
    assert list(libraries.TAGS) == ["free", "credit", "license"]
    assert libraries.TAGS["license"] == "Paid"
    assert libraries.FILTERS["any"] == {"free", "credit", "license"}
    assert "noncommercial" not in libraries.FILTERS["any"]
    assert libraries.tier("noncommercial") == "license"
    # old tracks still show their retired tag, and it stays the strictest
    assert libraries.strictest(["free", "noncommercial"]) == "noncommercial"


@pytest.mark.parametrize("library", libraries.LIBRARIES, ids=lambda library: library.identifier)
def test_every_library_has_a_licence_record(library):
    record = licenses.library_record(library)
    assert record["tier"] in libraries.TAGS
    assert record["clause"], f"{library.identifier} has no clause its tier rests on"
    commit = library.raw_base.rstrip("/").rsplit("/", 1)[-1]
    assert commit in record["where"] and record["where"].endswith(library.license_file)
    assert record["checked"] == licenses.CHECKED
    if library.tag == "credit":
        assert library.credit


@pytest.mark.parametrize("library", libraries.LIBRARIES, ids=lambda library: library.identifier)
def test_every_library_has_a_manifest(library):
    manifest = libraries.manifest(library.identifier)["instruments"]
    for instrument in library.instruments:
        if library.identifier == "vsco2" and not manifest:
            continue
        assert manifest.get(instrument.identifier, {}).get("files"), f"{instrument.identifier} has no file list"


def test_new_free_libraries_are_cc0_and_free():
    new = [library for library in libraries.LIBRARIES if library.identifier.startswith(("freepats_", "caveman", "cowsynth", "body_percussion"))]
    assert len(new) == 16
    assert all(library.tag == "free" and library.license_name == "CC0 1.0" for library in new)


def test_caveman_programs_carry_preset_controls():
    library = libraries.library("caveman_cosmonaut")
    for name in library.mapping_files:
        text = (libraries.MAPPINGS / name).read_text(encoding="utf-8")
        assert "<control>" in text and "set_cc16=" in text and '#include "mappings/poly_map.sfz"' in text


def test_rights_sheet_lists_every_sound_and_credit():
    sounds = [
        {"part": "Piano", "display": "Salamander grand", "tag": "credit", "library": "salamander_grand_piano", "kind": "sfz"},
        {"part": "Pad", "display": "Warm analog pad", "tag": "free", "library": "", "kind": "synth"},
        {"part": "Bass", "display": "Bass", "tag": "free", "library": "", "kind": "soundfont"},
        {"part": "Guitar", "display": "Kontakt 8", "tag": "license", "library": "", "kind": "plugin"},
    ]
    text = licenses.rights_text("Test", 2, sounds, {})
    assert "Tier: Paid" in text
    for entry in sounds:
        assert entry["part"] in text
    assert "Alexander Holm" in text  # the Salamander credit line
    assert "GeneralUser GS" in text and "Made by Tidewell itself" in text
    assert "You tagged this plugin Paid." in text


def test_code_made_synths_play_and_are_free():
    timeline = PartTimeline("pad", events=[TimedEvent(pitch, 0.1, 0.8, 90, "note") for pitch in (48, 55, 60)])
    for identifier in synths.PATCHES:
        audio = synths.render_synth(timeline, identifier, 24000, 24000 * 2)
        assert audio.shape == (48000, 2) and np.isfinite(audio).all()
        assert np.abs(audio).max() > 0.01, identifier
    catalog = instruments.catalog({})
    for identifier in synths.PATCHES:
        assert catalog[identifier].kind == "synth" and catalog[identifier].tag == "free"
    assert licenses.record_for_sound({"kind": "synth"}, {})["tier"] == "free"


def test_rooms_fall_back_when_the_pack_is_missing(tmp_path, monkeypatch):
    from tidewell.render import mixing

    monkeypatch.setenv("TIDEWELL_HOME", str(tmp_path))
    monkeypatch.setattr(rooms, "PACK", tmp_path / "missing.zip")
    assert rooms.available() == {} and rooms.find("nice drum room") is None
    audio = np.zeros((4800, 2), dtype=np.float32)
    audio[0] = 1.0
    out = mixing.room(audio, {"space": "nice drum room"}, 48000)
    assert out.shape == audio.shape and np.isfinite(out).all()


def test_rooms_use_a_real_recording(tmp_path, monkeypatch):
    import zipfile

    import soundfile

    from tidewell.render import mixing

    monkeypatch.setenv("TIDEWELL_HOME", str(tmp_path / "home"))
    impulse = np.zeros((2400, 2), dtype=np.float32)
    impulse[0] = 1.0
    impulse[1200] = 0.5
    soundfile.write(tmp_path / "Nice Drum Room.wav", impulse, 48000)
    pack = tmp_path / "IMreverbs.zip"
    with zipfile.ZipFile(pack, "w") as bundle:
        bundle.write(tmp_path / "Nice Drum Room.wav", "IMreverbs/Nice Drum Room.wav")
    monkeypatch.setattr(rooms, "PACK", pack)
    assert list(rooms.available()) == ["nice drum room"]
    assert rooms.find("Nice Drum Room") is not None
    sends = np.zeros((4800, 2), dtype=np.float32)
    sends[0] = 1.0
    out = mixing.room(sends, {"space": "nice drum room", "predelay_ms": 0}, 48000)
    echo, between = np.abs(out[1150:1300]).max(), np.abs(out[500:1000]).max()
    assert echo > 0.01 and echo > 5 * between  # the recording's single echo at 25 ms, silence before it


# ---------- Realistic = real only, and New track sound sources ----------

from tidewell.render import instruments as instrument_catalog
from tidewell.render.pipeline import choose_sounds
from tidewell.settings import DEFAULT_SETTINGS


def _settings(**changes):
    import copy
    settings = copy.deepcopy(DEFAULT_SETTINGS)
    settings.update(changes)
    return settings


def test_realistic_catalog_has_no_general_midi():
    catalog = instrument_catalog.catalog(_settings(), None, "realistic")
    assert catalog
    assert all(instrument.kind in ("sfz", "synth", "texture") for instrument in catalog.values())
    assert "steel_guitar" not in catalog
    assert "martin_acoustic_guitar" in catalog


def test_standard_catalog_keeps_general_midi():
    assert "steel_guitar" in instrument_catalog.catalog(_settings(), None, "standard")


def test_sources_keep_only_picked_sources():
    builtin_only = instrument_catalog.catalog(_settings(), None, None, ["builtin"])
    assert builtin_only and all(instrument_catalog.source_of(instrument) == "builtin" for instrument in builtin_only.values())
    assert instrument_catalog.catalog(_settings(), None, None, []) == instrument_catalog.catalog(_settings())
    assert instrument_catalog.catalog(_settings(), None, None, ["no_such_source"]) == {}


def test_catalog_text_follows_quality():
    text = instrument_catalog.catalog_text(_settings(), None, "realistic")
    assert "steel_guitar" not in text and "tidewell_warm_pad" in text


def test_plugin_counts_as_real_only_when_switched_on():
    plugin = instrument_catalog.Instrument("plugin_x", "X", "plugin", plugin_id="plugin_x")
    assert not instrument_catalog.is_real(plugin, _settings())
    assert instrument_catalog.is_real(plugin, _settings(plugin_real={"plugin_x": True}))


def test_realistic_choice_swaps_general_midi_guitar_for_martin():
    concept = {"parts": [{"name": "Guitar", "instrument": "steel_guitar"}, {"name": "Pad", "instrument": "tidewell_warm_pad"}]}
    playing, report = choose_sounds(concept, _settings(), "realistic", None)
    assert playing["Guitar"].identifier == "martin_acoustic_guitar"
    assert report[0]["realistic"] and not report[0]["fallback"]
    assert playing["Pad"].kind == "synth" and report[1]["realistic"]


def test_standard_choice_keeps_general_midi():
    playing, report = choose_sounds({"parts": [{"name": "Guitar", "instrument": "steel_guitar"}]}, _settings(), "standard", None)
    assert playing["Guitar"].identifier == "steel_guitar" and not report[0]["realistic"]


def test_plugin_settings_defaults():
    for key, value in {"plugin_folders": [], "plugin_real": {}, "plugin_presets": {}, "plugin_descriptions": {}}.items():
        assert DEFAULT_SETTINGS[key] == value


def test_plugin_presets_become_one_sound_each(tmp_path, monkeypatch):
    bundle = tmp_path / "Pianist.vst3"
    bundle.mkdir()
    found = instrument_catalog.Instrument("plugin_pianist", "Pianist", "plugin", plugin_path=str(bundle), plugin_id="plugin_pianist")
    monkeypatch.setattr(instrument_catalog, "find_plugin_instruments", lambda folders, tags: [found])
    preset = tmp_path / "Felt.vstpreset"
    preset.write_bytes(b"x")
    settings = _settings(plugin_presets={"plugin_pianist": [{"name": "Felt", "path": str(preset), "description": "soft felt piano", "range": "A0-C8"}]})
    sounds = instrument_catalog.plugin_instruments(settings)
    assert len(sounds) == 1
    assert sounds[0].preset_path == str(preset) and sounds[0].plugin_id == "plugin_pianist"


# ---------- Settings > Your plugins (engine commands) ----------

@pytest.fixture()
def plugin_engine(tmp_path, monkeypatch):
    from tidewell.database import Database
    from tidewell.engine import Engine

    monkeypatch.setenv("TIDEWELL_HOME", str(tmp_path / "home"))
    folder = tmp_path / "plugins"
    (folder / "Pianist.vst3").mkdir(parents=True)
    monkeypatch.setattr(instrument_catalog, "standard_plugin_folders", lambda: [])
    instrument_catalog._PLUGIN_SCANS.clear()
    engine = Engine(Database(tmp_path / "tidewell.db"))
    engine.set_plugin_folders([str(folder)])
    return engine, tmp_path


def test_plugin_overview_lists_found_plugins(plugin_engine):
    engine, _ = plugin_engine
    overview = engine.plugin_overview()
    assert [plugin["name"] for plugin in overview["plugins"]] == ["Pianist"]
    assert overview["plugins"][0]["tag"] == "license" and overview["plugins"][0]["real"] is False


def test_save_plugin_sets_tier_real_description_and_presets(plugin_engine):
    engine, tmp_path = plugin_engine
    preset = tmp_path / "Felt.vstpreset"
    preset.write_bytes(b"x")
    overview = engine.save_plugin("plugin_pianist", {"tag": "free", "real": True, "description": "felt piano",
                                                     "presets": [{"path": str(preset), "description": "soft"}]})
    plugin = overview["plugins"][0]
    assert plugin["tag"] == "free" and plugin["real"] and plugin["description"] == "felt piano"
    assert plugin["presets"][0]["name"] == "Felt" and plugin["presets"][0]["found"]
    listed = {item["id"]: item for item in engine.list_instruments()}
    assert listed["plugin_pianist__felt"]["real"] and listed["plugin_pianist__felt"]["source"] == "plugin_pianist__felt"


def test_save_plugin_refuses_other_files_and_unknown_tiers(plugin_engine):
    engine, _ = plugin_engine
    with pytest.raises(ValueError):
        engine.save_plugin("plugin_pianist", {"presets": [{"path": "C:/x.fxp"}]})
    with pytest.raises(ValueError):
        engine.save_plugin("plugin_pianist", {"tag": "noncommercial"})


def test_list_instruments_names_each_source(plugin_engine):
    engine, _ = plugin_engine
    listed = {item["id"]: item for item in engine.list_instruments()}
    assert listed["grand_piano"]["source_label"] == "Built in"
    assert listed["plugin_pianist"]["source_label"] == "Pianist"


def _production(quality, picks, only=False):
    from tidewell.producer import Production, ProductionState

    production = Production.__new__(Production)
    production.settings = _settings()
    production.state = ProductionState(track_id=1, version=1, length_seconds=200, genres_offered=["Ambient"], vibe="",
                                       instruments=picks, only_these_instruments=only, license_filter="free", quality=quality)
    return production


def test_realistic_brief_asks_to_swap_unreal_picks():
    production = _production("realistic", ["steel_guitar", "tidewell_warm_pad"])
    assert production._unreal_picks() == ["steel_guitar"]
    text = production._instrument_request_text()
    assert text.startswith("tidewell_warm_pad.") and "steel_guitar" in text and "closest real instrument" in text


def test_standard_brief_keeps_every_pick():
    production = _production("standard", ["steel_guitar"])
    assert production._unreal_picks() == [] and "closest real" not in production._instrument_request_text()


# ---------- the shipped Voxengo pack ----------

def test_shipped_room_pack_is_the_unaltered_original():
    import hashlib
    import zipfile

    assert hashlib.sha256(rooms.PACK.read_bytes()).hexdigest() == "712e6baeca7a0ed04934d84a1a2cdbb6501c63bd851c33588ad0d3de22390588"
    names = zipfile.ZipFile(rooms.PACK).namelist()
    assert "license.txt" in names and sum(name.endswith(".wav") for name in names) == 38


def test_shipped_rooms_unpack_and_describe_themselves(tmp_path, monkeypatch):
    monkeypatch.setenv("TIDEWELL_HOME", str(tmp_path))
    found = rooms.available()
    assert len(found) == 38 and rooms.find("Musikvereinsaal") is not None
    text = rooms.catalog_text()
    assert '"direct cabinet n1": a guitar speaker cabinet, not a room' in text
    assert '"st nicolaes church": decays in about 3.4 s' in text


def test_shipped_room_echoes_a_click(tmp_path, monkeypatch):
    import numpy as np
    from tidewell.render import mixing

    monkeypatch.setenv("TIDEWELL_HOME", str(tmp_path))
    click = np.zeros((48000 * 2, 2), dtype=np.float32)
    click[1000] = 1.0
    out = mixing.room(click, {"space": "musikvereinsaal", "predelay_ms": 0}, 48000)
    assert np.abs(out[24000:]).max() > 1e-4  # still ringing half a second later


def test_real_room_keeps_no_size_or_decay(tmp_path, monkeypatch):
    from tidewell.producer import _fit_room, _merged_mix

    monkeypatch.setenv("TIDEWELL_HOME", str(tmp_path))
    concept = {"parts": [], "room": {"space": "musikvereinsaal", "size": 0.9, "decay_seconds": 5, "damping": 0.4}}
    assert _fit_room(concept)["room"] == {"space": "musikvereinsaal", "damping": 0.4}
    algorithmic = {"parts": [], "room": {"size": 0.9, "decay_seconds": 5}}
    assert _fit_room(algorithmic)["room"] == {"size": 0.9, "decay_seconds": 5}
    merged = _merged_mix({"parts": [], "room": {"space": "nice drum room"}}, {"room": {"decay_seconds": 3}})
    assert "decay_seconds" not in merged["room"]
