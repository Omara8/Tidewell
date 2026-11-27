import pytest

from tidewell import notes


def test_parses_names_numbers_and_swells():
    events = notes.parse("# comment\nC4 0 1 80\nF#3 1.5 0.5 64\n60 2 1 50\nswell 0 12 70\n// another comment\nBb2 4 4 40")
    assert [event.pitch for event in events] == [60, 54, 60, None, 46]
    assert events[3].kind == "swell"


def test_rejects_bad_lines():
    with pytest.raises(notes.NotationError):
        notes.parse("C4 0 1")
    with pytest.raises(notes.NotationError):
        notes.parse("H4 0 1 80")
    with pytest.raises(notes.NotationError):
        notes.parse("C4 0 0 80")
    with pytest.raises(notes.NotationError):
        notes.parse("C4 0 1 200")


def test_check_fits_reports_every_event_outside():
    events = notes.parse("C4 15 4 80\nD4 16 1 80\nE4 20 1 80")
    problems = notes.check_fits(events, 16)
    assert len(problems) == 2


def test_name_round_trip():
    for value in (21, 46, 60, 61, 108):
        assert notes.pitch_to_midi(notes.midi_to_name(value)) == value


def test_every_catalog_sound_exists_in_the_soundfont():
    import fluidsynth

    from tidewell import paths
    from tidewell.render import instruments

    synth = fluidsynth.Synth()
    soundfont = synth.sfload(str(paths.default_soundfont()))
    missing = [
        instrument.identifier
        for instrument in instruments.SOUNDFONT_INSTRUMENTS
        if not synth.sfpreset_name(soundfont, 128 if instrument.kind == "drums" else instrument.bank, instrument.program)
    ]
    synth.delete()
    assert missing == []
    identifiers = [instrument.identifier for instrument in instruments.SOUNDFONT_INSTRUMENTS + instruments.TEXTURE_INSTRUMENTS]
    assert len(identifiers) == len(set(identifiers))


def test_every_genre_card_has_a_name_and_tempo():
    from tidewell.producer import genre_card, genre_catalog

    catalog = genre_catalog()
    assert len(catalog) == 86
    for name in catalog:
        card = genre_card(name)
        assert card.startswith(f"# {name}")
        assert "Tempo:" in card
