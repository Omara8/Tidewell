"""Meters, tempo range, swing, humanizing, key changes and quarter tones (0.4.0)."""

import numpy
import pretty_midi
import pytest

from tidewell import notes as notation
from tidewell import timing
from tidewell.producer import Production, ProductionState
from tidewell.render import pipeline
from tidewell.render.arrangement import expand, section_times
from tidewell.render.instruments import catalog


def test_meters_count_quarter_note_beats():
    assert timing.parse_meter("7/8") == (7, 8)
    assert [timing.beats_per_bar(meter) for meter in ("4/4", "3/4", "6/8", "7/8", "5/4", "10/8", "12/8")] == [4, 3, 3, 3.5, 5, 5, 6]
    for bad in ("4", "4/3", "0/4", "x/8"):
        with pytest.raises(ValueError):
            timing.parse_meter(bad)


def test_budget_fills_the_length_exactly_in_odd_meters():
    bars, tempo = timing.budget(60.0, 140.0, "7/8")
    assert bars == 40 and abs(bars * 3.5 * 60 / tempo - 60.0) < 1e-9


def test_swing_moves_only_the_off_beats():
    assert timing.swing(0.0, 66.667) == 0.0 and timing.swing(1.0, 66.667) == 1.0
    assert abs(timing.swing(0.5, 66.667) - 0.66667) < 1e-4  # triplet shuffle
    assert timing.swing(0.5, 50) == 0.5  # straight
    assert abs(timing.swing(0.25, 66.667, "16th") - 0.33333) < 1e-4


def test_quarter_tones_and_fractions_in_the_notation():
    events = notation.parse("E4- 0 1 90\nF#4+ 1/3 2/3 80\n64 1 1 70\nC-1 2 1 60")
    assert [(event.pitch, event.cents) for event in events] == [(64, -50), (66, 50), (64, 0), (0, 0)]
    assert abs(events[1].start - 1 / 3) < 1e-12 and abs(events[1].length - 2 / 3) < 1e-12
    assert notation.format_events(events[:2]).splitlines() == ["E4- 0 1 90", "F#4+ 0.333333 0.666667 80"]
    with pytest.raises(notation.NotationError):
        notation.parse("E4~ 0 1 90")


SECTIONS = [
    {"name": "A", "bars": 2, "parts": ["keys", "drums"]},
    {"name": "B", "bars": 2, "parts": ["keys", "drums"], "meter": "7/8", "key": "E major"},
    {"name": "C", "bars": 1, "parts": ["keys"], "meter": "6/8"},
]
NOTES = {
    "A": {"keys": "C4 0 1 90\nC4 0.5 0.5 90", "drums": "C2 0.5 0.5 100"},
    "B": {"keys": "E4- 0 1 90", "drums": "C2 3 0.5 100"},
    "C": {"keys": "C4 0.5 0.5 90"},
}


def test_sections_in_their_own_meter_with_swing_where_it_belongs():
    concept = {"meter": "4/4", "swing": 66.667, "parts": [{"name": "keys"}, {"name": "drums"}]}
    timelines = expand(SECTIONS, NOTES, 60.0, ["keys", "drums"], concept=concept)
    keys = timelines["keys"].events
    assert abs(keys[1].start_seconds - 0.66667) < 1e-4  # swung off-beat in 4/4
    b_start = 8.0  # 2 bars of 4/4 at 60 BPM
    assert abs(keys[2].start_seconds - b_start) < 1e-9 and keys[2].cents == -50
    c_start = b_start + 2 * 3.5
    assert abs(keys[3].start_seconds - (c_start + 0.5)) < 1e-9  # 6/8 already swings: left straight
    times = section_times(SECTIONS, 60.0, concept)
    assert [(item["first_bar"], item["last_bar"], item["meter"]) for item in times] == [(1, 2, "4/4"), (3, 4, "7/8"), (5, 5, "6/8")]
    assert abs(times[-1]["end_seconds"] - (c_start + 3)) < 1e-9


def test_humanizing_is_small_repeatable_and_can_be_switched_off_per_part():
    concept = {"humanize": 100, "parts": [{"name": "keys"}, {"name": "drums", "humanize": False}]}
    first = expand(SECTIONS[:1], NOTES, 60.0, ["keys", "drums"], concept=concept, seed="track")
    again = expand(SECTIONS[:1], NOTES, 60.0, ["keys", "drums"], concept=concept, seed="track")
    assert [(event.start_seconds, event.velocity) for event in first["keys"].events] == [(event.start_seconds, event.velocity) for event in again["keys"].events]
    assert all(abs(event.start_seconds - expected) < 0.05 for event, expected in zip(first["keys"].events, [0.0, 0.5]))
    assert [(event.start_seconds, event.velocity) for event in first["drums"].events] == [(0.5, 100)]


