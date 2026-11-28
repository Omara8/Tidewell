"""The production harness: the Producer agent steers the specialists until the track is done.

The engine never makes a musical decision. It carries out the Producer's actions, hands each agent the facts it
needs, checks only mechanical contracts (bars add up, notes are readable, parts exist) and reports one line back.
"""

from __future__ import annotations

import json
import re
import random
import threading
import traceback
from dataclasses import dataclass, field
from pathlib import Path

from . import notes as notation
from . import timing
from .agents.runner import AgentFormatError, AgentRunner, StopRequested
from .database import Database
from .events import EventBus, utc_timestamp
from .paths import GENRES_ROOT
from .render import rooms, instruments
from .render.synthesis import FluidSynthMissing
from .settings import save_folder

def genre_catalog() -> dict[str, Path]:
    """Every genre card in the genres folder, by its display name (the card's first heading)."""
    catalog = {}
    for path in sorted(GENRES_ROOT.glob("*.md")):
        first_line = path.read_text(encoding="utf-8").splitlines()[0]
        catalog[first_line.lstrip("# ").strip()] = path
    return dict(sorted(catalog.items(), key=lambda item: item[0].lower()))


GENRE_GROUP_ORDER = [
    "Calm and ambient", "Chill and lo-fi", "Rock and metal", "Electronic", "Hip-hop", "Pop, funk and soul",
    "Jazz, blues and country", "Latin and world", "Classical", "Film and games", "Functional",
]


def genre_groups() -> dict[str, str]:
    """Each genre's group, from its card's "- Group:" line, for the app's genre picker."""
    groups = {}
    for name, path in genre_catalog().items():
        line = next((line for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("- Group:")), "- Group: Other.")
        groups[name] = line.split(":", 1)[1].strip().rstrip(".")
    order = {group: index for index, group in enumerate(GENRE_GROUP_ORDER)}
    return dict(sorted(groups.items(), key=lambda item: (order.get(item[1], len(order)), item[0].lower())))


def genre_card(genre: str) -> str:
    path = genre_catalog().get(genre)
    return path.read_text(encoding="utf-8") if path else f"# {genre}\n(no genre card)"


NO_DRUMS_WORDS = re.compile(r"\b(no|without|zero)\s+(drums?|beats?|percussion|kit)\b|\bdrumless\b|\bbeatless\b", re.IGNORECASE)


def genre_wants_drums(card: str) -> bool:
    """Whether a genre is played with drums: its card's "- Drums:" line names drums and doesn't say none, no drums or
    no kit (those genres may still add soft percussion, but don't have to)."""
    line = next((line for line in card.splitlines() if line.startswith("- Drums:")), "")
    return bool(line) and not re.search(r"\bnone\b|\bno drums\b|\bno kit\b", line, re.IGNORECASE)


def listener_wants_no_drums(*texts: str) -> bool:
    return any(NO_DRUMS_WORDS.search(text or "") for text in texts)


EXPORT_FORMATS = ("wav", "flac", "mp3")


def _checked_export(export: dict) -> dict:
    """Per-track export choices; anything left out falls back to Settings."""
    checked = {}
    if "formats" in export:
        formats = [item for item in export["formats"] if item in EXPORT_FORMATS]
        if not formats:
            raise ValueError("Pick at least one file format (WAV, FLAC or MP3)")
        checked["formats"] = formats
    if "sample_rate" in export:
        if int(export["sample_rate"]) not in (44100, 48000):
            raise ValueError("Sample rate must be 44100 or 48000")
        checked["sample_rate"] = int(export["sample_rate"])
    if "bit_depth" in export:
        if int(export["bit_depth"]) not in (16, 24):
            raise ValueError("Bit depth must be 16 or 24")
        checked["bit_depth"] = int(export["bit_depth"])
    return checked


ACTIONS = {"concept", "structure", "arrange", "critique", "fix", "accept", "revise", "finish"}


def format_duration(seconds: float) -> str:
    whole = int(round(seconds))
    return f"{whole // 60}:{whole % 60:02d}"


# A track in one of these states can be resumed. "producing" and "rendering" are left behind when the app or the
# engine closed mid-track; the engine refuses to resume while that same track is still running.
RESUMABLE_STATUSES = {"stopped", "failed", "producing", "rendering"}


@dataclass
class Decision:
    choice: str  # accept | guide | regenerate
    guidance: str = ""


@dataclass
class ProductionState:
    track_id: int
    version: int
    length_seconds: float
    genres_offered: list[str]
    vibe: str
    concept: dict | None = None
    bar_budget: int = 0
    exact_tempo: float = 0.0
    beat_budget: float = 0.0  # quarter-note beats the sections must fill
    sections: list[dict] = field(default_factory=list)
    notes: dict[str, dict[str, str]] = field(default_factory=dict)
    status: dict[str, str] = field(default_factory=dict)
    rounds: dict[str, int] = field(default_factory=dict)
    fixer_generation: dict[str, int] = field(default_factory=dict)
    summaries: dict[str, str] = field(default_factory=dict)
    open_issues: dict[str, list] = field(default_factory=dict)
    revision_instructions: dict[str, str] = field(default_factory=dict)
    inspiration: str = ""
    instruments: list[str] = field(default_factory=list)  # instrument ids the listener picked
    only_these_instruments: bool = False  # True: the track uses only those; False: it uses them all and may add others
    license_filter: str = "free"  # free | credit | any: which sounds the track may use
    quality: str = "standard"  # standard | realistic: realistic offers only real sounds (instruments.is_real)
    sources: list[str] = field(default_factory=list)  # New track sound sources the listener picked; empty = all
    export: dict = field(default_factory=dict)  # per-track export overrides: formats, sample_rate, bit_depth
    reference: dict = field(default_factory=dict)  # the measured reference track (render/reference.py), if the listener gave one
    render_number: int = 1  # 1 for a version's first render; Render again makes 2, 3, … in their own folders

    def section(self, name: str) -> dict | None:
        return next((section for section in self.sections if section["name"] == name), None)

    def unique_sections(self) -> list[dict]:
        return [section for section in self.sections if not timing.copied_from(section)]


