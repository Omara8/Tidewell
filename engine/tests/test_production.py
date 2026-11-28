"""End to end: the recorded calm ocean replies run through the real harness and renderer."""

import json
from pathlib import Path

import pytest
import soundfile

from tidewell.agents.backend import extract_json_object
from tidewell.database import Database
from tidewell.engine import Engine
from tidewell.render.arrangement import expand

REPLAY = Path(__file__).parent / "replays" / "calm-ocean"


@pytest.fixture()
def engine(tmp_path, monkeypatch):
    monkeypatch.setenv("TIDEWELL_HOME", str(tmp_path / "home"))
    return Engine(Database(tmp_path / "tidewell.db"), replay_folder=REPLAY)


def test_calm_ocean_track_renders_at_the_exact_length(engine):
    events = []
    engine.events.subscribe(events.append)
    engine.save_settings({"save_stems": True})
    engine.produce(3, 5, ["Ambient"], "calm ocean", seed=9, background=False)
    finished = [event for event in events if event["event"] == "track_finished"]
    assert finished, [event for event in events if event["event"] in {"track_failed", "log"}]
    files = finished[0]["files"]
    audio, sample_rate = soundfile.read(files["wav"])
    assert abs(len(audio) / sample_rate - 236.0) < 0.01
    assert abs(audio).max() <= 10 ** (-1 / 20) + 1e-4  # ceiling at -1 dBFS
    assert len(files["stems"]) == 6
    assert Path(files["midi"]).exists() and Path(files["mp3"]).exists()


def test_critic_fixer_round_is_recorded(engine):
    engine.produce(3, 5, ["Ambient"], "calm ocean", seed=9, background=False)
    track = engine.get_track(1)
    by_name = {section["name"]: section for section in track["sections"]}
    assert by_name["B"]["rounds"] == 1
    assert all(section["status"] == "accepted" for section in track["sections"] if not section["repeat_of"])
    reviews = engine.database.query("SELECT section, verdict FROM critic_reviews ORDER BY id")
    assert ("B", "revise") in [(row["section"], row["verdict"]) for row in reviews]


def test_sessions_are_scoped_per_track_and_fixer_per_section(engine):
    engine.produce(3, 5, ["Ambient"], "calm ocean", seed=9, background=False)
    sessions = engine.database.query("SELECT agent, scope FROM agent_sessions WHERE track_id = 1")
    scopes = {(row["agent"], row["scope"]) for row in sessions}
    assert ("arranger", "track") in scopes and ("critic", "track") in scopes
    assert ("fixer", "section:B#1") in scopes


def test_repeat_expansion_applies_variation():
    sections = [
        {"name": "A", "bars": 1, "parts": ["piano", "pad"], "repeat_of": None},
        {"name": "A2", "bars": 1, "parts": ["piano"], "repeat_of": "A", "variation": {"drop_parts": [], "transpose": 2, "volume_db": {"piano": -3}}},
    ]
    notes_by_section = {"A": {"piano": "C4 0 1 80", "pad": "C3 0 4 50"}}
    timelines = expand(sections, notes_by_section, 60.0, ["piano", "pad"])
    assert [event.pitch for event in timelines["piano"].events] == [60, 62]
    assert len(timelines["pad"].events) == 1  # the pad does not play in A2
    assert timelines["piano"].gains[0].gain_db == -3


def test_extract_json_object_handles_fences_and_prose():
    assert extract_json_object('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json_object('Here you go: {"a": "b {c}"} thanks') == {"a": "b {c}"}
    assert extract_json_object("no json") is None


def test_replay_files_are_valid_json():
    for path in REPLAY.glob("*.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        assert {"agent", "reply"} <= set(record)
