"""JSON-lines server for the desktop app.

The app writes one JSON request per line to stdin: {"id": 1, "command": "produce", ...}.
The engine answers each request with {"reply_to": 1, "ok": true, "result": ...} and streams every
typed event as {"event": "...", ...}, one per line on stdout.
"""

from __future__ import annotations

import json
import sys
import threading
import traceback

from .engine import Engine


# Requests that wait on Claude, answered on their own thread.
# "status" runs the claude command to check it (a second or two), so start-up's other questions don't wait for it.
SLOW_COMMANDS = {"suggest_from_inspiration", "download_library_instrument", "listen_to_notes", "analyze_reference", "status"}


def friendly_error(error: Exception) -> str:
    """The app shows this text: a plain message for the errors Tidewell raises on purpose, the type name otherwise."""
    if isinstance(error, (ValueError, RuntimeError)):
        return str(error)
    return f"{type(error).__name__}: {error}"


class Server:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self._write_lock = threading.Lock()
        engine.events.subscribe(self.write)

    def write(self, message: dict) -> None:
        line = json.dumps(message, ensure_ascii=False)
        with self._write_lock:
            sys.stdout.write(line + "\n")
            sys.stdout.flush()

    def handle(self, request: dict):
        command = request.get("command")
        engine = self.engine
        if command == "status":
            return engine.status()
        if command == "get_settings":
            return engine.settings()
        if command == "save_settings":
            return engine.save_settings(request.get("values") or {})
        if command == "produce":
            engine.produce(
                request["minimum_minutes"], request["maximum_minutes"], request["genres"], request.get("vibe", ""),
                inspiration=request.get("inspiration", ""), instruments=request.get("instruments") or [],
                only_these_instruments=bool(request.get("only_these_instruments")),
                license_filter=request.get("license", "free"), quality=request.get("quality", "standard"), export=request.get("export") or {},
                reference=request.get("reference") or None, sources=request.get("sources") or [],
            )
            return {"started": True}
        if command == "analyze_reference":
            return engine.analyze_reference(request["path"])
        if command == "render_again":
            engine.render_again(int(request["track_id"]))
            return {"started": True}
        if command == "resume_track":
            engine.resume(int(request["track_id"]))
            return {"started": True}
        if command == "rename_track":
            return engine.rename_track(int(request["track_id"]), request.get("title", ""))
        if command == "suggest_from_inspiration":
            return engine.suggest_from_inspiration(request.get("inspiration", ""), request.get("genres"), request.get("license", "any"),
                request.get("quality", "standard"), request.get("sources") or [],
            )
        if command == "listen_to_notes":
            return engine.listen_to_notes(int(request["track_id"]), request.get("notes") or [], bool(request.get("detail")))
        if command == "revise_with_plan":
            return engine.revise_with_plan(int(request["track_id"]), request.get("plan") or {})
        if command == "revise":
            engine.revise(int(request["track_id"]), request.get("scope", "Whole track"), request["feedback"])
            return {"started": True}
        if command == "decide":
            engine.decide(request["choice"], request.get("guidance", ""))
            return {"accepted": True}
        if command == "note":
            engine.note(request["text"])
            return {"queued": True}
        if command == "stop":
            engine.stop()
            return {"stopping": True}
        if command == "list_genres":
            return engine.list_genres()
        if command == "list_genre_groups":
            return engine.list_genre_groups()
        if command == "list_instruments":
            return engine.list_instruments(request.get("license"))
        if command == "track_storage":
            return engine.track_storage()
        if command == "delete_track":
            return engine.delete_track(int(request["track_id"]))
        if command == "move_tracks":
            return engine.move_tracks(request.get("folder") or "")
        if command == "plugin_overview":
            return engine.plugin_overview(bool(request.get("rescan")))
        if command == "save_plugin":
            return engine.save_plugin(request["plugin"], request.get("values") or {})
        if command == "set_plugin_folders":
            return engine.set_plugin_folders(request.get("folders") or [])
        if command == "library_overview":
            return engine.library_overview()
        if command == "check_library_folder":
            return engine.check_library_folder(request.get("folder", ""))
        if command == "download_library_instrument":
            return engine.download_library_instrument(request["instrument"])
        if command == "cancel_library_download":
            return engine.cancel_library_download(request["instrument"])
        if command == "remove_library_instrument":
            return engine.remove_library_instrument(request["instrument"])
        if command == "add_own_library":
            return engine.add_own_library(request["folder"], request.get("name", ""), request.get("tag", ""), request.get("credit", ""))
        if command == "remove_own_library":
            return engine.remove_own_library(request["library"])
        if command == "set_plugin_tag":
            return engine.set_plugin_tag(request["plugin"], request["tag"])
        if command == "list_tracks":
            return engine.list_tracks()
        if command == "get_track":
            return engine.get_track(int(request["track_id"]))
        if command == "restore_version":
            return engine.restore_version(int(request["track_id"]), int(request["number"]), int(request["render"]) if request.get("render") is not None else None)
        raise ValueError(f"Unknown command: {command}")

    def serve_forever(self) -> None:
        self.write({"event": "log", "text": "Tidewell engine ready"})
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                request = json.loads(line)
            except json.JSONDecodeError as error:
                self.write({"reply_to": None, "ok": False, "error": f"Bad JSON: {error}"})
                continue
            if request.get("command") in SLOW_COMMANDS:
                # A Claude call can take a minute; answer it on its own thread so the app's other requests keep flowing.
                threading.Thread(target=self.answer, args=(request,), name=f"tidewell-{request.get('command')}", daemon=True).start()
            else:
                self.answer(request)

    def answer(self, request: dict) -> None:
        try:
            result = self.handle(request)
            self.write({"reply_to": request.get("id"), "ok": True, "result": result})
        except Exception as error:
            self.write({"reply_to": request.get("id"), "ok": False, "error": friendly_error(error), "trace": traceback.format_exc()})
