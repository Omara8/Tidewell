"""Sound libraries, license tags and filters, realistic fallbacks, credits, exports and file names (0.4.0)."""

import json
from pathlib import Path

import pytest
import soundfile

from tidewell import libraries, sfz, sound_libraries
from tidewell.database import Database
from tidewell.engine import Engine
from tidewell.render import instruments
from tidewell.render.pipeline import choose_sounds, credits_text, file_stem, render_track


def test_every_library_has_a_manifest_for_every_instrument_and_a_known_tag():
    for library in libraries.LIBRARIES:
        assert library.tag in libraries.TAGS
        assert library.raw_base.startswith("https://raw.githubusercontent.com/") and len(library.raw_base.rstrip("/").rsplit("/", 1)[1]) == 40
        if library.tag == "credit":
            assert library.credit
        manifest = libraries.manifest(library.identifier)
        for instrument in library.instruments:
            entry = manifest["instruments"][instrument.identifier]
            assert entry["files"] and entry["bytes"] == sum(size for _, size in entry["files"])
            for replaced in instrument.replaces:
                assert replaced in {item.identifier for item in instruments.SOUNDFONT_INSTRUMENTS}, replaced


def test_strictest_tag_wins():
    assert libraries.strictest(["free", "credit", "free"]) == "credit"
    assert libraries.strictest(["free", "noncommercial", "license"]) == "noncommercial"
    assert libraries.strictest([]) == "free"


def test_sfz_reader_follows_includes_defines_and_default_path():
    files = {
        "Programs/kit.sfz": '#define $DIR samples\n<control>\ndefault_path=../$DIR/\n#include "maps/snare.sfzh"\n<region> key=36 sample=Kick\\kick 1.wav',
        "Programs/maps/snare.sfzh": "<region> lokey=37 hikey=40 sample=snare.flac",
    }
    program = sfz.read_program(files.get, "Programs/kit.sfz")
    assert program.includes == ["Programs/maps/snare.sfzh"]
    assert program.samples == ["samples/snare.flac", "samples/Kick/kick 1.wav"]
    assert (program.low_key, program.high_key) == (36, 40)


def test_library_folder_rules(tmp_path, monkeypatch):
    assert sound_libraries.check_folder("")["ok"] is False
    inside = sound_libraries.paths.ENGINE_ROOT.parent / "assets"
    assert "outside Tidewell" in sound_libraries.check_folder(str(inside))["problem"]
    good = sound_libraries.check_folder(str(tmp_path / "libraries"))
    assert good["ok"] and (tmp_path / "libraries").is_dir()


def _fake_install(tmp_path, instrument_id):
    """Marks an instrument as downloaded without fetching it (the download itself is covered by the e2e script)."""
    settings = {"library_folder": str(tmp_path)}
    library, instrument = sound_libraries.find_instrument(instrument_id)
    program = tmp_path / library.identifier / instrument.sfz
    program.parent.mkdir(parents=True, exist_ok=True)
    program.write_text("<region> sample=x.wav", encoding="utf-8")
    (tmp_path / sound_libraries.STATE_FILE).write_text(json.dumps({"installed": {instrument_id: library.identifier}}), encoding="utf-8")
    return settings


def test_installed_instruments_join_the_catalog_and_the_license_filter_hides_credit_ones(tmp_path):
    settings = _fake_install(tmp_path, "salamander_grand")
    assert "salamander_grand" in instruments.catalog(settings, "any")
    assert "salamander_grand" in instruments.catalog(settings, "credit")
    assert "salamander_grand" not in instruments.catalog(settings, "free")
    assert instruments.catalog(settings)["salamander_grand"].tag == "credit"
    assert "grand_piano" in instruments.catalog(settings, "free")


def test_realistic_swaps_what_it_can_and_reports_fallbacks(tmp_path):
    settings = _fake_install(tmp_path, "salamander_grand")
    concept = {"parts": [{"name": "piano", "instrument": "grand_piano"}, {"name": "drums", "instrument": "power_kit"}]}
    _, under_free = choose_sounds(concept, settings, "realistic", "free")
    assert [entry["instrument"] for entry in under_free] == ["grand_piano", "power_kit"]  # the credit piano isn't allowed
    assert [entry["fallback"] for entry in under_free] == [True, True]
    playing, under_credit = choose_sounds(concept, settings, "realistic", "credit")
    assert playing["piano"].identifier == "salamander_grand" and under_credit[0]["tag"] == "credit" and not under_credit[0]["fallback"]
    assert "Alexander Holm" in credits_text("Glass Rain", under_credit)
    _, standard = choose_sounds(concept, settings, "standard", "credit")
    assert not any(entry["fallback"] for entry in standard)


