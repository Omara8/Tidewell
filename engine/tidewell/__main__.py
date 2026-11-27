"""Command line:

    python -m tidewell serve                      # the desktop app starts this
    python -m tidewell status                     # is Claude Code reachable?
    python -m tidewell produce --min 3 --max 5 --genre Ambient --vibe "calm ocean"
    python -m tidewell revise --track 1 --scope Bridge --feedback "calmer, no strings"
    python -m tidewell produce ... --replay <folder>   # re-run recorded agent replies without Claude
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .database import Database
from .engine import Engine


def _print_event(event: dict) -> None:
    kind = event.get("event")
    if kind == "agent_started":
        print(f"[{event['time']}] → {event.get('label') or event['agent']}")
    elif kind == "agent_text":
        print(f"    {event['agent']}: {event['text']}")
    elif kind == "agent_error":
        print(f"    ! {event['agent']}: {event['error']}")
    elif kind == "log":
        print(f"[{event['time']}] {event['text']}")
    elif kind == "section_status":
        print(f"    section {event['section']}: {event['status']} (rounds {event['rounds']}/{event['limit']})")
    elif kind == "needs_you":
        print(f"[{event['time']}] Section {event['section']} needs you: {json.dumps(event['issues'])}")
    elif kind == "render_progress":
        print(f"    render: {event['step']} ({event['fraction'] * 100:.0f}%)")
    elif kind in {"track_started", "track_finished", "track_failed", "track_stopped"}:
        print(f"[{event['time']}] {kind}: {json.dumps({key: value for key, value in event.items() if key not in {'event', 'time'}})}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tidewell")
    parser.add_argument("--database", type=Path, help="SQLite file (default: <Tidewell home>/tidewell.db)")
    parser.add_argument("--replay", type=Path, help="folder of recorded agent replies to play back instead of Claude")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve")
    commands.add_parser("status")
    produce = commands.add_parser("produce")
    produce.add_argument("--min", type=float, required=True)
    produce.add_argument("--max", type=float, required=True)
    produce.add_argument("--genre", action="append", required=True)
    produce.add_argument("--vibe", default="")
    produce.add_argument("--seed", type=int)
    revise = commands.add_parser("revise")
    revise.add_argument("--track", type=int, required=True)
    revise.add_argument("--scope", default="Whole track")
    revise.add_argument("--feedback", required=True)
    arguments = parser.parse_args(argv)

    engine = Engine(Database(arguments.database) if arguments.database else None, replay_folder=arguments.replay)
    if arguments.command == "serve":
        from . import native_libraries
        from .server import Server

        native_libraries.detach_standard_input()
        native_libraries.preload(engine.settings())
        Server(engine).serve_forever()
        return 0
    if arguments.command == "status":
        print(json.dumps(engine.status(), indent=2))
        return 0
    engine.events.subscribe(_print_event)
    if arguments.command == "produce":
        engine.produce(arguments.min, arguments.max, arguments.genre, arguments.vibe, arguments.seed, background=False)
    elif arguments.command == "revise":
        engine.revise(arguments.track, arguments.scope, arguments.feedback, background=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
