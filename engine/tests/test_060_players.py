"""0.6.0: the Performer, the realism check, drums by default and the wobble rules."""

import numpy as np

from tidewell import notes as notation
from tidewell.producer import genre_card, genre_wants_drums, listener_wants_no_drums
from tidewell.render import instruments, performance, realism
from tidewell.render.arrangement import PartTimeline, TimedEvent

CATALOG = instruments.catalog({})


def _parse(text):
    return notation.parse_all(text)


def test_acoustic_guitar_cannot_hold_a_bend():
    events, controls = _parse("E3 0 2 80\nbend 0.5 0.5 0 1")
    problems = performance.rule_problems(CATALOG["nylon_guitar"], events, controls)
    assert problems and "can't bend a note and hold it" in problems[0]
    events, controls = _parse("E3 0 2 80\nbend 0.5 0.5 0 2")
    assert performance.rule_problems(CATALOG["clean_guitar"], events, controls) == []


def test_acoustic_guitar_may_push_a_little_and_come_back():
    events, controls = _parse("E3 0 2 80\nbend 0.5 0.25 0.3 0")
    assert performance.rule_problems(CATALOG["steel_guitar"], events, controls) == []
    events, controls = _parse("E3 0 2 80\nbend 0.5 0.25 1 0")
    assert performance.rule_problems(CATALOG["steel_guitar"], events, controls)


def test_pads_hold_a_steady_level_except_in_the_first_and_last_sections():
    pad = CATALOG["tidewell_warm_pad"]
    events, controls = _parse("C3 0 8 70\nlevel 0 4 40 120")
    assert performance.rule_problems(pad, events, controls, fade_allowed=False)
    assert performance.rule_problems(pad, events, controls, fade_allowed=True) == []
    events, controls = _parse("C3 0 8 70\nlevel 0 4 100 120")
    assert performance.rule_problems(pad, events, controls, fade_allowed=False) == []


def test_performer_findings_name_what_a_player_would_change():
    flute = CATALOG["flute"]
    events, controls = _parse("\n".join([f"C5 {beat} 1 {80 if beat % 2 else 70}" for beat in range(20)] + ["E5 0 1 80"]))
    findings = performance.performer_findings(flute, events, controls, 4.0)
    assert any("chords on a one-note instrument" in item for item in findings)
    assert any("no breath" in item for item in findings)
    events, controls = _parse("\n".join(f"C2 {beat} 1 90" for beat in range(10)))
    findings = performance.performer_findings(CATALOG["flute"], events, controls, 4.0)
    assert any("outside the" in item for item in findings) and any("one velocity" in item for item in findings)


def test_drums_have_four_limbs():
    events, controls = _parse("36 0 1 90\n38 0 1 90\n42 0 1 90\n49 0 1 90\n51 0 1 90")
    assert any("two hands and two feet" in item for item in performance.performer_findings(CATALOG["drum_kit"], events, controls, 4.0))


def test_drums_by_default_where_the_genre_has_them():
    assert genre_wants_drums(genre_card("Boom bap")) and genre_wants_drums(genre_card("Bossa nova"))
    assert not genre_wants_drums(genre_card("Ambient"))
    assert listener_wants_no_drums("calm piano, no drums please") and listener_wants_no_drums("", "drumless jazz")
    assert not listener_wants_no_drums("big drums and bass")


def _section_times(seconds):
    return [{"name": "A", "start_seconds": 0.0, "end_seconds": seconds}]


def test_realism_hears_silent_notes():
    rate = 8000
    audio = np.zeros((rate * 4, 2), dtype=np.float32)
    audio[: rate, :] = 0.5  # only the first note sounds
    timeline = PartTimeline("lead", [TimedEvent(60, 0.0, 1.0, 90, "note")] + [TimedEvent(100, 1.0 + index * 0.5, 1.4 + index * 0.5, 90, "note") for index in range(4)])
    found = realism.findings({"lead": audio}, {"lead": timeline}, {"lead": CATALOG["flute"]}, [{"name": "A", "bars": 2}], _section_times(4.0), rate)
    assert found and found[0]["part"] == "lead" and "made no sound" in found[0]["problem"]