def test_plugins_are_untagged_until_the_listener_tags_them(tmp_path):
    folder = tmp_path / "plugins"
    (folder / "Oud.vst3").mkdir(parents=True)
    found = instruments.find_plugin_instruments(str(folder))
    assert found[0].tag == "license"
    assert instruments.find_plugin_instruments(str(folder), {found[0].identifier: "free"})[0].tag == "free"


def test_own_library_lists_every_sfz_program(tmp_path):
    (tmp_path / "Kits").mkdir()
    (tmp_path / "Kits" / "rock_kit.sfz").write_text("<region> sample=a.wav", encoding="utf-8")
    (tmp_path / "lead.sfz").write_text("<region> sample=b.wav", encoding="utf-8")
    own = {"name": "My Stuff", "folder": str(tmp_path), "tag": "license"}
    found = sound_libraries.own_instruments(own)
    assert [(item["name"], item["kind"]) for item in found] == [("rock kit (My Stuff)", "drums"), ("lead (My Stuff)", "melodic")]
    settings = {"own_libraries": [own]}
    assert instruments.catalog(settings, "free") == {key: value for key, value in instruments.catalog(settings, "free").items() if value.tag == "free"}
    assert {item["id"] for item in found} <= set(instruments.catalog(settings, "any"))


def test_file_names_follow_the_track_name_on_every_os():
    assert file_stem("Glass: Under/Neon *Rain*?", 1) == "Glass Under Neon Rain"
    assert file_stem("Glass Under Neon Rain", 3) == "Glass Under Neon Rain (v3)"
    assert file_stem("CON", 1) == "CON track"
    assert file_stem(" .. ", 1) == "Track"


CONCEPT = {"title": "Lanterns", "meter": "4/4", "parts": [{"name": "keys", "instrument": "grand_piano", "mix": {"volume_db": -6}}]}
SECTIONS = [{"name": "A", "bars": 2, "parts": ["keys"]}]
NOTES = {"A": {"keys": "C4 0 4 90\nE4 4 4 90"}}


def test_exports_flac_wav_mp3_at_48k_named_after_the_track(tmp_path):
    settings = {"export_formats": ["wav", "mp3"], "sample_rate": 44100, "bit_depth": 24, "save_stems": True}
    files = render_track(concept=CONCEPT, sections=SECTIONS, notes_by_section=NOTES, tempo=120.0, length_seconds=4.0, settings=settings,
                         output_folder=tmp_path / "v1", title="Lanterns: Low/Water", export={"formats": ["flac", "mp3"], "sample_rate": 48000, "bit_depth": 16})
    assert Path(files["flac"]).name == "Lanterns Low Water.flac" and "wav" not in files
    info = soundfile.info(files["flac"])
    assert (info.samplerate, info.subtype, info.format) == (48000, "PCM_16", "FLAC")
    assert Path(files["mp3"]).exists() and Path(files["midi"]).name == "Lanterns Low Water.mid"
    assert [Path(path).name for path in files["stems"]] == ["Lanterns Low Water - keys.flac"]
    assert files["license_tag"] == "free" and "credits" not in files


def test_renaming_a_track_renames_its_files(tmp_path, monkeypatch):
    monkeypatch.setenv("TIDEWELL_HOME", str(tmp_path / "home"))
    engine = Engine(Database(tmp_path / "tidewell.db"))
    database = engine.database
    track_id = database.create_track(["Ambient"], "", 4.0)
    database.update_track(track_id, title="Lanterns", status="finished", concept=CONCEPT, tempo=120.0)
    database.create_version(track_id, 1, "First produce")
    files = render_track(concept=CONCEPT, sections=SECTIONS, notes_by_section=NOTES, tempo=120.0, length_seconds=4.0, settings={"save_stems": True},
                         output_folder=tmp_path / "v1", title="Lanterns")
    database.update_version(track_id, 1, folder=str(tmp_path / "v1"), files={key: value for key, value in files.items() if key not in ("sounds", "license_tag")})
    track = engine.rename_track(track_id, "Paper Boats")
    renamed = track["versions"][0]["files"]
    assert Path(renamed["wav"]).name == "Paper Boats.wav" and Path(renamed["wav"]).exists()
    assert Path(renamed["stems"][0]).parent.name == "Paper Boats stems" and Path(renamed["stems"][0]).exists()
    assert not (tmp_path / "v1" / "Lanterns.wav").exists()


