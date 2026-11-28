"""The engine object shared by the command line and the desktop app's server."""

from __future__ import annotations

import json
import shutil
import threading
from pathlib import Path

from . import licenses, paths, settings as settings_module, timing
from .agents.backend import ClaudeCodeBackend, ReplayBackend
from .agents.runner import AgentRunner
from .database import Database
from .events import EventBus
from .producer import RESUMABLE_STATUSES, Production, genre_catalog, render_history


class Engine:
    def __init__(self, database: Database | None = None, replay_folder: Path | None = None) -> None:
        self.database = database or Database()
        self.events = EventBus()
        self.replay_folder = Path(replay_folder) if replay_folder else None
        self._production: Production | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._downloads: dict = {}  # instrument id -> sound_libraries.Download in progress

    # ---------- settings ----------
    def settings(self) -> dict:
        return settings_module.merged(self.database.load_settings())

    def save_settings(self, values: dict) -> dict:
        allowed = set(settings_module.DEFAULT_SETTINGS)
        self.database.save_settings({key: value for key, value in values.items() if key in allowed})
        return self.settings()

    # ---------- backend ----------
    def backend(self, settings: dict):
        if self.replay_folder:
            return ReplayBackend(self.replay_folder)
        return ClaudeCodeBackend(settings.get("claude_command", ""), workspace=paths.agent_workspace())

    def status(self) -> dict:
        settings = self.settings()
        available, detail = self.backend(settings).available()
        return {"claude_available": available, "claude_detail": detail, "busy": self.busy(), "models": settings["models"]}

    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # ---------- productions ----------
    def _new_production(self) -> Production:
        settings = self.settings()
        runner = AgentRunner(self.backend(settings), self.database, self.events, settings)
        return Production(self.database, runner, self.events, settings)

    def _start(self, target, *arguments, background: bool) -> Production:
        with self._lock:
            if self.busy():
                raise RuntimeError("A track is already being produced. Stop it or wait for it to finish.")
            production = self._new_production()
            self._production = production

            def run() -> None:
                try:
                    getattr(production, target)(*arguments)
                except Exception as error:  # already reported as track_failed by the production
                    self.events.emit("log", text=f"Production ended with an error: {type(error).__name__}: {error}")

            if background:
                self._thread = threading.Thread(target=run, name="tidewell-production", daemon=True)
                self._thread.start()
            else:
                getattr(production, target)(*arguments)
            return production

    def analyze_reference(self, path: str) -> dict:
        """Measures a reference track for New track: tempo, key, busyness, loudness, balance, width, hiss."""
        from .render import reference

        try:
            analysis = reference.analyse(path)
        except reference.ReferenceError as error:
            raise ValueError(str(error)) from error
        return {**analysis, "description": reference.describe(analysis)}

    def produce(
        self,
        minimum_minutes: float,
        maximum_minutes: float,
        genres: list[str],
        vibe: str = "",
        seed: int | None = None,
        background: bool = True,
        inspiration: str = "",
        instruments: list[str] | None = None,
        only_these_instruments: bool = False,
        license_filter: str = "free",
        quality: str = "standard",
        export: dict | None = None,
        reference: dict | None = None,
        sources: list[str] | None = None,
    ) -> None:
        from . import libraries
        from .producer import _checked_export

        # Checked here too, so a bad choice is answered at once instead of failing in the background.
        if license_filter not in libraries.FILTERS:
            raise ValueError(f"Unknown license choice '{license_filter}' (free, credit or any)")
        if quality not in ("standard", "realistic"):
            raise ValueError(f"Unknown sound quality '{quality}' (standard or realistic)")
        _checked_export(export or {})
        self._start(
            "produce", minimum_minutes, maximum_minutes, genres, vibe, seed, inspiration, instruments or [], only_these_instruments,
            license_filter, quality, export or {}, _checked_reference(reference), list(sources or []),
            background=background,
        )

    def revise(self, track_id: int, scope: str, feedback: str, background: bool = True) -> None:
        self._start("revise", track_id, scope, feedback, background=background)

    def resume(self, track_id: int, background: bool = True) -> None:
        self._start("resume", track_id, background=background)

    def render_again(self, track_id: int, background: bool = True) -> None:
        """Plays and mixes a finished track again from its saved notes (after an engine fix or new sounds)."""
        track = self.database.get_track(track_id)
        if not track:
            raise ValueError(f"No track {track_id}")
        if track["status"] != "finished":
            raise ValueError(f"'{track['title'] or 'This track'}' isn't finished; Resume it instead")
        self._start("render_again", track_id, background=background)

    def decide(self, choice: str, guidance: str = "") -> None:
        if not self._production:
            raise RuntimeError("Nothing is waiting for a decision")
        self._production.decide(choice, guidance)

    def note(self, text: str) -> None:
        if not self._production or not self.busy():
            raise RuntimeError("No production is running")
        self._production.runner.queue_note(text)

    def stop(self) -> None:
        if self._production:
            self._production.stop()

    # ---------- catalogs ----------
    @staticmethod
    def list_genres() -> list[str]:
        return list(genre_catalog())

    @staticmethod
    def list_genre_groups() -> list[dict]:
        """Genres with their group, in the picker's order: groups as the cards define them, genres A-Z inside each."""
        from .producer import genre_groups

        return [{"name": name, "group": group} for name, group in genre_groups().items()]

    def list_instruments(self, license_filter: str | None = None) -> list[dict]:
        from . import libraries
        from .render import instruments

        from . import sound_libraries

        settings = self.settings()
        names = {library.identifier: library.name for library in libraries.LIBRARIES}
        names.update({sound_libraries.own_library_id(own): own.get("name", "") for own in settings.get("own_libraries") or []})

        def source_label(instrument) -> str:
            source = instruments.source_of(instrument)
            if source == "builtin":
                return "Built in"
            if instrument.kind == "plugin":
                return instruments.short_label(instrument).replace(" (your plugin)", "")
            return names.get(source, source)

        return [
            {
                "id": instrument.identifier,
                "name": instrument.display,
                "label": instruments.short_label(instrument),
                "family": instruments.family(instrument),
                "kind": instrument.kind,
                "tag": instrument.tag,
                "tag_label": libraries.TAGS.get(instrument.tag, instrument.tag),
                "unusable": instrument.unusable,
                "real": instruments.is_real(instrument, settings),
                "source": instruments.source_of(instrument),
                "source_label": source_label(instrument),
                "plugin_id": instrument.plugin_id,
                "plugin_path": instrument.plugin_path,
                "preset_path": instrument.preset_path,
            }
            for instrument in list(instruments.catalog(settings, license_filter).values()) + self._unusable_plugins()
        ]

    def _unusable_plugins(self) -> list:
        """Plugins in the plugin folder that can't load on this computer (Intel-only on Apple Silicon): never offered
        to the agents, but listed so Settings can say why they're missing."""
        from .render import instruments

        settings = self.settings()
        return [plugin for plugin in instruments.find_plugin_instruments(instruments.plugin_folders(settings), settings.get("plugin_tags")) if plugin.unusable]

    def plugin_overview(self, rescan: bool = False) -> dict:
        """Settings > Sound libraries > Your plugins: the folders scanned and each plugin found, with the tier, Real
        switch, description and preset files the listener set for it."""
        from .render import instruments

        settings = self.settings()
        if rescan:
            instruments._PLUGIN_SCANS.clear()
        presets = settings.get("plugin_presets") or {}
        return {
            "standard_folders": [str(path) for path in instruments.standard_plugin_folders()],
            "folders": [folder for folder in instruments.plugin_folders(settings) if folder not in {str(path) for path in instruments.standard_plugin_folders()}],
            "plugins": [
                {
                    "id": plugin.identifier, "name": Path(plugin.plugin_path).stem, "path": plugin.plugin_path, "unusable": plugin.unusable,
                    "tag": plugin.tag, "real": bool((settings.get("plugin_real") or {}).get(plugin.identifier)),
                    "description": (settings.get("plugin_descriptions") or {}).get(plugin.identifier, ""),
                    "presets": [dict(preset, found=Path(preset.get("path", "")).is_file()) for preset in presets.get(plugin.identifier) or []],
                }
                for plugin in instruments.find_plugin_instruments(instruments.plugin_folders(settings), settings.get("plugin_tags"))
            ],
        }

    def save_plugin(self, plugin_id: str, values: dict) -> dict:
        """Saves one plugin's tier, Real switch, description or preset files (only the keys given)."""
        from . import libraries

        settings = self.settings()
        changes = {}
        if "tag" in values:
            if values["tag"] not in libraries.TAGS:
                raise ValueError("Unknown tier")
            changes["plugin_tags"] = {**(settings.get("plugin_tags") or {}), plugin_id: values["tag"]}
        if "real" in values:
            changes["plugin_real"] = {**(settings.get("plugin_real") or {}), plugin_id: bool(values["real"])}
        if "description" in values:
            changes["plugin_descriptions"] = {**(settings.get("plugin_descriptions") or {}), plugin_id: str(values["description"]).strip()}
        if "presets" in values:
            presets = []
            for preset in values["presets"] or []:
                path = str(preset.get("path", "")).strip()
                if not path:
                    continue
                if not path.lower().endswith(".vstpreset"):
                    raise ValueError("A preset must be a .vstpreset file")
                presets.append({"name": str(preset.get("name") or Path(path).stem).strip(), "path": path,
                                "description": str(preset.get("description", "")).strip(), "range": str(preset.get("range", "")).strip()})
            names = [preset["name"].lower() for preset in presets]
            if len(names) != len(set(names)):
                raise ValueError("Two presets of one plugin need different names")
            changes["plugin_presets"] = {**(settings.get("plugin_presets") or {}), plugin_id: presets}
        if changes:
            self.save_settings(changes)
        return self.plugin_overview()

    def set_plugin_folders(self, folders: list[str]) -> dict:
        self.save_settings({"plugin_folders": [folder.strip() for folder in dict.fromkeys(folders) if folder.strip()], "plugin_folder": ""})
        return self.plugin_overview(rescan=True)

    # ---------- track files: delete and move ----------
    def _track_folders(self, track_id: int) -> list[Path]:
        """The track's own folders ("0007-<name>" in a save folder): the parents of every version and render folder.
        Only folders named for this track count, so nothing else in a save folder is ever touched."""
        found: list[Path] = []

        def add(folder) -> None:
            if not folder:
                return
            root = Path(str(folder)).parent
            if root.name.startswith(f"{track_id:04d}-") and root not in found:
                found.append(root)

        for version in self.database.list_versions(track_id):
            add(version.get("folder"))
            for field in ("files", "renders"):
                value = version.get(field)
                value = json.loads(value) if isinstance(value, str) and value else value
                for item in (value if isinstance(value, list) else [value]):
                    if isinstance(item, dict):
                        add(item.get("folder") or (item.get("files") or {}).get("folder"))
        return found

    @staticmethod
    def _folder_bytes(folder: Path) -> int:
        return sum(path.stat().st_size for path in folder.rglob("*") if path.is_file()) if folder.is_dir() else 0

    def _producing(self, track_id: int | None = None) -> bool:
        production = self._production
        if not self.busy() or not production or not getattr(production, "state", None):
            return False
        return track_id is None or production.state.track_id == track_id

    def track_storage(self) -> dict:
        """Where tracks are saved and how much room they take, for Settings (and the delete confirmation)."""
        tracks = []
        for track in self.database.list_tracks():
            folders = [folder for folder in self._track_folders(int(track["id"])) if folder.is_dir()]
            tracks.append({"id": int(track["id"]), "title": track.get("title") or "", "folders": [str(folder) for folder in folders],
                           "bytes": sum(self._folder_bytes(folder) for folder in folders)})
        return {"folder": str(settings_module.save_folder(self.settings())), "tracks": tracks, "bytes": sum(item["bytes"] for item in tracks),
                "with_files": sum(1 for item in tracks if item["folders"])}

    def delete_track(self, track_id: int) -> dict:
        """Deletes a track: its folders on this computer (every version and render) and everything stored about it."""
        if self._producing(track_id):
            raise RuntimeError("This track is being produced. Stop it first, then delete it.")
        if not self.database.get_track(track_id):
            raise ValueError("No such track")
        freed, failed = 0, []
        for folder in self._track_folders(track_id):
            if not folder.is_dir():
                continue
            size = self._folder_bytes(folder)
            try:
                shutil.rmtree(folder)
                freed += size
            except OSError as error:
                failed.append(f"{folder}: {error.strerror or error}")
        if failed:
            raise RuntimeError("Some files could not be deleted (is one of them open in another app?): " + "; ".join(failed))
        self.database.delete_track(track_id)
        self.events.emit("track_deleted", track_id=track_id)
        return {"deleted": track_id, "freed_bytes": freed}

    def move_tracks(self, folder: str) -> dict:
        """Moves every track's folders to a new save folder, points the stored files at their new place, removes them
        from the old place and saves new tracks there from now on. A track whose folder name already exists in the
        new folder stays where it is and is reported."""
        if self._producing():
            raise RuntimeError("A track is being produced. Wait for it to finish (or stop it), then move your tracks.")
        target = Path(folder).expanduser()
        if not str(folder).strip():
            raise ValueError("Pick a folder")
        target.mkdir(parents=True, exist_ok=True)
        probe = target / ".tidewell-write-test"
        try:
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except OSError as error:
            raise ValueError(f"Tidewell can't write to {target}: {error.strerror or error}") from error
        old_folder = settings_module.save_folder(self.settings())
        storage = self.track_storage()
        moving = [track for track in storage["tracks"] if track["folders"]]
        total = sum(track["bytes"] for track in moving)
        for track in moving:
            for source in map(Path, track["folders"]):
                if target.resolve().is_relative_to(source.resolve()):
                    raise ValueError(f"The new folder can't be inside a track's folder ({source})")
        done, moved, skipped = 0, 0, []
        for index, track in enumerate(moving):
            self.events.emit("tracks_moving", done_bytes=done, total_bytes=total, index=index + 1, count=len(moving), title=track["title"])
            kept = False
            for source in map(Path, track["folders"]):
                destination = target / source.name
                if source.resolve() == destination.resolve():
                    continue
                if destination.exists():
                    skipped.append(f"{track['title']}: {destination} already exists")
                    kept = True
                    continue
                shutil.move(str(source), str(destination))
                self._rebase_track_files(track["id"], source, destination)
            moved += 0 if kept else 1
            done += track["bytes"]
        self.save_settings({"save_folder": str(target)})
        try:
            if old_folder.resolve() != target.resolve() and old_folder.is_dir() and not any(old_folder.iterdir()):
                old_folder.rmdir()  # the old save folder is empty now
        except OSError:
            pass
        self.events.emit("tracks_moving", done_bytes=total, total_bytes=total, index=len(moving), count=len(moving), title="")
        return {"folder": str(target), "moved": moved, "skipped": skipped, "bytes": total}

    def _rebase_track_files(self, track_id: int, old: Path, new: Path) -> None:
        """Every stored path of a track that pointed inside `old` now points at the same file inside `new`."""
        def rebase(value):
            if isinstance(value, str):
                try:
                    relative = Path(value).relative_to(old)
                except ValueError:
                    return value
                return str(new / relative)
            if isinstance(value, list):
                return [rebase(item) for item in value]
            if isinstance(value, dict):
                return {key: rebase(item) for key, item in value.items()}
            return value

        for version in self.database.list_versions(track_id):
            changes = {}
            for field in ("folder", "files", "renders"):
                if field not in version or version[field] in (None, ""):
                    continue
                stored = version[field]
                decoded = json.loads(stored) if field != "folder" and isinstance(stored, str) else stored
                rebased = rebase(decoded)
                if rebased != decoded:
                    changes[field] = rebased
            if changes:
                self.database.update_version(track_id, int(version["number"]), **changes)

    # ---------- sound libraries ----------
    def library_overview(self) -> dict:
        from . import sound_libraries
        from .render import rooms

        settings = self.settings()
        root = settings.get("library_folder") or ""
        sfizz = sound_libraries.sfizz_path(settings)
        return {
            "folder": root,
            "folder_check": sound_libraries.check_folder(root) if root else None,
            "sfizz": str(sfizz) if sfizz else "",
            "libraries": sound_libraries.overview(settings),
            "rooms": len(rooms.available()),
        }

    def check_library_folder(self, folder: str) -> dict:
        from . import sound_libraries

        return sound_libraries.check_folder(folder)

    def download_library_instrument(self, instrument_id: str) -> dict:
        """Downloads one library instrument (and the sfizz player the first time), reporting progress as events."""
        from . import sound_libraries

        settings = self.settings()
        if instrument_id in self._downloads:
            raise ValueError("That instrument is already downloading")
        download = sound_libraries.Download(
            settings, instrument_id,
            lambda done, total, name: self.events.emit("library_progress", instrument=instrument_id, done=done, total=total, file=name),
        )
        self._downloads[instrument_id] = download
        try:
            if not sound_libraries.sfizz_path(settings):
                sound_libraries.install_sfizz(settings, lambda text: self.events.emit("library_progress", instrument=instrument_id, done=0, total=0, file=text))
            download.run()
        finally:
            self._downloads.pop(instrument_id, None)
        finished = not download.cancelled.is_set()
        self.events.emit("library_done", instrument=instrument_id, finished=finished)
        return {"finished": finished}

    def cancel_library_download(self, instrument_id: str) -> dict:
        download = self._downloads.get(instrument_id)
        if download:
            download.cancel()
        return {"cancelling": bool(download)}

    def remove_library_instrument(self, instrument_id: str) -> dict:
        from . import sound_libraries

        sound_libraries.remove(self.settings(), instrument_id)
        return self.library_overview()

    def add_own_library(self, folder: str, name: str, tag: str, credit: str = "") -> dict:
        """A folder of the listener's own SFZ programs, with the license tag they chose for it."""
        from . import libraries, sound_libraries

        if tag not in libraries.TAGS:
            raise ValueError("Pick a license tag for the library")
        root = Path(folder).expanduser()
        name = " ".join(str(name or root.name).split())
        if not root.is_dir():
            raise ValueError("That folder doesn't exist")
        own = {"name": name, "folder": str(root), "tag": tag, "credit": credit.strip()}
        if not sound_libraries.own_instruments(own):
            raise ValueError("No .sfz files in that folder or its subfolders")
        settings = self.settings()
        existing = [item for item in settings.get("own_libraries") or [] if sound_libraries.own_library_id(item) != sound_libraries.own_library_id(own)]
        self.save_settings({"own_libraries": existing + [own]})
        return self.library_overview()

    def remove_own_library(self, library_id: str) -> dict:
        """Forgets one of the listener's own libraries. Their files are never touched."""
        from . import sound_libraries

        settings = self.settings()
        kept = [item for item in settings.get("own_libraries") or [] if sound_libraries.own_library_id(item) != library_id]
        self.save_settings({"own_libraries": kept})
        return self.library_overview()

    def set_plugin_tag(self, plugin_id: str, tag: str) -> dict:
        from . import libraries

        if tag not in libraries.TAGS:
            raise ValueError("Unknown license tag")
        tags = dict(self.settings().get("plugin_tags") or {})
        tags[plugin_id] = tag
        self.save_settings({"plugin_tags": tags})
        return {"plugin_tags": tags}

    # ---------- library ----------
    def list_tracks(self) -> list[dict]:
        tracks = []
        for row in self.database.list_tracks():
            tracks.append(self._track_summary(row))
        return tracks

    def get_track(self, track_id: int) -> dict:
        row = self.database.get_track(track_id)
        if not row:
            raise ValueError(f"No track {track_id}")
        summary = self._track_summary(row)
        versions = []
        for version in self.database.list_versions(track_id):
            folder = Path(version["folder"]) if version["folder"] else None
            files = {}
            if version.get("files"):
                files = json.loads(version["files"])
            elif folder and folder.exists():
                # Tracks made before 0.4.0 used fixed file names.
                files = {
                    "wav": str(folder / "track.wav"),
                    "mp3": str(folder / "track.mp3"),
                    "midi": str(folder / "track.mid"),
                    "stems": sorted(str(path) for path in (folder / "stems").glob("*.wav")),
                    "folder": str(folder),
                }
            if files and folder:
                peaks_file = folder / "waveform.json"
                files["peaks"] = json.loads(peaks_file.read_text(encoding="utf-8")) if peaks_file.exists() else []
                files["sounds"] = json.loads(version["sounds"]) if version.get("sounds") else []
                files["license_tag"] = version.get("license_tag") or "free"
                files["rights"] = licenses.rights_summary(files["sounds"], self.settings())
            # Every render of this version (Render again keeps the earlier ones), newest first, without the waveform.
            renders = [{"render": int(item["render"]), "created_at": item.get("created_at") or "", "files": item.get("files") or {},
                        "license_tag": item.get("license_tag") or "free"} for item in reversed(render_history(version))]
            versions.append({"number": version["number"], "change_note": version["change_note"], "created_at": version["created_at"], "files": files,
                             "renders": renders, "current_render": int(version.get("current_render") or 1)})
        sections = self.database.list_sections(track_id, int(row["current_version"]))
        concept = json.loads(row["concept"]) if row["concept"] else None
        times = {}
        if sections and row["tempo"]:
            from .render.arrangement import section_times

            plain = [{"name": section["name"], "bars": int(section["bars"]), "meter": section.get("meter")} for section in sections]
            times = {item["name"]: item for item in section_times(plain, float(row["tempo"]), concept)}
        summary.update(
            {
                "concept": json.loads(row["concept"]) if row["concept"] else None,
                "request": json.loads(row["request"]) if row["request"] else None,
                "vibe": row["vibe"] or "",
                "versions": versions,
                "sections": [
                    {
                        "name": section["name"], "bars": section["bars"], "repeat_of": section["repeat_of"], "status": section["status"],
                        "rounds": section["critic_rounds"], "meter": section.get("meter") or (concept or {}).get("meter") or "4/4",
                        "key": section.get("key_name") or None,
                        **({"start_seconds": round(times[section["name"]]["start_seconds"], 3), "end_seconds": round(times[section["name"]]["end_seconds"], 3),
                            "first_bar": times[section["name"]]["first_bar"], "last_bar": times[section["name"]]["last_bar"]} if section["name"] in times else {}),
                    }
                    for section in sections
                ],
                "log": self.database.agent_log(track_id),
            }
        )
        return summary

    def rename_track(self, track_id: int, title: str) -> dict:
        """The listener's own name for a track; Claude's name was only a suggestion."""
        title = " ".join(str(title or "").split())
        if not title:
            raise ValueError("The name can't be empty")
        if not self.database.get_track(track_id):
            raise ValueError(f"No track {track_id}")
        self.database.update_track(track_id, title=title)
        self._rename_files(track_id, title)
        return self.get_track(track_id)

    def _rename_files(self, track_id: int, title: str) -> None:
        """Renaming a track renames every version's files (made by 0.4.0 or later) to the new name."""
        from .render.pipeline import file_stem

        for version in self.database.list_versions(track_id):
            if not version.get("files"):
                continue
            new_stem = file_stem(title, int(version["number"]))
            history = render_history(version)
            current = int(version.get("current_render") or 1)
            for item in history:
                item["files"] = self._renamed_files(item["files"], new_stem)
            if version.get("renders"):
                current_files = next((item["files"] for item in history if int(item["render"]) == current), None)
                self.database.update_version(track_id, int(version["number"]), renders=history,
                                             files=current_files or self._renamed_files(json.loads(version["files"]), new_stem))
            else:
                self.database.update_version(track_id, int(version["number"]), files=history[0]["files"] if history else json.loads(version["files"]))

    @staticmethod
    def _renamed_files(files: dict, new_stem: str) -> dict:
        """One render's files renamed to the track's new name (files already renamed are left as they are)."""
        files = dict(files)
        old_stem = Path(files.get("midi", "")).stem
        if not old_stem or old_stem == new_stem:
            return files

        def renamed(path_text: str) -> str:
            path = Path(path_text)
            target = path.with_name(path.name.replace(old_stem, new_stem, 1))
            if path.exists() and path != target:
                path.rename(target)
            return str(target)

        for key in ("wav", "flac", "mp3", "midi", "credits"):
            if key in files:
                files[key] = renamed(files[key])
        stems = [renamed(path) for path in files.get("stems", [])]
        if stems:
            old_folder = Path(stems[0]).parent
            new_folder = old_folder.with_name(f"{new_stem} stems")
            if old_folder.exists() and old_folder != new_folder:
                old_folder.rename(new_folder)
            stems = [str(new_folder / Path(path).name) for path in stems]
        files["stems"] = stems
        return files

    # ---------- inspiration ----------
    def suggest_from_inspiration(
        self, inspiration: str, genres: list[str] | None = None, license_filter: str = "any",
        quality: str = "standard", sources: list[str] | None = None,
    ) -> dict:
        """Asks Claude which genres, instruments and length fit what the listener described in "What are you making?"
        (a mood, a use, a style or an artist), using only sounds their license choice allows. One short exchange in
        its own session; a reply naming a genre or instrument Tidewell doesn't have is steered in the same session,
        up to the Critic → Fixer rounds setting."""
        inspiration = " ".join(str(inspiration or "").split())
        if not inspiration:
            raise ValueError("Describe what you're making first")
        from .agents.runner import system_prompt_file
        from .render import instruments

        settings = self.settings()
        known_genres = list(genre_catalog())
        sources = [source for source in (sources or []) if source != "all"]
        catalog = instruments.catalog(settings, license_filter, quality, sources)
        backend = self.backend(settings)
        session_id = backend.new_session_id()
        message = (
            f"## What the listener is making\n{inspiration}\n\n"
            f"## Genres Tidewell has (pick from these names exactly)\n" + "\n".join(f"- {genre}" for genre in known_genres)
            + f"\n\n## Instrument catalog (pick ids from this list exactly)\n{instruments.catalog_text(settings, license_filter, quality, sources)}"
        )
        started = False
        problems: list[str] = []
        for attempt in range(max(1, int(settings.get("critic_fixer_rounds", 10)))):
            reply = backend.send(
                agent="inspiration", session_id=session_id, session_started=started, system_prompt_path=system_prompt_file("inspiration"),
                message=message, model=settings["models"].get("producer", "opus"),
            )
            started = True
            if reply.is_error:
                raise RuntimeError(f"Claude could not answer: {reply.error}")
            data = reply.data or {}
            suggestion = {
                "summary": str(data.get("summary", "")).strip(),
                "genres": [genre for genre in data.get("genres", []) if isinstance(genre, str)],
                "instruments": [identifier for identifier in data.get("instruments", []) if isinstance(identifier, str)],
            }
            problems = []
            if not suggestion["summary"]:
                problems.append("summary is missing")
            if not suggestion["genres"]:
                problems.append("pick at least one genre")
            problems += [f"'{genre}' is not one of the genres listed" for genre in suggestion["genres"] if genre not in known_genres]
            if not suggestion["instruments"]:
                problems.append("pick at least one instrument")
            problems += [f"'{identifier}' is not an id in the instrument catalog" for identifier in suggestion["instruments"] if identifier not in catalog]
            minutes = data.get("minutes")
            if minutes is not None:
                try:
                    low, high = sorted(float(value) for value in minutes)
                    if not 1 <= low <= high <= 30:
                        raise ValueError
                    suggestion["minutes"] = [low, high]
                except (TypeError, ValueError):
                    problems.append("minutes must be [shortest, longest] between 1 and 30")
            suggestion["inspired_by"] = str(data.get("inspired_by") or "").strip()
            if not problems:
                return suggestion
            message = "Your answer has problems: " + "; ".join(problems) + ". Answer again with the same JSON shape."
        raise RuntimeError("Claude's suggestion didn't match Tidewell's genres and instruments: " + "; ".join(problems))

    # ---------- Listener: notes about a finished track ----------
    def listen_to_notes(self, track_id: int, notes: list[dict], detail: bool = False) -> dict:
        """Turns the listener's notes (each pinned to the whole track, a section or a moment) into a plan of changes:
        where (section, bars, time), what (part) and how (in plain words and in musical detail), plus questions for
        notes that could mean different things. Replies naming unknown sections, parts or bars are steered in the
        same session, up to the Critic → Fixer rounds setting."""
        from .agents.runner import system_prompt_file
        from .render.arrangement import section_times

        notes = [note for note in notes or [] if str(note.get("text", "")).strip()]
        if not notes:
            raise ValueError("Write a note first")
        row = self.database.get_track(track_id)
        if not row or not row["concept"]:
            raise ValueError(f"No finished track {track_id}")
        concept = json.loads(row["concept"])
        version = int(row["current_version"])
        sections = [Production._section_from_row(item) for item in self.database.list_sections(track_id, version)]
        times = section_times(sections, float(row["tempo"]), concept)
        by_name = {item["name"]: item for item in times}
        written = self.database.latest_notes(track_id, version)
        parts = {part["name"]: part["instrument"] for part in concept["parts"]}

        def describe_pin(pin: dict) -> str:
            if pin.get("kind") == "section":
                index = int(pin.get("index", 0))
                return f"section {sections[index]['name']}" if 0 <= index < len(sections) else "the whole track"
            if pin.get("kind") == "moment":
                return f"the moment at {float(pin.get('seconds', 0)):.1f} s"
            return "the whole track"

        lines = [
            f"## Track\n- Genre: {concept.get('genre')}\n- Key: {concept.get('key')}\n- Meter: {concept.get('meter', '4/4')}\n- Tempo: {float(row['tempo']):.2f} BPM",
            "## Parts\n" + "\n".join(f"- {name}: {instrument}" for name, instrument in parts.items()),
            "## Sections",
        ]
        for section in sections:
            item = by_name[section["name"]]
            lines.append(
                f"### {section['name']}: bars {item['first_bar']}-{item['last_bar']}, {item['start_seconds']:.1f}-{item['end_seconds']:.1f} s, "
                f"{item['meter']}" + (f", key {section['key']}" if section.get("key") else "") + f", energy {section.get('energy', '')}"
                + (f", repeat of {section['repeat_of']}" if timing.copied_from(section) else f", a rewritten variation of {section['repeat_of']}" if section.get("repeat_of") else "")
                + f"\nParts: {', '.join(section.get('parts', []))}. {section.get('description', '')}"
            )
            for part, text in (written.get(timing.copied_from(section) or section["name"]) or {}).items():
                if not timing.copied_from(section):
                    lines.append(f"{part} notes (beats from the section start):\n{text}")
        lines.append("## The listener's notes")
        lines += [f"{index + 1}. On {describe_pin(note.get('pin') or {})}: {note['text'].strip()}" for index, note in enumerate(notes)]
        lines.append("They asked to see your plan " + ("in musical detail." if detail else "in plain words (keep `plain` simple; `detail` is still exact)."))
        message = "\n\n".join(lines)

        settings = self.settings()
        backend = self.backend(settings)
        session_id = backend.new_session_id()
        started = False
        problems: list[str] = []
        for attempt in range(max(1, int(settings.get("critic_fixer_rounds", 10)))):
            reply = backend.send(
                agent="listener", session_id=session_id, session_started=started, system_prompt_path=system_prompt_file("listener"),
                message=message, model=settings["models"].get("reviser", "opus"),
            )
            started = True
            if reply.is_error:
                raise RuntimeError(f"Claude could not answer: {reply.error}")
            data = reply.data or {}
            plan, problems = self._checked_plan(data, sections, by_name, parts)
            if not problems:
                return plan
            message = "Your answer has problems: " + "; ".join(problems) + ". Answer again with the same JSON shape."
        raise RuntimeError("The Listener's plan didn't match the track: " + "; ".join(problems))

    @staticmethod
    def _checked_plan(data: dict, sections: list[dict], by_name: dict, parts: dict) -> tuple[dict, list[str]]:
        problems = []
        questions = []
        for question in data.get("questions") or []:
            choices = [str(choice).strip() for choice in question.get("choices") or [] if str(choice).strip()]
            if not str(question.get("question", "")).strip() or not 2 <= len(choices) <= 4:
                problems.append("every question needs its text and 2-4 choices")
                continue
            questions.append({"question": question["question"].strip(), "choices": choices})
        changes = []
        for change in data.get("changes") or []:
            name = change.get("section")
            item = by_name.get(name)
            if not item:
                problems.append(f"'{name}' is not a section")
                continue
            try:
                first, last = (int(value) for value in change.get("bars", []))
            except (TypeError, ValueError):
                problems.append(f"{name}: bars must be [first, last]")
                continue
            if not item["first_bar"] <= first <= last <= item["last_bar"]:
                problems.append(f"{name}: bars {first}-{last} are outside the section's bars {item['first_bar']}-{item['last_bar']}")
                continue
            part = change.get("part")
            section = next(section for section in sections if section["name"] == name)
            if part != "all" and part not in parts:
                problems.append(f"'{part}' is not a part (parts: {', '.join(parts)}, or all)")
                continue
            if part != "all" and part not in section.get("parts", []):
                problems.append(f"{name}: the part '{part}' doesn't play there")
                continue
            if not all(str(change.get(field, "")).strip() for field in ("plain", "detail", "from_note")):
                problems.append(f"{name}: plain, detail and from_note are all needed")
                continue
            seconds_per_bar = (item["end_seconds"] - item["start_seconds"]) / (item["last_bar"] - item["first_bar"] + 1)
            changes.append({
                "section": name, "bars": [first, last], "part": part, "plain": change["plain"].strip(), "detail": change["detail"].strip(),
                "from_note": change["from_note"].strip(),
                "start": round(item["start_seconds"] + (first - item["first_bar"]) * seconds_per_bar, 3),
                "end": round(item["start_seconds"] + (last - item["first_bar"] + 1) * seconds_per_bar, 3),
            })
        if not changes and not questions:
            problems.append("list at least one change or one question")
        return {"questions": questions, "changes": changes}, problems

    def revise_with_plan(self, track_id: int, plan: dict) -> dict:
        """Sends the changes the listener kept (and their answers to the Listener's questions) to the Reviser."""
        kept = [change for change in plan.get("changes") or [] if not change.get("dropped")]
        answers = [question for question in plan.get("questions") or [] if question.get("answer")]
        unanswered = [question for question in plan.get("questions") or [] if not question.get("answer")]
        if unanswered:
            raise ValueError("Answer the Listener's question first")
        if not kept and not answers:
            raise ValueError("Every change is dropped; nothing to revise")
        lines = [f"- {change['section']}, bars {change['bars'][0]}-{change['bars'][1]}, part {change['part']}: {change['detail']}" for change in kept]
        lines += [f"- The listener answered \"{question['question']}\" with \"{question['answer']}\": apply that too." for question in answers]
        touched = {change["section"] for change in kept}
        scope = next(iter(touched)) if len(touched) == 1 and not answers else "Whole track"
        self.revise(track_id, scope, "Changes the listener approved:\n" + "\n".join(lines))
        return {"started": True, "scope": scope}

    def restore_version(self, track_id: int, number: int, render: int | None = None) -> dict:
        """Makes a version (and, with `render`, one of its renders) the one the track plays and opens."""
        version = next((row for row in self.database.list_versions(track_id) if int(row["number"]) == number), None)
        if version is None:
            raise ValueError(f"Track {track_id} has no version {number}")
        if render is not None:
            chosen = next((item for item in render_history(version) if int(item["render"]) == render), None)
            if chosen is None:
                raise ValueError(f"Version {number} has no render {render}")
            self.database.update_version(track_id, number, folder=chosen["folder"], files=chosen["files"], sounds=chosen.get("sounds") or [],
                                         license_tag=chosen.get("license_tag") or "free", current_render=render)
        self.database.update_track(track_id, current_version=number)
        return self.get_track(track_id)

    @staticmethod
    def _track_summary(row: dict) -> dict:
        return {
            "id": row["id"],
            "title": row["title"] or "Untitled (producing)",
            "genre": row["genre"],
            "length_seconds": row["length_seconds"],
            "key": row["key_name"],
            "tempo": row["tempo"],
            "status": row["status"],
            "resumable": row["status"] in RESUMABLE_STATUSES,
            "current_version": row["current_version"],
            "created_at": row["created_at"],
            "digest": row["digest"],
            "license_tag": row.get("license_tag") or ("free" if row["status"] == "finished" else None),
        }


def _checked_reference(reference: dict | None) -> dict:
    """A reference analysis from analyze_reference, as the app sends it back with produce: kept only if it has the
    fields the agents read."""
    if not reference:
        return {}
    if not isinstance(reference, dict) or not all(key in reference for key in ("file", "tempo_bpm", "key", "measurements")):
        raise ValueError("The reference track's analysis is incomplete; pick the file again.")
    return reference

