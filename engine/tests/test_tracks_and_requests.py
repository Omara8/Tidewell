"""0.3.0: what the listener asks for is kept and honoured, tracks can be renamed, the player gets a waveform,
render progress names its parts, failures carry their details, and FluidSynth is found wherever it was unzipped."""

import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pytest

from tidewell.agents.backend import AgentReply
from tidewell.database import Database
from tidewell.engine import Engine
from tidewell.producer import Production, ProductionState
from tidewell.render import instruments, pipeline, synthesis
from tidewell.render.arrangement import GainSegment, PartTimeline
from tidewell.server import Server, friendly_error

REPLAY = Path(__file__).parent / "replays" / "calm-ocean"
CALM_OCEAN_CONCEPT = json.loads((REPLAY / "002-concept.json").read_text(encoding="utf-8"))["reply"]


@pytest.fixture()
def engine(tmp_path, monkeypatch):
    monkeypatch.setenv("TIDEWELL_HOME", str(tmp_path / "home"))
    return Engine(Database(tmp_path / "tidewell.db"), replay_folder=REPLAY)


# ---------------- a full production with the new request fields ----------------
def test_request_waveform_and_part_progress_are_kept(engine):
    events = []
    engine.events.subscribe(events.append)
    engine.produce(3, 5, ["Ambient"], "calm ocean", seed=9, background=False,
                   inspiration="Brian Eno", instruments=["grand_piano", "ocean_waves"], only_these_instruments=False)
    assert [event for event in events if event["event"] == "track_finished"], [event for event in events if event["event"] == "track_failed"]

    track = engine.get_track(1)
    assert track["request"] == {
        "minimum_minutes": 3.0, "maximum_minutes": 5.0, "genres": ["Ambient"], "vibe": "calm ocean", "inspiration": "Brian Eno",
        "instruments": ["grand_piano", "ocean_waves"], "only_these_instruments": False,
        "license": "free", "quality": "standard", "export": {}, "reference": {}, "sources": [],
    }
    files = track["versions"][0]["files"]
    assert Path(files["wav"]).name == f"{track['title']}.wav" and Path(files["wav"]).exists()
    assert track["license_tag"] == "free"
    sounds = [event for event in events if event["event"] == "render_sounds"][0]["sounds"]
    assert [entry["fallback"] for entry in sounds] == [False] * 6
    peaks = track["versions"][0]["files"]["peaks"]
    assert len(peaks) == pipeline.WAVEFORM_POINTS and max(peaks) == 1.0 and min(peaks) >= 0.0

    playing = [event for event in events if event["event"] == "render_progress" and event["parts"]]
    assert [event["part"] for event in playing] == [1, 2, 3, 4, 5, 6]
    assert all(event["parts"] == 6 for event in playing)
    assert playing[0]["step"].endswith("(part 1 of 6)")


def test_the_concept_brief_carries_the_inspiration_and_the_picked_instruments(engine):
    engine.produce(3, 5, ["Ambient"], "calm ocean", seed=9, background=False,
                   inspiration="Brian Eno", instruments=["grand_piano"], only_these_instruments=False)
    sent = engine.database.query("SELECT message FROM agent_messages WHERE agent = 'concept' ORDER BY id LIMIT 1")[0]["message"]
    assert "Inspired by: Brian Eno" in sent and "never reuse its melodies" in sent
    assert "grand_piano. Use every one of these" in sent


def test_unknown_instruments_are_refused(engine):
    with pytest.raises(ValueError, match="Unknown instruments, or not allowed by the license you picked: kazoo"):
        engine.produce(3, 5, ["Ambient"], "", seed=9, background=False, instruments=["kazoo"])


# ---------------- the Concept check honours the listener's instruments ----------------
def concept_problems(picked, only_these):
    production = Production(None, None, None, {})
    production.state = ProductionState(1, 1, 236.0, ["Ambient"], "", instruments=picked, only_these_instruments=only_these)
    return production._check_concept(json.loads(json.dumps(CALM_OCEAN_CONCEPT)))