class Production:
    def __init__(self, database: Database, runner: AgentRunner, events: EventBus, settings: dict) -> None:
        self.database = database
        self.runner = runner
        self.events = events
        self.settings = settings
        self.decision_ready = threading.Event()
        self.decision: Decision | None = None
        self.state: ProductionState | None = None

    # ================= public entry points =================
    def produce(
        self,
        minimum_minutes: float,
        maximum_minutes: float,
        genres: list[str],
        vibe: str,
        seed: int | None = None,
        inspiration: str = "",
        picked_instruments: list[str] | None = None,
        only_these_instruments: bool = False,
        license_filter: str = "free",
        quality: str = "standard",
        export: dict | None = None,
        reference: dict | None = None,
        sources: list[str] | None = None,
    ) -> int:
        from . import libraries

        if license_filter not in libraries.FILTERS:
            raise ValueError(f"Unknown license choice '{license_filter}' (free, credit or any)")
        if quality not in ("standard", "realistic"):
            raise ValueError(f"Unknown sound quality '{quality}' (standard or realistic)")
        export = _checked_export(export or {})
        if not genres:
            raise ValueError("Pick at least one genre")
        unknown = [genre for genre in genres if genre not in genre_catalog()]
        if unknown:
            raise ValueError(f"Unknown genres: {', '.join(unknown)}")
        picked_instruments = list(dict.fromkeys(picked_instruments or []))
        sources = [source for source in dict.fromkeys(sources or []) if source != "all"]
        # Picked instruments are checked against the licence and sources only: on a Realistic track the listener may
        # still pick a sound that isn't real (New track asked them to confirm), and the producer leaves it out or
        # replaces it with the closest real one.
        catalog = instruments.catalog(self.settings, license_filter, None, sources)
        unknown_instruments = [identifier for identifier in picked_instruments if identifier not in catalog]
        if unknown_instruments:
            raise ValueError(f"Unknown instruments, or not allowed by the license you picked: {', '.join(unknown_instruments)}")
        only_these_instruments = bool(only_these_instruments and picked_instruments)
        inspiration = (inspiration or "").strip()
        low, high = sorted((float(minimum_minutes), float(maximum_minutes)))
        length_seconds = float(round(random.Random(seed).uniform(low * 60, high * 60)))
        track_id = self.database.create_track(genres, vibe, length_seconds)
        # Everything the listener asked for, so "Use as template" can fill New track with it later.
        self.database.update_track(
            track_id,
            request={
                "minimum_minutes": low, "maximum_minutes": high, "genres": genres, "vibe": vibe, "inspiration": inspiration,
                "instruments": picked_instruments, "only_these_instruments": only_these_instruments,
                "license": license_filter, "quality": quality, "export": export, "reference": reference or {}, "sources": sources,
            },
        )
        self.database.create_version(track_id, 1, "First produce")
        self.state = ProductionState(
            track_id, 1, length_seconds, genres, vibe,
            inspiration=inspiration, instruments=picked_instruments, only_these_instruments=only_these_instruments,
            license_filter=license_filter, quality=quality, export=export, reference=reference or {}, sources=sources,
        )
        self.events.emit(
            "track_started", track_id=track_id, length_seconds=length_seconds, genres=genres, vibe=vibe, version=1
        )
        opening = (
            "## New track\n"
            f"- Exact length: {format_duration(length_seconds)} ({length_seconds:.0f} seconds), picked from {low:g}-{high:g} minutes\n"
            f"- Genres offered by the listener: {', '.join(genres)} (the Concept agent picks one)\n"
            f"- Listener's vibe: {vibe or '(none: surprise them)'}\n"
            f"- Inspired by: {inspiration or '(nothing named)'}\n"
            + (f"- Reference track: {reference['file']} (about {reference['tempo_bpm']:g} BPM, {reference['key']}); the Concept agent and the Mixer get its measurements\n" if reference else "")
            + f"- Listener's instruments: {self._instrument_request_text()}\n"
            f"- Sounds allowed: {self._license_text()}\n"
            f"- Critic → Fixer rounds per section before the listener is asked: {self.settings.get('critic_fixer_rounds', 10)}\n"
        )
        return self._run(opening)

    def _license_text(self) -> str:
        return {
            "free": "only sounds the listener can sell music with, with no credit needed (the catalog shows only those)",
            "credit": "free sounds plus libraries that need a credit (the catalog shows only those)",
            "any": "every installed sound",
        }[self.state.license_filter]

    @staticmethod
    def _is_drum_part(instrument) -> bool:
        if instrument is None:
            return False
        return instrument.kind == "drums" or (instrument.kind == "sfz" and instrument.drums) or instruments.family(instrument) in ("Drum kits", "Percussion")

    def _unreal_picks(self) -> list[str]:
        """Picked instruments a Realistic track can't use (not real); New track warned the listener, who chose to go on."""
        from .render import instruments

        if self.state.quality != "realistic" or not self.state.instruments:
            return []
        usable = instruments.catalog(self.settings, self.state.license_filter, "realistic", self.state.sources)
        return [identifier for identifier in self.state.instruments if identifier not in usable]

    def _instrument_request_text(self) -> str:
        state = self.state
        if not state.instruments:
            return "(none picked: choose every instrument)"
        unreal = self._unreal_picks()
        usable = [identifier for identifier in state.instruments if identifier not in unreal]
        swap = (f" The listener also picked {', '.join(unreal)}, which this Realistic track can't use (not a real instrument): "
                "use the closest real instrument from the catalog for each instead, or leave it out if nothing fits.") if unreal else ""
        if not usable:
            return f"(none usable).{swap}"
        names = ", ".join(usable)
        if state.only_these_instruments:
            return f"{names}. Use ONLY these instruments, every one of them, and no others.{swap}"
        return f"{names}. Use every one of these; add other instruments only where the track needs them.{swap}"

    def revise(self, track_id: int, scope: str, feedback: str) -> int:
        track = self.database.get_track(track_id)
        if not track:
            raise ValueError(f"No track {track_id}")
        previous = int(track["current_version"])
        version = previous + 1
        concept = json.loads(track["concept"])
        previous_sections = self.database.list_sections(track_id, previous)
        sections = [self._section_from_row(row) for row in previous_sections]
        notes_by_section = self.database.latest_notes(track_id, previous)
        self.database.create_version(track_id, version, f"{scope}: {feedback}")
        self.database.replace_sections(track_id, version, sections)
        for section_name, parts in notes_by_section.items():
            for part, text in parts.items():
                self.database.save_notes(track_id, version, section_name, part, text, "copied")
        request = json.loads(track["request"]) if track["request"] else {}
        state = ProductionState(
            track_id, version, float(track["length_seconds"]), json.loads(track["genres_offered"]), track["vibe"] or "",
            inspiration=request.get("inspiration", ""), instruments=request.get("instruments", []),
            only_these_instruments=bool(request.get("only_these_instruments")),
            license_filter=request.get("license", "any"), quality=request.get("quality", "standard"), export=request.get("export") or {},
            reference=request.get("reference") or {}, sources=request.get("sources") or [],
        )
        state.concept = concept
        state.beat_budget = sum(timing.section_beats(section, concept) for section in sections)
        state.bar_budget = sum(section["bars"] for section in sections)
        state.exact_tempo = state.beat_budget * 60.0 / state.length_seconds
        state.sections = sections
        state.notes = notes_by_section
        for section in sections:
            state.status[section["name"]] = "accepted"
            self.database.update_section(track_id, version, section["name"], status="accepted")
        self.state = state
        self.database.update_track(track_id, status="producing", current_version=version)
        self.events.emit("track_started", track_id=track_id, length_seconds=state.length_seconds, version=version, revision=True)
        opening = (
            "## Revision requested by the listener\n"
            f"- Scope: {scope}\n- Feedback: {feedback}\n"
            f"- This becomes version {version}. Every section is currently accepted from version {previous}.\n"
            "Call revise first, then arrange/critique/fix only the sections it names, then finish."
        )
        return self._run(opening)

    def _load_state(self, track: dict) -> ProductionState:
        """A track's production state from the database: concept, structure, notes, each section's status, review
        rounds and open points, and the newest Fixer generation (for Resume and Render again)."""
        track_id = int(track["id"])
        version = int(track["current_version"])
        request = json.loads(track["request"]) if track["request"] else {}
        state = ProductionState(
            track_id, version, float(track["length_seconds"]), json.loads(track["genres_offered"] or "[]"), track["vibe"] or "",
            inspiration=request.get("inspiration", ""), instruments=request.get("instruments", []),
            only_these_instruments=bool(request.get("only_these_instruments")),
            license_filter=request.get("license", "any"), quality=request.get("quality", "standard"), export=request.get("export") or {},
            reference=request.get("reference") or {}, sources=request.get("sources") or [],
        )
        if track["concept"]:
            state.concept = json.loads(track["concept"])
            state.bar_budget, state.exact_tempo = timing.budget(state.length_seconds, float(state.concept["tempo"]), state.concept.get("meter"))
            state.beat_budget = state.bar_budget * timing.beats_per_bar(state.concept.get("meter"))
        rows = self.database.list_sections(track_id, version)
        state.sections = [self._section_from_row(row) for row in rows]
        state.notes = self.database.latest_notes(track_id, version)
        for row in rows:
            name = row["name"]
            state.status[name] = row["status"] or ("repeat" if timing.copied_from(self._section_from_row(row)) else "waiting")
            state.rounds[name] = int(row["critic_rounds"] or 0)
            state.open_issues[name] = self.database.open_issues(track_id, version, name)
            state.summaries[name] = row["description"] or ""
        # Each Fixer generation has its own session (section:<name>#<n>); carry on in the newest one.
        for session in self.database.query("SELECT scope FROM agent_sessions WHERE track_id = ? AND agent = 'fixer'", (track_id,)):
            scope = session["scope"]
            if scope.startswith("section:") and "#" in scope:
                name, generation = scope[len("section:"):].rsplit("#", 1)
                if generation.isdigit():
                    state.fixer_generation[name] = max(state.fixer_generation.get(name, 1), int(generation))
        return state

    def resume(self, track_id: int) -> int:
        """Continues a stopped or failed track from what the database kept: the concept, the structure, each section's
        notes, status, review rounds and the Critic's open points. Every agent goes on in its own earlier session,
        so it remembers what it already did; accepted sections stay accepted."""
        track = self.database.get_track(track_id)
        if not track:
            raise ValueError(f"No track {track_id}")
        if track["status"] not in RESUMABLE_STATUSES:
            raise ValueError(f"'{track['title'] or 'This track'}' is {track['status']}; only a stopped or failed track can be resumed")
        state = self._load_state(track)
        version = state.version
        if version > 1:
            state.revision_instructions = self._saved_revision_instructions(track_id, state)
        self.state = state
        previous_status = track["status"]
        self.database.update_track(track_id, status="producing")
        self.events.emit("track_started", track_id=track_id, length_seconds=state.length_seconds, version=version, resumed=True)
        for section in state.sections:
            self._publish_section(section["name"])
        settled = [name for name, status in state.status.items() if status == "accepted"]
        opening = (
            "## Resuming this track\n"
            f"- It stopped before it was finished (it was {previous_status}). The listener asked to resume it.\n"
            f"- Everything saved so far is in the state card below; accepted sections stay accepted ({', '.join(settled) or 'none yet'}).\n"
            "- You and every agent continue in your earlier sessions. Pick up from where it stopped.\n"
            + (f"- This is version {version}, a revision: {self.database.list_versions(track_id)[0]['change_note']}\n" if version > 1 else "")
        )
        return self._run(opening)

    def render_again(self, track_id: int) -> int:
        """Plays and mixes a finished track's current version again from its saved notes, with today's engine and
        sounds (and the Mixer's rounds): the files are replaced, the notes stay exactly as they were."""
        track = self.database.get_track(track_id)
        if not track:
            raise ValueError(f"No track {track_id}")
        if track["status"] != "finished":
            raise ValueError(f"'{track['title'] or 'This track'}' isn't finished ({track['status']}); Resume it instead")
        state = self._load_state(track)
        if not state.concept or not state.sections:
            raise ValueError("This track has no saved notes to play again")
        version_row = next((row for row in self.database.list_versions(track_id) if int(row["number"]) == state.version), {})
        state.render_number = max([int(item["render"]) for item in render_history(version_row)] or [1]) + 1
        self.state = state
        self.events.emit("track_started", track_id=track_id, length_seconds=state.length_seconds, version=state.version, rendered_again=True)
        for section in state.sections:
            self._publish_section(section["name"])
        try:
            self._render()
        except StopRequested:
            self.database.update_track(track_id, status="finished")  # the earlier files are still there
            self.events.emit("track_stopped", track_id=track_id)
        except Exception as error:  # reported to the app, then re-raised for the log
            self.database.update_track(track_id, status="finished")
            self.events.emit("track_failed", track_id=track_id, error=f"{type(error).__name__}: {error}", detail=traceback.format_exc())
            raise
        return track_id

    def _saved_revision_instructions(self, track_id: int, state: ProductionState) -> dict[str, str]:
        """The Reviser's last per-section instructions, read back from its saved reply."""
        from .agents.backend import extract_json_object

        row = self.database.query_one(
            "SELECT reply FROM agent_messages WHERE track_id = ? AND agent = 'reviser' AND is_error = 0 ORDER BY id DESC LIMIT 1", (track_id,)
        )
        data = extract_json_object(row["reply"]) if row and row["reply"] else None
        if not data:
            return {}
        instructions = data.get("instructions") or {}
        return {
            name: str(instructions.get(name, ""))
            for name in data.get("sections", [])
            if state.section(name) and not timing.copied_from(state.section(name)) and state.status.get(name) != "accepted"
        }

    def decide(self, choice: str, guidance: str = "") -> None:
        """The listener's answer when a section reached the round limit."""
        if choice not in {"accept", "guide", "regenerate"}:
            raise ValueError("choice must be accept, guide or regenerate")
        self.decision = Decision(choice, guidance)
        self.decision_ready.set()

    def stop(self) -> None:
        self.runner.stop_flag.set()
        self.decision_ready.set()

    # ================= the steering loop =================
    def _run(self, opening: str) -> int:
        state = self.state
        assert state is not None
        last_result = "Production starts."
        try:
            while True:
                message = (
                    (opening + "\n\n" if opening else "")
                    + f"## Last result\n{last_result}\n\n## State card\n{self._state_card()}\n\nYour next action?"
                )
                opening = ""
                reply = self.runner.ask(state.track_id, "producer", "track", message, label="Producer")
                action = reply.data or {}
                outcome = self._execute(action)
                if outcome == "finished":
                    break
                last_result = outcome
            self._perform()
            self._render(listen=True)
            return state.track_id
        except StopRequested:
            self.database.update_track(state.track_id, status="stopped")
            self.events.emit("track_stopped", track_id=state.track_id)
            return state.track_id
        except AgentFormatError as error:
            self.database.update_track(state.track_id, status="failed")
            self.events.emit("track_failed", track_id=state.track_id, error=str(error), detail=traceback.format_exc())
            raise
        except FluidSynthMissing as error:
            self.database.update_track(state.track_id, status="failed")
            self.events.emit("track_failed", track_id=state.track_id, error=str(error), detail=(f"To fix it: {error.command}\n\n" if error.command else "") + traceback.format_exc())
            raise
        except Exception as error:  # reported to the app with the full error text, then re-raised for the log
            self.database.update_track(state.track_id, status="failed")
            self.events.emit("track_failed", track_id=state.track_id, error=f"{type(error).__name__}: {error}", detail=traceback.format_exc())
            raise

    def _execute(self, action: dict) -> str:
        name = str(action.get("action", "")).strip().lower()
        section = action.get("section") or None
        brief = str(action.get("message") or "")
        reason = str(action.get("reason") or "")
        self.events.emit("log", track_id=self.state.track_id, text=f"Producer → {name}{' ' + section if section else ''}: {reason}")
        if name not in ACTIONS:
            return f"'{name}' is not an action. Use one of: {', '.join(sorted(ACTIONS))}."
        handler = getattr(self, f"_action_{name}")
        if name in {"arrange", "critique", "fix", "accept"}:
            return handler(section, brief)
        return handler(brief)

    # ================= actions =================
    def _reference_text(self) -> str:
        from .render import reference

        return (
            "## Reference track the listener gave (measured by Tidewell)\n"
            "Aim for its feel: take its tempo (or half or double), its key or a close one, how busy it is, how bright or "
            "dark, wide and dynamic it sounds. Never copy its melodies or chords: the track must be original.\n\n"
            + reference.describe(self.state.reference)
        )

    def _action_concept(self, brief: str) -> str:
        state = self.state
        digests_mode = self.settings.get("past_tracks_read", "all")
        if digests_mode == "none":
            digests = []
        elif digests_mode == "same_genre":
            digests = [
                line
                for genre in state.genres_offered
                for line in self.database.past_track_digests(state.track_id, genre=genre)
            ]
        else:
            digests = self.database.past_track_digests(state.track_id)
        cards = "\n\n".join(genre_card(genre) for genre in state.genres_offered)
        message = (
            f"## Producer's brief\n{brief}\n\n## Genre cards\n{cards}\n\n"
            f"## Track facts\n- Exact length: {format_duration(state.length_seconds)} ({state.length_seconds:.0f} s)\n"
            f"- Bar budget = round(seconds × tempo ÷ 60 ÷ beats per bar), counting quarter-note beats (4/4 = 4, 3/4 and 6/8 = 3, 7/8 = 3.5); the engine nudges the tempo slightly so the bars fill the length exactly.\n"
            f"- Listener's vibe: {state.vibe or '(none)'}\n"
            f"- Inspired by: {state.inspiration or '(nothing named)'}"
            + (" (capture its feel: energy, instrumentation, production and arc; never reuse its melodies, riffs, chord progressions or lyrics' ideas, the track must be original)" if state.inspiration else "")
            + "\n"
            f"- Listener's instruments: {self._instrument_request_text()}\n\n"
            + (self._reference_text() + "\n\n" if state.reference else "")
            + f"## Instrument catalog (only these sounds are allowed for this track)\n{instruments.catalog_text(self.settings, state.license_filter, state.quality, state.sources)}\n\n"
            + (f"## Real room recordings for room.space\n{rooms.catalog_text()}\n\n" if rooms.catalog_text() else "")
            + "## Past tracks (one line each; make this one different)\n"
            + ("\n".join(f"- {line}" for line in digests) if digests else "- (none yet)")
        )
        reply = self.runner.ask(state.track_id, "concept", "track", message, label="Concept")
        concept = reply.data
        problems = self._check_concept(concept)
        _fit_room(concept)
        if problems:
            return "Concept has problems to fix: " + "; ".join(problems)
        state.concept = concept
        tempo = float(concept["tempo"])
        concept.setdefault("meter", timing.DEFAULT_METER)
        state.bar_budget, state.exact_tempo = timing.budget(state.length_seconds, tempo, concept["meter"])
        state.beat_budget = state.bar_budget * timing.beats_per_bar(concept["meter"])
        self.database.update_track(
            state.track_id,
            title=concept["title"],
            genre=concept["genre"],
            key_name=concept["key"],
            tempo=state.exact_tempo,
            concept=concept,
            digest=concept.get("digest", ""),
        )
        part_list = ", ".join(f"{part['name']}={part['instrument']}" for part in concept["parts"])
        return (
            f"Concept accepted mechanically: '{concept['title']}' ({concept['genre']}, {concept['key']}, {concept['meter']}, {tempo:g} BPM). "
            f"Parts: {part_list}. Bar budget: {state.bar_budget} bars of {concept['meter']} ({state.beat_budget:g} beats); tempo set to {state.exact_tempo:.3f} BPM "
            f"so the track lasts exactly {format_duration(state.length_seconds)}."
        )

    def _check_concept(self, concept: dict | None) -> list[str]:
        problems = []
        if not isinstance(concept, dict):
            return ["no concept"]
        catalog = instruments.catalog(self.settings, self.state.license_filter, self.state.quality, self.state.sources)
        if concept.get("genre") not in self.state.genres_offered:
            problems.append(f"genre '{concept.get('genre')}' was not offered ({', '.join(self.state.genres_offered)})")
        try:
            tempo = float(concept.get("tempo"))
            low, high = timing.TEMPO_RANGE
            if not low <= tempo <= high:
                problems.append(f"tempo must be {low:g}-{high:g} BPM")
        except (TypeError, ValueError):
            problems.append("tempo must be a number")
        try:
            timing.parse_meter(concept.get("meter"))
        except ValueError as error:
            problems.append(str(error))
        for field, (low, high) in (("swing", timing.SWING_RANGE), ("humanize", timing.HUMANIZE_RANGE), ("band_drift", (0, 100)), ("rubato", (0, 100)), ("ritardando_bars", timing.RITARDANDO_RANGE)):
            value = concept.get(field)
            if value is not None and (not isinstance(value, (int, float)) or not low <= value <= high):
                problems.append(f"{field} must be a number from {low:g} to {high:g}")
        if concept.get("swing_grid", "8th") not in ("8th", "16th"):
            problems.append("swing_grid must be 8th or 16th")
        names = [part.get("name") for part in concept.get("parts", [])]
        if len(names) != len(set(names)) or not names:
            problems.append("part names must be present and unique")
        used = []
        problems += self._mix_problems(concept)
        for part in concept.get("parts", []):
            problems += self._feel_problems(part)
            if part.get("instrument") not in catalog:
                problems.append(f"part '{part.get('name')}' uses '{part.get('instrument')}', which is not in the catalog (or not allowed by the track's license)")
            used.append(part.get("instrument"))
        genre = concept.get("genre")
        if genre in genre_catalog() and genre_wants_drums(genre_card(genre)) and not listener_wants_no_drums(self.state.vibe, self.state.inspiration):
            if not any(self._is_drum_part(catalog.get(part.get("instrument"))) for part in concept.get("parts", [])) and not self.state.only_these_instruments:
                problems.append(f"{genre} is played with drums (see the genre card's Drums line) but no part is a drum kit or percussion: add one, unless the listener asked for no drums")
        if self.state.instruments:
            unreal = self._unreal_picks()
            missing = [identifier for identifier in self.state.instruments if identifier not in used and identifier not in unreal]
            if missing:
                problems.append(f"the listener picked {', '.join(missing)} but no part uses {'it' if len(missing) == 1 else 'them'}")
            if self.state.only_these_instruments:
                extra = sorted({identifier for identifier in used if identifier not in self.state.instruments})
                if len(extra) > len(unreal):  # each unreal pick may be swapped for one real instrument
                    problems.append(f"the listener asked for only their instruments, but parts use {', '.join(extra)}")
        try:
            notation.parse(concept.get("motif", ""))
        except notation.NotationError as error:
            problems.append(f"motif: {error}")
        return problems

    @staticmethod
    def _mix_problems(concept: dict) -> list[str]:
        """Mix, room and master settings must be numbers in range, and a sidechain must name another part."""
        from .render import mixing

        def check(where: str, values, ranges: dict) -> list[str]:
            found = []
            if values is None:
                return found
            if not isinstance(values, dict):
                return [f"{where} must be an object"]
            for key, value in values.items():
                if key not in ranges:
                    continue
                low, high = ranges[key]
                if not isinstance(value, (int, float)) or isinstance(value, bool) or not low <= value <= high:
                    found.append(f"{where} {key} must be a number from {low:g} to {high:g}")
            return found

        problems = check("room", concept.get("room"), mixing.ROOM_RANGES) + check("master", concept.get("master"), mixing.MASTER_RANGES)
        space = (concept.get("room") or {}).get("space") if isinstance(concept.get("room"), dict) else None
        if space and rooms.find(space) is None:
            problems.append(f"room space \"{space}\" is not one of the real room recordings listed in your brief (leave it empty for the algorithmic room)")
        names = {part.get("name") for part in concept.get("parts", [])}
        for part in concept.get("parts", []):
            mix = part.get("mix")
            where = f"part '{part.get('name')}' mix"
            problems += check(where, mix, mixing.RANGES)
            if isinstance(mix, dict):
                problems += check(f"{where} eq", mix.get("eq"), mixing.EQ_RANGES)
                sidechain = mix.get("sidechain")
                if sidechain is not None:
                    if not isinstance(sidechain, dict) or sidechain.get("from") not in names - {part.get("name")}:
                        problems.append(f"{where} sidechain must name another part in 'from'")
                    else:
                        problems += check(f"{where} sidechain", sidechain, {"depth_db": mixing.SIDECHAIN_DEPTH_RANGE})
            problems += _guitar_problems(part)
        return problems

    @staticmethod
    def _feel_problems(part: dict) -> list[str]:
        """A part's feel and pocket must be numbers in range, so the engine plays what the agent meant."""
        problems = []
        name = part.get("name")
        feel = part.get("feel")
        if feel is not None:
            if not isinstance(feel, dict):
                return [f"part '{name}': feel must be an object"]
            for field, (low, high) in (("behind_ms", timing.FEEL_BEHIND_RANGE), ("looseness", (0, 100)), ("chord_spread_ms", timing.CHORD_SPREAD_RANGE)):
                value = feel.get(field)
                if value is not None and (not isinstance(value, (int, float)) or not low <= value <= high):
                    problems.append(f"part '{name}': feel {field} must be a number from {low:g} to {high:g}")
        pocket = part.get("pocket")
        if pocket is not None:
            if not isinstance(pocket, dict):
                return problems + [f"part '{name}': pocket must be an object"]
            for piece, value in pocket.items():
                if piece not in timing.DRUM_PIECES and piece != "percussion":
                    problems.append(f"part '{name}': pocket piece '{piece}' is not one of {', '.join([*timing.DRUM_PIECES, 'percussion'])}")
                elif not isinstance(value, (int, float)) or not timing.POCKET_RANGE[0] <= value <= timing.POCKET_RANGE[1]:
                    problems.append(f"part '{name}': pocket {piece} must be {timing.POCKET_RANGE[0]:g} to {timing.POCKET_RANGE[1]:g} ms")
        return problems

    def _action_structure(self, brief: str) -> str:
        state = self.state
        if not state.concept:
            return "No concept yet: call concept first."
        message = (
            f"## Producer's brief\n{brief}\n\n## Concept card\n{self._concept_card()}\n\n"
            f"## Budget\n- Exact length: {format_duration(state.length_seconds)}\n- Tempo: {state.exact_tempo:.3f} BPM\n"
            f"- Meter: {state.concept.get('meter', timing.DEFAULT_METER)} (a section may set its own \"meter\" and \"key\")\n"
            f"- Bar budget: {state.bar_budget} bars of {state.concept.get('meter', timing.DEFAULT_METER)} = {state.beat_budget:g} quarter-note beats. "
            "The sections must add up to exactly this many beats; a section in another meter counts its own bars × its beats per bar."
        )
        reply = self.runner.ask(state.track_id, "structure", "track", message, label="Structure")
        sections = reply.data.get("sections") if reply.data else None
        problems = self._check_structure(sections)
        if problems:
            return "Structure has problems to fix: " + "; ".join(problems)
        state.sections = sections
        state.notes = {}
        state.status = {section["name"]: ("repeat" if timing.copied_from(section) else "waiting") for section in sections}
        state.rounds = {section["name"]: 0 for section in sections}
        self.database.replace_sections(state.track_id, state.version, sections)
        for section in sections:
            self._publish_section(section["name"])
        listing = ", ".join(
            f"{section['name']} {section['bars']}" + (f" in {section['meter']}" if section.get("meter") else "") + (f" in {section['key']}" if section.get("key") else "") + (f"(={section['repeat_of']})" if timing.copied_from(section) else f"(~{section['repeat_of']}, rewritten)" if section.get("repeat_of") else "")
            for section in sections
        )
        return f"Structure accepted mechanically: {len(sections)} sections, {state.beat_budget:g} beats: {listing}."

    def _check_structure(self, sections) -> list[str]:
        if not isinstance(sections, list) or not sections:
            return ["no sections"]
        problems = []
        part_names = {part["name"] for part in self.state.concept["parts"]}
        seen: dict[str, dict] = {}
        total = 0.0
        for section in sections:
            name = section.get("name")
            if not name or name in seen:
                problems.append(f"section name '{name}' is missing or repeated")
                continue
            bars = section.get("bars")
            if not isinstance(bars, int) or bars <= 0:
                problems.append(f"{name}: bars must be a positive whole number")
                bars = 0
            if section.get("meter") is not None:
                try:
                    timing.parse_meter(section.get("meter"))
                except ValueError as error:
                    problems.append(f"{name}: {error}")
                    section = {**section, "meter": None}
            if bars:
                total += bars * timing.beats_per_bar(timing.section_meter(section, self.state.concept))
            unknown = [part for part in section.get("parts", []) if part not in part_names]
            if unknown:
                problems.append(f"{name}: unknown parts {unknown}")
            if not section.get("parts"):
                problems.append(f"{name}: no parts")
            source_name = section.get("repeat_of")
            if source_name:
                source = seen.get(source_name)
                if not source or source.get("repeat_of"):
                    problems.append(f"{name}: repeat_of must name an earlier unique section")
                else:
                    if source.get("bars") != bars:
                        problems.append(f"{name}: a repeat must have the same bars as {source_name}")
                    if timing.section_meter(section, self.state.concept) != timing.section_meter(source, self.state.concept):
                        problems.append(f"{name}: a repeat must keep the meter of {source_name}")
                    extra = set(section.get("parts", [])) - set(source.get("parts", []))
                    if extra:
                        problems.append(f"{name}: parts {sorted(extra)} do not play in {source_name}")
            seen[name] = section
        if abs(total - self.state.beat_budget) > 1e-6:
            problems.append(f"sections add up to {total:g} beats, the budget is {self.state.beat_budget:g} beats ({self.state.bar_budget} bars of {self.state.concept.get('meter', timing.DEFAULT_METER)})")
        return problems

    def _unique_section_or_problem(self, name: str | None) -> tuple[dict | None, str]:
        if not self.state.sections:
            return None, "No structure yet: call structure first."
        section = self.state.section(name or "")
        if not section:
            return None, f"There is no section '{name}'. Sections: {', '.join(s['name'] for s in self.state.sections)}."
        if timing.copied_from(section):
            return None, f"{name} is a repeat of {section['repeat_of']}; it is copied by the engine, never written."
        return section, ""

    def _action_arrange(self, name: str | None, brief: str) -> str:
        state = self.state
        section, problem = self._unique_section_or_problem(name)
        if problem:
            return problem
        current = state.notes.get(section["name"])
        revision = state.revision_instructions.get(section["name"], "")
        source_notes = state.notes.get(section["repeat_of"]) if section.get("repeat_of") else None
        if section.get("repeat_of") and not source_notes:
            return f"{section['name']} is a variation of {section['repeat_of']}: write {section['repeat_of']} first."
        message = (
            f"## Producer's brief\n{brief}\n\n## Concept card\n{self._concept_card()}\n\n"
            f"## Section to write\n{self._section_row(section)}\n\n## Main motif\n{state.concept['motif']}\n\n"
            f"## Neighbouring sections\n{self._neighbours(section['name'])}"
        )
        if source_notes:
            note = ((section.get("variation") or {}).get("note") or "").strip()
            message += (
                f"\n\n## This section comes back: a variation of {section['repeat_of']}\n"
                "Keep its material, motif and chords, so the listener recognises it, and play it the way a band plays "
                "a part the second time: a new fill, a few notes changed or left out, different accents and dynamics, "
                "a different last bar into what follows." + (f" The Structure's note: {note}" if note else "")
                + f"\n\n### {section['repeat_of']}'s notes\n" + self._notes_block(source_notes)
            )
        if current:
            message += "\n\n## Current notes of this section\n" + self._notes_block(current)
        if revision:
            message += f"\n\n## What the listener's revision needs here\n{revision}"
        reply = self.runner.ask(state.track_id, "arranger", "track", message, label=f"Arranger · {section['name']}")
        written = reply.data.get("parts") or {}
        problems = self._store_parts(section, written, "arranger", require_all=True)
        state.summaries[section["name"]] = reply.data.get("summary", "")
        state.status[section["name"]] = "arranged" if not problems else "needs notes"
        self._publish_section(section["name"])
        if problems:
            return f"Arranger wrote {section['name']} but: " + "; ".join(problems)
        return f"Arranger wrote {section['name']}: {reply.data.get('summary', '')}"

    def _action_critique(self, name: str | None, brief: str) -> str:
        state = self.state
        section, problem = self._unique_section_or_problem(name)
        if problem:
            return problem
        current = state.notes.get(section["name"])
        if not current:
            return f"{section['name']} has no notes yet: arrange it first."
        review_round = state.rounds.get(section["name"], 0) + 1
        verdict, issues, summary = self._critique(section, brief, review_round)
        if verdict == "accept":
            return f"Critic accepts {section['name']} (review {review_round}): {summary}"
        listed = "; ".join(f"#{issue.get('id')} {issue.get('part')} bars {issue.get('bars')}: {issue.get('problem')}" for issue in issues)
        return f"Critic has {len(issues)} issue(s) on {section['name']} (review {review_round}): {listed}"

    def _critique(self, section: dict, brief: str, review_round: int) -> tuple[str, list, str]:
        state = self.state
        message = (
            f"## Producer's brief\n{brief}\n\n## Concept card\n{self._concept_card()}\n\n"
            f"## Section under review (review {review_round})\n{self._section_row(section)}\n\n"
            f"## Its notes\n{self._notes_block(state.notes[section['name']])}\n\n"
            f"## Neighbouring sections\n{self._neighbours(section['name'])}"
        )
        reply = self.runner.ask(state.track_id, "critic", "track", message, label=f"Critic · {section['name']}")
        verdict = str(reply.data.get("verdict", "")).lower()
        issues = reply.data.get("issues") or []
        verdict = "accept" if verdict == "accept" else "revise"
        if verdict == "revise" and not issues:
            verdict = "accept"
        self.database.save_critic_review(state.track_id, state.version, section["name"], review_round, verdict, issues)
        state.open_issues[section["name"]] = [] if verdict == "accept" else issues
        state.status[section["name"]] = "critic accepts" if verdict == "accept" else "issues"
        self._publish_section(section["name"])
        return verdict, issues, reply.data.get("summary", "")

    def _action_fix(self, name: str | None, brief: str) -> str:
        state = self.state
        section, problem = self._unique_section_or_problem(name)
        if problem:
            return problem
        issues = state.open_issues.get(section["name"]) or []
        if not issues:
            return f"{section['name']} has no open Critic issues to fix."
        limit = int(self.settings.get("critic_fixer_rounds", 10))
        if state.rounds.get(section["name"], 0) >= limit:
            return self._ask_listener(section)
        state.rounds[section["name"]] = state.rounds.get(section["name"], 0) + 1
        summary, problems = self._fix(section, brief, issues, source="Critic")
        self._publish_section(section["name"])
        if problems:
            return f"Fixer round {state.rounds[section['name']]} on {section['name']} but: " + "; ".join(problems)
        return f"Fixer round {state.rounds[section['name']]}/{limit} on {section['name']}: {summary}. Ask the Critic to review it again."

    def _fix(self, section: dict, brief: str, issues: list, source: str) -> tuple[str, list[str]]:
        state = self.state
        generation = state.fixer_generation.get(section["name"], 1)
        scope = f"section:{section['name']}#{generation}"
        issue_lines = "\n".join(
            f"- #{issue.get('id')} {issue.get('part')} bars {issue.get('bars')}: {issue.get('problem')} → {issue.get('suggestion')}"
            for issue in issues
        )
        message = (
            f"## Producer's brief\n{brief}\n\n## Section\n{self._section_row(section)}\n\n"
            f"## Open issues ({source})\n{issue_lines}\n\n## Current notes\n{self._notes_block(state.notes[section['name']])}"
        )
        reply = self.runner.ask(state.track_id, "fixer", scope, message, label=f"Fixer · {section['name']}")
        problems = self._store_parts(section, reply.data.get("parts") or {}, "fixer", require_all=False)
        state.status[section["name"]] = "fixed, awaiting review"
        state.summaries[section["name"]] = reply.data.get("summary", state.summaries.get(section["name"], ""))
        return reply.data.get("summary", ""), problems

    def _action_accept(self, name: str | None, brief: str) -> str:
        state = self.state
        section, problem = self._unique_section_or_problem(name)
        if problem:
            return problem
        if not state.notes.get(section["name"]):
            return f"{section['name']} has no notes yet."
        open_count = len(state.open_issues.get(section["name"]) or [])
        state.status[section["name"]] = "accepted"
        state.revision_instructions.pop(section["name"], None)
        self._publish_section(section["name"])
        extra = f" with {open_count} open issue(s) (Producer's call)" if open_count else ""
        return f"{section['name']} accepted{extra}."

    def _action_revise(self, brief: str) -> str:
        state = self.state
        track = self.database.get_track(state.track_id)
        latest = self.database.list_versions(state.track_id)[0]
        section_map = "\n".join(
            f"- {section['name']} ({section['bars']} bars, {section.get('energy', '')})"
            + (f" = repeat of {section['repeat_of']}" if timing.copied_from(section) else f" = a rewritten variation of {section['repeat_of']}" if section.get("repeat_of") else "")
            + f": {state.summaries.get(section['name']) or section.get('description', '')}"
            for section in state.sections
        )
        message = (
            f"## Producer's brief\n{brief}\n\n## Listener's feedback\n{latest['change_note']}\n\n"
            f"## Concept card\n{self._concept_card()}\n\n## Section map\n{section_map}"
        )
        reply = self.runner.ask(state.track_id, "reviser", "track", message, label="Reviser")
        targets = [name for name in reply.data.get("sections", []) if state.section(name) and not timing.copied_from(state.section(name))]
        instructions = reply.data.get("instructions") or {}
        for name in targets:
            state.revision_instructions[name] = str(instructions.get(name, ""))
            state.status[name] = "to revise"
            self._publish_section(name)
        for part_name, changes in (reply.data.get("mix_changes") or {}).items():
            for part in state.concept["parts"]:
                if part["name"] == part_name and isinstance(changes, dict):
                    part.setdefault("mix", {}).update(changes)
        self.database.update_track(state.track_id, concept=state.concept)
        if track is None:
            return "Track missing."
        return f"Reviser: {reply.data.get('summary', '')}. Sections to change: {', '.join(targets) or 'none (mix only)'}."

    def _action_finish(self, brief: str) -> str:
        state = self.state
        if not state.sections:
            return "No structure yet."
        waiting = [section["name"] for section in state.unique_sections() if state.status.get(section["name"]) != "accepted"]
        if waiting:
            return f"Cannot finish: not accepted yet: {', '.join(waiting)}."
        return "finished"

    # ================= the listener steps in =================
    def _ask_listener(self, section: dict) -> str:
        state = self.state
        while True:
            issues = state.open_issues.get(section["name"]) or []
            state.status[section["name"]] = "needs you"
            self._publish_section(section["name"])
            self.database.update_track(state.track_id, status="needs_you")
            self.events.emit(
                "needs_you",
                track_id=state.track_id,
                section=section["name"],
                rounds=state.rounds.get(section["name"], 0),
                issues=issues,
                title=state.concept.get("title") if state.concept else "",
            )
            self.decision = None
            self.decision_ready.clear()
            self.decision_ready.wait()
            if self.runner.stop_flag.is_set():
                raise StopRequested()
            decision = self.decision
            self.database.update_track(state.track_id, status="producing")
            if decision.choice == "accept":
                state.status[section["name"]] = "accepted"
                self._publish_section(section["name"])
                return f"The listener accepted {section['name']} as it is with {len(issues)} open issue(s)."
            if decision.choice == "regenerate":
                state.fixer_generation[section["name"]] = state.fixer_generation.get(section["name"], 1) + 1
                state.rounds[section["name"]] = 0
                failed = "\n".join(f"- {issue.get('problem')}" for issue in issues)
                brief = (
                    f"Rewrite {section['name']} from scratch. The earlier version kept failing review on:\n{failed}\n"
                    "Avoid these problems; keep the connection to the sections around it."
                )
                state.notes.pop(section["name"], None)
                result = self._action_arrange(section["name"], brief)
                return f"The listener chose to regenerate {section['name']}. {result} Ask the Critic to review it."
            # guide: the listener's words go into the same Fixer session, then the Critic reviews again
            guidance_issue = [{"id": "listener", "part": "any", "bars": "any", "problem": decision.guidance, "suggestion": "follow the listener"}]
            state.rounds[section["name"]] = state.rounds.get(section["name"], 0) + 1
            self._fix(section, "Follow the listener's guidance exactly.", guidance_issue + issues, source="Listener")
            verdict, _, summary = self._critique(section, "The listener guided this fix; check it carefully.", state.rounds[section["name"]] + 1)
            if verdict == "accept":
                state.status[section["name"]] = "accepted"
                self._publish_section(section["name"])
                return f"The listener's guidance fixed {section['name']}; the Critic accepts it ({summary}). It is accepted."
            # Still open: ask the listener again, they keep iterating with the same session.

    # ================= helpers =================
    def _store_parts(self, section: dict, written: dict, author: str, require_all: bool) -> list[str]:
        state = self.state
        problems = []
        expected = section.get("parts", [])
        section_beats = timing.section_beats(section, state.concept)
        missing = [part for part in expected if part not in written] if require_all else []
        if missing:
            problems.append(f"no notes for parts {missing}")
        current = dict(state.notes.get(section["name"], {}))
        for part, text in written.items():
            if part not in expected:
                problems.append(f"part '{part}' does not play in {section['name']}")
                continue
            try:
                events, controls = notation.parse_all(str(text))
            except notation.NotationError as error:
                problems.append(f"{part}: {error}")
                continue
            outside = notation.check_fits(events, section_beats, controls)
            if outside:
                problems.append(f"{part}: " + "; ".join(outside))
                continue
            playing = self._playing_problems(part, events, controls, section)
            if playing:
                problems.append(f"{part}: " + "; ".join(playing))
                continue
            current[part] = str(text)
            self.database.save_notes(state.track_id, state.version, section["name"], part, str(text), author)
        state.notes[section["name"]] = current
        return problems

    def _playing_problems(self, part: str, events: list, controls: list, section: dict | None = None) -> list[str]:
        """What the part's instrument can't play the way it was written: vibrato deeper than its players use, any
        bend, slide or vibrato on an instrument that can't bend (a piano, mallets, drums), and the 0.6.0 rules
        (render/performance.py): no held bends on acoustic guitars, steady pad levels."""
        from .render import performance

        settings = next((item for item in self.state.concept.get("parts", []) if item.get("name") == part), {})
        instrument = instruments.catalog(self.settings).get(settings.get("instrument"))
        if not instrument:
            return []
        limit = instruments.vibrato_limit(instrument)
        name = instruments.short_label(instrument)
        problems = []
        if limit == 0:
            if any(control.kind in ("bend", "vibrato") for control in controls) or any("slide" in event.articulations for event in events):
                problems.append(f"a {name} can't bend, slide or play vibrato: take those lines and slides out")
            return problems
        names = [item["name"] for item in getattr(self.state, "sections", None) or [] if not item.get("repeat_of")]
        fade_allowed = section is None or not names or section.get("name") in (names[0], names[-1])
        problems += performance.rule_problems(instrument, events, controls, fade_allowed)
        for control in controls:
            if control.kind == "vibrato" and control.values[0] > limit:
                problems.append(f"vibrato {control.values[0]:g} cents at beat {control.start:g} is deeper than a {name} player goes (at most {limit} cents; most phrases far less)")
        return problems

    def _publish_section(self, name: str) -> None:
        state = self.state
        section = state.section(name)
        if not section:
            return
        status = state.status.get(name, "waiting")
        rounds = state.rounds.get(name, 0)
        self.database.update_section(state.track_id, state.version, name, status=status, critic_rounds=rounds)
        self.events.emit(
            "section_status",
            track_id=state.track_id,
            section=name,
            bars=section["bars"],
            status=status,
            rounds=rounds,
            limit=int(self.settings.get("critic_fixer_rounds", 10)),
            repeat_of=section.get("repeat_of"),
            description=section.get("description", ""),
        )

    def _concept_card(self) -> str:
        concept = self.state.concept or {}
        parts = "\n".join(
            f"  - {part['name']}: {part['instrument']} — {part.get('role', '')}" for part in concept.get("parts", [])
        )
        return (
            f"- Title: {concept.get('title')}\n- Genre: {concept.get('genre')}\n- Theme: {concept.get('theme')}\n"
            f"- Mood: {concept.get('mood')}\n- Key: {concept.get('key')}\n- Meter: {concept.get('meter', timing.DEFAULT_METER)}\n- Tempo: {self.state.exact_tempo:.3f} BPM\n"
            f"- Feel: {self._feel_text()}\n"
            f"- Lead: {concept.get('lead')}\n- Arc: {concept.get('arc')}\n- Parts:\n{parts}"
        )

    def _feel_text(self) -> str:
        concept = self.state.concept or {}
        swing = concept.get("swing")
        parts = [f"swing {swing:g}% on {concept.get('swing_grid', '8th')} notes (applied by the engine: write straight)" if swing and swing > 50 else "straight"]
        parts.append(f"humanize {concept.get('humanize', 0):g}/100 (applied by the engine: write on the grid)")
        if concept.get("band_drift"):
            parts.append(f"band drift {concept['band_drift']:g}/100")
        if concept.get("rubato"):
            parts.append(f"rubato {concept['rubato']:g}/100 (the tempo breathes over phrases)")
        if concept.get("ritardando_bars"):
            parts.append(f"the last {concept['ritardando_bars']:g} bars slow down into the ending")
        for part in concept.get("parts", []):
            feel = part.get("feel") or {}
            bits = []
            if feel.get("behind_ms"):
                bits.append(f"{abs(feel['behind_ms']):g} ms {'behind' if feel['behind_ms'] > 0 else 'ahead of'} the beat")
            if feel.get("chord_spread_ms"):
                bits.append(f"chords rolled over {feel['chord_spread_ms']:g} ms")
            if part.get("pocket"):
                bits.append("pocket " + ", ".join(f"{piece} {value:+g} ms" for piece, value in part["pocket"].items()))
            if bits:
                parts.append(f"{part['name']}: " + ", ".join(bits))
        return "; ".join(parts) + " (all applied by the engine: write on the grid)"

    def _section_row(self, section: dict) -> str:
        return (
            f"- Name: {section['name']}\n- Bars: {section['bars']} of {timing.section_meter(section, self.state.concept)} (quarter-note beats 0 to {timing.section_beats(section, self.state.concept):g})\n"
            + (f"- Key: {section['key']} (a key change for this section)\n" if section.get("key") else "")
            + f"- Energy: {section.get('energy', '')}\n- Parts: {', '.join(section.get('parts', []))}\n"
            f"- Description: {section.get('description', '')}"
        )

    def _neighbours(self, name: str) -> str:
        sections = self.state.sections
        index = next(position for position, section in enumerate(sections) if section["name"] == name)
        lines = []
        for position in (index - 1, index + 1):
            if 0 <= position < len(sections):
                neighbour = sections[position]
                where = "before" if position < index else "after"
                source = timing.copied_from(neighbour) or neighbour["name"]
                summary = self.state.summaries.get(source) or neighbour.get("description", "")
                lines.append(f"- {where}: {neighbour['name']} ({neighbour['bars']} bars, {neighbour.get('energy', '')}): {summary}")
        return "\n".join(lines) or "- (none)"

    @staticmethod
    def _notes_block(parts: dict[str, str]) -> str:
        return "\n\n".join(f"### {part}\n{text}" for part, text in parts.items())

    def _state_card(self) -> str:
        state = self.state
        if not state.concept:
            return f"- Length: {format_duration(state.length_seconds)}\n- Concept: none yet\n- Structure: none yet"
        lines = [
            f"- Concept: '{state.concept['title']}' — {state.concept['genre']}, {state.concept['key']}, "
            f"{state.exact_tempo:.2f} BPM, lead {state.concept.get('lead')}",
            f"- Length: {format_duration(state.length_seconds)} = {state.bar_budget} bars of {state.concept.get('meter', timing.DEFAULT_METER)}",
        ]
        if not state.sections:
            lines.append("- Structure: none yet")
        else:
            lines.append("- Sections:")
            limit = int(self.settings.get("critic_fixer_rounds", 10))
            for section in state.sections:
                name = section["name"]
                if timing.copied_from(section):
                    lines.append(f"  - {name} ({section['bars']} bars): repeat of {section['repeat_of']}")
                    continue
                issues = state.open_issues.get(name) or []
                lines.append(
                    f"  - {name} ({section['bars']} bars, {section.get('energy', '')}): {state.status.get(name, 'waiting')}, "
                    f"fixer rounds {state.rounds.get(name, 0)}/{limit}, open issues {len(issues)}"
                )
        if state.revision_instructions:
            lines.append("- Revision to apply: " + "; ".join(f"{name}: {text}" for name, text in state.revision_instructions.items()))
        return "\n".join(lines)

    @staticmethod
    def _section_from_row(row: dict) -> dict:
        variation = json.loads(row["variation"] or "{}")
        return {
            "name": row["name"],
            "bars": int(row["bars"]),
            "energy": row["energy"],
            "parts": json.loads(row["parts"] or "[]"),
            "description": row["description"],
            "repeat_of": row["repeat_of"],
            "variation": variation or None,
            "meter": row.get("meter") or None,
            "key": row.get("key_name") or None,
        }

    # ================= render =================
    def _review_mix(self, measurements: dict, mix_round: int):
        """One Mixer round: it reads the measured mix and returns mix changes; the concept is updated and saved.
        Returns the updated concept, None when the Mixer keeps the mix, or False when its changes didn't pass the
        checks (the next round tells it why)."""
        from .render import measure

        state = self.state
        rounds = int(self.settings.get("mixer_rounds", 3))
        settings_now = {
            "parts": {part["name"]: {**(part.get("mix") or {}), **({"guitar": part["guitar"]} if part.get("guitar") else {})} for part in state.concept.get("parts", [])},
            "room": _fit_room(state.concept).get("room") or {},
            "master": state.concept.get("master") or {},
        }
        message = (
            f"## Concept card\n{self._concept_card()}\n\n## Mix settings now\n{json.dumps(settings_now, indent=1)}\n\n"
            + measure.describe(measurements, "The mix as it sounds now")
            + f"\n\n## Round\n{mix_round} of {rounds}" + (" (the last one)" if mix_round == rounds else "")
        )
        if rooms.catalog_text():
            message += f"\n\n## Real room recordings for room.space\n{rooms.catalog_text()}"
        if state.reference.get("measurements"):
            message += "\n\n" + measure.describe(state.reference["measurements"], f"Reference track the listener gave: {state.reference.get('file', '')} (aim for its balance, width and dynamics)")
        if getattr(self, "_mix_problems_last_round", None):
            message += "\n\n## Your last changes were not applied\n" + "\n".join(f"- {problem}" for problem in self._mix_problems_last_round)
        reply = self.runner.ask(state.track_id, "mixer", "track", message, label=f"Mixer · round {mix_round}")
        self._mix_problems_last_round = []
        if str(reply.data.get("verdict", "")).lower() != "adjust" or not reply.data.get("changes"):
            return None
        updated = _merged_mix(state.concept, reply.data.get("changes") or {})
        problems = self._mix_problems(updated)
        if problems:
            self._mix_problems_last_round = problems
            return False  # nothing to mix again this round; the next round tells the Mixer why
        state.concept = updated
        self.database.update_track(state.track_id, concept=state.concept)
        return updated

    def _perform(self) -> None:
        """The Performer step: every unique section is played once by the session players before recording. Tidewell
        measures the written notes first (render/performance.py) and the Performer fixes what a player would; its
        changes pass the same checks as everyone else's, and a part it gets wrong keeps its accepted notes."""
        from .render import performance

        state = self.state
        for section in state.sections:
            if section.get("repeat_of") or not state.notes.get(section["name"]):
                continue
            per_bar = timing.beats_per_bar(timing.section_meter(section, state.concept))
            findings = []
            for part, text in state.notes[section["name"]].items():
                instrument = instruments.catalog(self.settings).get(
                    next((item.get("instrument") for item in state.concept.get("parts", []) if item.get("name") == part), None))
                if not instrument:
                    continue
                try:
                    events, controls = notation.parse_all(str(text))
                except notation.NotationError:
                    continue
                findings += [f"- {part}: {finding}" for finding in performance.performer_findings(instrument, events, controls, per_bar)]
            message = (
                f"## Concept card\n{self._concept_card()}\n\n## Section\n{self._section_row(section)}\n\n"
                f"## Findings (measured in the written notes)\n{chr(10).join(findings) or '- none: read it as the players'}\n\n"
                f"## Current notes\n{self._notes_block(state.notes[section['name']])}"
            )
            reply = self.runner.ask(state.track_id, "performer", "track", message, label=f"Performer · {section['name']}")
            changed = (reply.data or {}).get("parts") or {}
            if changed:
                problems = self._store_parts(section, changed, "performer", require_all=False)
                if problems:
                    self.events.emit("log", track_id=state.track_id, text=f"Performer · {section['name']}: kept the accepted notes for parts it got wrong ({'; '.join(problems)})")
            self.events.emit("log", track_id=state.track_id, text=f"Performer · {section['name']}: {(reply.data or {}).get('summary', '')}")

    def _listen_for_realism(self, findings: list[dict], round_number: int) -> dict | None:
        """The realism check heard problems in the played parts (render/realism.py): each section with findings goes
        to its Fixer, and the new notes are played again. Returns the updated notes, or None to keep them."""
        state = self.state
        if round_number > int(self.settings.get("realism_rounds", 1)) or not findings:
            return None
        changed = False
        for name in dict.fromkeys(finding["section"] for finding in findings):
            section = state.section(name)
            if not section or section.get("repeat_of"):
                continue
            issues = [{"id": index + 1, "part": finding["part"], "bars": finding["bars"], "problem": finding["problem"], "suggestion": finding["suggestion"]}
                      for index, finding in enumerate(item for item in findings if item["section"] == name)]
            before = json.dumps(state.notes.get(name, {}), sort_keys=True)
            self._fix(section, "The realism check heard these problems in the played parts. Fix only these; keep the rest as accepted.", issues, source="Realism check")
            state.status[name] = "accepted"
            self._publish_section(name)
            changed = changed or json.dumps(state.notes.get(name, {}), sort_keys=True) != before
        return state.notes if changed else None

    def _render(self, listen: bool = False) -> None:
        from .render.pipeline import choose_sounds, render_track

        state = self.state
        self.database.update_track(state.track_id, status="rendering")
        _, sounds = choose_sounds(state.concept, self.settings, state.quality, state.license_filter)
        # Which sound each part plays, and which parts stayed standard because no realistic library covers them.
        self.events.emit("render_sounds", track_id=state.track_id, quality=state.quality, sounds=sounds)
        title = (self.database.get_track(state.track_id) or {}).get("title") or state.concept["title"]
        # A version's first render goes in v<n>; Render again keeps the earlier files and writes v<n>-render<m>.
        version_folder = f"v{state.version}" if state.render_number <= 1 else f"v{state.version}-render{state.render_number}"
        folder = save_folder(self.settings) / f"{state.track_id:04d}-{_slug(state.concept['title'])}" / version_folder
        result = render_track(
            concept=state.concept,
            sections=state.sections,
            notes_by_section=state.notes,
            tempo=state.exact_tempo,
            length_seconds=state.length_seconds,
            settings=self.settings,
            output_folder=folder,
            progress=lambda step, fraction, part=0, parts=0: self.events.emit(
                "render_progress", track_id=state.track_id, step=step, fraction=round(fraction, 3), part=part, parts=parts
            ),
            title=title,
            version=state.version,
            quality=state.quality,
            license_filter=state.license_filter,
            export=state.export,
            review_mix=self._review_mix,
            mix_rounds=int(self.settings.get("mixer_rounds", 3)),
            review_parts=self._listen_for_realism if listen else None,
        )
        files = {key: value for key, value in result.items() if key not in ("sounds", "license_tag")}
        version_row = next((row for row in self.database.list_versions(state.track_id) if int(row["number"]) == state.version), {})
        earlier = [item for item in render_history(version_row) if int(item["render"]) != state.render_number] if state.render_number > 1 else []
        renders = earlier + [{"render": state.render_number, "folder": str(folder), "files": files, "sounds": result["sounds"],
                              "license_tag": result["license_tag"], "created_at": utc_timestamp()}]
        self.database.update_version(state.track_id, state.version, folder=str(folder), structure=state.sections, files=files, sounds=result["sounds"],
                                     license_tag=result["license_tag"], renders=renders, current_render=state.render_number)
        self.database.update_track(state.track_id, status="finished", current_version=state.version, license_tag=result["license_tag"])
        self.events.emit("track_finished", track_id=state.track_id, version=state.version, files=files, license_tag=result["license_tag"], sounds=result["sounds"])