def test_quarter_tone_notes_sound_a_quarter_tone_lower():
    concept = {"meter": "4/4", "parts": [{"name": "lead", "instrument": "square_lead"}]}
    for text, expected in (("A4 0 2 100", 440.0), ("A4- 0 2 100", 440.0 * 2 ** (-50 / 1200))):
        timelines = expand([{"name": "A", "bars": 1, "parts": ["lead"]}], {"A": {"lead": text}}, 60.0, ["lead"], concept=concept)
        audio = pipeline.render_soundfont(timelines["lead"], catalog({})["square_lead"], 48000, 48000 * 2, pipeline.paths.default_soundfont())
        segment = audio[24000:72000, 0].astype(float)
        spectrum = numpy.abs(numpy.fft.rfft(segment * numpy.hanning(len(segment)), n=len(segment) * 8))
        frequency = numpy.fft.rfftfreq(len(segment) * 8, 1 / 48000)[spectrum.argmax()]
        assert abs(frequency - expected) < 2.0, (text, frequency, expected)


def test_midi_has_time_signatures_and_a_bent_track_for_quarter_tones(tmp_path):
    concept = {"meter": "4/4", "parts": [{"name": "keys", "instrument": "grand_piano"}, {"name": "drums", "instrument": "drum_kit"}]}
    timelines = expand(SECTIONS, NOTES, 60.0, ["keys", "drums"], concept=concept)
    path = tmp_path / "track.mid"
    pipeline._write_midi(path, concept, timelines, catalog({}), 60.0, SECTIONS)
    midi = pretty_midi.PrettyMIDI(str(path))
    assert [(change.numerator, change.denominator, round(change.time, 3)) for change in midi.time_signature_changes] == [(4, 4, 0.0), (7, 8, 8.0), (6, 8, 15.0)]
    tracks = {track.name: track for track in midi.instruments}
    assert set(tracks) == {"keys", "keys (-50 cents)", "drums"}
    assert [bend.pitch for bend in tracks["keys (-50 cents)"].pitch_bends] == [-2048]
    assert [note.pitch for note in tracks["keys (-50 cents)"].notes] == [64]


def _producer(concept):
    producer = Production.__new__(Production)
    producer.settings = {}
    producer.state = ProductionState(1, 1, 60.0, ["Ambient"], "")
    producer.state.concept = concept
    producer.state.bar_budget, producer.state.exact_tempo = timing.budget(60.0, float(concept["tempo"]), concept["meter"])
    producer.state.beat_budget = producer.state.bar_budget * timing.beats_per_bar(concept["meter"])
    return producer


def test_structure_budget_counts_beats_across_meter_changes():
    concept = {"meter": "4/4", "tempo": 60, "parts": [{"name": "keys"}]}
    producer = _producer(concept)  # 15 bars of 4/4 = 60 beats
    good = [{"name": "A", "bars": 11, "parts": ["keys"]}, {"name": "B", "bars": 4, "parts": ["keys"], "meter": "7/8"}, {"name": "C", "bars": 1, "parts": ["keys"], "meter": "2/4"}]
    assert producer._check_structure(good) == []
    bad_meter = [{"name": "A", "bars": 15, "parts": ["keys"], "meter": "4/3"}]
    assert any("bottom number" in problem for problem in producer._check_structure(bad_meter))
    repeat_changes_meter = [{"name": "A", "bars": 7, "parts": ["keys"]}, {"name": "A2", "bars": 7, "parts": ["keys"], "repeat_of": "A", "meter": "3/4"}, {"name": "C", "bars": 2, "parts": ["keys"], "meter": "5/4"}]
    assert any("keep the meter" in problem for problem in producer._check_structure(repeat_changes_meter))


def test_concept_checks_tempo_range_meter_and_feel():
    producer = _producer({"meter": "4/4", "tempo": 60, "parts": []})
    producer.state.genres_offered = ["Ambient"]
    base = {"genre": "Ambient", "parts": [{"name": "keys", "instrument": "grand_piano"}], "motif": "C4 0 1 90"}
    assert producer._check_concept({**base, "tempo": 20, "meter": "7/8", "swing": 66, "humanize": 30}) == []
    problems = producer._check_concept({**base, "tempo": 310, "meter": "7/3", "swing": 90, "humanize": -1, "swing_grid": "32nd"})
    assert len(problems) == 5, problems


def test_every_genre_card_has_a_group_a_valid_meter_a_tempo_in_range_and_real_instruments():
    import re

    from tidewell.producer import genre_catalog, genre_groups
    from tidewell.render.instruments import SOUNDFONT_INSTRUMENTS, TEXTURE_INSTRUMENTS

    identifiers = {instrument.identifier for instrument in SOUNDFONT_INSTRUMENTS + TEXTURE_INSTRUMENTS}
    cards = genre_catalog()
    assert len(cards) >= 80
    assert "Other" not in set(genre_groups().values())
    for name, path in cards.items():
        text = path.read_text(encoding="utf-8")
        meter = re.search(r"- Meter: ([0-9]+/[0-9]+)", text)
        assert meter, name
        timing.parse_meter(meter.group(1))
        numbers = [float(value) for value in re.search(r"- Tempo: ([0-9]+(?:-[0-9]+)?)", text).group(1).split("-")]
        low, high = numbers[0], numbers[-1]
        assert timing.TEMPO_RANGE[0] <= low <= high <= timing.TEMPO_RANGE[1], name
        unknown = {word for word in re.findall(r"\b[a-z0-9]+(?:_[a-z0-9]+)+\b", text)} - identifiers
        assert not unknown, (name, unknown)
