"""0.4.1: the things that make a track sound played rather than programmed."""

import numpy

from tidewell.render import instruments
from tidewell.render.arrangement import PartTimeline, TimedEvent
from tidewell.render.pipeline import REFERENCE_RMS_DB, TEXTURE_LEVEL_DB, TEXTURE_PEAK_ROOM_DB, _calibrate
from tidewell.render.synthesis import render_texture

SAMPLE_RATE = 48000


def _texture(name: str, seconds: float = 12.0) -> numpy.ndarray:
    timeline = PartTimeline(name, [TimedEvent(None, 0.0, seconds, 90, "swell")])
    audio = render_texture(timeline, instruments.catalog({})[name], SAMPLE_RATE, int(seconds * SAMPLE_RATE), seed=7)
    return _calibrate(audio, TEXTURE_LEVEL_DB[name])


def _decibels(value: float) -> float:
    return 20 * numpy.log10(max(value, 1e-12))


def test_every_texture_renders_real_numbers():
    for name in TEXTURE_LEVEL_DB:
        audio = _texture(name, 6.0)
        assert numpy.isfinite(audio).all(), name
        assert numpy.abs(audio).max() > 0, name


def test_textures_sit_under_the_instruments_and_their_peaks_stay_low():
    for name, offset in TEXTURE_LEVEL_DB.items():
        audio = _texture(name, 6.0)
        rms = _decibels(float(numpy.sqrt((audio ** 2).mean())))
        peak = _decibels(float(numpy.abs(audio).max()))
        assert rms <= REFERENCE_RMS_DB + offset + 0.1, name
        assert peak <= REFERENCE_RMS_DB + offset + TEXTURE_PEAK_ROOM_DB + 0.1, name