def render_history(version_row: dict) -> list[dict]:
    """Every render of a version, oldest first. A version from before 0.4.3 has one: the files in its own columns."""
    if version_row.get("renders"):
        return json.loads(version_row["renders"])
    if not version_row.get("files"):
        return []
    return [{"render": 1, "folder": version_row.get("folder") or "", "files": json.loads(version_row["files"]),
             "sounds": json.loads(version_row["sounds"]) if version_row.get("sounds") else [],
             "license_tag": version_row.get("license_tag") or "free", "created_at": version_row.get("created_at") or ""}]


def _guitar_problems(part: dict) -> list[str]:
    """A part's "guitar" settings: the amp model (classic or cabinet), the recorded cabinet (1-4) and the takes (1 or
    2). Only guitar parts take them; the amp settings only change a guitar played through Tidewell's amp."""
    from .render import synthesis

    guitar = part.get("guitar")
    if guitar is None:
        return []
    where = f"part '{part.get('name')}' guitar"
    from . import libraries

    identifier = part.get("instrument")
    built_in = instruments.catalog({}).get(identifier)
    families = {item.identifier: item.family for library in libraries.LIBRARIES for item in library.instruments}
    known = (instruments.family(built_in) if built_in else families.get(identifier)) == "Guitars"
    if not isinstance(guitar, dict):
        return [f"{where} must be an object"]
    problems = [] if known else [f"{where}: only guitar parts take guitar settings"]
    if guitar.get("amp", "classic") not in synthesis.AMP_MODELS:
        problems.append(f"{where} amp must be one of {', '.join(synthesis.AMP_MODELS)}")
    if guitar.get("cabinet", 1) not in synthesis.CABINETS:
        problems.append(f"{where} cabinet must be 1, 2, 3 or 4")
    if guitar.get("takes", 1) not in (1, 2):
        problems.append(f"{where} takes must be 1 or 2")
    unknown = sorted(set(guitar) - {"amp", "cabinet", "takes"})
    if unknown:
        problems.append(f"{where} has unknown settings: {', '.join(unknown)}")
    return problems


