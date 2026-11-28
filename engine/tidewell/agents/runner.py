"""Sends messages to the agents' persistent sessions, logs them and reports typed events.

Session scope (decided in the v0.1 plan):
- producer, concept, structure, arranger, critic, reviser: one session per track (scope "track")
- fixer: one session per section (scope "section:<name>", a regenerated section gets a new generation suffix)
"""

from __future__ import annotations

import threading
from pathlib import Path

from .. import paths
from ..database import Database
from ..events import EventBus
from .backend import AgentReply, BackendError

REQUIRED_KEYS = {
    "producer": ["action", "reason"],
    "concept": ["title", "genre", "theme", "key", "tempo", "parts", "motif", "digest"],
    "structure": ["sections"],
    "arranger": ["section", "parts", "summary"],
    "critic": ["section", "verdict", "issues", "summary"],
    "fixer": ["section", "parts", "summary"],
    "performer": ["parts", "summary"],
    "reviser": ["sections", "instructions", "summary"],
    "mixer": ["verdict", "summary"],
}


class AgentFormatError(RuntimeError):
    def __init__(self, agent: str, scope: str, detail: str) -> None:
        super().__init__(f"{agent} ({scope}) kept answering in the wrong format: {detail}")
        self.agent = agent
        self.scope = scope
        self.detail = detail


class StopRequested(RuntimeError):
    pass


def system_prompt_file(agent: str) -> Path:
    """The agent's own prompt followed by the shared rules, written once to a file the CLI reads."""
    shared = (paths.PROMPTS_ROOT / "shared.md").read_text(encoding="utf-8")
    own = (paths.PROMPTS_ROOT / f"{agent}.md").read_text(encoding="utf-8")
    target = paths.agent_workspace() / f"system-{agent}.md"
    content = own + "\n\n" + shared
    if not target.exists() or target.read_text(encoding="utf-8") != content:
        target.write_text(content, encoding="utf-8")
    return target


def missing_keys(agent: str, data: dict | None) -> list[str]:
    if not isinstance(data, dict):
        return ["(no JSON object found)"]
    return [key for key in REQUIRED_KEYS[agent] if key not in data]


class AgentRunner:
    def __init__(self, backend, database: Database, events: EventBus, settings: dict) -> None:
        self.backend = backend
        self.database = database
        self.events = events
        self.settings = settings
        self.stop_flag = threading.Event()
        self._notes_lock = threading.Lock()
        self._pending_notes: list[str] = []
        self.current_agent: str | None = None

    # ---------- notes from the listener ----------
    def queue_note(self, text: str) -> None:
        """A note to the running agent, delivered with its next message."""
        with self._notes_lock:
            self._pending_notes.append(text)

    def _take_notes(self) -> list[str]:
        with self._notes_lock:
            notes, self._pending_notes = self._pending_notes, []
        return notes

    # ---------- sessions ----------
    def session_for(self, track_id: int, agent: str, scope: str) -> tuple[str, bool]:
        existing = self.database.get_session(track_id, agent, scope)
        if existing:
            return existing["session_id"], bool(existing["started"])
        session_id = self.backend.new_session_id()
        self.database.save_session(track_id, agent, scope, session_id, started=False)
        return session_id, False

    # ---------- messages ----------
    def ask(self, track_id: int, agent: str, scope: str, message: str, label: str = "") -> AgentReply:
        if self.stop_flag.is_set():
            raise StopRequested()
        notes = self._take_notes()
        if notes:
            message = message + "\n\n## Note from the listener\n" + "\n".join(f"- {note}" for note in notes)
        attempts_allowed = int(self.settings.get("critic_fixer_rounds", 10))
        attempt = 0
        outgoing = message
        while True:
            attempt += 1
            reply = self._send_once(track_id, agent, scope, outgoing, label)
            problems = missing_keys(agent, reply.data) if not reply.is_error else [reply.error or "error reply"]
            if not problems:
                return reply
            if attempt >= attempts_allowed:
                raise AgentFormatError(agent, scope, "; ".join(problems))
            # Steer the same session instead of starting over: it sees its own earlier answer.
            outgoing = (
                "Your last answer could not be used: "
                + "; ".join(problems)
                + ". Answer again with ONE JSON object exactly in the format of your instructions, nothing else."
            )

    def _send_once(self, track_id: int, agent: str, scope: str, message: str, label: str) -> AgentReply:
        if self.stop_flag.is_set():
            raise StopRequested()
        session_id, started = self.session_for(track_id, agent, scope)
        model = self.settings.get("models", {}).get(agent, "opus")
        self.current_agent = agent
        self.events.emit("agent_started", track_id=track_id, agent=agent, scope=scope, label=label, model=model)
        try:
            reply = self.backend.send(
                agent=agent,
                session_id=session_id,
                session_started=started,
                system_prompt_path=system_prompt_file(agent),
                message=message,
                model=model,
            )
        except BackendError as error:
            reply = AgentReply("", None, session_id, is_error=True, error=str(error))
        if not reply.is_error:
            self.database.save_session(track_id, agent, scope, reply.session_id or session_id, started=True)
        summary = ""
        if isinstance(reply.data, dict):
            summary = str(reply.data.get("summary") or reply.data.get("reason") or reply.data.get("title") or "")
        self.database.log_agent_message(
            track_id=track_id,
            agent=agent,
            scope=scope,
            session_id=reply.session_id or session_id,
            model=model,
            message=message,
            reply=reply.text,
            summary=summary,
            duration_ms=reply.duration_ms,
            input_tokens=reply.input_tokens,
            output_tokens=reply.output_tokens,
            is_error=int(reply.is_error),
        )
        if reply.is_error:
            self.events.emit("agent_error", track_id=track_id, agent=agent, scope=scope, error=reply.error)
        else:
            if summary:
                self.events.emit("agent_text", track_id=track_id, agent=agent, scope=scope, text=summary)
            self.events.emit(
                "agent_usage",
                track_id=track_id,
                agent=agent,
                input_tokens=reply.input_tokens,
                output_tokens=reply.output_tokens,
                duration_ms=reply.duration_ms,
            )
        self.events.emit("agent_ended", track_id=track_id, agent=agent, scope=scope, ok=not reply.is_error)
        self.current_agent = None
        return reply
