"""0.6.2: delete a track with its files, and move every track to a new save folder."""

import json
from pathlib import Path

import pytest

from tidewell.database import Database
from tidewell.engine import Engine

REPLAYS = Path(__file__).parent / "replays"


@pytest.fixture()
def finished(tmp_path, monkeypatch):
    monkeypatch.setenv("TIDEWELL_HOME", str(tmp_path / "home"))
    engine = Engine(Database(tmp_path / "tidewell.db"), replay_folder=REPLAYS / "calm-ocean")
    engine.save_settings({"save_folder": str(tmp_path / "old place")})
    engine.produce(3, 5, ["Ambient"], "calm ocean", seed=9, background=False)
    return engine, tmp_path


def _files(engine, track_id):
    return engine.get_track(track_id)["versions"][-1]["files"]


def test_tracks_move_to_a_new_folder_and_leave_nothing_behind(finished):
    engine, tmp_path = finished
    before = _files(engine, 1)
    storage = engine.track_storage()
    assert storage["with_files"] == 1 and storage["bytes"] > 0
    old_root = Path(storage["tracks"][0]["folders"][0])
    result = engine.move_tracks(str(tmp_path / "new place"))
    assert result["moved"] == 1 and not result["skipped"] and result["bytes"] == storage["bytes"]
    assert not old_root.exists() and not (tmp_path / "old place").exists()  # the empty old save folder goes too
    after = _files(engine, 1)
    assert Path(after["wav"]).is_file() and Path(after["wav"]).is_relative_to(tmp_path / "new place")
    assert Path(after["wav"]).name == Path(before["wav"]).name
    assert all(Path(stem).is_file() for stem in after["stems"])
    assert engine.settings()["save_folder"] == str(tmp_path / "new place")
    assert str(tmp_path / "old place") not in json.dumps(engine.database.list_versions(1))


def test_a_track_in_the_way_stays_and_is_reported(finished):
    engine, tmp_path = finished
    name = Path(engine.track_storage()["tracks"][0]["folders"][0]).name
    (tmp_path / "new place" / name).mkdir(parents=True)
    result = engine.move_tracks(str(tmp_path / "new place"))
    assert result["moved"] == 0 and len(result["skipped"]) == 1
    assert Path(_files(engine, 1)["wav"]).is_relative_to(tmp_path / "old place")


def test_delete_removes_the_files_and_everything_stored(finished):
    engine, tmp_path = finished
    folder = Path(engine.track_storage()["tracks"][0]["folders"][0])
    (tmp_path / "old place" / "keep me.txt").write_text("not Tidewell's", encoding="utf-8")
    result = engine.delete_track(1)
    assert result["freed_bytes"] > 0 and not folder.exists()
    assert (tmp_path / "old place" / "keep me.txt").exists()  # only the track's own folder goes
    assert engine.list_tracks() == []
    for table in engine.database.TRACK_TABLES:
        assert engine.database.query(f"SELECT * FROM {table} WHERE track_id = 1") == []
    with pytest.raises(ValueError):
        engine.delete_track(1)