MIX_FIELDS = ("volume_db", "pan", "reverb", "delay", "lowpass_hz", "eq", "compress", "saturation", "width", "sidechain")


def _merged_mix(concept: dict, changes: dict) -> dict:
    """The concept with the Mixer's changes laid over it: only the fields it named change; eq is merged key by key."""
    updated = json.loads(json.dumps(concept))
    by_name = {part["name"]: part for part in updated.get("parts", [])}
    for name, fields in ((changes or {}).get("parts") or {}).items():
        if name not in by_name or not isinstance(fields, dict):
            continue
        mix = by_name[name].setdefault("mix", {})
        for key, value in fields.items():
            if key == "guitar" and isinstance(value, dict):
                by_name[name]["guitar"] = {**(by_name[name].get("guitar") or {}), **value}  # the part is played again
                continue
            if key not in MIX_FIELDS:
                continue
            if key == "eq" and isinstance(value, dict):
                mix.setdefault("eq", {}).update(value)
            elif key == "sidechain" and value in (None, {}, False):
                mix.pop("sidechain", None)
            else:
                mix[key] = value
    for block in ("room", "master"):
        values = (changes or {}).get(block)
        if isinstance(values, dict):
            updated.setdefault(block, {}).update(values)
    return _fit_room(updated)


def _fit_room(concept: dict) -> dict:
    """A real room recording has its own size and length, so its concept keeps no size or decay_seconds (they only
    shape the algorithmic room). Removes them in place when room.space names a recording that's there."""
    room = concept.get("room") if isinstance(concept, dict) else None
    if isinstance(room, dict) and rooms.find(room.get("space")) is not None:
        room.pop("size", None)
        room.pop("decay_seconds", None)
    return concept


def _slug(text: str) -> str:
    cleaned = "".join(character.lower() if character.isalnum() else "-" for character in text)
    while "--" in cleaned:
        cleaned = cleaned.replace("--", "-")
    return cleaned.strip("-") or "track"
