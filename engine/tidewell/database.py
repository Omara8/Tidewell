"""SQLite storage: tracks, versions, sections, notes, critic reviews, agent messages, sessions, settings."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from . import paths
from .events import utc_timestamp

SCHEMA = """
CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT,
    genre TEXT,
    genres_offered TEXT,
    vibe TEXT,
    length_seconds REAL,
    key_name TEXT,
    tempo REAL,
    concept TEXT,
    digest TEXT,
    status TEXT,
    current_version INTEGER DEFAULT 1,
    created_at TEXT,
    request TEXT
);
CREATE TABLE IF NOT EXISTS versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id INTEGER,
    number INTEGER,
    change_note TEXT,
    structure TEXT,
    folder TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS sections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id INTEGER,
    version INTEGER,
    position INTEGER,
    name TEXT,
    bars INTEGER,
    energy TEXT,
    parts TEXT,
    repeat_of TEXT,
    variation TEXT,
    description TEXT,
    status TEXT,
    critic_rounds INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id INTEGER,
    version INTEGER,
    section TEXT,
    part TEXT,
    text TEXT,
    written_by TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS critic_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id INTEGER,
    version INTEGER,
    section TEXT,
    round INTEGER,
    verdict TEXT,
    issues TEXT,
    fixer_patch TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS agent_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id INTEGER,
    agent TEXT,
    scope TEXT,
    session_id TEXT,
    model TEXT,
    message TEXT,
    reply TEXT,
    summary TEXT,
    duration_ms INTEGER,
    input_tokens INTEGER,
    output_tokens INTEGER,
    is_error INTEGER,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS agent_sessions (
    track_id INTEGER,
    agent TEXT,
    scope TEXT,
    session_id TEXT,
    started INTEGER DEFAULT 0,
    created_at TEXT,
    PRIMARY KEY (track_id, agent, scope)
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""


class Database:
    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else paths.database_path()
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(str(self.path), check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        with self._lock:
            self._connection.executescript(SCHEMA)
            self._add_missing_columns()
            self._connection.commit()

    # Columns added after 0.2.0; a database from an older version gets them on open, its tracks untouched.
    ADDED_COLUMNS = {
        "tracks": {"request": "TEXT", "license_tag": "TEXT"},
        "sections": {"meter": "TEXT", "key_name": "TEXT"},
        # renders: every render of the version (Render again adds one, none is replaced); current_render: the one in use
        "versions": {"files": "TEXT", "sounds": "TEXT", "license_tag": "TEXT", "renders": "TEXT", "current_render": "INTEGER"},
    }

    def _add_missing_columns(self) -> None:
        for table, columns in self.ADDED_COLUMNS.items():
            existing = {row["name"] for row in self._connection.execute(f"PRAGMA table_info({table})")}
            for name, kind in columns.items():
                if name not in existing:
                    self._connection.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")

    # ---------- low level ----------
    def execute(self, sql: str, parameters: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cursor = self._connection.execute(sql, parameters)
            self._connection.commit()
            return cursor

    def query(self, sql: str, parameters: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(row) for row in self._connection.execute(sql, parameters).fetchall()]

    def query_one(self, sql: str, parameters: tuple = ()) -> dict | None:
        rows = self.query(sql, parameters)
        return rows[0] if rows else None

    # ---------- settings ----------
    def load_settings(self) -> dict:
        return {row["key"]: json.loads(row["value"]) for row in self.query("SELECT key, value FROM settings")}

    def save_settings(self, values: dict) -> None:
        for key, value in values.items():
            self.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value)),
            )

    # ---------- tracks ----------
    def create_track(self, genres_offered: list[str], vibe: str, length_seconds: float) -> int:
        cursor = self.execute(
            "INSERT INTO tracks (genres_offered, vibe, length_seconds, status, created_at) VALUES (?, ?, ?, ?, ?)",
            (json.dumps(genres_offered), vibe, length_seconds, "producing", utc_timestamp()),
        )
        return int(cursor.lastrowid)

    def update_track(self, track_id: int, **fields) -> None:
        if not fields:
            return
        assignments = ", ".join(f"{name} = ?" for name in fields)
        values = tuple(json.dumps(value) if isinstance(value, (dict, list)) else value for value in fields.values())
        self.execute(f"UPDATE tracks SET {assignments} WHERE id = ?", values + (track_id,))

    def get_track(self, track_id: int) -> dict | None:
        return self.query_one("SELECT * FROM tracks WHERE id = ?", (track_id,))

    TRACK_TABLES = ("versions", "sections", "notes", "critic_reviews", "agent_messages", "agent_sessions")

    def delete_track(self, track_id: int) -> None:
        """Removes a track and everything stored about it (versions, sections, notes, reviews, agent history)."""
        for table in self.TRACK_TABLES:
            self.execute(f"DELETE FROM {table} WHERE track_id = ?", (track_id,))
        self.execute("DELETE FROM tracks WHERE id = ?", (track_id,))

    def list_tracks(self) -> list[dict]:
        return self.query("SELECT * FROM tracks ORDER BY id DESC")

    def past_track_digests(self, exclude_track_id: int, genre: str | None = None) -> list[str]:
        rows = self.query(
            "SELECT title, genre, digest FROM tracks WHERE id != ? AND digest IS NOT NULL ORDER BY id DESC",
            (exclude_track_id,),
        )
        if genre:
            rows = [row for row in rows if row["genre"] == genre]
        return [f"{row['title']} ({row['genre']}): {row['digest']}" for row in rows]

    # ---------- versions ----------
    def create_version(self, track_id: int, number: int, change_note: str) -> None:
        self.execute(
            "INSERT INTO versions (track_id, number, change_note, created_at) VALUES (?, ?, ?, ?)",
            (track_id, number, change_note, utc_timestamp()),
        )

    def update_version(self, track_id: int, number: int, **fields) -> None:
        assignments = ", ".join(f"{name} = ?" for name in fields)
        values = tuple(json.dumps(value) if isinstance(value, (dict, list)) else value for value in fields.values())
        self.execute(f"UPDATE versions SET {assignments} WHERE track_id = ? AND number = ?", values + (track_id, number))

    def list_versions(self, track_id: int) -> list[dict]:
        return self.query("SELECT * FROM versions WHERE track_id = ? ORDER BY number DESC", (track_id,))

    # ---------- sections and notes ----------
    def replace_sections(self, track_id: int, version: int, sections: list[dict]) -> None:
        self.execute("DELETE FROM sections WHERE track_id = ? AND version = ?", (track_id, version))
        for position, section in enumerate(sections):
            self.execute(
                "INSERT INTO sections (track_id, version, position, name, bars, energy, parts, repeat_of, variation, description, status, meter, key_name) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    track_id,
                    version,
                    position,
                    section["name"],
                    section["bars"],
                    section.get("energy", ""),
                    json.dumps(section.get("parts", [])),
                    section.get("repeat_of"),
                    json.dumps(section.get("variation") or {}),
                    section.get("description", ""),
                    "waiting",
                    section.get("meter"),
                    section.get("key"),
                ),
            )

    def update_section(self, track_id: int, version: int, name: str, **fields) -> None:
        assignments = ", ".join(f"{field} = ?" for field in fields)
        self.execute(
            f"UPDATE sections SET {assignments} WHERE track_id = ? AND version = ? AND name = ?",
            tuple(fields.values()) + (track_id, version, name),
        )

    def list_sections(self, track_id: int, version: int) -> list[dict]:
        return self.query(
            "SELECT * FROM sections WHERE track_id = ? AND version = ? ORDER BY position", (track_id, version)
        )

    def save_notes(self, track_id: int, version: int, section: str, part: str, text: str, written_by: str) -> None:
        self.execute(
            "INSERT INTO notes (track_id, version, section, part, text, written_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (track_id, version, section, part, text, written_by, utc_timestamp()),
        )

    def latest_notes(self, track_id: int, version: int) -> dict[str, dict[str, str]]:
        """section -> part -> latest note text for one version."""
        rows = self.query(
            "SELECT section, part, text FROM notes WHERE track_id = ? AND version = ? ORDER BY id",
            (track_id, version),
        )
        result: dict[str, dict[str, str]] = {}
        for row in rows:
            result.setdefault(row["section"], {})[row["part"]] = row["text"]
        return result

    def save_critic_review(self, track_id: int, version: int, section: str, round_number: int, verdict: str, issues: list) -> None:
        self.execute(
            "INSERT INTO critic_reviews (track_id, version, section, round, verdict, issues, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (track_id, version, section, round_number, verdict, json.dumps(issues), utc_timestamp()),
        )

    def open_issues(self, track_id: int, version: int, section: str) -> list:
        row = self.query_one(
            "SELECT verdict, issues FROM critic_reviews WHERE track_id = ? AND version = ? AND section = ? ORDER BY id DESC LIMIT 1",
            (track_id, version, section),
        )
        if not row or row["verdict"] == "accept":
            return []
        return json.loads(row["issues"] or "[]")

    # ---------- agents ----------
    def get_session(self, track_id: int, agent: str, scope: str) -> dict | None:
        return self.query_one(
            "SELECT * FROM agent_sessions WHERE track_id = ? AND agent = ? AND scope = ?", (track_id, agent, scope)
        )

    def save_session(self, track_id: int, agent: str, scope: str, session_id: str, started: bool) -> None:
        self.execute(
            "INSERT INTO agent_sessions (track_id, agent, scope, session_id, started, created_at) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(track_id, agent, scope) DO UPDATE SET session_id = excluded.session_id, started = excluded.started",
            (track_id, agent, scope, session_id, int(started), utc_timestamp()),
        )

    def log_agent_message(self, **fields) -> None:
        fields.setdefault("created_at", utc_timestamp())
        names = ", ".join(fields)
        placeholders = ", ".join("?" for _ in fields)
        self.execute(f"INSERT INTO agent_messages ({names}) VALUES ({placeholders})", tuple(fields.values()))

    def agent_log(self, track_id: int) -> list[dict]:
        return self.query(
            "SELECT agent, scope, summary, is_error, created_at FROM agent_messages WHERE track_id = ? ORDER BY id",
            (track_id,),
        )
