"""How agent messages reach Claude.

ClaudeCodeBackend runs the user's installed Claude Code CLI headless, on their own subscription.
Each agent keeps one session: the first message starts it with --session-id, every later message
resumes it with --resume, so the agent remembers earlier rounds.

ReplayBackend plays recorded replies back in order. It is used by the tests and to re-run a recorded
production without Claude.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

# Tools are never needed by Tidewell's agents: they only read the brief and answer.
DISALLOWED_TOOLS = "Bash,Edit,Write,Read,Glob,Grep,WebFetch,WebSearch,NotebookEdit,Task,TodoWrite"


@dataclass
class AgentReply:
    text: str
    data: dict | None
    session_id: str
    duration_ms: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    is_error: bool = False
    error: str = ""
    raw: dict = field(default_factory=dict)


class BackendError(RuntimeError):
    pass


def extract_json_object(text: str) -> dict | None:
    """The first complete JSON object in a reply (agents are asked to answer with JSON only)."""
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    start = text.find("{")
    while start != -1:
        depth = 0
        in_string = False
        escaped = False
        for index in range(start, len(text)):
            character = text[index]
            if in_string:
                if escaped:
                    escaped = False
                elif character == "\\":
                    escaped = True
                elif character == '"':
                    in_string = False
                continue
            if character == '"':
                in_string = True
            elif character == "{":
                depth += 1
            elif character == "}":
                depth -= 1
                if depth == 0:
                    try:
                        value = json.loads(text[start : index + 1])
                        if isinstance(value, dict):
                            return value
                    except json.JSONDecodeError:
                        break
                    break
        start = text.find("{", start + 1)
    return None


class ClaudeCodeBackend:
    name = "claude-code"

    def __init__(self, claude_command: str = "", workspace: Path | None = None, timeout_seconds: int = 900) -> None:
        self.claude_command = claude_command or shutil.which("claude") or ""
        self.workspace = workspace
        self.timeout_seconds = timeout_seconds

    def available(self) -> tuple[bool, str]:
        if not self.claude_command:
            return False, "Claude Code CLI not found on PATH. Install it and sign in, or set its path in Settings."
        try:
            completed = subprocess.run(
                [self.claude_command, "--version"], capture_output=True, text=True, timeout=30
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            return False, f"Could not run Claude Code: {error}"
        if completed.returncode != 0:
            return False, completed.stderr.strip() or "Claude Code returned an error"
        return True, completed.stdout.strip()

    def new_session_id(self) -> str:
        return str(uuid.uuid4())

    def send(
        self,
        *,
        agent: str,
        session_id: str,
        session_started: bool,
        system_prompt_path: Path,
        message: str,
        model: str,
    ) -> AgentReply:
        if not self.claude_command:
            raise BackendError("Claude Code CLI not found on PATH")
        command = [
            self.claude_command,
            "-p",
            "--output-format",
            "json",
            "--model",
            model,
            "--tools",
            "",
            "--disallowedTools",
            DISALLOWED_TOOLS,
            "--system-prompt-file",
            str(system_prompt_path),
        ]
        command += ["--resume", session_id] if session_started else ["--session-id", session_id]
        environment = dict(os.environ)
        started = time.monotonic()
        try:
            # The message goes through stdin: no command-line length limit on any OS.
            completed = subprocess.run(
                command,
                input=message,
                capture_output=True,
                text=True,
                encoding="utf-8",
                cwd=str(self.workspace) if self.workspace else None,
                env=environment,
                timeout=self.timeout_seconds,
            )
        except subprocess.TimeoutExpired:
            return AgentReply("", None, session_id, is_error=True, error=f"{agent} timed out after {self.timeout_seconds}s")
        duration_ms = int((time.monotonic() - started) * 1000)
        try:
            payload = json.loads(completed.stdout)
        except json.JSONDecodeError:
            detail = (completed.stderr or completed.stdout or "no output").strip()
            return AgentReply("", None, session_id, duration_ms=duration_ms, is_error=True, error=detail[:4000])
        text = payload.get("result") or ""
        usage = payload.get("usage") or {}
        data = extract_json_object(text)
        is_error = bool(payload.get("is_error")) or completed.returncode != 0
        return AgentReply(
            text=text,
            data=data,
            session_id=payload.get("session_id") or session_id,
            duration_ms=int(payload.get("duration_ms") or duration_ms),
            input_tokens=int(usage.get("input_tokens") or 0)
            + int(usage.get("cache_read_input_tokens") or 0)
            + int(usage.get("cache_creation_input_tokens") or 0),
            output_tokens=int(usage.get("output_tokens") or 0),
            is_error=is_error,
            error=(text if is_error else ""),
            raw=payload,
        )


class ReplayBackend:
    """Plays back recorded replies: files named NNN-<agent>.json holding {"agent": ..., "reply": {...}}."""

    name = "replay"

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self.replies = sorted(self.folder.glob("*.json"))
        self.position = 0

    def available(self) -> tuple[bool, str]:
        return True, f"replay of {len(self.replies)} recorded replies"

    def new_session_id(self) -> str:
        return str(uuid.uuid4())

    # Agents added after a replay was recorded: when the replay holds no reply for them, they answer "no change".
    LATER_AGENTS = {"performer": {"parts": {}, "summary": "played as written"}}

    def send(self, *, agent: str, session_id: str, session_started: bool, system_prompt_path: Path, message: str, model: str) -> AgentReply:
        upcoming = json.loads(self.replies[self.position].read_text(encoding="utf-8")).get("agent") if self.position < len(self.replies) else None
        if agent in self.LATER_AGENTS and upcoming != agent:
            reply = self.LATER_AGENTS[agent]
            return AgentReply(text=json.dumps(reply), data=reply, session_id=session_id, duration_ms=0)
        if self.position >= len(self.replies):
            raise BackendError(f"Replay ran out of recorded replies at {agent}")
        path = self.replies[self.position]
        self.position += 1
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("agent") != agent:
            raise BackendError(f"Replay expected {record.get('agent')} but the Producer called {agent} ({path.name})")
        reply = record["reply"]
        return AgentReply(text=json.dumps(reply), data=reply, session_id=session_id, duration_ms=0)