def test_picked_instruments_must_all_be_used():
    assert concept_problems(["grand_piano", "ocean_waves"], False) == []
    problems = concept_problems(["grand_piano", "cello"], False)
    assert problems == ["the listener picked cello but no part uses it"]


def test_only_these_refuses_any_other_instrument():
    used = sorted(part["instrument"] for part in CALM_OCEAN_CONCEPT["parts"])
    assert concept_problems(used, True) == []
    problems = concept_problems(["grand_piano", "ocean_waves"], True)
    assert len(problems) == 1 and problems[0].startswith("the listener asked for only their instruments, but parts use ")
    assert "warm_pad" in problems[0]


# ---------------- rename ----------------
def test_rename_tidies_spaces_and_refuses_empty_names(engine):
    engine.produce(3, 5, ["Ambient"], "calm ocean", seed=9, background=False)
    assert engine.rename_track(1, "  Lanterns   on the Water ")["title"] == "Lanterns on the Water"
    assert engine.list_tracks()[0]["title"] == "Lanterns on the Water"
    with pytest.raises(ValueError, match="empty"):
        engine.rename_track(1, "   ")
    with pytest.raises(ValueError, match="No track 99"):
        engine.rename_track(99, "Anything")


# ---------------- databases made by 0.2.0 ----------------
def test_a_database_from_0_2_0_gains_the_request_column_and_keeps_its_tracks(tmp_path):
    path = tmp_path / "old.db"
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TABLE tracks (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, genre TEXT, genres_offered TEXT, vibe TEXT,"
        " length_seconds REAL, key_name TEXT, tempo REAL, concept TEXT, digest TEXT, status TEXT, current_version INTEGER DEFAULT 1, created_at TEXT)"
    )
    connection.execute("INSERT INTO tracks (title, genre, status) VALUES ('Lanterns Over Low Water', 'Post-rock', 'finished')")
    connection.commit()
    connection.close()
    database = Database(path)
    row = database.get_track(1)
    assert row["title"] == "Lanterns Over Low Water" and row["request"] is None
    engine = Engine(database)
    assert engine.get_track(1)["request"] is None  # "Use as template" falls back to the track's own genre and length


