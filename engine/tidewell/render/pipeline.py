"""Render, mix, master and export one track version. Mechanical work only: every musical choice (notes,
instruments, mix levels, reverb, delay, filters) comes from the agents' concept and notes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

import numpy as np

from .. import paths, timing
from . import instruments as instrument_catalog, rooms
from .arrangement import PartTimeline, expand
from .synthesis import render_plugin, render_sfz, render_soundfont, render_texture
from .synths import render_synth

# step (plain words for the app), fraction 0..1, then the part being played and how many parts there are (0 when not playing parts)
ProgressCallback = Callable[[str, float, int, int], None]
# How many bars the player's waveform has; the app scales it to any width.
WAVEFORM_POINTS = 600

FADE_IN_SECONDS = 2.0
FADE_OUT_SECONDS = 6.0
# Every rendered part is calibrated to this loudness before the Concept's volume_db is applied, so the agents'
# mix levels mean the same thing for a soundfont piano, a plugin or a synthesised texture.
REFERENCE_RMS_DB = -20.0
CEILING_DB = -1.0


def _db_to_gain(decibels: float) -> float:
    return float(10.0 ** (decibels / 20.0))


# Textures sit under the music, not beside it: their reference loudness is this far below an instrument's, before
# the Concept's own mix level for the part. Vinyl is the quietest (a record's crackle is heard, not listened to).
TEXTURE_LEVEL_DB = {"vinyl": -22.0, "rain": -12.0, "ocean_waves": -10.0}
TEXTURE_PEAK_ROOM_DB = 24.0


def _calibrate(audio: np.ndarray, offset_db: float = 0.0) -> np.ndarray:
    """Scale a part so its sounding passages sit at the reference loudness (silence is ignored); offset_db moves a
    texture under the instruments."""
    mono = np.abs(audio).mean(axis=1)
    sounding = mono > 1e-4
    if not np.any(sounding):
        return audio
    rms = float(np.sqrt(np.mean(audio[sounding] ** 2)))
    if rms <= 0:
        return audio
    gain = _db_to_gain(REFERENCE_RMS_DB + offset_db) / rms
    if offset_db:
        # a texture's clicks must stay under the music too: its peaks no higher than 24 dB over its reference level
        peak = float(np.max(np.abs(audio))) or 1.0
        gain = min(gain, _db_to_gain(REFERENCE_RMS_DB + offset_db + TEXTURE_PEAK_ROOM_DB) / peak)
    return (audio * gain).astype(np.float32)


def _apply_level_lines(audio: np.ndarray, timeline: PartTimeline, sample_rate: int) -> np.ndarray:
    """The part's level lines (swells, fades, breathing phrases) as a volume curve on its audio."""
    from .expression import level_curve

    curve = level_curve(timeline, audio.shape[0], sample_rate)
    return audio if curve is None else (audio * curve[:, None]).astype(np.float32)


def _apply_gain_segments(audio: np.ndarray, timeline: PartTimeline, sample_rate: int) -> np.ndarray:
    if not timeline.gains:
        return audio
    curve = np.ones(audio.shape[0], dtype=np.float32)
    ramp = int(0.25 * sample_rate)
    for segment in timeline.gains:
        start = max(0, int(segment.start_seconds * sample_rate))
        end = min(audio.shape[0], int(segment.end_seconds * sample_rate))
        curve[start:end] *= _db_to_gain(segment.gain_db)
    # smooth the steps so volume changes never click (a quarter-second moving average; the FFT method gives the
    # same result as a plain convolution but takes well under a second instead of minutes on long tracks)
    from scipy.signal import oaconvolve

    kernel = np.ones(ramp, dtype=np.float32) / ramp
    curve = oaconvolve(curve, kernel, mode="same").astype(np.float32)
    return audio * curve[:, None]


