"""Typed events. Every engine step reports what it is doing so the app can show it live."""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Callable

EventListener = Callable[[dict], None]

EVENT_TYPES = {
    "track_started",
    "agent_started",
    "agent_text",
    "agent_usage",
    "agent_error",
    "agent_ended",
    "section_status",
    "needs_you",
    "render_progress",
    "render_sounds",  # which sound each part plays, and which parts stayed standard on a realistic track
    "track_finished",
    "track_failed",
    "track_stopped",
    "log",
    "library_progress",  # a sound library download: bytes done of total
    "library_done",
    "track_deleted",  # a track and its files were deleted
    "tracks_moving",  # moving every track to a new save folder: bytes done of total, track n of count
}


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class EventBus:
    def __init__(self) -> None:
        self._listeners: list[EventListener] = []
        self._lock = threading.Lock()

    def subscribe(self, listener: EventListener) -> None:
        with self._lock:
            self._listeners.append(listener)

    def emit(self, event_type: str, **fields) -> dict:
        if event_type not in EVENT_TYPES:
            raise ValueError(f"Unknown event type: {event_type}")
        event = {"event": event_type, "time": utc_timestamp(), **fields}
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            listener(event)
        return event