def test_vinyl_is_crackle_over_near_silence_not_a_steady_hiss():
    audio = _texture("vinyl")[:, 0]
    frames = audio[: len(audio) // 1024 * 1024].reshape(-1, 1024)
    spectrum = numpy.abs(numpy.fft.rfft(frames, axis=1)) ** 2
    frequencies = numpy.fft.rfftfreq(1024, 1 / SAMPLE_RATE)
    high = spectrum[:, (frequencies > 4000) & (frequencies < 12000)].sum(axis=1)
    # a steady hiss barely changes from one 20 ms frame to the next (the 0.4.0 vinyl: 0.37); crackle comes and goes
    assert high.std() / high.mean() > 1.0
    # and between clicks the hiss range is near-silent: the median frame far below the loudest clicks
    assert 10 * numpy.log10(numpy.median(high)) < 10 * numpy.log10(high.max()) - 20


# ---------------- expression (0.4.1 item 3) ----------------
import pytest

from tidewell import notes, paths
from tidewell.render import expression
from tidewell.render.arrangement import expand
from tidewell.render.synthesis import render_soundfont

SECTIONS = [{"name": "A", "bars": 2, "parts": ["lead"]}]


def _timeline(text: str, instrument: str = "grand_piano"):
    concept = {"meter": "4/4", "parts": [{"name": "lead", "instrument": instrument}]}
    return expand(SECTIONS, {"A": {"lead": text}}, 120.0, ["lead"], concept=concept)["lead"]


def _level(audio, start, end):
    return _decibels(float(numpy.sqrt((audio[int(start * SAMPLE_RATE):int(end * SAMPLE_RATE)] ** 2).mean())))


def _pitch(audio, start, end):
    segment = audio[int(start * SAMPLE_RATE):int(end * SAMPLE_RATE), 0]
    spectrum = numpy.abs(numpy.fft.rfft(segment * numpy.hanning(len(segment)), n=SAMPLE_RATE * 4))
    frequencies = numpy.fft.rfftfreq(SAMPLE_RATE * 4, 1 / SAMPLE_RATE)
    window = (frequencies > 300) & (frequencies < 600)
    return float(frequencies[window][numpy.argmax(spectrum[window])])


def test_expression_lines_and_articulations_are_read_and_checked():
    events, controls = notes.parse_all("C4 0 1 90 down accent\npedal 0 4\nlevel 0 2 40 127\nbend 1 0.5 0 2\nvibrato 2 1 30\n")
    assert events[0].articulations == ("down", "accent")
    assert [control.kind for control in controls] == ["pedal", "level", "bend", "vibrato"]
    assert notes.parse("C4 0 1 90\npedal 0 4") == notes.parse("C4 0 1 90")
    for bad in ("C4 0 1 90 wobble", "bend 0 1 0 3", "level 0 1 0 200", "vibrato 0 1 500", "pedal 0", "swell 0 4 60 roll"):
        with pytest.raises(notes.NotationError):
            notes.parse_all(bad)
    assert notes.check_fits([], 8.0, notes.parse_controls("pedal 9 1")) == ["pedal starts at beat 9.0, past the section end (beat 8.0)"]


def test_articulations_change_how_notes_are_played():
    timeline = _timeline("C4 0 1 80 staccato\nD4 1 1 80 accent\nE4 2 1 80 ghost\nC3 4 1 90 down\nE3 4 1 90 down\nG3 4 1 90 down\nA4 6 1 80 flam")
    by_pitch = {event.pitch: event for event in timeline.events}
    assert by_pitch[60].end_seconds - by_pitch[60].start_seconds == pytest.approx(0.5 * 0.45)
    assert by_pitch[62].velocity == 94 and by_pitch[64].velocity <= 34
    strum = sorted((by_pitch[pitch].start_seconds for pitch in (48, 52, 55)))
    assert strum[0] < strum[1] < strum[2] and by_pitch[48].start_seconds == strum[0]  # down: low string first
    assert len([event for event in timeline.events if event.pitch == 69]) == 2  # a flam is two hits


def test_a_drum_roll_fills_its_length_and_a_slide_bends_into_the_note():
    roll = [event for event in _timeline("D2 0 2 100 roll", "drum_kit").events]
    assert len(roll) >= 8 and roll[-1].velocity >= roll[0].velocity * 0.8
    slide = _timeline("C4 0 1 90\nD4 1 1 90 slide")
    assert [(control.kind, control.values) for control in slide.controls] == [("bend", (-2.0, 0.0))]


def test_the_sustain_pedal_lets_notes_ring_on():
    chord = "C4 0 0.5 90\nE4 0 0.5 90\n"
    soundfont = paths.default_soundfont()
    pedalled = render_soundfont(_timeline(chord + "pedal 0 4"), instruments.catalog({})["grand_piano"], SAMPLE_RATE, SAMPLE_RATE * 3, soundfont)
    dry = render_soundfont(_timeline(chord), instruments.catalog({})["grand_piano"], SAMPLE_RATE, SAMPLE_RATE * 3, soundfont)
    assert _level(pedalled, 1.0, 1.5) > _level(dry, 1.0, 1.5) + 30


def test_a_bend_is_heard_and_held():
    timeline = _timeline("A4 0 3 100\nbend 0 0.25 0 2", "violin")
    audio = render_soundfont(timeline, instruments.catalog({})["violin"], SAMPLE_RATE, SAMPLE_RATE * 2, paths.default_soundfont())
    assert _pitch(audio, 0.6, 1.2) == pytest.approx(440 * 2 ** (2 / 12), abs=4)  # held a whole step up


def test_level_lines_shape_the_volume():
    timeline = _timeline("C4 0 8 100\nlevel 4 4 127 0")
    curve = expression.level_curve(timeline, SAMPLE_RATE * 5, SAMPLE_RATE)
    assert curve[int(1.0 * SAMPLE_RATE)] == pytest.approx(1.0) and curve[int(3.9 * SAMPLE_RATE)] < 0.01


def test_fluidsynth_renders_in_float():
    audio = render_soundfont(_timeline("C4 0 1 100"), instruments.catalog({})["grand_piano"], SAMPLE_RATE, SAMPLE_RATE, paths.default_soundfont())
    assert audio.dtype == numpy.float32
    quantum = 1 / 32768
    nonzero = numpy.abs(audio[audio != 0])
    assert numpy.any(numpy.abs(nonzero / quantum - numpy.round(nonzero / quantum)) > 0.01)  # not on the 16-bit grid


# ---------------- feel, living repeats (0.4.1 items 4-5) ----------------
from tidewell import timing


def _band(parts: list[dict], notes_by_part: dict, sections=None, **concept_fields):
    concept = {"meter": "4/4", "parts": parts, **concept_fields}
    sections = sections or [{"name": "A", "bars": 2, "parts": [part["name"] for part in parts]}]
    notes_by_section = {section["name"]: notes_by_part for section in sections if not timing.copied_from(section)}
    return expand(sections, notes_by_section, 120.0, [part["name"] for part in parts], concept=concept, seed="feel-test")


def test_a_drum_pocket_lays_the_snare_back_and_pushes_the_hats():
    drums = {"name": "drums", "instrument": "drum_kit", "feel": {"behind_ms": 10, "looseness": 0}, "pocket": {"snare": 12, "hihat": -6}}
    timeline = _band([drums], {"drums": "C2 0 0.5 100\nD2 1 0.5 100\nF#2 2 0.5 100"})["drums"]
    by_pitch = {event.pitch: event.start_seconds for event in timeline.events}
    assert by_pitch[36] == pytest.approx(0.010)  # kick: the part's 10 ms
    assert by_pitch[38] == pytest.approx(0.5 + 0.022)  # snare: 10 + 12 ms behind
    assert by_pitch[42] == pytest.approx(1.0 + 0.004)  # hi-hat: 10 - 6 ms


def test_band_drift_moves_every_part_together():
    parts = [{"name": "keys", "instrument": "grand_piano", "feel": {"looseness": 0}}, {"name": "bass", "instrument": "acoustic_bass", "feel": {"looseness": 0}}]
    line = "\n".join(f"C3 {beat} 0.5 90" for beat in range(8))
    timelines = _band(parts, {"keys": line, "bass": line}, band_drift=100)
    keys = [event.start_seconds - index * 0.5 for index, event in enumerate(timelines["keys"].events)]
    bass = [event.start_seconds - index * 0.5 for index, event in enumerate(timelines["bass"].events)]
    assert keys == pytest.approx(bass)  # the same drift for both
    assert max(abs(value) for value in keys) > 0.002  # and it really moves


def test_chords_roll_from_the_lowest_note_up_with_the_parts_chord_spread():
    keys = {"name": "keys", "instrument": "grand_piano", "feel": {"chord_spread_ms": 40, "looseness": 0}}
    events = sorted(_band([keys], {"keys": "C3 0 1 90\nE3 0 1 90\nG3 0 1 90\nC4 0 1 90"})["keys"].events, key=lambda event: event.pitch)
    starts = [event.start_seconds for event in events]
    assert starts == sorted(starts) and starts[0] == 0.0
    assert 0.024 - 1e-9 <= starts[-1] <= 0.040 + 1e-9


def test_a_played_kit_varies_every_hit_but_a_drum_machine_does_not():
    hats = "\n".join(f"F#2 {beat} 0.5 100" for beat in range(4))
    for exact, should_match in ((False, False), (True, True)):
        part = {"name": "drums", "instrument": "drum_kit", **({"humanize": False} if exact else {"feel": {"looseness": 0}})}
        timeline = _band([part], {"drums": hats})["drums"]
        for event in timeline.events:
            event.velocity = 100  # the same velocity, so only the hit itself can differ
        audio = render_soundfont(timeline, instruments.catalog({})["drum_kit"], SAMPLE_RATE, SAMPLE_RATE * 3, paths.default_soundfont())
        hits = [audio[int(round(event.start_seconds * SAMPLE_RATE)):int(round(event.start_seconds * SAMPLE_RATE)) + 4000, 0] for event in timeline.events]
        same = all(numpy.corrcoef(hits[0], hit)[0, 1] > 0.99 for hit in hits[1:])
        assert same == should_match


def test_a_rewritten_repeat_plays_its_own_notes_and_a_copy_plays_its_sources():
    sections = [
        {"name": "A", "bars": 1, "parts": ["keys"]},
        {"name": "A2", "bars": 1, "parts": ["keys"], "repeat_of": "A", "variation": {"rewrite": True}},
        {"name": "A3", "bars": 1, "parts": ["keys"], "repeat_of": "A", "variation": {"transpose": 2}},
    ]
    concept = {"meter": "4/4", "parts": [{"name": "keys", "instrument": "grand_piano", "humanize": False}]}
    timelines = expand(sections, {"A": {"keys": "C4 0 1 90"}, "A2": {"keys": "E4 0 1 90"}}, 120.0, ["keys"], concept=concept)
    assert [event.pitch for event in timelines["keys"].events] == [60, 64, 62]
    assert timing.copied_from(sections[1]) is None and timing.copied_from(sections[2]) == "A"


# ---------------- one room and a real mix (0.4.1 item 8) ----------------
from tidewell.render import mixing


def _tone(frequency: float, seconds: float = 1.0, stereo_offset: float = 0.0) -> numpy.ndarray:
    time = numpy.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    left = 0.3 * numpy.sin(2 * numpy.pi * frequency * time)
    right = 0.3 * numpy.sin(2 * numpy.pi * frequency * time + stereo_offset)
    return numpy.stack([left, right], axis=1).astype(numpy.float32)


def test_stems_add_up_to_the_mix_with_one_shared_room():
    parts = [{"name": "keys", "mix": {"volume_db": -6, "reverb": 0.5, "pan": -0.3}}, {"name": "bass", "mix": {"volume_db": -6, "reverb": 0.1}}]
    audio = {"keys": _tone(440), "bass": _tone(110)}
    mixed, stems = mixing.mix(audio, parts, {"room": {"decay_seconds": 2.0}}, 120.0, SAMPLE_RATE)
    assert numpy.allclose(mixed, stems["keys"] + stems["bass"], atol=1e-5)
    assert _level(stems["keys"], 0.5, 1.0) > _level(mixing.channel(audio["keys"], parts[0]["mix"], SAMPLE_RATE), 0.5, 1.0)  # the room adds to it


def test_a_low_cut_removes_the_lows_of_a_part():
    cut = mixing.channel(_tone(60), {"volume_db": 0, "eq": {"low_cut_hz": 300}}, SAMPLE_RATE)
    kept = mixing.channel(_tone(60), {"volume_db": 0}, SAMPLE_RATE)
    assert _level(cut, 0.3, 1.0) < _level(kept, 0.3, 1.0) - 20


def test_sidechain_ducks_a_part_when_the_kick_hits():
    kick = numpy.zeros((SAMPLE_RATE, 2), dtype=numpy.float32)
    kick[: SAMPLE_RATE // 20] = 0.9  # a hit in the first 50 ms
    parts = [{"name": "pad", "mix": {"volume_db": 0, "sidechain": {"from": "kick", "depth_db": 12}}}, {"name": "kick", "mix": {"volume_db": 0}}]
    channels = {"pad": _tone(220), "kick": kick}
    ducked = mixing.apply_sidechains(channels, parts, SAMPLE_RATE)["pad"]
    assert _level(ducked, 0.0, 0.05) < _level(channels["pad"], 0.0, 0.05) - 8
    assert _level(ducked, 0.8, 1.0) > _level(channels["pad"], 0.8, 1.0) - 1  # and comes back up


def test_the_mix_bus_keeps_the_low_end_in_the_centre():
    wide_bass = _tone(60, 1.0, stereo_offset=numpy.pi)  # left and right out of phase: all side, no centre
    result = mixing.mix_bus(wide_bass, {"mono_below_hz": 150, "glue": 0}, SAMPLE_RATE)
    side = (result[:, 0] - result[:, 1]) / 2
    assert _decibels(float(numpy.sqrt((side[SAMPLE_RATE // 2:] ** 2).mean()))) < _decibels(float(numpy.sqrt((wide_bass[:, 0] ** 2).mean()))) - 15


# ---------------- breathing tempo (0.4.1 item 9) ----------------
import tempfile
from pathlib import Path

import pretty_midi

from tidewell.render.arrangement import section_times
from tidewell.render.pipeline import _write_midi

EIGHT_BARS = [{"name": "A", "bars": 4, "parts": ["keys"]}, {"name": "B", "bars": 4, "parts": ["keys"]}]


def test_a_plain_track_keeps_strict_time():
    clock = timing.tempo_map(EIGHT_BARS, 120.0, {"meter": "4/4"})
    assert clock.plain and clock.seconds(32) == pytest.approx(16.0)


def test_a_ritardando_slows_the_last_bars_and_rubato_evens_out():
    slowing = timing.tempo_map(EIGHT_BARS, 120.0, {"meter": "4/4", "ritardando_bars": 2})
    assert slowing.tempo_at(2) == pytest.approx(120.0)
    assert slowing.tempo_at(31.9) < 120.0 * 0.75
    assert slowing.seconds(32) > 16.0 + 0.5  # the ending takes longer
    breathing = timing.tempo_map(EIGHT_BARS, 120.0, {"meter": "4/4", "rubato": 80}, seed="song")
    assert breathing.seconds(32) == pytest.approx(16.0, abs=0.3)
    assert max(abs(breathing.tempo_at(beat / 4) - 120.0) for beat in range(128)) > 1.0


def test_sections_and_notes_follow_the_tempo_map():
    concept = {"meter": "4/4", "ritardando_bars": 4, "title": "song", "parts": [{"name": "keys", "instrument": "grand_piano", "humanize": False}]}
    times = section_times(EIGHT_BARS, 120.0, concept)
    assert times[0]["end_seconds"] == pytest.approx(8.0, abs=1e-6)  # the first section is before the ritardando
    assert times[1]["end_seconds"] > 16.5
    timeline = expand(EIGHT_BARS, {"A": {"keys": "C4 0 1 90"}, "B": {"keys": "C4 15 1 90"}}, 120.0, ["keys"], concept=concept, seed="song")
    assert timeline["keys"].events[-1].start_seconds == pytest.approx(times[1]["end_seconds"] - (times[1]["end_seconds"] - timing.tempo_map(EIGHT_BARS, 120.0, concept, "song").seconds(31)), abs=1e-6)


def test_the_midi_file_carries_the_breathing_tempo():
    concept = {"meter": "4/4", "ritardando_bars": 2, "title": "song", "parts": [{"name": "keys", "instrument": "grand_piano", "humanize": False}]}
    timelines = expand(EIGHT_BARS, {"A": {"keys": "C4 0 1 90"}, "B": {"keys": "C4 15 1 90"}}, 120.0, ["keys"], concept=concept, seed="song")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "track.mid"
        _write_midi(path, concept, timelines, instruments.catalog({}), 120.0, EIGHT_BARS)
        midi = pretty_midi.PrettyMIDI(str(path))
    times, tempos = midi.get_tempo_changes()
    assert len(tempos) > 4 and min(tempos) < 120.0 * 0.8
    assert midi.instruments[0].notes[-1].start == pytest.approx(timelines["keys"].events[-1].start_seconds, abs=0.01)


# ---------------- the Mixer hears the result (0.4.1 item 10) ----------------
from tidewell.producer import _merged_mix
from tidewell.render import measure
from tidewell.render.pipeline import render_track


def test_the_mixers_changes_are_laid_over_the_concept_field_by_field():
    concept = {"parts": [{"name": "keys", "mix": {"volume_db": -6, "eq": {"low_cut_hz": 80, "air_db": 2}}}], "room": {"decay_seconds": 1.5}}
    updated = _merged_mix(concept, {"parts": {"keys": {"volume_db": -9, "eq": {"low_cut_hz": 150}, "nonsense": 1}, "ghost": {"volume_db": 0}},
                                    "room": {"damping": 0.7}, "master": {"tape": 0.3}})
    assert updated["parts"][0]["mix"] == {"volume_db": -9, "eq": {"low_cut_hz": 150, "air_db": 2}}
    assert updated["room"] == {"decay_seconds": 1.5, "damping": 0.7} and updated["master"] == {"tape": 0.3}
    assert concept["parts"][0]["mix"]["volume_db"] == -6  # the original is untouched


def test_measurements_hear_a_hiss_crowding_and_a_wide_low_end():
    time = numpy.arange(SAMPLE_RATE * 4) / SAMPLE_RATE
    bass = numpy.stack([0.3 * numpy.sin(2 * numpy.pi * 80 * time)] * 2, axis=1).astype(numpy.float32)
    kick = numpy.stack([0.3 * numpy.sin(2 * numpy.pi * 90 * time)] * 2, axis=1).astype(numpy.float32)
    noise = numpy.random.default_rng(1).standard_normal((len(time), 2)).astype(numpy.float32) * 0.02
    from scipy.signal import butter, sosfilt
    noise = sosfilt(butter(4, 5000, btype="highpass", fs=SAMPLE_RATE, output="sos"), noise, axis=0).astype(numpy.float32)
    wide_low = numpy.stack([0.2 * numpy.sin(2 * numpy.pi * 60 * time), -0.2 * numpy.sin(2 * numpy.pi * 60 * time)], axis=1).astype(numpy.float32)
    stems = {"bass": bass, "kick": kick, "hiss": noise, "wide": wide_low}
    result = measure.measure_mix(sum(stems.values()), stems, SAMPLE_RATE, [{"name": "A", "start_seconds": 0, "end_seconds": 4}])
    assert any("bass" in finding and "kick" in finding for finding in result["crowding"])
    assert result["hiss"]["steadiness"] > 0.6
    assert result["stereo"]["low_end_width_db"] > -10
    assert result["sections"][0]["name"] == "A"
    text = measure.describe(result)
    assert "Crowding" in text and "LUFS" in text


def test_the_mixer_round_mixes_again_without_playing_the_parts_again(tmp_path, monkeypatch):
    concept = {"title": "Mixer test", "meter": "4/4", "parts": [{"name": "keys", "instrument": "grand_piano", "mix": {"volume_db": -6}},
                                                                {"name": "bass", "instrument": "acoustic_bass", "mix": {"volume_db": -6}}]}
    sections = [{"name": "A", "bars": 2, "parts": ["keys", "bass"]}]
    notes_by_section = {"A": {"keys": "C4 0 4 80\nE4 0 4 80\nC4 4 4 80", "bass": "C2 0 4 90\nC2 4 4 90"}}
    played = []
    import tidewell.render.pipeline as pipeline_module
    original = pipeline_module.render_soundfont
    monkeypatch.setattr(pipeline_module, "render_soundfont", lambda *arguments, **keywords: played.append(1) or original(*arguments, **keywords))
    rounds = []

    def review(measurements, mix_round):
        rounds.append(measurements)
        if mix_round == 1:
            return _merged_mix(concept, {"parts": {"bass": {"volume_db": -14}}})
        return None

    render_track(concept=concept, sections=sections, notes_by_section=notes_by_section, tempo=120.0, length_seconds=4.0,
                 settings={"export_formats": ["wav"], "sample_rate": 48000, "bit_depth": 24}, output_folder=tmp_path,
                 review_mix=review, mix_rounds=3)
    assert len(played) == 2  # each part played once, however many mix rounds
    assert len(rounds) == 2  # round 1 changed the mix, round 2 kept it
    assert rounds[1]["parts"]["bass"]["against_mix_lu"] < rounds[0]["parts"]["bass"]["against_mix_lu"] - 3


# ---------------- reference track (0.4.1 item 11) ----------------
from tidewell.render import reference


def _write_track(path, text_by_part, parts, tempo=96.0, bars=8):
    import soundfile
    concept = {"meter": "4/4", "parts": [{**part, "humanize": False} for part in parts]}
    sections = [{"name": "A", "bars": bars, "parts": [part["name"] for part in parts]}]
    timelines = expand(sections, {"A": text_by_part}, tempo, [part["name"] for part in parts], concept=concept)
    total = int((bars * 4 * 60 / tempo + 1) * SAMPLE_RATE)
    audio = sum(render_soundfont(timelines[part["name"]], instruments.catalog({})[part["instrument"]], SAMPLE_RATE, total, paths.default_soundfont()) for part in parts)
    soundfile.write(str(path), audio, SAMPLE_RATE)


def test_a_reference_tracks_tempo_and_key_are_measured(tmp_path):
    # C minor: i - iv - v - i over a steady kick and hat at 96 BPM
    chords = [("C3", "Eb3", "G3"), ("F3", "Ab3", "C4"), ("G3", "Bb3", "D4"), ("C3", "Eb3", "G3")] * 2
    keys = "\n".join(f"{note} {bar * 4} 4 80" for bar, chord in enumerate(chords) for note in chord)
    bass = "\n".join(f"{chord[0][:-1]}2 {bar * 4} 4 90" for bar, chord in enumerate(chords))
    drums = "\n".join(f"C2 {beat} 0.5 110\nF#2 {beat + 0.5} 0.5 70" for beat in range(32))
    path = tmp_path / "reference.wav"
    _write_track(path, {"keys": keys, "bass": bass, "drums": drums},
                 [{"name": "keys", "instrument": "grand_piano"}, {"name": "bass", "instrument": "acoustic_bass"}, {"name": "drums", "instrument": "drum_kit"}])
    analysis = reference.analyse(path)
    assert analysis["tempo_bpm"] == pytest.approx(96, abs=2)
    assert analysis["key"] == "C minor" or analysis["key_runner_up"] == "C minor"
    text = reference.describe(analysis)
    assert "96" in text or "95" in text or "97" in text
    assert "Its sound" in text


def test_a_screen_recording_is_read_through_ffmpeg(tmp_path):
    import av
    path = tmp_path / "recording.m4a"
    tone = (0.3 * numpy.sin(2 * numpy.pi * 440 * numpy.arange(SAMPLE_RATE * 2) / SAMPLE_RATE)).astype(numpy.float32)
    with av.open(str(path), "w", format="mp4") as container:
        stream = container.add_stream("aac", rate=SAMPLE_RATE, layout="stereo")
        frame = av.AudioFrame.from_ndarray(numpy.stack([tone, tone]), format="fltp", layout="stereo")
        frame.sample_rate = SAMPLE_RATE
        for packet in stream.encode(frame):
            container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)
    audio = reference.load_audio(path)
    assert audio.shape[1] == 2 and abs(audio.shape[0] / SAMPLE_RATE - 2.0) < 0.1
    with pytest.raises(reference.ReferenceError):
        reference.load_audio(tmp_path / "missing.wav")


def test_a_reference_must_be_a_complete_analysis():
    from tidewell.engine import _checked_reference
    assert _checked_reference(None) == {}
    with pytest.raises(ValueError):
        _checked_reference({"file": "a.mp3"})
    complete = {"file": "a.mp3", "tempo_bpm": 70, "key": "G minor", "measurements": {}}
    assert _checked_reference(complete) == complete


# ---------------- 0.4.2: each instrument's own bend range ----------------
from tidewell import sfz


def test_the_pitch_wheel_follows_the_instruments_bend_range():
    assert timing.pitch_wheel(200, 200, -200) == 8191 and timing.pitch_wheel(-200, 200, -200) == -8192
    assert timing.pitch_wheel(200, 1200, -1200) == round(8192 / 6)  # an octave-range guitar: a sixth of the wheel
    assert timing.pitch_wheel(12, 1200, -1200) == round(12 / 1200 * 8192)
    assert timing.pitch_wheel(-100, 300, 300) == 0  # a wheel that only bends up can't go down
    assert timing.pitch_wheel(50, 0, 0) == 0  # an instrument that can't bend at all


def test_a_programs_bend_range_is_read_the_way_regions_inherit_it():
    files = {
        "kit.sfz": "<global> bend_up=1200 bend_down=-1200\n<group> <region> sample=a.wav\n<region> sample=b.wav\n#include \"more.sfz\"",
        "more.sfz": "<group> bend_up=300 bend_down=300 <region> sample=c.wav",
    }
    program = sfz.read_program(lambda path: files.get(path), "kit.sfz")
    assert (program.bend_up, program.bend_down) == (1200.0, -1200.0)  # two regions of three use the global range
    plain = sfz.read_program(lambda path: {"p.sfz": "<region> sample=a.wav"}.get(path), "p.sfz")
    assert (plain.bend_up, plain.bend_down) == (200.0, -200.0)


import os

LIBRARY_FOLDER = os.environ.get("TIDEWELL_TEST_LIBRARY_FOLDER", "")


@pytest.mark.skipif(not LIBRARY_FOLDER, reason="set TIDEWELL_TEST_LIBRARY_FOLDER to a folder with downloaded libraries and the sfizz library")
@pytest.mark.parametrize("identifier, written", [("emily_jazz_guitar", "D4"), ("meatbass_pizz", "D2"), ("weresax_alto", "D4"), ("hofner_guitar_high_gain", "D4"), ("splendid_grand", "D4")])
def test_a_written_whole_step_bend_lands_on_a_whole_step_on_every_library(identifier, written):
    from tidewell import sound_libraries
    from tidewell.render.instruments import library_instruments
    from tidewell.render.synthesis import render_sfz

    settings = {"library_folder": LIBRARY_FOLDER}
    instrument = {item.identifier: item for item in library_instruments(settings)}.get(identifier)
    if instrument is None:
        pytest.skip(f"{identifier} isn't downloaded")
    concept = {"meter": "4/4", "parts": [{"name": "part", "instrument": identifier, "humanize": False}]}
    timeline = expand([{"name": "A", "bars": 1, "parts": ["part"]}], {"A": {"part": f"{written} 0 4 100\nbend 2 0.5 0 2"}}, 60.0, ["part"], concept=concept)["part"]
    audio = render_sfz(timeline, instrument, SAMPLE_RATE, SAMPLE_RATE * 5, sound_libraries.sfizz_path(settings))
    expected = 440 * 2 ** ((notes.pitch_to_midi(written) - 69) / 12)

    def autocorrelation_pitch(start, end):
        segment = audio[int(start * SAMPLE_RATE):int(end * SAMPLE_RATE), 0]
        segment = segment - segment.mean()
        correlation = numpy.correlate(segment, segment, "full")[len(segment) - 1:]
        shortest, longest = int(SAMPLE_RATE / (expected * 1.5)), int(SAMPLE_RATE / (expected * 0.8))
        return SAMPLE_RATE / (shortest + numpy.argmax(correlation[shortest:longest]))

    assert autocorrelation_pitch(0.5, 1.5) == pytest.approx(expected, rel=0.012)
    assert autocorrelation_pitch(3.0, 3.9) == pytest.approx(expected * 2 ** (2 / 12), rel=0.012)


# ---------------- 0.4.2: a player's vibrato ----------------
def test_vibrato_waits_grows_and_drifts_like_a_hand():
    timeline = _timeline("A4 0 8 100\nvibrato 0 8 20")
    controls = [control for control in timeline.controls if control.kind == "vibrato"]
    assert expression.cents_at(controls, 0.1) == 0.0  # the note speaks first
    samples = [expression.cents_at(controls, 0.5 + step * 0.005) for step in range(600)]  # 3 seconds
    assert max(abs(value) for value in samples) <= 20 * 1.13
    peaks = [abs(samples[index]) for index in range(1, len(samples) - 1) if abs(samples[index]) >= abs(samples[index - 1]) and abs(samples[index]) >= abs(samples[index + 1]) and abs(samples[index]) > 5]
    assert max(peaks) - min(peaks) > 1.0  # the depth drifts instead of repeating exactly
    crossings = [index for index in range(1, len(samples)) if samples[index - 1] < 0 <= samples[index]]
    gaps = numpy.diff(crossings)
    assert numpy.mean(gaps) * 0.005 == pytest.approx(1 / expression.DEFAULT_VIBRATO_SPEED, rel=0.1)
    assert gaps.max() != gaps.min()  # and the speed drifts too


def test_instruments_that_cant_bend_or_wobble_are_flagged_and_deep_vibrato_is_capped():
    piano, guitar = instruments.catalog({})["grand_piano"], instruments.catalog({})["jazz_guitar"]
    assert instruments.vibrato_limit(piano) == 0
    assert instruments.vibrato_limit(guitar) == 25


def test_the_producer_sends_back_impossible_or_too_deep_expression():
    from types import SimpleNamespace

    from tidewell.producer import Production

    production = Production.__new__(Production)
    production.settings = {}
    production.state = SimpleNamespace(concept={"parts": [{"name": "keys", "instrument": "grand_piano"}, {"name": "lead", "instrument": "jazz_guitar"}]})
    events, controls = notes.parse_all("C4 0 2 80\nD4 2 2 80 slide\nvibrato 2 2 10")
    assert "can't bend, slide or play vibrato" in production._playing_problems("keys", events, controls)[0]
    events, controls = notes.parse_all("C4 0 4 80\nvibrato 1 3 40")
    assert "deeper than" in production._playing_problems("lead", events, controls)[0]
    events, controls = notes.parse_all("C4 0 4 80\nvibrato 1 3 12")
    assert production._playing_problems("lead", events, controls) == []


# ---------------- 0.4.2: Render again ----------------
def test_render_again_plays_a_finished_track_from_its_saved_notes(tmp_path):
    from tidewell.database import Database
    from tidewell.engine import Engine

    replay = Path(__file__).parent / "replays" / "calm-ocean"
    engine = Engine(Database(tmp_path / "tidewell.db"), replay_folder=replay)
    engine.save_settings({"save_folder": str(tmp_path / "tracks"), "mixer_rounds": 0})
    engine.produce(3, 5, ["Ambient"], "calm ocean", seed=9, background=False)
    track = engine.get_track(1)
    wav = Path(track["versions"][0]["files"]["wav"])
    first = wav.stat().st_mtime_ns
    notes_before = engine.database.latest_notes(1, track["current_version"])
    events = []
    engine.events.subscribe(events.append)
    engine.render_again(1, background=False)
    assert [event for event in events if event["event"] == "track_started" and event.get("rendered_again")]
    assert [event for event in events if event["event"] == "track_finished"]
    # the first render's files stay; the new render has its own folder and becomes the one in use
    assert wav.exists() and wav.stat().st_mtime_ns == first
    again = engine.get_track(1)
    version = again["versions"][0]
    assert version["current_render"] == 2
    assert [item["render"] for item in version["renders"]] == [2, 1]
    second = Path(version["files"]["wav"])
    assert second.exists() and second.parent.name == "v1-render2" and wav.parent.name == "v1"
    assert engine.database.latest_notes(1, track["current_version"]) == notes_before
    assert again["status"] == "finished"
    # a second Render again makes render 3; restoring render 1 brings its files back
    engine.render_again(1, background=False)
    assert [item["render"] for item in engine.get_track(1)["versions"][0]["renders"]] == [3, 2, 1]
    restored = engine.restore_version(1, 1, render=1)
    assert restored["versions"][0]["current_render"] == 1 and Path(restored["versions"][0]["files"]["wav"]) == wav
    # renaming renames every render's files
    engine.rename_track(1, "Renamed Tide")
    renamed = engine.get_track(1)["versions"][0]
    assert all(Path(item["files"]["wav"]).name.startswith("Renamed Tide") and Path(item["files"]["wav"]).exists() for item in renamed["renders"])
    with pytest.raises(ValueError):
        engine.render_again(99, background=False)
    with pytest.raises(ValueError):
        engine.restore_version(1, 1, render=9)


# ---------------- 0.4.3 ----------------
def test_the_built_in_martin_guitar_is_always_there_and_plays_steel_guitar_parts_on_realistic(tmp_path, monkeypatch):
    from tidewell import sfz
    from tidewell.render import instruments as catalog_module
    from tidewell.render.pipeline import choose_sounds

    monkeypatch.setenv("TIDEWELL_HOME", str(tmp_path))
    settings = {"library_folder": ""}
    guitar = catalog_module.catalog(settings, "free")["martin_acoustic_guitar"]
    assert guitar.kind == "sfz" and guitar.tag == "free" and Path(guitar.sfz_path).exists()
    program = sfz.read_program(lambda relative: (Path(guitar.sfz_path).parent / relative).read_text() if (Path(guitar.sfz_path).parent / relative).exists() else None, Path(guitar.sfz_path).name)
    assert len(program.samples) == 15 and all((Path(guitar.sfz_path).parent / sample).exists() for sample in program.samples)
    concept = {"parts": [{"name": "guitar", "instrument": "steel_guitar"}]}
    _, realistic = choose_sounds(concept, settings, "realistic", "free")
    assert realistic[0]["instrument"] == "martin_acoustic_guitar" and realistic[0]["realistic"] and not realistic[0]["fallback"]
    _, standard = choose_sounds(concept, settings, "standard", "free")
    assert standard[0]["instrument"] == "steel_guitar"


def test_without_a_library_folder_sfizz_goes_into_tidewells_own_folder(tmp_path, monkeypatch):
    from tidewell import sound_libraries

    monkeypatch.setenv("TIDEWELL_HOME", str(tmp_path))
    library = tmp_path / "sfizz" / sound_libraries.SFIZZ_LIBRARY_NAME
    library.parent.mkdir(parents=True)
    library.write_bytes(b"x")
    assert sound_libraries.sfizz_path({"library_folder": ""}) == library


def test_a_built_in_sound_falls_back_to_its_standard_sound_when_sfizz_cant_be_had(tmp_path, monkeypatch):
    from tidewell import sound_libraries
    from tidewell.render import instruments as catalog_module
    from tidewell.render.pipeline import sfz_player_for

    monkeypatch.setenv("TIDEWELL_HOME", str(tmp_path))
    monkeypatch.setattr(sound_libraries, "sfizz_path", lambda settings: None)

    def offline(settings, progress):
        raise sound_libraries.LibraryError("offline")

    monkeypatch.setattr(sound_libraries, "install_sfizz", offline)
    catalog = catalog_module.catalog({})
    played, sfizz = sfz_player_for(catalog["martin_acoustic_guitar"], {}, None, lambda text: None)
    assert played.identifier == "steel_guitar" and played.kind == "soundfont" and sfizz is None
    # a downloaded library has no standard sound to fall back to: its error still stops the track
    library_instrument = instruments.Instrument("emily_jazz_guitar", "Emily", "sfz", sfz_path="x.sfz")
    with pytest.raises(sound_libraries.LibraryError):
        sfz_player_for(library_instrument, {}, None, lambda text: None)


def test_shinyguitar_downloads_only_its_microphone_samples_with_tidewells_program():
    from tidewell import libraries

    library = libraries.library("shinyguitar")
    assert library.tag == "free" and "Programs/tidewell-shinyguitar-acoustic.sfz" in library.mapping_files
    assert (libraries.MAPPINGS / "Programs" / "tidewell-shinyguitar-acoustic.sfz").exists()
    files = [path for path, _ in libraries.manifest("shinyguitar")["instruments"]["shinyguitar_acoustic"]["files"]]
    assert files and not any("electric" in path for path in files)
    assert any(path.startswith("Samples/acoustic/") for path in files)


def test_fluidsynth_error_says_it_plainly_and_keeps_the_command_for_details():
    from tidewell.render.synthesis import FluidSynthMissing

    error = FluidSynthMissing("FluidSynth could not be loaded. Run Tidewell's setup again to reinstall it.", "py run.py --setup")
    assert "py run.py" not in str(error) and error.command == "py run.py --setup"


def test_arranger_and_critic_treat_slides_bends_and_vibrato_as_rare():
    from tidewell.paths import PROMPTS_ROOT

    arranger = (PROMPTS_ROOT / "arranger.md").read_text(encoding="utf-8")
    critic = (PROMPTS_ROOT / "critic.md").read_text(encoding="utf-8")
    assert "Give the longest melody notes a subtle vibrato" not in arranger
    assert "Bends, slides and vibrato are rare" in arranger
    assert "no clear reason" in critic and "clean, straight playing is never a" in critic