def _master(mixed: np.ndarray, sample_rate: int, target_lufs: float, length_samples: int) -> tuple[np.ndarray, float]:
    import pyloudnorm
    from pedalboard import Limiter, Pedalboard

    glued = mixed[:length_samples].copy()  # the mix bus already did the low cut and the glue
    fade_in = min(int(FADE_IN_SECONDS * sample_rate), length_samples // 4)
    fade_out = min(int(FADE_OUT_SECONDS * sample_rate), length_samples // 3)
    glued[:fade_in] *= np.linspace(0.0, 1.0, fade_in, dtype=np.float32)[:, None]
    glued[length_samples - fade_out :] *= (np.linspace(1.0, 0.0, fade_out, dtype=np.float32) ** 1.5)[:, None]
    meter = pyloudnorm.Meter(sample_rate)
    ceiling = _db_to_gain(CEILING_DB)
    limiter = Pedalboard([Limiter(threshold_db=CEILING_DB - 0.5, release_ms=150.0)])

    def finish(gain: float) -> tuple[np.ndarray, float]:
        """Gain, limiter, then a hard ceiling (the limiter is not brickwall). Returns audio and the gain really applied."""
        limited = limiter((glued * gain).T.copy(), sample_rate).T
        peak = float(np.max(np.abs(limited)))
        if peak > ceiling:
            return limited * (ceiling / peak), gain * ceiling / peak
        return limited, gain

    # Converge on the target loudness with the ceiling applied inside every pass.
    master_gain = 1.0
    output, applied_gain = finish(master_gain)
    for _ in range(8):
        loudness = meter.integrated_loudness(output.astype(np.float64))
        if not np.isfinite(loudness) or abs(target_lufs - loudness) < 0.2:
            break
        master_gain *= _db_to_gain(target_lufs - loudness)
        output, applied_gain = finish(master_gain)
    master_gain = applied_gain
    return output.astype(np.float32), master_gain


def _set_tempo_changes(midi, changes: list[tuple[float, float]]) -> None:
    """Writes a breathing tempo into the MIDI file's tempo track, so a DAW's grid follows the music. pretty_midi keeps
    tempo as a list of (tick, seconds per tick) steps and writes one tempo event per step."""
    resolution = midi.resolution
    scales = []
    tick, previous_seconds, previous_scale = 0, 0.0, None
    for seconds, bpm in changes:
        if previous_scale is not None:
            tick += int(round((seconds - previous_seconds) / previous_scale))
        scale = 60.0 / (bpm * resolution)
        scales.append((tick, scale))
        previous_seconds, previous_scale = seconds, scale
    midi._tick_scales = scales
    midi._update_tick_to_time(tick + resolution * 1024)


def _write_midi(path: Path, concept: dict, timelines: dict[str, PartTimeline], catalog: dict, tempo: float, sections: list[dict] | None = None,
                playing: dict | None = None) -> None:
    """One MIDI track per part, plus time and key signatures. Quarter-tone notes go on a companion track per part
    with a fixed pitch bend, since pitch bend in MIDI bends a whole channel."""
    import pretty_midi

    from .. import timing
    from . import expression
    from .arrangement import section_times

    midi = pretty_midi.PrettyMIDI(initial_tempo=tempo)
    clock = timing.tempo_map(sections or [], tempo, concept, concept.get("title", ""))
    if not clock.plain:
        _set_tempo_changes(midi, clock.changes())
    for times in section_times(sections or [], tempo, concept):
        numerator, denominator = timing.parse_meter(times["meter"])
        if not midi.time_signature_changes or (midi.time_signature_changes[-1].numerator, midi.time_signature_changes[-1].denominator) != (numerator, denominator):
            midi.time_signature_changes.append(pretty_midi.TimeSignature(numerator, denominator, times["start_seconds"]))
    if not midi.time_signature_changes:
        numerator, denominator = timing.parse_meter(concept.get("meter"))
        midi.time_signature_changes.append(pretty_midi.TimeSignature(numerator, denominator, 0.0))
    for part in concept["parts"]:
        instrument = (playing or {}).get(part["name"]) or catalog.get(part["instrument"])  # the sound the part really played
        timeline = timelines.get(part["name"])
        if not instrument or not timeline or instrument.kind == "texture":
            continue
        drums = instrument_catalog.midi_drums(instrument)
        groups: dict[int, list] = {}
        for event in timeline.events:
            if event.pitch is not None:
                groups.setdefault(0 if drums else event.cents, []).append(event)
        for cents in sorted(groups, key=lambda value: (value != 0, value)):
            name = part["name"] if cents == 0 else f"{part['name']} ({'+' if cents > 0 else ''}{cents} cents)"
            # Library, synth and built-in sounds name the General MIDI sound closest to them, and library drum kits
            # go on the drum channel, so a DAW opening the file starts from the right kind of sound.
            track = pretty_midi.Instrument(program=instrument_catalog.midi_program(instrument), is_drum=drums, name=name)
            if instrument.kind == "soundfont" and instrument.bank:
                # Bank select (CC0), so a DAW with a GS soundfont picks the same variation sound.
                track.control_changes.append(pretty_midi.ControlChange(number=0, value=instrument.bank, time=0.0))
            if cents:
                track.pitch_bends.append(pretty_midi.PitchBend(timing.pitch_bend_for_cents(cents), 0.0))
            for event in groups[cents]:
                track.notes.append(pretty_midi.Note(velocity=event.velocity, pitch=event.pitch, start=event.start_seconds, end=event.end_seconds))
            if not drums:
                # expression: sustain pedal (CC64), level lines (CC11) and bends and vibrato on top of the track's tuning
                for seconds, value in expression.pedal_changes(timeline):
                    track.control_changes.append(pretty_midi.ControlChange(number=64, value=value, time=seconds))
                for seconds, value in expression.midi_level_changes(timeline):
                    track.control_changes.append(pretty_midi.ControlChange(number=11, value=value, time=seconds))
                for seconds, bend in expression.pitch_changes(timeline):
                    track.pitch_bends.append(pretty_midi.PitchBend(timing.pitch_bend_for_cents(cents + bend), seconds))
            midi.instruments.append(track)
    midi.write(str(path))


FORBIDDEN_IN_FILE_NAMES = '<>:"/\\|?*'
RESERVED_FILE_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"COM{number}" for number in range(1, 10)), *(f"LPT{number}" for number in range(1, 10))}