def test_produce_rejects_unknown_license_and_quality(tmp_path, monkeypatch):
    monkeypatch.setenv("TIDEWELL_HOME", str(tmp_path / "home"))
    engine = Engine(Database(tmp_path / "tidewell.db"))
    production = engine._new_production()
    with pytest.raises(ValueError, match="license"):
        production.produce(1, 2, ["Ambient"], "", license_filter="whatever")
    with pytest.raises(ValueError, match="quality"):
        production.produce(1, 2, ["Ambient"], "", quality="ultra")
    with pytest.raises(ValueError, match="format"):
        production.produce(1, 2, ["Ambient"], "", export={"formats": ["ogg"]})


class ScriptedListener:
    def __init__(self, replies):
        self.replies = list(replies)
        self.messages = []

    def new_session_id(self):
        return "listener-session"

    def send(self, *, agent, session_id, session_started, system_prompt_path, message, model):
        from tidewell.agents.backend import AgentReply

        self.messages.append((agent, session_started, message))
        reply = self.replies.pop(0)
        return AgentReply(text=json.dumps(reply), data=reply, session_id=session_id)


def test_listener_plans_changes_with_times_and_is_steered_on_bad_bars(tmp_path, monkeypatch):
    from tidewell.producer import Production

    monkeypatch.setenv("TIDEWELL_HOME", str(tmp_path / "home"))
    replay = Path(__file__).parent / "replays" / "calm-ocean"
    engine = Engine(Database(tmp_path / "tidewell.db"), replay_folder=replay)
    engine.produce(3, 5, ["Ambient"], "calm ocean", seed=9, background=False)
    track = engine.get_track(1)
    first = track["sections"][0]
    part = next(name for name in Production._section_from_row(engine.database.list_sections(1, 1)[0])["parts"])
    bad = {"questions": [], "changes": [{"section": first["name"], "bars": [1, 999], "part": part, "plain": "x", "detail": "y", "from_note": "boring"}]}
    good = {"questions": [{"question": "\"weak\": which part?", "choices": ["Piano", "Everything"]}],
            "changes": [{"section": first["name"], "bars": [1, 2], "part": part, "plain": "Add movement.", "detail": "Bars 1-2: add passing notes.", "from_note": "boring"}]}
    backend = ScriptedListener([bad, good])
    monkeypatch.setattr(engine, "backend", lambda settings: backend)
    plan = engine.listen_to_notes(1, [{"pin": {"kind": "moment", "seconds": 3}, "text": "boring"}, {"pin": {"kind": "track"}, "text": "weak"}])
    assert "outside the section's bars" in backend.messages[1][2] and backend.messages[1][1] is True  # same session, steered
    assert "the moment at 3.0 s" in backend.messages[0][2] and f"### {first['name']}: bars 1-" in backend.messages[0][2]
    change = plan["changes"][0]
    seconds_per_bar = (first["end_seconds"] - first["start_seconds"]) / first["bars"]
    assert change["start"] == round(first["start_seconds"], 3) and abs(change["end"] - (first["start_seconds"] + 2 * seconds_per_bar)) < 0.01
    sent = {}
    monkeypatch.setattr(engine, "revise", lambda track_id, scope, feedback: sent.update(scope=scope, feedback=feedback))
    with pytest.raises(ValueError, match="question"):
        engine.revise_with_plan(1, plan)
    plan["questions"][0]["answer"] = "Piano"
    engine.revise_with_plan(1, plan)
    assert sent["scope"] == "Whole track" and "Bars 1-2: add passing notes." in sent["feedback"] and "with \"Piano\"" in sent["feedback"]
    plan["changes"][0]["dropped"] = True
    plan["questions"] = []
    with pytest.raises(ValueError, match="dropped"):
        engine.revise_with_plan(1, plan)