def test_realism_hears_a_pad_that_pumps():
    rate = 8000
    seconds = 8
    envelope = np.where((np.arange(rate * seconds) // (rate // 2)) % 2 == 0, 0.5, 0.05).astype(np.float32)
    audio = np.stack([envelope, envelope], axis=1)
    timeline = PartTimeline("pad", [TimedEvent(60, 0.0, float(seconds), 70, "note")])
    sections = [{"name": "Intro", "bars": 2}, {"name": "A", "bars": 4}, {"name": "Outro", "bars": 2}]
    times = [{"name": "Intro", "start_seconds": -2.0, "end_seconds": 0.0}, {"name": "A", "start_seconds": 0.0, "end_seconds": 8.0},
             {"name": "Outro", "start_seconds": 8.0, "end_seconds": 10.0}]
    found = realism.findings({"pad": audio}, {"pad": timeline}, {"pad": CATALOG["tidewell_warm_pad"]}, sections, times, rate)
    assert any("swings" in item["problem"] for item in found)
    steady = np.full((rate * seconds, 2), 0.3, dtype=np.float32)
    assert not realism.findings({"pad": steady}, {"pad": timeline}, {"pad": CATALOG["tidewell_warm_pad"]}, sections, times, rate)


def test_realism_findings_go_to_the_fixer_and_the_parts_play_again(tmp_path, monkeypatch):
    """A full replay production with the realism check on: the pad that pumps is sent to the Fixer once."""
    from pathlib import Path

    from tidewell import producer, settings as settings_module
    from tidewell.database import Database
    from tidewell.engine import Engine

    monkeypatch.setitem(settings_module.DEFAULT_SETTINGS, "realism_rounds", 1)
    monkeypatch.setenv("TIDEWELL_HOME", str(tmp_path / "home"))
    fixed = []
    original_fix = producer.Production._fix

    def fake_fix(self, section, brief, issues, source):
        if source != "Realism check":
            return original_fix(self, section, brief, issues, source)
        fixed.append((section["name"], source, [issue["part"] for issue in issues]))
        notes = dict(self.state.notes[section["name"]])
        notes["pad"] = "\n".join(line for line in notes["pad"].splitlines() if not line.startswith("level"))
        self.state.notes[section["name"]] = notes
        return "steadied the pad", []

    monkeypatch.setattr(producer.Production, "_fix", fake_fix)
    engine = Engine(Database(tmp_path / "tidewell.db"), replay_folder=Path(__file__).parent / "replays" / "calm-ocean")
    engine.produce(3, 5, ["Ambient"], "calm ocean", seed=9, background=False)
    assert fixed and all(source == "Realism check" and parts == ["pad"] for _, source, parts in fixed)
    assert len({name for name, _, _ in fixed}) == len(fixed)  # each section once
    assert engine.get_track(1)["status"] == "finished"


# ---------- 0.6.1: the exported MIDI names real instruments ----------

def test_midi_names_the_sound_each_part_really_played(tmp_path):
    import pretty_midi

    from tidewell.render import pipeline
    from tidewell.render.arrangement import expand

    library_guitar = instruments.Instrument("emilyguitar", "Emilyguitar — realistic", "sfz", group="Guitars", library="emilyguitar")
    library_kit = instruments.Instrument("virtuosity_drums", "Virtuosity Drums — realistic", "sfz", drums=True, group="Drum kits", library="virtuosity_drums")
    concept = {"meter": "4/4", "parts": [{"name": "guitar", "instrument": "clean_guitar"}, {"name": "drums", "instrument": "drum_kit"},
                         {"name": "pad", "instrument": "tidewell_warm_pad"}, {"name": "cello", "instrument": "vsco_cello_section"}]}
    sections = [{"name": "A", "bars": 1, "parts": ["guitar", "drums", "pad", "cello"]}]
    notes = {"A": {"guitar": "E3 0 1 80", "drums": "36 0 1 90", "pad": "C3 0 4 70", "cello": "C3 0 4 70"}}
    timelines = expand(sections, notes, 120.0, [part["name"] for part in concept["parts"]], concept=concept, seed="midi")
    cello = instruments.Instrument("vsco_cello_section", "Cello section — realistic", "sfz", group="Ensembles and choir", library="vsco2")
    playing = {"guitar": library_guitar, "drums": library_kit, "pad": CATALOG["tidewell_warm_pad"], "cello": cello}
    path = tmp_path / "track.mid"
    pipeline._write_midi(path, concept, timelines, instruments.catalog({}), 120.0, sections, playing)
    tracks = {track.name: track for track in pretty_midi.PrettyMIDI(str(path)).instruments}
    assert tracks["drums"].is_drum
    assert not tracks["guitar"].is_drum and tracks["guitar"].program == instruments.midi_program(library_guitar) != 0
    assert tracks["pad"].program == 89 and tracks["cello"].program == 48


def test_midi_programs_for_every_kind_of_sound():
    assert instruments.midi_program(CATALOG["flute"]) == CATALOG["flute"].program
    assert instruments.midi_program(CATALOG["martin_acoustic_guitar"]) == CATALOG["steel_guitar"].program
    assert instruments.midi_program(instruments.Instrument("x", "X", "plugin")) == 0
    assert instruments.midi_drums(CATALOG["drum_kit"]) and not instruments.midi_drums(CATALOG["flute"])