def file_stem(title: str, version: int) -> str:
    """The track's name as a file name on every OS: characters Windows forbids become spaces, (v2) and up for revisions."""
    cleaned = "".join(" " if character in FORBIDDEN_IN_FILE_NAMES or ord(character) < 32 else character for character in title)
    cleaned = " ".join(cleaned.split()).strip(" .") or "Track"
    if cleaned.upper() in RESERVED_FILE_NAMES:
        cleaned += " track"
    cleaned = cleaned[:120].rstrip(" .")
    return cleaned if version <= 1 else f"{cleaned} (v{version})"


def sfz_player_for(instrument, settings: dict, sfizz, progress):
    """The sfizz player for an SFZ part: the one found earlier, else the installed one, else fetched now (the first
    realistic sound fetches it; libraries downloaded with an earlier Tidewell came with the sfizz program, not the
    library). A built-in sound whose player can't be had (offline, say) plays its standard sound instead of failing:
    returns (the instrument to play, the sfizz library or None)."""
    from .. import sound_libraries

    sfizz = sfizz or sound_libraries.sfizz_path(settings)
    if sfizz is not None:
        return instrument, sfizz
    try:
        return instrument, sound_libraries.install_sfizz(settings, progress)
    except Exception:
        fallback = instrument_catalog.BUILTIN_FALLBACKS.get(instrument.identifier)
        if not fallback:
            raise
        return instrument_catalog.catalog(settings)[fallback], None


def second_take(timeline: PartTimeline, seed: str) -> PartTimeline:
    """The same part played again by the same player: every note lands a little earlier or later (up to 12 ms) and a
    little softer or harder (up to 6 velocity), as two real takes never match, whatever the part's humanize."""
    import dataclasses
    import zlib

    generator = np.random.default_rng(zlib.crc32(seed.encode("utf-8")))
    events = []
    for event in timeline.events:
        shift = float(generator.uniform(-0.012, 0.012))
        events.append(dataclasses.replace(
            event, start_seconds=max(0.0, event.start_seconds + shift), end_seconds=max(0.0, event.end_seconds + shift),
            velocity=int(min(127, max(1, event.velocity + int(generator.integers(-6, 7))))),
        ))
    return dataclasses.replace(timeline, events=events)


def guitar_takes(part: dict) -> int:
    return 2 if (part.get("guitar") or {}).get("takes") == 2 else 1