# ---------------- inspiration suggestion ----------------
class ScriptedBackend:
    """Answers the inspiration advisor with prepared replies and records what it was sent."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.messages = []

    def new_session_id(self):
        return "session-1"

    def send(self, *, agent, session_id, session_started, system_prompt_path, message, model):
        self.messages.append((agent, session_started, message))
        reply = self.replies.pop(0)
        return AgentReply(text=json.dumps(reply), data=reply, session_id=session_id)


def test_suggestion_is_steered_until_it_uses_real_genres_and_instruments(engine, monkeypatch):
    backend = ScriptedBackend([
        {"summary": "Big emotional rock.", "genres": ["Space polka"], "instruments": ["laser_harp", "room_kit"]},
        {"summary": "Big emotional rock.", "genres": ["Post-rock", "Cinematic"], "instruments": ["muted_guitar", "room_kit", "saw_lead"]},
    ])
    monkeypatch.setattr(engine, "backend", lambda settings: backend)
    suggestion = engine.suggest_from_inspiration("Linkin Park")
    assert suggestion == {"summary": "Big emotional rock.", "genres": ["Post-rock", "Cinematic"], "instruments": ["muted_guitar", "room_kit", "saw_lead"], "inspired_by": ""}
    (first_agent, first_started, first_message), (_, second_started, second_message) = backend.messages
    assert first_agent == "inspiration" and not first_started and second_started  # same session, steered
    assert "Linkin Park" in first_message and "room_kit" in first_message
    assert "'Space polka' is not one of the genres listed" in second_message
    assert "'laser_harp' is not an id in the instrument catalog" in second_message


def test_suggestion_gives_up_after_the_rounds_setting(engine, monkeypatch):
    engine.save_settings({"critic_fixer_rounds": 2})
    bad = {"summary": "x", "genres": ["Space polka"], "instruments": ["room_kit"]}
    monkeypatch.setattr(engine, "backend", lambda settings: ScriptedBackend([bad, bad]))
    with pytest.raises(RuntimeError, match="didn't match Tidewell's genres"):
        engine.suggest_from_inspiration("Linkin Park")


def test_suggestion_needs_a_description(engine):
    with pytest.raises(ValueError, match="Describe what you're making"):
        engine.suggest_from_inspiration("   ")


# ---------------- failures carry details ----------------
def test_a_render_failure_reaches_the_app_with_its_details(engine, monkeypatch):
    def fail(**arguments):
        raise synthesis.FluidSynthMissing("FluidSynth, the sound engine for the built-in instruments, could not be loaded. Run it again.")

    monkeypatch.setattr(pipeline, "render_track", fail)
    events = []
    engine.events.subscribe(events.append)
    with pytest.raises(synthesis.FluidSynthMissing):
        engine.produce(3, 5, ["Ambient"], "calm ocean", seed=9, background=False)
    failed = [event for event in events if event["event"] == "track_failed"][0]
    assert failed["error"].startswith("FluidSynth, the sound engine")
    assert "Traceback" in failed["detail"] and "FluidSynthMissing" in failed["detail"]
    assert engine.get_track(1)["status"] == "failed"


def test_missing_fluidsynth_says_how_to_fix_it(monkeypatch):
    monkeypatch.setitem(sys.modules, "fluidsynth", None)  # makes "import fluidsynth" fail
    with pytest.raises(synthesis.FluidSynthMissing, match="could not be loaded"):
        synthesis.load_fluidsynth()


def test_fluidsynth_is_found_inside_the_zip_top_folder(tmp_path):
    nested = tmp_path / "fluidsynth-v2.6.1-win10-x64-cpp11" / "bin"
    nested.mkdir(parents=True)
    (nested / "libfluidsynth-3.dll").write_bytes(b"")
    newer = tmp_path / "fluidsynth-v2.7.0" / "bin"
    newer.mkdir(parents=True)
    (newer / "fluidsynth-3.dll").write_bytes(b"")
    assert synthesis.vendor_fluidsynth_folders(tmp_path) == sorted([nested, newer])
    assert synthesis.vendor_fluidsynth_folders(tmp_path / "missing") == []


# ---------------- render helpers ----------------
def test_fast_volume_smoothing_matches_a_plain_convolution():
    sample_rate = 8000
    audio = np.ones((sample_rate * 6, 2), dtype=np.float32)
    timeline = PartTimeline(name="pad", gains=[GainSegment(2.0, 4.0, -6.0)])
    smoothed = pipeline._apply_gain_segments(audio, timeline, sample_rate)
    curve = np.ones(audio.shape[0], dtype=np.float32)
    curve[2 * sample_rate:4 * sample_rate] *= 10 ** (-6 / 20)
    ramp = int(0.25 * sample_rate)
    expected = np.convolve(curve, np.ones(ramp, dtype=np.float32) / ramp, mode="same")
    assert np.max(np.abs(smoothed[:, 0] - expected)) < 1e-5


def test_waveform_peaks_are_scaled_to_the_loudest_slice():
    audio = np.zeros((1000, 2), dtype=np.float32)
    audio[100, 0] = 0.5
    audio[900, 1] = -0.25
    peaks = pipeline.waveform_peaks(audio, 10)
    assert len(peaks) == 10 and peaks[1] == 1.0 and peaks[9] == 0.5 and peaks[0] == 0.0
    assert pipeline.waveform_peaks(np.zeros((0, 2)), 10) == []


# ---------------- the instrument picker's data ----------------
def test_every_instrument_has_a_short_label_and_a_family(engine):
    listed = engine.list_instruments()
    assert len(listed) == len(instruments.catalog({}))
    by_id = {item["id"]: item for item in listed}
    assert by_id["drum_kit"]["label"] == "Standard drum kit" and by_id["drum_kit"]["family"] == "Drum kits"
    assert by_id["ocean_waves"]["family"] == "Textures"
    assert by_id["cello"]["family"] == "Solo strings" and by_id["grand_piano"]["family"] == "Keys"
    assert all(len(item["label"]) <= 32 for item in listed)


# ---------------- the server ----------------
def test_server_answers_rename_and_gives_plain_errors(engine, capsys):
    engine.produce(3, 5, ["Ambient"], "calm ocean", seed=9, background=False)
    server = Server(engine)
    server.answer({"id": 7, "command": "rename_track", "track_id": 1, "title": "Night Shore"})
    server.answer({"id": 8, "command": "rename_track", "track_id": 1, "title": ""})
    replies = [json.loads(line) for line in capsys.readouterr().out.splitlines() if '"reply_to"' in line]
    assert replies[0]["ok"] and replies[0]["result"]["title"] == "Night Shore"
    assert not replies[1]["ok"] and replies[1]["error"] == "The name can't be empty"
    assert friendly_error(KeyError("track_id")) == "KeyError: 'track_id'"


# ---------------- notifications ----------------
def test_ready_notifications_are_on_by_default_and_can_be_turned_off(engine):
    assert engine.settings()["notify_when_ready"] is True
    assert engine.save_settings({"notify_when_ready": False})["notify_when_ready"] is False


# ---------------- resume ----------------
from tidewell.agents.backend import ReplayBackend


def stop_when(engine, condition):
    """Presses Stop the moment an event matches, like the listener would in the app."""
    def listener(event):
        if condition(event):
            engine.stop()
    engine.events.subscribe(listener)


def test_a_stopped_track_resumes_where_it_left_off_and_finishes(engine, monkeypatch):
    backend = ReplayBackend(REPLAY)  # one backend for both runs, so the recording continues where it stopped
    monkeypatch.setattr(engine, "backend", lambda settings: backend)
    events = []
    engine.events.subscribe(events.append)
    stop_when(engine, lambda event: event["event"] == "section_status" and event["section"] == "A" and event["status"] == "accepted")
    engine.produce(3, 5, ["Ambient"], "calm ocean", seed=9, background=False)
    assert engine.get_track(1)["status"] == "stopped" and engine.get_track(1)["resumable"]
    replies_before = backend.position

    engine._production.runner.stop_flag.clear()
    engine.events._listeners = [events.append]  # the listener no longer presses Stop
    engine.resume(1, background=False)

    track = engine.get_track(1)
    assert track["status"] == "finished" and not track["resumable"]
    assert backend.position == len(backend.replies) and replies_before < backend.position
    sections = {section["name"]: section for section in track["sections"]}
    assert sections["B"]["rounds"] == 1 and all(s["status"] in {"accepted", "repeat"} for s in sections.values())
    started = [event for event in events if event["event"] == "track_started"]
    assert started[-1].get("resumed") is True
    resumed_message = engine.database.query(
        "SELECT message FROM agent_messages WHERE agent = 'producer' AND message LIKE '%Resuming this track%'"
    )[0]["message"]
    assert "it was stopped" in resumed_message and "accepted sections stay accepted (Intro, A)" in resumed_message
    # every agent went on in its earlier session: one session per agent and scope
    sessions = engine.database.query("SELECT agent, scope, COUNT(*) AS count FROM agent_sessions WHERE track_id = 1 GROUP BY agent, scope")
    assert all(row["count"] == 1 for row in sessions)
    audio_file = Path(track["versions"][0]["files"]["wav"])
    assert audio_file.exists()


def test_the_critics_open_points_and_the_fixer_session_survive_a_stop(engine, monkeypatch):
    backend = ReplayBackend(REPLAY)
    monkeypatch.setattr(engine, "backend", lambda settings: backend)
    stop_when(engine, lambda event: event["event"] == "section_status" and event["section"] == "B" and event["status"] == "issues")
    engine.produce(3, 5, ["Ambient"], "calm ocean", seed=9, background=False)
    production = engine._production
    production.runner.stop_flag.clear()
    engine.events._listeners = []
    resumed = Production(engine.database, production.runner, engine.events, engine.settings())
    track_id = 1
    # rebuild the state only (no agent calls) by stopping again at once
    resumed.runner.stop_flag.set()
    resumed.resume(track_id)
    state = resumed.state
    assert state.status["B"] == "issues" and state.open_issues["B"] and state.status["Intro"] == "accepted"
    assert state.exact_tempo > 0 and state.bar_budget == sum(section["bars"] for section in state.sections)


def test_only_unfinished_tracks_can_be_resumed(engine):
    engine.produce(3, 5, ["Ambient"], "calm ocean", seed=9, background=False)
    with pytest.raises(ValueError, match="only a stopped or failed track can be resumed"):
        engine.resume(1, background=False)
    with pytest.raises(ValueError, match="No track 9"):
        engine.resume(9, background=False)


def test_catalog_has_every_general_midi_instrument_the_variation_sounds_and_every_drum_kit():
    from tidewell.render import instruments
    melodic = [instrument for instrument in instruments.SOUNDFONT_INSTRUMENTS if instrument.kind == "soundfont"]
    assert sorted(instrument.program for instrument in melodic if instrument.bank == 0) == list(range(128))
    variations = {(instrument.bank, instrument.program): instrument.identifier for instrument in melodic if instrument.bank}
    assert variations[(16, 25)] == "mandolin" and variations[(8, 24)] == "ukulele" and variations[(8, 25)] == "twelve_string_guitar"
    kits = {instrument.program: instrument.identifier for instrument in instruments.SOUNDFONT_INSTRUMENTS if instrument.kind == "drums"}
    assert kits[16] == "power_kit" and kits[24] == "electronic_kit" and kits[26] == "dance_kit"
    identifiers = [instrument.identifier for instrument in instruments.SOUNDFONT_INSTRUMENTS]
    assert len(identifiers) == len(set(identifiers))


def test_exported_midi_selects_the_variation_bank(tmp_path):
    import pretty_midi
    from tidewell.render import pipeline
    from tidewell.render.arrangement import PartTimeline, TimedEvent
    from tidewell.render.instruments import catalog
    concept = {"parts": [{"name": "Mandolin", "instrument": "mandolin"}, {"name": "Piano", "instrument": "grand_piano"}]}
    timelines = {name: PartTimeline(name, [TimedEvent(60, 0.0, 1.0, 90, "note")]) for name in ("Mandolin", "Piano")}
    path = tmp_path / "track.mid"
    pipeline._write_midi(path, concept, timelines, catalog({}), 120.0)
    tracks = {track.name: track for track in pretty_midi.PrettyMIDI(str(path)).instruments}
    assert [(change.number, change.value) for change in tracks["Mandolin"].control_changes] == [(0, 16)]
    assert tracks["Mandolin"].program == 25 and tracks["Piano"].control_changes == []


def test_suggestion_proposes_a_length_and_only_sounds_the_license_allows(engine, monkeypatch, tmp_path):
    from tidewell import sound_libraries

    settings_folder = tmp_path / "libraries"
    library, instrument = sound_libraries.find_instrument("salamander_grand")
    (settings_folder / library.identifier / instrument.sfz).parent.mkdir(parents=True)
    (settings_folder / library.identifier / instrument.sfz).write_text("<region> sample=x.wav", encoding="utf-8")
    (settings_folder / sound_libraries.STATE_FILE).write_text(json.dumps({"installed": {"salamander_grand": library.identifier}}), encoding="utf-8")
    engine.save_settings({"library_folder": str(settings_folder)})
    backend = ScriptedBackend([
        {"summary": "Big rock.", "genres": ["Nu metal"], "instruments": ["salamander_grand", "power_kit"], "minutes": [3, 4], "inspired_by": "Linkin Park"},
        {"summary": "Big rock.", "genres": ["Nu metal"], "instruments": ["grand_piano", "power_kit"], "minutes": [4, 3], "inspired_by": "Linkin Park"},
    ])
    monkeypatch.setattr(engine, "backend", lambda settings: backend)
    suggestion = engine.suggest_from_inspiration("head banger like Linkin Park", license_filter="free")
    assert "salamander_grand" not in backend.messages[0][2]  # the credit-only piano isn't offered under Free only
    assert "'salamander_grand' is not an id in the instrument catalog" in backend.messages[1][2]
    assert suggestion["minutes"] == [3.0, 4.0] and suggestion["inspired_by"] == "Linkin Park"
