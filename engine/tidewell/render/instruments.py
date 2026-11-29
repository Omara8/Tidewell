"""The instrument catalog the Concept agent picks from.

Soundfont instruments use General MIDI program numbers (bank 0) of the bundled GeneralUser GS soundfont.
Textures are synthesised by Tidewell itself from `swell` events. Plugin instruments are added at run time from
the user's plugin folder when Settings > Instrument sounds is set to plugins.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Instrument:
    identifier: str
    display: str
    kind: str  # soundfont | drums | texture | synth | sfz | plugin
    program: int = 0
    range_hint: str = ""
    plugin_path: str = ""
    bank: int = 0  # soundfont bank for melodic instruments; drum kits always use bank 128
    sfz_path: str = ""  # for kind "sfz": the program sfizz plays
    drums: bool = False  # for kind "sfz": a kit on the GM drum map (or a percussion map) rather than pitched notes
    amp: str = ""  # for kind "sfz": "" | clean | crunch | high_gain (Tidewell's guitar amp for clean DI guitars)
    tag: str = "free"  # licence tier: free | credit | license (Paid)
    group: str = ""  # picker group for library instruments
    library: str = ""  # library id for kind "sfz"
    transpose: int = 0  # for kind "sfz": semitones added to every note, for a program mapped in another octave
    unusable: str = ""  # for kind "plugin": why it can't load on this computer (e.g. Intel-only on Apple Silicon)
    preset_path: str = ""  # for kind "plugin": a preset file (.vstpreset, .aupreset) loaded before playing
    plugin_id: str = ""  # for kind "plugin": the plugin a preset sound belongs to (its own id for the plain plugin)
    recording: str = ""  # for kind "texture": a real recording in assets/recordings (empty = made by Tidewell in code)


# Every General MIDI instrument (bank 0), then GeneralUser GS's variation sounds (other banks), then its drum kits.
SOUNDFONT_INSTRUMENTS = [
    # keys
    Instrument("grand_piano", "Acoustic grand piano", "soundfont", 0, "A0-C8; soft melodies C4-C6"),
    Instrument("bright_piano", "Bright piano", "soundfont", 1, "A0-C8"),
    Instrument("electric_grand", "Electric grand piano (CP-70)", "soundfont", 2, "A0-C8"),
    Instrument("honky_tonk", "Honky-tonk piano (detuned saloon piano)", "soundfont", 3, "A0-C8"),
    Instrument("electric_piano", "Electric piano (Rhodes)", "soundfont", 4, "E1-E7; chords C3-C5"),
    Instrument("electric_piano_fm", "FM electric piano", "soundfont", 5, "E1-E7"),
    Instrument("harpsichord", "Harpsichord", "soundfont", 6, "F1-F6"),
    Instrument("clavinet", "Clavinet (funky plucked keys)", "soundfont", 7, "F1-E6"),
    # bells and mallets
    Instrument("celesta", "Celesta", "soundfont", 8, "C4-C8; sparkles"),
    Instrument("glockenspiel", "Glockenspiel", "soundfont", 9, "G5-C8"),
    Instrument("music_box", "Music box", "soundfont", 10, "C4-C7"),
    Instrument("vibraphone", "Vibraphone", "soundfont", 11, "F3-F6"),
    Instrument("marimba", "Marimba", "soundfont", 12, "C2-C7"),
    Instrument("xylophone", "Xylophone", "soundfont", 13, "F4-C8"),
    Instrument("tubular_bells", "Tubular bells", "soundfont", 14, "C4-F5"),
    Instrument("dulcimer", "Hammered dulcimer", "soundfont", 15, "C3-C6"),
    # organ and accordion
    Instrument("drawbar_organ", "Drawbar organ (Hammond)", "soundfont", 16, "C2-C7; jazz, gospel, soul"),
    Instrument("percussive_organ", "Percussive organ", "soundfont", 17, "C2-C7"),
    Instrument("rock_organ", "Rock organ (overdriven Hammond)", "soundfont", 18, "C2-C7; classic and hard rock"),
    Instrument("church_organ", "Church pipe organ", "soundfont", 19, "C1-C7; hymns, epic, dark"),
    Instrument("reed_organ", "Reed organ (harmonium)", "soundfont", 20, "C2-C6"),
    Instrument("accordion", "Accordion", "soundfont", 21, "F2-A5"),
    Instrument("harmonica", "Harmonica", "soundfont", 22, "C4-C6"),
    Instrument("bandoneon", "Bandoneon (tango accordion)", "soundfont", 23, "C2-C6; tango"),
    # guitars
    Instrument("nylon_guitar", "Nylon-string guitar", "soundfont", 24, "E2-B5"),
    Instrument("steel_guitar", "Steel-string guitar", "soundfont", 25, "E2-B5"),
    Instrument("jazz_guitar", "Jazz guitar (hollow body)", "soundfont", 26, "E2-E6"),
    Instrument("clean_guitar", "Clean electric guitar", "soundfont", 27, "E2-E6"),
    Instrument("muted_guitar", "Palm-muted guitar", "soundfont", 28, "E2-E5"),
    Instrument("overdrive_guitar", "Overdriven electric guitar (crunch)", "soundfont", 29, "E2-E6; rock riffs, power chords"),
    Instrument("distortion_guitar", "Distorted electric guitar (high gain)", "soundfont", 30, "D2-E6; metal and hard rock riffs, power chords (root + fifth)"),
    Instrument("guitar_harmonics", "Guitar harmonics", "soundfont", 31, "E3-E7; bell-like accents"),
    # basses
    Instrument("acoustic_bass", "Acoustic bass", "soundfont", 32, "E1-G3"),
    Instrument("finger_bass", "Fingered electric bass", "soundfont", 33, "E1-G3"),
    Instrument("pick_bass", "Picked electric bass (punk, rock, metal)", "soundfont", 34, "E1-G3"),
    Instrument("fretless_bass", "Fretless bass", "soundfont", 35, "E1-G3"),
    Instrument("slap_bass", "Slap bass 1 (funk)", "soundfont", 36, "E1-G3"),
    Instrument("slap_bass_2", "Slap bass 2 (funk)", "soundfont", 37, "E1-G3"),
    Instrument("synth_bass", "Synth bass", "soundfont", 38, "C1-C4"),
    Instrument("synth_bass_2", "Synth bass 2 (round)", "soundfont", 39, "C1-C4"),
    # solo strings
    Instrument("violin", "Solo violin", "soundfont", 40, "G3-A7; singing lines G4-E6"),
    Instrument("viola", "Solo viola", "soundfont", 41, "C3-E6"),
    Instrument("cello", "Solo cello", "soundfont", 42, "C2-A5; warm melodies C3-A4"),
    Instrument("double_bass", "Double bass (bowed)", "soundfont", 43, "E1-G3"),
    Instrument("tremolo_strings", "Tremolo strings", "soundfont", 44, "C2-C7; shimmering tension"),
    Instrument("pizzicato_strings", "Pizzicato strings", "soundfont", 45, "C2-C7; plucked, short notes"),
    Instrument("harp", "Orchestral harp", "soundfont", 46, "C1-G7; arpeggios"),
    Instrument("timpani", "Timpani", "soundfont", 47, "D2-A3; soft rolls and swells at peaks"),
    # ensembles and choir
    Instrument("strings", "String ensemble", "soundfont", 48, "C2-C7"),
    Instrument("slow_strings", "Slow string ensemble", "soundfont", 49, "C2-C7; soft swells"),
    Instrument("synth_strings", "Synth strings", "soundfont", 50, "C2-C7"),
    Instrument("synth_strings_2", "Synth strings 2", "soundfont", 51, "C2-C7"),
    Instrument("choir_aahs", "Choir aahs (wordless)", "soundfont", 52, "C3-C6"),
    Instrument("voice_oohs", "Voice oohs (wordless)", "soundfont", 53, "C3-C6"),
    Instrument("synth_voice", "Synth voice", "soundfont", 54, "C3-C6"),
    Instrument("orchestra_hit", "Orchestra hit (one big stab)", "soundfont", 55, "C3-C5; accents only"),
    # brass
    Instrument("trumpet", "Trumpet", "soundfont", 56, "F#3-D6; fanfares, jazz, ska"),
    Instrument("trombone", "Trombone", "soundfont", 57, "E2-F5"),
    Instrument("tuba", "Tuba", "soundfont", 58, "D1-F4"),
    Instrument("muted_trumpet", "Muted trumpet", "soundfont", 59, "E3-C6"),
    Instrument("french_horn", "French horn", "soundfont", 60, "B1-F5"),
    Instrument("brass_section", "Brass section", "soundfont", 61, "F2-C6; funk and soul hits, big band"),
    Instrument("synth_brass", "Synth brass", "soundfont", 62, "C2-C6; 80s stabs"),
    Instrument("synth_brass_2", "Synth brass 2", "soundfont", 63, "C2-C6"),
    # reeds
    Instrument("soprano_sax", "Soprano sax", "soundfont", 64, "G#3-E6"),
    Instrument("alto_sax", "Alto sax", "soundfont", 65, "C#3-A5"),
    Instrument("tenor_sax", "Tenor sax", "soundfont", 66, "G#2-E5"),
    Instrument("baritone_sax", "Baritone sax", "soundfont", 67, "C#2-A4; funk and big-band bass lines"),
    Instrument("oboe", "Oboe", "soundfont", 68, "Bb3-G6"),
    Instrument("english_horn", "English horn", "soundfont", 69, "E3-C6"),
    Instrument("bassoon", "Bassoon", "soundfont", 70, "Bb1-Eb5"),
    Instrument("clarinet", "Clarinet", "soundfont", 71, "D3-Bb6"),
    # flutes and pipes
    Instrument("piccolo", "Piccolo", "soundfont", 72, "D5-C8"),
    Instrument("flute", "Flute", "soundfont", 73, "C4-C7"),
    Instrument("recorder", "Recorder", "soundfont", 74, "C5-D7"),
    Instrument("pan_flute", "Pan flute", "soundfont", 75, "C4-C7"),
    Instrument("blown_bottle", "Blown bottle", "soundfont", 76, "C4-C6"),
    Instrument("shakuhachi", "Shakuhachi (Japanese bamboo flute)", "soundfont", 77, "D4-D7"),
    Instrument("whistle", "Whistle", "soundfont", 78, "C5-C7"),
    Instrument("ocarina", "Ocarina", "soundfont", 79, "C4-C7"),
    # synth leads
    Instrument("square_lead", "Square lead synth", "soundfont", 80, "C3-C7"),
    Instrument("saw_lead", "Saw lead synth", "soundfont", 81, "C3-C7"),
    Instrument("calliope_lead", "Calliope lead", "soundfont", 82, "C3-C7"),
    Instrument("chiff_lead", "Chiff lead", "soundfont", 83, "C3-C7"),
    Instrument("charang_lead", "Charang lead (distorted synth guitar)", "soundfont", 84, "C2-C6"),
    Instrument("voice_lead", "Voice lead", "soundfont", 85, "C3-C6"),
    Instrument("fifths_lead", "Fifths lead (power-chord synth)", "soundfont", 86, "C2-C6"),
    Instrument("bass_lead", "Bass and lead synth", "soundfont", 87, "C1-C5; EDM, synthwave"),
    # synth pads
    Instrument("new_age_pad", "New age pad", "soundfont", 88, "C2-C6"),
    Instrument("warm_pad", "Warm pad", "soundfont", 89, "C2-C6"),
    Instrument("polysynth_pad", "Polysynth pad", "soundfont", 90, "C2-C6"),
    Instrument("choir_pad", "Choir pad", "soundfont", 91, "C2-C6"),
    Instrument("bowed_pad", "Bowed glass pad", "soundfont", 92, "C2-C6"),
    Instrument("metallic_pad", "Metallic pad", "soundfont", 93, "C2-C6"),
    Instrument("halo_pad", "Halo pad", "soundfont", 94, "C2-C6"),
    Instrument("sweep_pad", "Sweep pad", "soundfont", 95, "C2-C6"),
    # synth effects
    Instrument("ice_rain", "Ice rain (glassy rain-like pad)", "soundfont", 96, "C3-C6"),
    Instrument("soundtrack_fx", "Soundtrack FX", "soundfont", 97, "C2-C6"),
    Instrument("crystal", "Crystal FX", "soundfont", 98, "C4-C7; bell-like sparkles"),
    Instrument("atmosphere", "Atmosphere FX", "soundfont", 99, "C3-C6"),
    Instrument("brightness_fx", "Brightness FX", "soundfont", 100, "C3-C6"),
    Instrument("goblins_fx", "Goblins FX (eerie)", "soundfont", 101, "C2-C6; horror, dark ambient"),
    Instrument("echoes_fx", "Echoes FX", "soundfont", 102, "C3-C6"),
    Instrument("sci_fi_fx", "Sci-fi FX", "soundfont", 103, "C3-C6"),
    # world
    Instrument("sitar", "Sitar", "soundfont", 104, "C3-C6; drones and slow bends"),
    Instrument("banjo", "Banjo", "soundfont", 105, "C3-C6"),
    Instrument("shamisen", "Shamisen (Japanese lute)", "soundfont", 106, "C3-C6"),
    Instrument("koto", "Koto (Japanese zither)", "soundfont", 107, "C3-C6"),
    Instrument("kalimba", "Kalimba", "soundfont", 108, "C4-C7"),
    Instrument("bagpipe", "Bagpipe", "soundfont", 109, "G4-A5; Celtic, with a drone"),
    Instrument("fiddle", "Fiddle (folk violin)", "soundfont", 110, "G3-E6; Celtic, country, bluegrass"),
    Instrument("shanai", "Shehnai (Indian reed)", "soundfont", 111, "C4-C6"),
    # percussion
    Instrument("tinkle_bell", "Tinkle bell", "soundfont", 112, "C5-C7"),
    Instrument("agogo", "Agogo bells", "soundfont", 113, "C4-C6; samba"),
    Instrument("steel_drums", "Steel drums", "soundfont", 114, "C4-C6"),
    Instrument("woodblock", "Woodblock (pitched)", "soundfont", 115, "C4-C6"),
    Instrument("taiko", "Taiko drum (pitched, play one low note)", "soundfont", 116, "C2-C4"),
    Instrument("melodic_tom", "Melodic tom", "soundfont", 117, "C2-C5"),
    Instrument("synth_drum", "Synth drum (pitched)", "soundfont", 118, "C2-C5; 80s toms"),
    Instrument("reverse_cymbal", "Reverse cymbal (swell into a hit)", "soundfont", 119, "C4; one note before a downbeat"),
    # nature and effects
    Instrument("fret_noise", "Guitar fret noise", "soundfont", 120, "C4"),
    Instrument("breath_noise", "Breath noise", "soundfont", 121, "C4"),
    Instrument("seashore", "Seashore (sampled surf; hold long notes, overlap them for continuous sea)", "soundfont", 122, "C3-C5; C4 is natural"),
    Instrument("birds", "Birds (sampled birdsong; short or held notes)", "soundfont", 123, "C4-C6"),
    Instrument("telephone", "Telephone ring", "soundfont", 124, "C4"),
    Instrument("helicopter", "Helicopter", "soundfont", 125, "C4"),
    Instrument("applause", "Applause", "soundfont", 126, "C4"),
    Instrument("gunshot", "Gunshot", "soundfont", 127, "C4"),
    # variation sounds: same General MIDI family, different bank
    Instrument("synth_bass_101", "Synth bass 101 (classic analog)", "soundfont", 38, "C1-C4", bank=1),
    Instrument("tremolo_strings_mono", "Tremolo strings (mono)", "soundfont", 44, "C2-C7", bank=1),
    Instrument("fast_strings_mono", "Fast strings (mono)", "soundfont", 48, "C2-C7", bank=1),
    Instrument("slow_strings_mono", "Slow strings (mono)", "soundfont", 49, "C2-C7", bank=1),
    Instrument("concert_choir", "Concert choir", "soundfont", 52, "C3-C6", bank=1),
    Instrument("trumpet_2", "Trumpet 2", "soundfont", 56, "F#3-D6", bank=1),
    Instrument("trombone_2", "Trombone 2", "soundfont", 57, "E2-F5", bank=1),
    Instrument("solo_french_horn", "Solo French horn", "soundfont", 60, "B1-F5", bank=1),
    Instrument("brass_section_mono", "Brass section (mono)", "soundfont", 61, "F2-C6", bank=1),
    Instrument("square_wave", "Square wave (pure chiptune)", "soundfont", 80, "C3-C7; 8-bit games", bank=1),
    Instrument("saw_wave", "Saw wave (pure)", "soundfont", 81, "C2-C7", bank=1),
    Instrument("synth_mallet", "Synth mallet", "soundfont", 98, "C3-C7", bank=1),
    Instrument("cut_noise", "Cut noise", "soundfont", 120, "C4", bank=1),
    Instrument("key_click", "Flute key click", "soundfont", 121, "C4", bank=1),
    Instrument("rain_sample", "Rain (sampled)", "soundfont", 122, "C4; hold long notes", bank=1),
    Instrument("dog", "Dog bark", "soundfont", 123, "C4", bank=1),
    Instrument("telephone_2", "Telephone 2", "soundfont", 124, "C4", bank=1),
    Instrument("car_engine", "Car engine", "soundfont", 125, "C4", bank=1),
    Instrument("laughing", "Laughing", "soundfont", 126, "C4", bank=1),
    Instrument("machine_gun", "Machine gun", "soundfont", 127, "C4", bank=1),
    Instrument("echo_pan", "Echo pan", "soundfont", 102, "C3-C6", bank=2),
    Instrument("string_slap", "String slap", "soundfont", 120, "C3-C5", bank=2),
    Instrument("thunder", "Thunder", "soundfont", 122, "C4; storms", bank=2),
    Instrument("horse_gallop", "Horse gallop", "soundfont", 123, "C4", bank=2),
    Instrument("door_creaking", "Door creaking", "soundfont", 124, "C4", bank=2),
    Instrument("car_stop", "Car stop", "soundfont", 125, "C4", bank=2),
    Instrument("scream", "Scream", "soundfont", 126, "C4", bank=2),
    Instrument("laser_gun", "Laser gun", "soundfont", 127, "C4", bank=2),
    Instrument("wind", "Wind (sampled)", "soundfont", 122, "C4; hold long notes", bank=3),
    Instrument("bird_2", "Bird 2", "soundfont", 123, "C4-C6", bank=3),
    Instrument("door", "Door", "soundfont", 124, "C4", bank=3),
    Instrument("car_pass", "Car pass", "soundfont", 125, "C4", bank=3),
    Instrument("punch", "Punch", "soundfont", 126, "C4", bank=3),
    Instrument("explosion", "Explosion", "soundfont", 127, "C4", bank=3),
    Instrument("stream", "Stream (running water)", "soundfont", 122, "C4; hold long notes", bank=4),
    Instrument("scratch", "Scratch (turntable)", "soundfont", 124, "C3-C5; hip-hop", bank=4),
    Instrument("car_crash", "Car crash", "soundfont", 125, "C4", bank=4),
    Instrument("heart_beat", "Heart beat", "soundfont", 126, "C4", bank=4),
    Instrument("bubbles", "Bubbles", "soundfont", 122, "C4", bank=5),
    Instrument("windchime", "Wind chime", "soundfont", 124, "C4-C6", bank=5),
    Instrument("siren", "Siren", "soundfont", 125, "C4", bank=5),
    Instrument("footsteps", "Footsteps", "soundfont", 126, "C4", bank=5),
    Instrument("train", "Train", "soundfont", 125, "C4", bank=6),
    Instrument("jet_plane", "Jet plane", "soundfont", 125, "C4", bank=7),
    Instrument("chorused_tine_ep", "Chorused tine electric piano", "soundfont", 4, "E1-E7; neo-soul, lo-fi", bank=8),
    Instrument("chorused_fm_ep", "Chorused FM electric piano", "soundfont", 5, "E1-E7; 80s ballads", bank=8),
    Instrument("coupled_harpsichord", "Coupled harpsichord", "soundfont", 6, "F1-F6", bank=8),
    Instrument("church_bells", "Church bells", "soundfont", 14, "C3-C5", bank=8),
    Instrument("detuned_tonewheel_organ", "Detuned tonewheel organ", "soundfont", 16, "C2-C7", bank=8),
    Instrument("detuned_percussive_organ", "Detuned percussive organ", "soundfont", 17, "C2-C7", bank=8),
    Instrument("pipe_organ_2", "Pipe organ 2", "soundfont", 19, "C1-C7", bank=8),
    Instrument("italian_accordion", "Italian accordion (musette)", "soundfont", 21, "F2-A5; French and Italian folk", bank=8),
    Instrument("ukulele", "Ukulele", "soundfont", 24, "C4-A5", bank=8),
    Instrument("twelve_string_guitar", "12-string guitar", "soundfont", 25, "E2-B5; folk rock strumming", bank=8),
    Instrument("hawaiian_guitar", "Hawaiian slide guitar", "soundfont", 26, "E2-E6", bank=8),
    Instrument("chorused_clean_guitar", "Chorused clean guitar", "soundfont", 27, "E2-E6; 80s, indie, dream pop", bank=8),
    Instrument("funk_guitar", "Funk guitar (muted scratch)", "soundfont", 28, "E2-E5; funk and disco rhythm", bank=8),
    Instrument("feedback_guitar", "Feedback guitar", "soundfont", 30, "E2-E6; sustained rock leads", bank=8),
    Instrument("guitar_feedback", "Guitar feedback (howl)", "soundfont", 31, "E3-E6", bank=8),
    Instrument("acid_bass", "Acid bass (303-style)", "soundfont", 38, "C1-C4; acid house, techno", bank=8),
    Instrument("beef_fm_bass", "Beef FM bass", "soundfont", 39, "C1-C4", bank=8),
    Instrument("orchestra_pad", "Orchestra pad", "soundfont", 48, "C2-C6", bank=8),
    Instrument("synth_strings_3", "Synth strings 3", "soundfont", 50, "C2-C7", bank=8),
    Instrument("brass_section_2", "Brass section 2", "soundfont", 61, "F2-C6", bank=8),
    Instrument("synth_brass_3", "Synth brass 3", "soundfont", 62, "C2-C6", bank=8),
    Instrument("synth_brass_4", "Synth brass 4", "soundfont", 63, "C2-C6", bank=8),
    Instrument("sine_wave", "Sine wave (pure)", "soundfont", 80, "C2-C7; sub bass, soft leads", bank=8),
    Instrument("doctor_solo", "Doctor solo lead", "soundfont", 81, "C3-C7", bank=8),
    Instrument("taisho_koto", "Taisho koto", "soundfont", 107, "C3-C6", bank=8),
    Instrument("castanets", "Castanets", "soundfont", 115, "C4; flamenco", bank=8),
    Instrument("concert_bass_drum", "Concert bass drum", "soundfont", 116, "C2-C3; orchestral hits", bank=8),
    Instrument("melodic_tom_2", "Melodic tom 2", "soundfont", 117, "C2-C5", bank=8),
    Instrument("tom_808", "808 tom", "soundfont", 118, "C2-C5; hip-hop, trap", bank=8),
    Instrument("starship", "Starship", "soundfont", 125, "C4", bank=8),
    Instrument("carillon", "Carillon", "soundfont", 14, "C3-C6", bank=9),
    Instrument("burst_noise", "Burst noise", "soundfont", 125, "C4", bank=9),
    Instrument("piano_and_strings_fade", "Piano and strings (strings fade in)", "soundfont", 0, "A0-C8; ballads", bank=11),
    Instrument("piano_and_strings", "Piano and strings (sustained)", "soundfont", 1, "A0-C8; ballads", bank=11),
    Instrument("tine_and_fm_eps", "Tine and FM electric pianos", "soundfont", 4, "E1-E7", bank=11),
    Instrument("piano_and_fm_ep", "Piano and FM electric piano", "soundfont", 5, "A0-C8", bank=11),
    Instrument("harpsichord_flat", "Harpsichord (no velocity)", "soundfont", 6, "F1-F6", bank=11),
    Instrument("tinkling_bells", "Tinkling bells", "soundfont", 8, "C4-C8", bank=11),
    Instrument("vibraphone_no_tremolo", "Vibraphone (no tremolo)", "soundfont", 11, "F3-F6; jazz", bank=11),
    Instrument("bell_tower", "Bell tower", "soundfont", 14, "C3-C5", bank=11),
    Instrument("tonewheel_organ_flat", "Tonewheel organ (no velocity)", "soundfont", 16, "C2-C7", bank=11),
    Instrument("percussive_organ_flat", "Percussive organ (no velocity)", "soundfont", 17, "C2-C7", bank=11),
    Instrument("rock_organ_flat", "Rock organ (no velocity)", "soundfont", 18, "C2-C7", bank=11),
    Instrument("pipe_organ_flat", "Pipe organ (no velocity)", "soundfont", 19, "C1-C7", bank=11),
    Instrument("reed_organ_flat", "Reed organ (no velocity)", "soundfont", 20, "C2-C6", bank=11),
    Instrument("wah_guitar", "Wah guitar", "soundfont", 29, "E2-E6; funk, 70s rock", bank=11),
    Instrument("techno_bass", "Techno bass", "soundfont", 38, "C1-C4", bank=11),
    Instrument("pulse_bass", "Pulse bass", "soundfont", 39, "C1-C4", bank=11),
    Instrument("velocity_strings", "Velocity strings", "soundfont", 49, "C2-C7", bank=11),
    Instrument("synth_strings_4", "Synth strings 4", "soundfont", 50, "C2-C7", bank=11),
    Instrument("synth_strings_5", "Synth strings 5", "soundfont", 51, "C2-C7", bank=11),
    Instrument("brass_section_3", "Brass section 3", "soundfont", 61, "F2-C6", bank=11),
    Instrument("whistling", "Whistling (human)", "soundfont", 78, "C5-C7; westerns, folk", bank=11),
    Instrument("sawtooth_stab", "Sawtooth stab", "soundfont", 81, "C3-C6; trance, house", bank=11),
    Instrument("harpsichord_pad", "Harpsichord pad", "soundfont", 88, "C2-C6", bank=11),
    Instrument("solar_wind", "Solar wind pad", "soundfont", 89, "C2-C6", bank=11),
    Instrument("mystery_pad", "Mystery pad", "soundfont", 96, "C2-C6", bank=11),
    Instrument("synth_chime", "Synth chime", "soundfont", 98, "C4-C7", bank=11),
    Instrument("bright_saw_stack", "Bright saw stack (supersaw)", "soundfont", 100, "C2-C6; trance, EDM chords", bank=11),
    Instrument("cymbal_crash_pitched", "Cymbal crash (pitched)", "soundfont", 119, "C4", bank=11),
    Instrument("filter_snap", "Filter snap", "soundfont", 121, "C4", bank=11),
    Instrument("howling_winds", "Howling winds", "soundfont", 122, "C4; hold long notes", bank=11),
    Instrument("interference", "Interference", "soundfont", 127, "C4", bank=11),
    Instrument("bell_piano", "Bell piano", "soundfont", 0, "A0-C8", bank=12),
    Instrument("bell_tine_ep", "Bell tine electric piano", "soundfont", 4, "E1-E7", bank=12),
    Instrument("coupled_harpsichord_flat", "Coupled harpsichord (no velocity)", "soundfont", 6, "F1-F6", bank=12),
    Instrument("christmas_bells", "Christmas bells", "soundfont", 10, "C4-C7; holiday", bank=12),
    Instrument("detuned_tonewheel_organ_flat", "Detuned tonewheel organ (no velocity)", "soundfont", 16, "C2-C7", bank=12),
    Instrument("detuned_percussive_organ_flat", "Detuned percussive organ (no velocity)", "soundfont", 17, "C2-C7", bank=12),
    Instrument("pipe_organ_2_flat", "Pipe organ 2 (no velocity)", "soundfont", 19, "C1-C7", bank=12),
    Instrument("clean_guitar_2", "Clean guitar 2", "soundfont", 27, "E2-E6", bank=12),
    Instrument("mean_saw_bass", "Mean saw bass", "soundfont", 38, "C1-C4; dubstep, EDM", bank=12),
    Instrument("full_orchestra", "Full orchestra", "soundfont", 48, "C2-C6; epic, trailers", bank=12),
    Instrument("velocity_strings_mono", "Velocity strings (mono)", "soundfont", 49, "C2-C7", bank=12),
    Instrument("square_lead_2", "Square lead 2", "soundfont", 80, "C3-C7", bank=12),
    Instrument("saw_lead_2", "Saw lead 2", "soundfont", 81, "C3-C7", bank=12),
    Instrument("fantasia_2", "Fantasia 2 pad", "soundfont", 88, "C2-C6", bank=12),
    Instrument("solar_wind_2", "Solar wind 2 pad", "soundfont", 89, "C2-C6", bank=12),
    Instrument("tambourine_pitched", "Tambourine (pitched)", "soundfont", 119, "C4", bank=12),
    Instrument("white_noise_wave", "White noise wave", "soundfont", 122, "C4; risers and sweeps", bank=12),
    Instrument("shooting_star", "Shooting star", "soundfont", 127, "C4", bank=12),
    Instrument("woodwind_choir", "Woodwind choir", "soundfont", 48, "C3-C6", bank=13),
    Instrument("square_lead_3", "Square lead 3", "soundfont", 80, "C3-C7", bank=13),
    Instrument("saw_lead_3", "Saw lead 3", "soundfont", 81, "C3-C7", bank=13),
    Instrument("night_vision", "Night vision pad", "soundfont", 88, "C2-C6", bank=13),
    Instrument("mandolin", "Mandolin", "soundfont", 25, "G3-A6; bluegrass, Italian folk, tremolo picking", bank=16),
    Instrument("tin_whistle", "Tin whistle (Irish)", "soundfont", 75, "D5-D7; Celtic", bank=24),
    Instrument("tin_whistle_plain", "Tin whistle (plain)", "soundfont", 75, "D5-D7", bank=25),
    Instrument("tin_whistle_ornamented", "Tin whistle (ornamented)", "soundfont", 75, "D5-D7; Celtic", bank=26),
    # drum kits (all use the General MIDI drum map)
    Instrument("drum_kit", "Standard drum kit (GM drum map: 36 kick, 38 snare, 37 rim, 42 closed hat, 46 open hat, 49 crash, 51 ride; hand percussion 60-64 bongos and congas, 69 cabasa, 70 maracas, 75 claves, 82 shaker)", "drums", 0),
    Instrument("standard_kit_2", "Standard drum kit 2 (same GM drum map, punchier)", "drums", 1),
    Instrument("standard_kit_3", "Standard drum kit 3 (same GM drum map, tighter)", "drums", 2),
    Instrument("room_kit", "Room drum kit (warm, roomy, same GM drum map)", "drums", 8),
    Instrument("power_kit", "Power drum kit (big, gated, same GM drum map; rock, metal, 80s)", "drums", 16),
    Instrument("electronic_kit", "Electronic drum kit (Simmons-style, same GM drum map; 80s, synthpop)", "drums", 24),
    Instrument("drum_machine", "808/909 drum machine (same GM drum map, electronic)", "drums", 25),
    Instrument("dance_kit", "Dance drum kit (same GM drum map; house, techno, EDM)", "drums", 26),
    Instrument("jazz_kit", "Jazz drum kit (same GM drum map, light)", "drums", 32),
    Instrument("brush_kit", "Brush drum kit (same GM drum map, soft)", "drums", 40),
    Instrument("orchestral_kit", "Orchestral percussion (GM drum map: 41-53 concert toms and timpani-style hits, 49 cymbal, 52 gong-like)", "drums", 48),
    Instrument("sfx_kit", "Sound effects kit (one effect per key, keys 39-85; not a drum kit)", "drums", 56),
    Instrument("cm64_kit", "CM-64 kit (vintage Roland MT-32 era drums, same GM drum map)", "drums", 127),
]

TEXTURE_INSTRUMENTS = [
    Instrument("ocean_waves", "Ocean waves, a real recording (each swell = a stretch of sea, faded in and out)", "texture", recording="ocean_waves.flac"),
    Instrument("rain", "Rain, a real recording (each swell = a stretch of rain, faded in and out)", "texture", recording="rain.flac"),
    Instrument("vinyl", "Vinyl crackle, made by Tidewell (each swell = a stretch of crackle)", "texture"),
]


# Synths Tidewell makes itself in code (render/synths.py): free, nothing to download, and they move like a real
# analog synth instead of the General MIDI set's static waveforms. The program is the closest General MIDI
# program, used only for the MIDI file.
SYNTH_PROGRAMS = {"tidewell_warm_pad": 89, "tidewell_glass_pad": 92, "tidewell_string_machine": 50, "tidewell_dark_drone": 95,
                  "tidewell_analog_bass": 38, "tidewell_sub_bass": 38, "tidewell_soft_lead": 81, "tidewell_square_lead": 80,
                  "tidewell_soft_keys": 5, "tidewell_pluck": 84}


def synth_instruments() -> list[Instrument]:
    from .synths import DISPLAY

    return [Instrument(identifier, display, "synth", SYNTH_PROGRAMS.get(identifier, 0), range_hint=range_hint, group=group)
            for identifier, (display, range_hint, group) in DISPLAY.items()]


# Small realistic SFZ sounds Tidewell ships itself: always in the catalog, no download needed (sfizz plays them; it is
# fetched on first use if it isn't there yet). Each also stands in for standard sounds on a Realistic track.
def builtin_sfz_instruments() -> list[Instrument]:
    from .. import paths

    return [
        Instrument("martin_acoustic_guitar", "Steel-string acoustic guitar (Martin HD28) — realistic, built in", "sfz", range_hint="E2-B5; fingerpicking, arpeggios and strums",
                   sfz_path=str(paths.builtin_sfz("martin-hd28/martin-hd28.sfz")), tag="free", group="Guitars", library="builtin"),
    ]


# Standard sound id -> the built-in realistic sound that plays it on a Realistic track.
BUILTIN_STAND_INS = {"steel_guitar": "martin_acoustic_guitar"}
# Built-in realistic sound -> the standard sound it falls back to when the sfizz player can't be had (offline).
BUILTIN_FALLBACKS = {"martin_acoustic_guitar": "steel_guitar"}


# Mach-O processor types (mach/machine.h): what a macOS plugin's program was built for.
MACH_PROCESSORS = {0x01000007: "x86_64", 0x0100000C: "arm64", 0x07: "i386"}


def mac_architectures(bundle: Path) -> set[str]:
    """The processors a macOS plugin bundle's program was built for (a universal one has several), read from its
    Mach-O header. Empty when the bundle has no readable program (then nothing is assumed)."""
    import struct

    programs = sorted((bundle / "Contents" / "MacOS").glob("*")) if (bundle / "Contents" / "MacOS").is_dir() else []
    for program in programs:
        try:
            header = program.read_bytes()[:4096]
        except OSError:
            continue
        if len(header) < 8:
            continue
        magic = struct.unpack(">I", header[:4])[0]
        if magic in (0xCAFEBABE, 0xCAFEBABF):  # universal: a list of (processor, …) entries
            count = struct.unpack(">I", header[4:8])[0]
            size = 32 if magic == 0xCAFEBABF else 20
            return {MACH_PROCESSORS.get(struct.unpack(">I", header[8 + index * size:12 + index * size])[0], "other") for index in range(min(count, 16)) if 12 + index * size <= len(header)}
        if magic in (0xCFFAEDFE, 0xCEFAEDFE):  # a single-processor program (little-endian header)
            return {MACH_PROCESSORS.get(struct.unpack("<I", header[4:8])[0], "other")}
    return set()


def plugin_problem(path: Path) -> str:
    """Why a plugin can't load here, in plain words, or "" when it can. On an Apple Silicon Mac, Tidewell's Python is
    an ARM program and can only load plugins built for Apple Silicon (an Intel-only plugin needs Rosetta, which a
    plugin inside an ARM program can't use)."""
    import platform
    import sys

    if sys.platform != "darwin" or platform.machine() != "arm64":
        return ""
    found = mac_architectures(path)
    if found and "arm64" not in found:
        return "Intel-only: this plugin has no Apple Silicon version, so it can't load on this Mac. Check its maker's site for a Universal or Apple Silicon build."
    return ""


def standard_plugin_folders() -> list[Path]:
    """Where plugin installers put instruments on this system (scanned automatically, plus the folders the listener
    adds in Settings)."""
    import sys

    home = Path.home()
    if sys.platform == "win32":
        return [Path(r"C:\Program Files\Common Files\VST3")]
    if sys.platform == "darwin":
        return [Path("/Library/Audio/Plug-Ins/VST3"), home / "Library/Audio/Plug-Ins/VST3",
                Path("/Library/Audio/Plug-Ins/Components"), home / "Library/Audio/Plug-Ins/Components"]
    return [home / ".vst3", Path("/usr/lib/vst3"), Path("/usr/local/lib/vst3")]


def plugin_identifier(path: Path) -> str:
    return "plugin_" + "".join(character.lower() if character.isalnum() else "_" for character in path.stem)


def is_instrument_bundle(path: Path) -> bool:
    """False only when the bundle says it holds no instrument: a VST3's moduleinfo.json lists its classes with
    sub-categories ("Instrument" or "Fx"), and an Audio Unit's Info.plist gives its type ("aumu" is an instrument).
    A bundle that says nothing is kept, so no instrument is ever hidden by mistake."""
    import json
    import plistlib

    info = path / "Contents" / "Resources" / "moduleinfo.json"
    if info.is_file():
        try:
            classes = json.loads(info.read_text(encoding="utf-8", errors="replace")).get("Classes", [])
            categories = " ".join(" ".join(item.get("Sub Categories", []) if isinstance(item.get("Sub Categories"), list) else [str(item.get("Sub Categories", ""))]) for item in classes)
            if classes and "Instrument" not in categories and "Synth" not in categories:
                return False
        except (OSError, ValueError):
            pass
    plist = path / "Contents" / "Info.plist"
    if path.suffix == ".component" and plist.is_file():
        try:
            components = plistlib.loads(plist.read_bytes()).get("AudioComponents", [])
            if components and not any(item.get("type") in ("aumu", "aumf") for item in components):
                return False
        except Exception:  # noqa: BLE001 - an unreadable plist says nothing
            pass
    return True


def find_plugin_instruments(folders: list[str] | str, tags: dict | None = None) -> list[Instrument]:
    """VST3 instruments in the given folders (AU components too on macOS), each listed once. Their tier is whatever
    the listener set in Settings; untagged plugins count as Paid. A plugin that can't load on this computer
    (Intel-only on an Apple Silicon Mac) is listed with the reason in `unusable`, and kept out of the catalog."""
    if isinstance(folders, str):
        folders = [folders] if folders else []
    key = (tuple(folders), tuple(sorted((tags or {}).items())))
    cached = _PLUGIN_SCANS.get(key)
    if cached and time.monotonic() - cached[0] < PLUGIN_SCAN_SECONDS:
        return list(cached[1])
    found: dict[str, Instrument] = {}
    for path in _plugin_bundles(folders):
        if True:
            identifier = plugin_identifier(path)
            if identifier in found or not is_instrument_bundle(path):
                continue
            found[identifier] = Instrument(identifier, f"{path.stem} (your plugin)", "plugin", plugin_path=str(path), tag=(tags or {}).get(identifier, "license"),
                                           unusable=plugin_problem(path), plugin_id=identifier)
    _PLUGIN_SCANS[key] = (time.monotonic(), list(found.values()))
    return list(found.values())


PLUGIN_SCAN_SECONDS = 20.0  # the catalog is built often while producing; plugin folders are scanned at most this often
_PLUGIN_SCANS: dict = {}


def _plugin_bundles(folders: list[str]) -> list[Path]:
    """Every .vst3 / .component bundle (or single-file .vst3) in the folders, without walking inside bundles."""
    import os

    bundles = []
    for folder in folders:
        root = Path(folder).expanduser() if folder else None
        if not root or not root.exists():
            continue
        for directory, subdirectories, files in os.walk(root):
            keep = []
            for name in sorted(subdirectories):
                if name.endswith((".vst3", ".component")):
                    bundles.append(Path(directory) / name)
                else:
                    keep.append(name)
            subdirectories[:] = keep
            bundles += [Path(directory) / name for name in sorted(files) if name.endswith(".vst3")]
    return bundles


def plugin_folders(settings: dict) -> list[str]:
    """The standard plugin folders, then the listener's own (Settings), then the single folder 0.5.0 used."""
    folders = [str(path) for path in standard_plugin_folders()] + list(settings.get("plugin_folders") or [])
    if settings.get("plugin_folder"):
        folders.append(settings["plugin_folder"])
    return list(dict.fromkeys(folders))


def _slug(text: str) -> str:
    return "".join(character.lower() if character.isalnum() else "_" for character in text).strip("_")


def plugin_instruments(settings: dict) -> list[Instrument]:
    """Every sound the listener's plugins offer: a plugin with saved presets offers one sound per preset (named and
    described by the listener), a plugin without presets offers its default sound. Each carries the plugin's tier."""
    sounds = []
    descriptions = settings.get("plugin_descriptions") or {}
    for plugin in find_plugin_instruments(plugin_folders(settings), settings.get("plugin_tags")):
        presets = (settings.get("plugin_presets") or {}).get(plugin.identifier) or []
        description = descriptions.get(plugin.identifier, "")
        if not presets:
            label = f"{plugin.display}" + (f" — {description}" if description else "")
            sounds.append(Instrument(plugin.identifier, label, "plugin", plugin_path=plugin.plugin_path, tag=plugin.tag, unusable=plugin.unusable,
                                     plugin_id=plugin.identifier, range_hint=(settings.get("plugin_ranges") or {}).get(plugin.identifier, "")))
            continue
        for preset in presets:
            name = preset.get("name") or Path(preset.get("path", "")).stem
            label = f"{name} ({Path(plugin.plugin_path).stem}, your plugin)" + (f" — {preset.get('description')}" if preset.get("description") else "")
            sounds.append(Instrument(f"{plugin.identifier}__{_slug(name)}", label, "plugin", plugin_path=plugin.plugin_path, tag=plugin.tag,
                                     unusable=plugin.unusable, preset_path=preset.get("path", ""), plugin_id=plugin.identifier,
                                     range_hint=preset.get("range", "")))
    return sounds


def library_instruments(settings: dict) -> list[Instrument]:
    """Downloaded realistic library instruments and the listener's own SFZ libraries."""
    from .. import libraries, sound_libraries

    found = []
    have = sound_libraries.installed(settings)
    for library in libraries.LIBRARIES:
        for item in library.instruments:
            if item.identifier not in have:
                continue
            found.append(Instrument(
                item.identifier, f"{item.display} — realistic, {library.name}", "sfz", range_hint=item.range_hint,
                sfz_path=str(sound_libraries.program_path(settings, item.identifier)), drums=item.kind == "drums", amp=item.amp,
                tag=library.tag, group=item.family, library=library.identifier, transpose=item.transpose,
            ))
    for own in settings.get("own_libraries") or []:
        for item in sound_libraries.own_instruments(own):
            found.append(Instrument(item["id"], f"{item['name']} — your library", "sfz", sfz_path=item["path"], drums=item["kind"] == "drums",
                                    tag=own.get("tag", "license"), group="Your libraries", library=sound_libraries.own_library_id(own)))
    return found


def is_real(instrument: Instrument, settings: dict) -> bool:
    """Whether a Realistic track may use it. Real means a recording of a real instrument or sound: the sound
    libraries, the built-in Martin, the recorded textures (rain, ocean waves) and plugins the listener marks Real in
    Settings; plus Tidewell's synths (synths are electronic in real life too). Sounds Tidewell makes in code to imitate
    something real (vinyl crackle) and the General MIDI set are never real."""
    if instrument.kind == "plugin":
        return bool((settings.get("plugin_real") or {}).get(instrument.plugin_id or instrument.identifier))
    if instrument.kind == "texture":
        return bool(instrument.recording)
    return instrument.kind in ("sfz", "synth")


def source_of(instrument: Instrument) -> str:
    """The New track source chip an instrument belongs to: "builtin" (everything Tidewell ships), a downloaded
    library's id, one of the listener's own libraries, or a plugin sound."""
    if instrument.kind == "plugin":
        return instrument.identifier  # each plugin sound (or preset) is its own source chip
    if instrument.kind == "sfz" and instrument.library and instrument.library != "builtin":
        return instrument.library
    return "builtin"


def catalog(settings: dict, license_filter: str | None = None, quality: str | None = None, sources: list[str] | None = None) -> dict[str, Instrument]:
    """Every instrument the agents may use. license_filter (free | credit | any) hides sounds the track's licence
    choice doesn't allow; quality "realistic" keeps only real sounds (is_real); sources (empty means all) keeps only
    the New track sources the listener picked."""
    from .. import libraries

    instruments = SOUNDFONT_INSTRUMENTS + TEXTURE_INSTRUMENTS + synth_instruments() + builtin_sfz_instruments() + library_instruments(settings)
    instruments = instruments + [plugin for plugin in plugin_instruments(settings) if not plugin.unusable]
    allowed = libraries.FILTERS.get(license_filter or "any", libraries.FILTERS["any"])
    picked = set(sources or [])
    return {
        instrument.identifier: instrument for instrument in instruments
        if instrument.tag in allowed
        and (quality != "realistic" or is_real(instrument, settings))
        and (not picked or "all" in picked or source_of(instrument) in picked)
    }


# General MIDI program ranges, 8 programs each, named the way the picker groups them.
PROGRAM_FAMILIES = [
    "Keys", "Bells and mallets", "Organ and accordion", "Guitars", "Basses", "Solo strings", "Ensembles and choir",
    "Brass", "Reeds", "Flutes and pipes", "Synth leads", "Synth pads", "Synth effects", "World", "Percussion", "Nature and effects",
]


# The deepest vibrato (in cents, either way) each family's players use; 0 = the instrument can't play vibrato.
VIBRATO_LIMITS = {
    "Keys": 0, "Bells and mallets": 0, "Percussion": 0, "Drum kits": 0, "Textures": 0,
    "Organ and accordion": 15, "Guitars": 25, "Basses": 15, "Solo strings": 35, "Ensembles and choir": 30,
    "Brass": 30, "Reeds": 35, "Flutes and pipes": 30, "Synth leads": 40, "Synth pads": 15, "Synth effects": 60,
    "World": 40, "Nature and effects": 60, "Your plugins": 40, "Your libraries": 40, "Realistic libraries": 30,
}


def vibrato_limit(instrument: Instrument) -> int:
    return VIBRATO_LIMITS.get(family(instrument), 30)


def family(instrument: Instrument) -> str:
    """The group an instrument is listed under in the app's instrument picker."""
    if instrument.kind == "drums":
        return "Drum kits"
    if instrument.kind == "texture":
        return "Textures"
    if instrument.kind == "plugin":
        return "Your plugins"
    if instrument.kind in ("sfz", "synth"):
        return instrument.group or "Realistic libraries"
    return PROGRAM_FAMILIES[max(0, min(127, instrument.program)) // 8]


# The General MIDI program (0-127) that stands for each picker family in an exported MIDI file, for sounds that are not
# General MIDI themselves and replace none (a DAW opening the file then starts from a sound of the same kind).
FAMILY_MIDI_PROGRAMS = {
    "Keys": 0, "Bells and mallets": 11, "Organ and accordion": 16, "Guitars": 25, "Basses": 33, "Solo strings": 40,
    "Ensembles and choir": 48, "Brass": 61, "Reeds": 65, "Flutes and pipes": 73, "Synth leads": 81, "Synth pads": 89,
    "Synth effects": 99, "World": 104, "Percussion": 47, "Nature and effects": 122,
}
# Tidewell's synths made in code -> the General MIDI program closest to each.
SYNTH_MIDI_PROGRAMS = {
    "tidewell_warm_pad": 89, "tidewell_glass_pad": 92, "tidewell_string_machine": 50, "tidewell_dark_drone": 95,
    "tidewell_analog_bass": 38, "tidewell_sub_bass": 38, "tidewell_soft_lead": 81, "tidewell_square_lead": 80,
    "tidewell_soft_keys": 5, "tidewell_pluck": 84,
}


def midi_drums(instrument: Instrument) -> bool:
    """Whether an exported MIDI file puts this sound on the drum channel: General MIDI kits and library drum kits."""
    return instrument.kind == "drums" or (instrument.kind == "sfz" and instrument.drums)


def midi_program(instrument: Instrument) -> int:
    """The General MIDI program an exported MIDI file names for this sound. General MIDI sounds use their own; a
    library sound uses the General MIDI sound it replaces, Tidewell's synths the closest one, and anything else the
    usual program of its family. A plugin is unknown to Tidewell, so it stays at 0 (piano)."""
    from .. import libraries

    if instrument.kind in ("soundfont", "drums"):
        return instrument.program
    if instrument.kind == "synth":
        return SYNTH_MIDI_PROGRAMS.get(instrument.identifier, FAMILY_MIDI_PROGRAMS["Synth pads"])
    general = {item.identifier: item.program for item in SOUNDFONT_INSTRUMENTS}
    stand_in = BUILTIN_FALLBACKS.get(instrument.identifier)
    if stand_in in general:
        return general[stand_in]
    for library in libraries.LIBRARIES:
        for item in library.instruments:
            if item.identifier == instrument.identifier:
                replaced = next((general[identifier] for identifier in item.replaces if identifier in general), None)
                if replaced is not None:
                    return replaced
    return FAMILY_MIDI_PROGRAMS.get(family(instrument), 0)


def short_label(instrument: Instrument) -> str:
    """The name without the agents' playing hints (the part in brackets after a long name)."""
    display = instrument.display.split(" — ")[0]  # library instruments add " — realistic, <library>"
    if len(display) <= 32:
        return display
    return display.split(" (")[0]


def catalog_text(settings: dict, license_filter: str | None = None, quality: str | None = None, sources: list[str] | None = None) -> str:
    lines = []
    for instrument in catalog(settings, license_filter, quality, sources).values():
        hint = f" — range {instrument.range_hint}" if instrument.range_hint else ""
        kind = "drums" if instrument.kind == "sfz" and instrument.drums else instrument.kind
        lines.append(f"- {instrument.identifier}: {instrument.display} [{kind}]{hint}")
    return "\n".join(lines)