def choose_sounds(concept: dict, settings: dict, quality: str, license_filter: str | None) -> tuple[dict, list[dict]]:
    """The instrument each part really plays. On a Realistic track a part whose sound isn't real (instruments.is_real)
    is swapped for a real one that replaces it and that the track's license allows. The Concept check already keeps
    unreal sounds out of new Realistic tracks, so a part keeps an unreal sound (listed as a fallback) only on a track
    made before 0.6.0."""
    from .. import libraries, sound_libraries

    everything = instrument_catalog.catalog(settings)
    allowed = instrument_catalog.catalog(settings, license_filter)
    have = sound_libraries.installed(settings) if quality == "realistic" else {}
    playing, report = {}, []
    for part in concept["parts"]:
        chosen = everything[part["instrument"]]
        real = instrument_catalog.is_real(chosen, settings)
        entry = {"part": part["name"], "asked": part["instrument"], "instrument": chosen.identifier, "display": instrument_catalog.short_label(chosen),
                 "tag": chosen.tag, "library": chosen.library, "kind": chosen.kind, "realistic": real, "fallback": False}
        if quality == "realistic" and not real:
            replacement = None
            built_in = instrument_catalog.BUILTIN_STAND_INS.get(chosen.identifier)
            if built_in and built_in in allowed and instrument_catalog.is_real(allowed[built_in], settings):
                replacement = allowed[built_in]
            for library in libraries.LIBRARIES if replacement is None else ():
                for item in library.instruments:
                    if chosen.identifier in item.replaces and item.identifier in have and item.identifier in allowed:
                        replacement = allowed[item.identifier]
                        break
                if replacement:
                    break
            if replacement:
                chosen = replacement
                entry.update(instrument=chosen.identifier, display=instrument_catalog.short_label(chosen), tag=chosen.tag, library=chosen.library, kind=chosen.kind, realistic=True)
            else:
                entry["fallback"] = True
        playing[part["name"]] = chosen
        report.append(entry)
    return playing, report


def credits_text(title: str, report: list[dict]) -> str:
    """The credit lines a track needs (only for libraries tagged "credit"), ready to paste."""
    from .. import libraries

    needed = []
    for entry in report:
        library = libraries.library(entry["library"]) if entry["library"] else None
        if library and library.tag == "credit" and library.credit not in needed:
            needed.append(library.credit)
    if not needed:
        return ""
    return f"Credits for \"{title}\"\n\nThis track uses sounds that ask to be credited. Put these lines wherever you publish it\n(the video description, the album notes, the game credits):\n\n" + "\n".join(needed) + "\n"


def render_track(
    *, concept: dict, sections: list[dict], notes_by_section: dict, tempo: float, length_seconds: float, settings: dict,
    output_folder: Path, progress: ProgressCallback | None = None, title: str | None = None, version: int = 1,
    quality: str = "standard", license_filter: str | None = None, export: dict | None = None,
    review_mix: Callable[[dict, int], dict | bool | None] | None = None, mix_rounds: int = 0,
    review_parts: Callable[[list[dict], int], dict | None] | None = None,
) -> dict:
    """Plays every part, mixes and masters it, lets the Mixer agent adjust the mix (review_mix gets the measurements
    and the round number and returns an updated concept, None to keep the mix, or False to skip a round), then writes
    every file."""
    import lameenc
    import soundfile

    from .. import libraries, licenses, sound_libraries

    report = progress or (lambda step, fraction, part=0, parts=0: None)
    export = {"formats": settings.get("export_formats", ["wav", "mp3"]), "sample_rate": int(settings.get("sample_rate", 48000)),
              "bit_depth": int(settings.get("bit_depth", 24)), **(export or {})}
    sample_rate = int(export["sample_rate"])
    subtype = "PCM_24" if int(export["bit_depth"]) == 24 else "PCM_16"
    output_folder = Path(output_folder)
    output_folder.mkdir(parents=True, exist_ok=True)
    stem = file_stem(title or concept.get("title", "Track"), version)
    stems_folder = output_folder / f"{stem} stems"
    save_stems = bool(settings.get("save_stems", False))  # Settings > Sound and export > Save stems
    catalog = instrument_catalog.catalog(settings)
    playing, sounds = choose_sounds(concept, settings, quality, license_filter)
    part_names = [part["name"] for part in concept["parts"]]
    timelines = expand(sections, notes_by_section, tempo, part_names, concept=concept, seed=concept.get("title", ""))
    clock = timing.tempo_map(sections, tempo, concept, concept.get("title", ""))
    if not clock.plain:
        # a ritardando stretches the ending; rubato evens out: the track lasts as long as its music
        length_seconds = clock.seconds(clock.total_beats)
    length_samples = int(round(length_seconds * sample_rate))
    # render past the end so reverbs and long notes ring naturally into the fade
    total_samples = length_samples + int(8 * sample_rate)
    soundfont = paths.default_soundfont()
    sfizz = None

    processed_parts: dict[str, np.ndarray] = {}
    part_count = len(concept["parts"])

    def play(index: int, part: dict) -> np.ndarray:
        """Plays one part. A guitar part with "guitar": {"takes": 2} is played twice (the second take with its own
        human timing) and the takes go hard left and right, as rhythm guitars are double-tracked."""
        audio = play_take(index, part, timelines[part["name"]])
        if guitar_takes(part) == 2:
            second = expand(sections, notes_by_section, tempo, [part["name"]], concept=concept,
                            seed=f"{concept.get('title', '')} / {part['name']} take 2")[part["name"]]
            other = play_take(index, part, second_take(second, f"{concept.get('title', '')} / {part['name']}"))
            audio = np.stack([audio.mean(axis=1), other.mean(axis=1)], axis=1).astype(np.float32)
        return audio

    def play_take(index: int, part: dict, timeline) -> np.ndarray:
        nonlocal sfizz
        instrument = playing[part["name"]]
        label = instrument_catalog.short_label(instrument).lower()
        report(f"Playing the {part['name']} part on {label} (part {index + 1} of {part_count})", index / max(1, part_count) * 0.7, index + 1, part_count)
        if instrument.kind == "texture":
            audio = render_texture(timeline, instrument, sample_rate, total_samples, seed=index + 7)
        elif instrument.kind == "synth":
            audio = render_synth(timeline, instrument.identifier, sample_rate, total_samples, seed=index + 11)
        elif instrument.kind == "plugin":
            audio = render_plugin(timeline, instrument, sample_rate, total_samples)
        elif instrument.kind == "sfz":
            instrument, sfizz = sfz_player_for(instrument, settings, sfizz, lambda text: report(text, index / max(1, part_count) * 0.7, index + 1, part_count))
            audio = (render_sfz(timeline, instrument, sample_rate, total_samples, sfizz, part.get("guitar")) if instrument.kind == "sfz"
                     else render_soundfont(timeline, instrument, sample_rate, total_samples, soundfont))
        else:
            audio = render_soundfont(timeline, instrument, sample_rate, total_samples, soundfont)
        audio = _calibrate(audio, TEXTURE_LEVEL_DB.get(instrument.identifier, -10.0) if instrument.kind == "texture" else 0.0)
        audio = _apply_gain_segments(audio, timeline, sample_rate)
        return _apply_level_lines(audio, timeline, sample_rate)

    for index, part in enumerate(concept["parts"]):
        processed_parts[part["name"]] = play(index, part)

    # The realism check listens to the played parts; the Fixer corrects what it heard, and those parts play again.
    if review_parts:
        from . import realism
        from .arrangement import section_times as times_of_parts

        listen_round = 1
        while True:
            report("Listening to every part for anything that doesn't sound real", 0.72, 0, 0)
            heard = realism.findings(processed_parts, timelines, playing, sections, times_of_parts(sections, tempo, concept, concept.get("title", "")), sample_rate, settings)
            updated = review_parts(heard, listen_round) if heard else None
            if not updated:
                break
            notes_by_section = updated
            heard_parts = {finding["part"] for finding in heard}
            timelines = expand(sections, notes_by_section, tempo, part_names, concept=concept, seed=concept.get("title", ""))
            for index, part in enumerate(concept["parts"]):
                if part["name"] in heard_parts:
                    processed_parts[part["name"]] = play(index, part)
            listen_round += 1

    report("Mixing the parts and mastering to the target loudness", 0.75, 0, 0)
    from . import measure, mixing
    from .arrangement import section_times as times_of_sections

    parts_before_mixing = processed_parts

    def mix_and_master(current: dict) -> tuple[np.ndarray, dict, float]:
        mixed, stems = mixing.mix(parts_before_mixing, current["parts"], current, tempo, sample_rate)
        mixed = mixing.mix_bus(mixed, current.get("master") or {}, sample_rate)
        mastered, gain = _master(mixed, sample_rate, float(settings.get("loudness_lufs", -14.0)), length_samples)
        return mastered, stems, gain

    mastered, processed_parts, master_gain = mix_and_master(concept)
    # The Mixer listens: measure the mix, let it adjust the mix settings, mix again (the parts are played only once).
    for mix_round in range(1, max(0, int(mix_rounds)) + 1):
        if not review_mix:
            break
        report(f"The Mixer is listening (round {mix_round} of {mix_rounds})", 0.8, 0, 0)
        stems_in_mix = {name: audio[:length_samples] * master_gain for name, audio in processed_parts.items()}
        measurements = measure.measure_mix(mastered, stems_in_mix, sample_rate, times_of_sections(sections, tempo, concept))
        updated = review_mix(measurements, mix_round)
        if updated is None:
            break  # the Mixer keeps this mix
        if updated is False:
            continue  # its changes were sent back; nothing to mix again this round
        # A guitar's amp, cabinet or takes changed: those parts are played again before mixing.
        replay = [part for part in updated["parts"] if (part.get("guitar") or {}) != (next((item for item in concept["parts"] if item["name"] == part["name"]), {}).get("guitar") or {})]
        concept = updated
        for part in replay:
            parts_before_mixing[part["name"]] = play(part_names.index(part["name"]), part)
        report(f"Mixing again with the Mixer's changes (round {mix_round} of {mix_rounds})", 0.85, 0, 0)
        mastered, processed_parts, master_gain = mix_and_master(concept)

    formats = [item for item in ("wav", "flac", "mp3") if item in export["formats"]]
    report(f"Writing {', '.join(item.upper() for item in formats)}, MIDI and one stem per part", 0.9, 0, 0)
    files: dict = {"folder": str(output_folder)}
    if "wav" in formats:
        files["wav"] = str(output_folder / f"{stem}.wav")
        soundfile.write(files["wav"], mastered, sample_rate, subtype=subtype)
    if "flac" in formats:
        files["flac"] = str(output_folder / f"{stem}.flac")
        soundfile.write(files["flac"], mastered, sample_rate, format="FLAC", subtype=subtype)
    if "mp3" in formats:
        encoder = lameenc.Encoder()
        encoder.set_bit_rate(int(settings.get("mp3_bitrate", 320)))
        encoder.set_in_sample_rate(sample_rate)
        encoder.set_channels(2)
        encoder.set_quality(2)
        pcm = (np.clip(mastered, -1.0, 1.0) * 32767.0).astype(np.int16)
        files["mp3"] = str(output_folder / f"{stem}.mp3")
        Path(files["mp3"]).write_bytes(encoder.encode(pcm.tobytes()) + encoder.flush())
    # The stems use the same lossless format as the track (FLAC when only FLAC was asked for, else WAV).
    stem_format = "flac" if "flac" in formats and "wav" not in formats else "wav"
    files["stems"] = []
    if save_stems:
        stems_folder.mkdir(parents=True, exist_ok=True)
    for name, audio in processed_parts.items() if save_stems else ():
        part_audio = np.clip(audio[:length_samples] * master_gain, -1.0, 1.0)
        stem_path = stems_folder / f"{stem} - {file_stem(name, 1)}.{stem_format}"
        soundfile.write(str(stem_path), part_audio, sample_rate, format=stem_format.upper(), subtype=subtype)
        files["stems"].append(str(stem_path))
    files["midi"] = str(output_folder / f"{stem}.mid")
    _write_midi(Path(files["midi"]), concept, timelines, {**catalog, **{instrument.identifier: instrument for instrument in playing.values()}}, tempo, sections, playing)
    tag = libraries.strictest([entry["tag"] for entry in sounds])
    credits = credits_text(title or concept.get("title", "Track"), sounds)
    if credits:
        files["credits"] = str(output_folder / f"{stem} - credits.txt")
        Path(files["credits"]).write_text(credits, encoding="utf-8")
    # The rights sheet: the track's tier and every sound's licence record, so the listener can see why.
    files["rights_file"] = str(output_folder / f"{stem} - rights.txt")
    Path(files["rights_file"]).write_text(licenses.rights_text(title or concept.get("title", "Track"), version, sounds, settings, room=rooms.find((concept.get("room") or {}).get("space")) is not None), encoding="utf-8")
    (output_folder / "spec.json").write_text(
        json.dumps({"concept": concept, "tempo": tempo, "length_seconds": length_seconds, "sections": sections, "notes": notes_by_section,
                    "sounds": sounds, "license_tag": tag, "export": export}, indent=2),
        encoding="utf-8",
    )
    peaks = waveform_peaks(mastered[:length_samples], WAVEFORM_POINTS)
    (output_folder / "waveform.json").write_text(json.dumps(peaks), encoding="utf-8")
    report("Done", 1.0, 0, 0)
    files.update({"sounds": sounds, "license_tag": tag})
    return files


def waveform_peaks(audio: np.ndarray, points: int) -> list[float]:
    """The loudest sample in each of `points` equal slices, scaled so the loudest slice is 1, for the app's player."""
    mono = np.max(np.abs(audio), axis=1) if audio.ndim == 2 else np.abs(audio)
    if mono.size == 0:
        return []
    edges = np.linspace(0, mono.size, points + 1).astype(int)
    peaks = np.array([mono[start:end].max() if end > start else 0.0 for start, end in zip(edges[:-1], edges[1:])], dtype=np.float64)
    top = peaks.max()
    return [round(float(value / top), 3) for value in peaks] if top > 0 else [0.0] * points
