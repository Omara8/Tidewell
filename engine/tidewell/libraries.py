"""Optional realistic sound libraries (SFZ), played by sfizz.

Each library is a list of instruments. An instrument is one SFZ program plus the exact files it needs, so Settings
can download a single instrument (a cello section) instead of a whole 3 GB library. The file lists are generated
by tools/build_library_manifests.py and stored in library_manifests/, pinned to one commit, so a download is
always the same files.

License tiers (what the listener may do with music made with them). A track's tier is the strictest tier among
the sounds it used:
  free     no credit needed, music can be sold (CC0, public domain, Unlicense)
  credit   "Free with credit": music can be sold, but the library must be credited (CC-BY); Tidewell writes the
           credit lines into the track's rights sheet and a credits file
  license  "Paid": the listener needs a licence of their own (a plugin or library they bought, or tagged that way)
Every library also carries its licence record (licence link, the file the licence was read from at the pinned
commit, the exact clause the tier rests on, and the date it was checked): see licenses.py.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

MANIFESTS = Path(__file__).parent / "library_manifests"
MAPPINGS = Path(__file__).parent / "library_mappings"

# The three tiers. The key "license" is kept from 0.5.0 (settings and tracks store it); it means Paid.
TAGS = {
    "free": "Free",
    "credit": "Free with credit",
    "license": "Paid",
}
# Tracks made before 0.6.0 may carry this retired tag; it is only ever shown, never offered.
RETIRED_TAGS = {"noncommercial": "Non-commercial (made before 0.6.0)"}
# Strictness order: a track's tier is the strictest tier among the sounds it used.
TAG_ORDER = ["free", "credit", "license", "noncommercial"]
# What each New track license choice allows: Free only, Free + credit, Free + credit + Paid.
FILTERS = {"free": {"free"}, "credit": {"free", "credit"}, "any": {"free", "credit", "license"}}


def tier(tag: str | None) -> str:
    """A stored tag as one of the three tiers (an unknown or retired tag counts as Paid, the strictest offer)."""
    return tag if tag in TAGS else "license"


@dataclass(frozen=True)
class LibraryInstrument:
    identifier: str
    display: str
    sfz: str  # path of the SFZ program inside the library folder
    kind: str  # melodic | drums
    family: str
    range_hint: str = ""
    replaces: tuple[str, ...] = ()  # standard catalog ids this can stand in for when a track asks for Realistic
    amp: str = ""  # "" | clean | crunch | high_gain: Tidewell's guitar amp for clean DI guitars
    transpose: int = 0  # semitones added to every note: the erhu's program plays an octave above its keys


@dataclass(frozen=True)
class Library:
    identifier: str
    name: str
    by: str
    license_name: str
    tag: str
    source: str  # the repository people can visit
    raw_base: str  # where files are downloaded from (pinned commit)
    credit: str = ""  # attribution line for "credit" libraries
    instruments: tuple[LibraryInstrument, ...] = field(default_factory=tuple)
    mapping_files: tuple[str, ...] = ()  # SFZ files Tidewell ships itself (for libraries without SFZ)
    license_file: str = "LICENSE"  # where the licence was read, inside the repository at the pinned commit
    clause: str = ""  # the exact words the tier rests on, when they differ from the licence's standard clause


def _raw(owner_repo: str, commit: str) -> str:
    return f"https://raw.githubusercontent.com/{owner_repo}/{commit}/"


VSCO = "VS Chamber Orchestra 2 Community Edition"
LIBRARIES: tuple[Library, ...] = (
    Library(
        "vsco2", VSCO, "Versilian Studios", "CC0 1.0", "free", "https://github.com/sgossner/VSCO-2-CE",
        _raw("sgossner/VSCO-2-CE", "6dd651d55dde97fd4028699be9d4481f26917891"),
        instruments=(
            LibraryInstrument("vsco_violin_section", "Violin section (VSCO)", "ViolinEnsSusVib.sfz", "melodic", "Ensembles and choir", "G3-E7", ("strings", "slow_strings", "fast_strings_mono", "slow_strings_mono", "velocity_strings")),
            LibraryInstrument("vsco_violin_section_tremolo", "Violin section tremolo (VSCO)", "ViolinEnsTrem.sfz", "melodic", "Ensembles and choir", "G3-E7", ("tremolo_strings", "tremolo_strings_mono")),
            LibraryInstrument("vsco_violin_section_pizzicato", "Violin section pizzicato (VSCO)", "ViolinEnsPizz.sfz", "melodic", "Ensembles and choir", "G3-E7", ("pizzicato_strings",)),
            LibraryInstrument("vsco_viola_section", "Viola section (VSCO)", "ViolaEnsSusVib.sfz", "melodic", "Ensembles and choir", "C3-E6", ("viola",)),
            LibraryInstrument("vsco_cello_section", "Cello section (VSCO)", "CelloEnsSusVib.sfz", "melodic", "Ensembles and choir", "C2-A5"),
            LibraryInstrument("vsco_contrabass", "Solo contrabass (VSCO)", "ContrabassSusVB.sfz", "melodic", "Solo strings", "E1-G3", ("double_bass",)),
            LibraryInstrument("vsco_solo_violin", "Solo violin (VSCO)", "SViolinVib.sfz", "melodic", "Solo strings", "G3-A7", ("violin", "fiddle")),
            LibraryInstrument("vsco_harp", "Harp (VSCO)", "Harp.sfz", "melodic", "Solo strings", "C1-G7", ("harp",)),
            LibraryInstrument("vsco_trumpet", "Trumpet (VSCO)", "TrumpetSusVib.sfz", "melodic", "Brass", "F#3-D6", ("trumpet", "trumpet_2")),
            LibraryInstrument("vsco_muted_trumpet", "Muted trumpet (VSCO)", "TrumpetHarmonMuteSus.sfz", "melodic", "Brass", "E3-C6", ("muted_trumpet",)),
            LibraryInstrument("vsco_french_horn", "French horn (VSCO)", "FHornSus.sfz", "melodic", "Brass", "B1-F5", ("french_horn", "solo_french_horn")),
            LibraryInstrument("vsco_trombone", "Trombone (VSCO)", "TromboneSus.sfz", "melodic", "Brass", "E2-F5", ("trombone", "trombone_2")),
            LibraryInstrument("vsco_tuba", "Tuba (VSCO)", "TubaSus.sfz", "melodic", "Brass", "D1-F4", ("tuba",)),
            LibraryInstrument("vsco_flute", "Flute (VSCO)", "FluteSusVib.sfz", "melodic", "Flutes and pipes", "C4-C7", ("flute",)),
            LibraryInstrument("vsco_piccolo", "Piccolo (VSCO)", "PiccoloSus.sfz", "melodic", "Flutes and pipes", "D5-C8", ("piccolo",)),
            LibraryInstrument("vsco_oboe", "Oboe (VSCO)", "OboeSusVib.sfz", "melodic", "Reeds", "Bb3-G6", ("oboe", "english_horn")),
            LibraryInstrument("vsco_clarinet", "Clarinet (VSCO)", "ClarinetSus.sfz", "melodic", "Reeds", "D3-Bb6", ("clarinet",)),
            LibraryInstrument("vsco_bassoon", "Bassoon (VSCO)", "BassoonSus.sfz", "melodic", "Reeds", "Bb1-Eb5", ("bassoon",)),
            LibraryInstrument("vsco_upright_piano", "Upright piano (VSCO)", "UprightPiano.sfz", "melodic", "Keys", "A0-C8", ("honky_tonk",)),
            LibraryInstrument("vsco_organ", "Pipe organ (VSCO)", "OrganLoud.sfz", "melodic", "Organ and accordion", "C1-C7", ("church_organ", "pipe_organ_2")),
            LibraryInstrument("vsco_timpani", "Timpani (VSCO)", "Timpani.sfz", "melodic", "Solo strings", "D2-A3", ("timpani",)),
            LibraryInstrument("vsco_glockenspiel", "Glockenspiel (VSCO)", "Glockenspiel.sfz", "melodic", "Bells and mallets", "G5-C8", ("glockenspiel",)),
            LibraryInstrument("vsco_xylophone", "Xylophone (VSCO)", "Xylophone.sfz", "melodic", "Bells and mallets", "F4-C8", ("xylophone",)),
            LibraryInstrument("vsco_marimba", "Marimba (VSCO)", "Marimba.sfz", "melodic", "Bells and mallets", "C2-C7", ("marimba",)),
            LibraryInstrument("vsco_tubular_bells", "Tubular bells (VSCO)", "TubularBells.sfz", "melodic", "Bells and mallets", "C4-F5", ("tubular_bells",)),
        ),
    ),
    Library(
        "vcsl_arabic_percussion", "Arabic percussion (from the Versilian Community Sample Library)", "Versilian Studios", "CC0 1.0", "free",
        "https://github.com/sgossner/VCSL", _raw("sgossner/VCSL", "c1ea7bcc3c7309650ab0da9d15c9cd1fbc4a4c7e"),
        instruments=(
            LibraryInstrument("darbuka", "Darbuka (36 dum, 38 tak, 37 ka, 39 slap, 40 muted)", "tidewell-darbuka.sfz", "drums", "Percussion", "keys 36-40"),
            LibraryInstrument("frame_drum", "Frame drum (41 low, 43 low muted, 45 high, 47 high muted, 48 low hand, 50 high hand)", "tidewell-frame-drum.sfz", "drums", "Percussion", "keys 41-50"),
            LibraryInstrument("finger_cymbals", "Finger cymbals (key 53)", "tidewell-finger-cymbals.sfz", "drums", "Percussion", "key 53"),
        ),
        mapping_files=("tidewell-darbuka.sfz", "tidewell-frame-drum.sfz", "tidewell-finger-cymbals.sfz"),
    ),
    Library(
        "virtuosity_drums", "Virtuosity Drums", "Versilian Studios and Karoryfer Samples", "CC0 1.0", "free",
        "https://github.com/sfzinstruments/virtuosity_drums", _raw("sfzinstruments/virtuosity_drums", "9f04cf9a734527edfbb0a4eee1f674e45bbf71bc"),
        instruments=(LibraryInstrument("virtuosity_kit", "Virtuosity acoustic kit (GM drum map; jazz, pop, funk)", "Programs/01-basic-kit.sfz", "drums", "Drum kits", "GM drum map", ("drum_kit", "standard_kit_2", "standard_kit_3", "jazz_kit", "room_kit")),),
    ),
    Library(
        "big_rusty_drums", "Big Rusty Drums", "Karoryfer Samples", "CC0 1.0", "free",
        "https://github.com/sfzinstruments/karoryfer.big-rusty-drums", _raw("sfzinstruments/karoryfer.big-rusty-drums", "f07ce00df34a46b6b08375be56fe116cf15782bc"),
        instruments=(LibraryInstrument("big_rusty_kit", "Big Rusty kit (GM drum map; big rock kit)", "Programs/02-basic.sfz", "drums", "Drum kits", "GM drum map", ("power_kit",)),),
    ),
    Library(
        "splendid_grand_piano", "Splendid Grand Piano", "AKAI (mapped by kinwie)", "Public domain", "free",
        "https://github.com/sfzinstruments/SplendidGrandPiano", _raw("sfzinstruments/SplendidGrandPiano", "1c595d827b7fd7f0be3134aaed0f90b3662a09cf"), license_file="README.md", clause="This samples set was released as public domain in early 2000 by Akai company.",
        instruments=(LibraryInstrument("splendid_grand", "Splendid grand piano (Steinway)", "Splendid Grand Piano.sfz", "melodic", "Keys", "A0-C8", ("grand_piano", "bright_piano")),),
    ),
    Library(
        "osiris_piano", "Osiris Piano", "Versilian Studios and Karoryfer Samples", "CC0 1.0", "free",
        "https://github.com/sfzinstruments/Osiris_Piano", _raw("sfzinstruments/Osiris_Piano", "18c6afccb60cff458edbf7c394571783e074e1e9"),
        instruments=(LibraryInstrument("osiris_piano", "Osiris piano (natural)", "Programs/01-natural.sfz", "melodic", "Keys", "A0-C8"),),
    ),
    Library(
        "black_and_green_guitars", "Black And Green Guitars", "Karoryfer Samples", "CC0 1.0", "free",
        "https://github.com/sfzinstruments/karoryfer.black-and-green-guitars", _raw("sfzinstruments/karoryfer.black-and-green-guitars", "b3b3249d37dc977a1a297bd2dc053e6d9b6b805c"),
        instruments=(
            LibraryInstrument("gretsch_guitar", "Gretsch electric guitar, clean", "Programs/04-green_twang.sfz", "melodic", "Guitars", "E2-E6", ("clean_guitar", "clean_guitar_2", "chorused_clean_guitar")),
            LibraryInstrument("gretsch_guitar_crunch", "Gretsch electric guitar through Tidewell's crunch amp", "Programs/04-green_twang.sfz", "melodic", "Guitars", "E2-E6", ("overdrive_guitar",), amp="crunch"),
            LibraryInstrument("hofner_guitar_high_gain", "Hofner electric guitar through Tidewell's high-gain amp", "Programs/07-black_twang.sfz", "melodic", "Guitars", "D2-E6; power chords", ("distortion_guitar", "feedback_guitar"), amp="high_gain"),
            LibraryInstrument("hofner_guitar_muted", "Hofner electric guitar, staccato (palm-muted feel)", "Programs/08-black_staccato.sfz", "melodic", "Guitars", "E2-E5", ("muted_guitar", "funk_guitar")),
            LibraryInstrument("hofner_guitar_muted_high_gain", "Hofner electric guitar, palm-muted, through Tidewell's high-gain amp (metal and rock chugs)", "Programs/08-black_staccato.sfz", "melodic", "Guitars", "E2-E5; low chugs", (), amp="high_gain"),
        ),
    ),
    Library(
        "black_and_blue_basses", "Black And Blue Basses", "Karoryfer Samples", "CC0 1.0", "free",
        "https://github.com/sfzinstruments/karoryfer.black-and-blue-basses", _raw("sfzinstruments/karoryfer.black-and-blue-basses", "6e7d674cdb41be7a54dbccb15472401ad01099b9"), license_file="license",
        instruments=(LibraryInstrument("black_bass", "Electric bass, fingered", "Programs/05-darkblack_pluck.sfz", "melodic", "Basses", "E1-G3", ("finger_bass", "pick_bass", "fretless_bass")),),
    ),
    Library(
        "meatbass", "Meatbass", "Karoryfer Samples", "CC0 1.0", "free",
        "https://github.com/sfzinstruments/karoryfer.meatbass", _raw("sfzinstruments/karoryfer.meatbass", "ac9e859564bda286ab5ec672d00ff1aa2fef2895"),
        instruments=(LibraryInstrument("meatbass_pizz", "Double bass, plucked (jazz)", "Programs/04_pizz.sfz", "melodic", "Basses", "E1-G3", ("acoustic_bass",)),),
    ),
    Library(
        "bigcat_cello", "Karoryfer x bigcat cello", "Karoryfer Samples and bigcat instruments", "CC0 1.0", "free",
        "https://github.com/sfzinstruments/karoryfer-bigcat.cello", _raw("sfzinstruments/karoryfer-bigcat.cello", "6fd75fbfc1dbb3109bf26220ba1adea46188a18b"),
        instruments=(LibraryInstrument("bigcat_cello", "Solo cello (bowed)", "Programs/01- Bowed (velocity layer).sfz", "melodic", "Solo strings", "C2-A5", ("cello",)),),
    ),
    Library(
        "bear_sax", "Bear Sax", "Karoryfer Samples", "CC0 1.0", "free",
        "https://github.com/sfzinstruments/karoryfer.bear-sax", _raw("sfzinstruments/karoryfer.bear-sax", "7abb3c652525a15dfac80e1b5dfbba9964ee568f"),
        instruments=(LibraryInstrument("bear_baritone_sax", "Baritone sax (1926 Conn)", "Programs/2-solo-poly.sfz", "melodic", "Reeds", "C#2-A4", ("baritone_sax",)),),
    ),
    Library(
        "steel_drum", "jSteelDrum", "J. Learman", "Unlicense (public domain)", "free",
        "https://github.com/sfzinstruments/jlearman.SteelDrum", _raw("sfzinstruments/jlearman.SteelDrum", "dc15a36ad69a43b0d240fcbd0cc78fbc61b2b47e"),
        instruments=(LibraryInstrument("steel_drum", "Steel drum (tenor, C4-B5)", "jSteelDrum.sfz", "melodic", "Percussion", "C4-B5", ("steel_drums",)),),
    ),
    Library(
        "jrhodes3d", "jRhodes3d", "Jeff Learman", "Samples CC BY 4.0; music made with it CC0", "free",
        "https://github.com/sfzinstruments/jlearman.jRhodes3d", _raw("sfzinstruments/jlearman.jRhodes3d", "4508215a0ec6613a2af19d6f4dc7b329e0e7bba0"), clause="License for musicians using this to make music: CC0",
        instruments=(LibraryInstrument("jrhodes_mark_i", "Rhodes Mark I Stage 73 electric piano (jRhodes3d)", "jRhodes3d-st.sfz", "melodic", "Keys", "E1-E7", ("electric_piano",)),),
    ),
    Library(
        "emilyguitar", "Emilyguitar", "Karoryfer Samples", "CC0 1.0", "free",
        "https://github.com/sfzinstruments/karoryfer.emilyguitar", _raw("sfzinstruments/karoryfer.emilyguitar", "b4920dc662fd9cad6dcaccdeecffdd91c8725d8c"),
        instruments=(LibraryInstrument("emily_jazz_guitar", "Epiphone electric guitar with flatwound strings through Tidewell's clean amp (jazz, soul)", "emily_basic.sfz", "melodic", "Guitars", "Db2-C6", ("jazz_guitar",), amp="clean"),),
    ),
    Library(
        "shinyguitar", "Shinyguitar", "Karoryfer Samples", "CC0 1.0", "free",
        "https://github.com/sfzinstruments/karoryfer.shinyguitar", _raw("sfzinstruments/karoryfer.shinyguitar", "57243cca85277dbcc120ce17c6178032f93c80f3"),
        instruments=(LibraryInstrument("shinyguitar_acoustic", "Archtop guitar, recorded acoustically with a microphone (fingerpicking, chords, chill and jazz)", "Programs/tidewell-shinyguitar-acoustic.sfz", "melodic", "Guitars", "E2-E6"),),
        mapping_files=("Programs/tidewell-shinyguitar-acoustic.sfz",),
    ),
    Library(
        "weresax", "Weresax", "Karoryfer Samples", "CC0 1.0", "free",
        "https://github.com/sfzinstruments/karoryfer.weresax", _raw("sfzinstruments/karoryfer.weresax", "a4d756b21d2a573aca0d840cce7e71ba5effd4c6"),
        instruments=(LibraryInstrument("weresax_alto", "Alto sax (Weresax)", "Programs/Sax.sfz", "melodic", "Reeds", "Db3-Ab5", ("alto_sax",)),),
    ),
    Library(
        "aliexpress_erhu", "Erhu", "Karoryfer Samples (D. Smolken)", "CC0 1.0", "free",
        "https://github.com/sfzinstruments/aliexpress-erhu", _raw("sfzinstruments/aliexpress-erhu", "6615047b2fd06126877483e97b8bb4af9d00b080"),
        instruments=(LibraryInstrument("erhu", "Erhu, Chinese two-string fiddle (long bowed notes)", "Programs/02-erhu_long.sfz", "melodic", "Solo strings", "D4-Bb5", transpose=-12),),
    ),
    Library(
        "hungarian_zither", "Hungarian zither", "Karoryfer Samples (D. Smolken)", "CC0 1.0", "free",
        "https://github.com/sfzinstruments/hungarian_zither", _raw("sfzinstruments/hungarian_zither", "973d9445ba890661a4f4cd8e417d36134fb5f337"),
        instruments=(LibraryInstrument("hungarian_zither", "Hungarian zither in G (strums over G drones; meditative)", "Programs/hungarian_zither.sfz", "melodic", "Guitars", "G2-C5"),),
    ),
    Library(
        "salamander_grand_piano", "Salamander Grand Piano v3", "Alexander Holm", "CC BY 3.0", "credit",
        "https://github.com/sfzinstruments/SalamanderGrandPiano", _raw("sfzinstruments/SalamanderGrandPiano", "3382bf9496bba2486f5ab0de55a264d1dfc38404"),
        credit="Salamander Grand Piano v3 by Alexander Holm, licensed under CC BY 3.0 (https://creativecommons.org/licenses/by/3.0/).",
        instruments=(LibraryInstrument("salamander_grand", "Salamander grand piano (Yamaha C5)", "Salamander Grand Piano V3.sfz", "melodic", "Keys", "A0-C8", ("grand_piano", "bright_piano")),),
    ),
    Library(
        "sullivan_e_pianos", "Greg Sullivan's E-Pianos", "Greg Sullivan (mapped by kinwie)", "CC BY 3.0", "credit",
        "https://github.com/sfzinstruments/GregSullivan.E-Pianos", _raw("sfzinstruments/GregSullivan.E-Pianos", "8c3e581acda3594b553948ff0222d4f84a698376"),
        credit="Electric pianos (Wurlitzer EP200, Yamaha CP80, Hohner Pianet T) by Greg Sullivan (sullivang.net), SFZ by kinwie, licensed under CC BY 3.0 (https://creativecommons.org/licenses/by/3.0/).",
        instruments=(
            LibraryInstrument("wurlitzer_ep200", "Wurlitzer EP200 electric piano", "Wurlitzer EP200/Wurlitzer EP200.sfz", "melodic", "Keys", "A1-C7"),
            LibraryInstrument("yamaha_cp80", "Yamaha CP80 electric grand piano", "CP80/CP80.sfz", "melodic", "Keys", "A0-C8", ("electric_grand",)),
            LibraryInstrument("hohner_pianet", "Hohner Pianet T electric piano", "Pianet T/Pianet T.sfz", "melodic", "Keys", "F1-F6"),
        ),
    ),
    Library(
        "gtown_church", "G-Town Church Sampling Project", "Tobias Marberger (SFZ by S. Christian Collins)", "CC Sampling Plus 1.0", "credit",
        "https://github.com/sfzinstruments/GTownChurchSamplingProject", _raw("sfzinstruments/GTownChurchSamplingProject", "6a1454ad43c24a91b1a55ae053dd8b0e148969e4"), license_file="README.md", clause="To sample, mash-up, or otherwise creatively transform this work for commercial or noncommercial purposes.",
        credit="Mandolin from the G-Town Church Sampling Project by Tobias Marberger, SFZ by S. Christian Collins, licensed under CC Sampling Plus 1.0 (https://creativecommons.org/licenses/sampling+/1.0/).",
        instruments=(LibraryInstrument("gtown_mandolin", "Mandolin (G-Town Church)", "G-Town Church Sampling Project/Mandolin.sfz", "melodic", "Guitars", "C3-F7", ("mandolin",)),),
    ),
    Library(
        "naked_drums", "Naked Drums", "Wilkinson Audio (SFZ by kinwie)", "CC BY 4.0", "credit",
        "https://github.com/sfzinstruments/WilkinsonAudio.NakedDrums", _raw("sfzinstruments/WilkinsonAudio.NakedDrums", "407732a548606ac715ad8f3fbac63d9f4df77c0d"),
        credit="Naked Drums by Wilkinson Audio, SFZ version by kinwie, licensed under CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/).",
        instruments=(LibraryInstrument("naked_drums", "Naked Drums kit (GM drum map; multi-mic rock and pop kit)", "Wilkinson Audio/Naked Drums/User/Naked Drums GM.sfz", "drums", "Drum kits", "GM drum map", ("drum_kit", "room_kit", "power_kit")),),
    ),
    Library(
        "mtg_solo_sax", "MTG Solo Saxophones", "Music Technology Group (SFZ by kinwie)", "CC BY 4.0", "credit",
        "https://github.com/sfzinstruments/MTG.SoloSax", _raw("sfzinstruments/MTG.SoloSax", "b494d256549b3d088fdec176ce82867f8a1f58b2"),
        credit="MTG Solo Saxophones from the Music Technology Group (Universitat Pompeu Fabra) samples on Freesound, SFZ by kinwie, licensed under CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/).",
        instruments=(
            LibraryInstrument("mtg_soprano_sax", "Soprano sax (MTG)", "MTG Solo Saxophones/MTG Soprano Sax.sfz", "melodic", "Reeds", "G#3-E6", ("soprano_sax",)),
            LibraryInstrument("mtg_alto_sax", "Alto sax (MTG)", "MTG Solo Saxophones/MTG Alto Sax.sfz", "melodic", "Reeds", "C#3-A5", ("alto_sax",)),
            LibraryInstrument("mtg_tenor_sax", "Tenor sax (MTG)", "MTG Solo Saxophones/MTG Tenor Sax.sfz", "melodic", "Reeds", "G#2-E5", ("tenor_sax",)),
            LibraryInstrument("mtg_baritone_sax", "Baritone sax (MTG)", "MTG Solo Saxophones/MTG Baritone Sax.sfz", "melodic", "Reeds", "C#2-A4", ("baritone_sax",)),
        ),
    ),
    Library(
        "freepats_synth_pad_choir", "FreePats: Choir-like synth pad", "FreePats project", "CC0 1.0", "free",
        "https://github.com/freepats/synth-pad-choir", _raw("freepats/synth-pad-choir", "b801f7fc3eee44f575cd480750aea4f6a16a07a9"), license_file="LICENSE.txt",
        instruments=(LibraryInstrument("freepats_synth_pad_choir", "Choir-like synth pad (FreePats, made with ZynAddSubFX)", "SynthPadChoir 20200516.sfz", "melodic", "Synth pads", "C2-C6", ('choir_pad',)),),
    ),
    Library(
        "freepats_sweep_pad", "FreePats: Sweeping synth pad", "FreePats project", "CC0 1.0", "free",
        "https://github.com/freepats/sweep-pad", _raw("freepats/sweep-pad", "ed3e294fcec8c3ea3ec84471f8c7a75bc09eba04"), license_file="LICENSE.txt",
        instruments=(LibraryInstrument("freepats_sweep_pad", "Sweeping synth pad (FreePats, ZynAddSubFX / Yoshimi)", "SweepPad 20190813.sfz", "melodic", "Synth pads", "C2-C6", ('sweep_pad',)),),
    ),
    Library(
        "freepats_new_age", "FreePats: Soft new-age synth pad", "FreePats project", "CC0 1.0", "free",
        "https://github.com/freepats/new-age", _raw("freepats/new-age", "f277fa2463180f2aee6f481c3d08644533f3ce98"), license_file="LICENSE.txt",
        instruments=(LibraryInstrument("freepats_new_age_pad", "Soft new-age synth pad (FreePats, ZynAddSubFX / Yoshimi)", "NewAge 20190730.sfz", "melodic", "Synth pads", "C2-C6", ('new_age_pad',)),),
    ),
    Library(
        "freepats_synth_pad_bowed", "FreePats: Bowed synth pad", "FreePats project", "CC0 1.0", "free",
        "https://github.com/freepats/synth-pad-bowed", _raw("freepats/synth-pad-bowed", "1646e448ff4cfa966496af3e07a68d7778c85d58"), license_file="LICENSE.txt",
        instruments=(LibraryInstrument("freepats_bowed_pad", "Bowed synth pad (FreePats, ZynAddSubFX / Yoshimi)", "SynthPadBowed 20190719.sfz", "melodic", "Synth pads", "C2-C6", ('bowed_pad',)),),
    ),
    Library(
        "freepats_synth_strings_1", "FreePats: Synth strings", "FreePats project", "CC0 1.0", "free",
        "https://github.com/freepats/synth-strings-1", _raw("freepats/synth-strings-1", "c0ecbfd69cc242703c6342fcb3a7ffe8cd493ec7"), license_file="LICENSE.txt",
        instruments=(LibraryInstrument("freepats_synth_strings_1", "Synth strings (FreePats, ZynAddSubFX / Yoshimi)", "SynthStrings1 20200528.sfz", "melodic", "Synth pads", "C2-C7", ('synth_strings',)),),
    ),
    Library(
        "freepats_synth_strings_2", "FreePats: Synth strings 2", "FreePats project", "CC0 1.0", "free",
        "https://github.com/freepats/synth-strings-2", _raw("freepats/synth-strings-2", "1f4f3ba29bcbbb182fa9843f3e3acb463155e9aa"), license_file="LICENSE.txt",
        instruments=(LibraryInstrument("freepats_synth_strings_2", "Synth strings 2 (FreePats, ZynAddSubFX / Yoshimi)", "SynthStrings2 20200528.sfz", "melodic", "Synth pads", "C2-C7", ('synth_strings_2',)),),
    ),
    Library(
        "freepats_synth_bass_lead", "FreePats: Bass and lead synth", "FreePats project", "CC0 1.0", "free",
        "https://github.com/freepats/synth-bass-lead", _raw("freepats/synth-bass-lead", "426f32da700c42a4071b5061ee3bb2fc92de0680"), license_file="LICENSE.txt",
        instruments=(LibraryInstrument("freepats_bass_and_lead", "Bass and lead synth (FreePats, made with Surge)", "SynthBassLead 20200522.sfz", "melodic", "Synth leads", "C1-C5", ('bass_lead',)),),
    ),
    Library(
        "freepats_synth_fifths", "FreePats: Fifths lead synth", "FreePats project", "CC0 1.0", "free",
        "https://github.com/freepats/synth-fifths", _raw("freepats/synth-fifths", "7ee6901252a818c257c387bdf89a0a52cc5cb3fc"), license_file="LICENSE.txt",
        instruments=(LibraryInstrument("freepats_fifths_lead", "Fifths lead synth (FreePats, made with Surge)", "SynthFifths 20200519.sfz", "melodic", "Synth leads", "C2-C6", ('fifths_lead',)),),
    ),
    Library(
        "freepats_synth_square", "FreePats: Square lead synth", "FreePats project", "CC0 1.0", "free",
        "https://github.com/freepats/synth-square", _raw("freepats/synth-square", "6d204b085af42f023770a3add2eeea9f9dbc5f14"), license_file="LICENSE.txt",
        instruments=(LibraryInstrument("freepats_square_lead", "Square lead synth (FreePats, ZynAddSubFX / Yoshimi)", "SynthSquare 20200512.sfz", "melodic", "Synth leads", "C3-C7", ('square_lead',)),),
    ),
    Library(
        "freepats_synth_calliope", "FreePats: Calliope lead synth", "FreePats project", "CC0 1.0", "free",
        "https://github.com/freepats/synth-calliope", _raw("freepats/synth-calliope", "b2a14048eeb82c8e6745a94221f1d559e22e2700"), license_file="LICENSE.txt",
        instruments=(LibraryInstrument("freepats_calliope_lead", "Calliope lead synth (FreePats, Hexter + ZynAddSubFX)", "SynthCalliope 20200512.sfz", "melodic", "Synth leads", "C3-C7", ('calliope_lead',)),),
    ),
    Library(
        "freepats_lately_bass", "FreePats: Lately Bass, the classic 80s FM bass", "FreePats project", "CC0 1.0", "free",
        "https://github.com/freepats/lately-bass", _raw("freepats/lately-bass", "e27530dec05161ec3b661e86f4feb2065e0675aa"), license_file="LICENSE.txt",
        instruments=(LibraryInstrument("freepats_lately_bass", "Lately Bass, the classic 80s FM bass (FreePats, Dexed, Yamaha TX81Z patch)", "LatelyBass 20240409.sfz", "melodic", "Basses", "C1-C4", ()),),
    ),
    Library(
        "freepats_synth_bass_1", "FreePats: Synth bass", "FreePats project", "CC0 1.0", "free",
        "https://github.com/freepats/synth-bass-1", _raw("freepats/synth-bass-1", "17095d4d23e960b0566489dc506cc858e3b50e0b"), license_file="LICENSE.txt",
        instruments=(LibraryInstrument("freepats_synth_bass_1", "Synth bass (FreePats, ZynAddSubFX / Yoshimi)", "SynthBass1 20190723.sfz", "melodic", "Basses", "C1-C4", ('synth_bass',)),),
    ),
    Library(
        "freepats_synth_bass_2", "FreePats: Synth bass 2, DX7 'BASS 1'", "FreePats project", "CC0 1.0", "free",
        "https://github.com/freepats/synth-bass-2", _raw("freepats/synth-bass-2", "66e5cee74977d2b7804ce9820c1667e7aaf3737f"), license_file="LICENSE.txt",
        instruments=(LibraryInstrument("freepats_synth_bass_2", "Synth bass 2, DX7 'BASS 1' (FreePats, Hexter)", "SynthBass2 20210405.sfz", "melodic", "Basses", "C1-C4", ('synth_bass_2',)),),
    ),
    Library(
        "caveman_cosmonaut", "Caveman Cosmonaut", "Karoryfer Samples", "CC0 1.0", "free",
        "https://github.com/sfzinstruments/karoryfer.caveman-cosmonaut", _raw("sfzinstruments/karoryfer.caveman-cosmonaut", "9de9bcfcbc6d2b20bea5c1116cd07a310febc339"),
        mapping_files=("Programs/tidewell-caveman-dramatic-bass.sfz", "Programs/tidewell-caveman-trad-monosynth.sfz", "Programs/tidewell-caveman-unstable-lead.sfz", "Programs/tidewell-caveman-supersawism.sfz", "Programs/tidewell-caveman-todays-80s-music.sfz", "Programs/tidewell-caveman-evolving-pad.sfz", "Programs/tidewell-caveman-elaborate-drone.sfz", "Programs/tidewell-caveman-plucky-pluck.sfz", "Programs/tidewell-caveman-e-piano.sfz", "Programs/tidewell-caveman-original-b-11.sfz", "Programs/tidewell-caveman-dos-game.sfz", "Programs/tidewell-caveman-scifx.sfz", "Programs/tidewell-caveman-metal-pots.sfz"),
        instruments=(
            LibraryInstrument("caveman_dramatic_bass", "Dramatic bass (Caveman Cosmonaut synth)", "Programs/tidewell-caveman-dramatic-bass.sfz", "melodic", "Basses", "C1-C4", ()),
            LibraryInstrument("caveman_trad_monosynth", "Classic monosynth lead (Caveman Cosmonaut synth)", "Programs/tidewell-caveman-trad-monosynth.sfz", "melodic", "Synth leads", "C2-C6", ()),
            LibraryInstrument("caveman_unstable_lead", "Unstable lead (drifting, vintage) (Caveman Cosmonaut synth)", "Programs/tidewell-caveman-unstable-lead.sfz", "melodic", "Synth leads", "C3-C7", ()),
            LibraryInstrument("caveman_supersawism", "Supersaw (big detuned chords) (Caveman Cosmonaut synth)", "Programs/tidewell-caveman-supersawism.sfz", "melodic", "Synth leads", "C2-C6", ('saw_lead',)),
            LibraryInstrument("caveman_todays_80s_music", "80s polysynth (Caveman Cosmonaut synth)", "Programs/tidewell-caveman-todays-80s-music.sfz", "melodic", "Synth pads", "C2-C6", ('polysynth_pad',)),
            LibraryInstrument("caveman_evolving_pad", "Evolving pad (Caveman Cosmonaut synth)", "Programs/tidewell-caveman-evolving-pad.sfz", "melodic", "Synth pads", "C2-C6", ('warm_pad',)),
            LibraryInstrument("caveman_elaborate_drone", "Elaborate drone (long held notes) (Caveman Cosmonaut synth)", "Programs/tidewell-caveman-elaborate-drone.sfz", "melodic", "Synth pads", "C1-C5", ()),
            LibraryInstrument("caveman_plucky_pluck", "Plucky synth pluck (Caveman Cosmonaut synth)", "Programs/tidewell-caveman-plucky-pluck.sfz", "melodic", "Synth leads", "C2-C6", ()),
            LibraryInstrument("caveman_e_piano", "Synth electric piano (Caveman Cosmonaut synth)", "Programs/tidewell-caveman-e-piano.sfz", "melodic", "Keys", "C2-C6", ()),
            LibraryInstrument("caveman_original_b_11", "Original transistor organ (Unitra B-11) (Caveman Cosmonaut synth)", "Programs/tidewell-caveman-original-b-11.sfz", "melodic", "Organ and accordion", "C2-C6", ()),
            LibraryInstrument("caveman_dos_game", "DOS game chip lead (Caveman Cosmonaut synth)", "Programs/tidewell-caveman-dos-game.sfz", "melodic", "Synth leads", "C3-C7", ()),
            LibraryInstrument("caveman_scifx", "Sci-fi effects (Caveman Cosmonaut synth)", "Programs/tidewell-caveman-scifx.sfz", "melodic", "Synth effects", "C2-C6", ()),
            LibraryInstrument("caveman_metal_pots", "Metal pots (metallic hits) (Caveman Cosmonaut synth)", "Programs/tidewell-caveman-metal-pots.sfz", "melodic", "Synth effects", "C2-C6", ()),
        ),
    ),
    Library(
        "cowsynth", "Cowsynth", "Karoryfer Samples", "CC0 1.0", "free",
        "https://github.com/sfzinstruments/karoryfer.cowsynth", _raw("sfzinstruments/karoryfer.cowsynth", "5a5b5afc2dabbe54cf9d75ab64711ce01862b42c"),
        instruments=(
            LibraryInstrument("cowsynth_asthmatic_pad", "Asthmatic pad (Cowsynth: bagpipe-based synth)", "cowsynth_asthmatic_pad.sfz", "melodic", "Synth pads", "C2-C6"),
            LibraryInstrument("cowsynth_asthmatic_pluck", "Asthmatic pluck (Cowsynth: bagpipe-based synth)", "cowsynth_asthmatic_pluck.sfz", "melodic", "Synth leads", "C2-C6"),
            LibraryInstrument("cowsynth_asthmatic_organ", "Asthmatic organ (Cowsynth: bagpipe-based synth)", "cowsynth_asthmatic_organ.sfz", "melodic", "Organ and accordion", "C2-C6"),
            LibraryInstrument("cowsynth_fancy_pad", "Fancy pad (Cowsynth: bagpipe-based synth)", "cowsynth_fancy_pad.sfz", "melodic", "Synth pads", "C2-C6"),
            LibraryInstrument("cowsynth_fancy_pluck", "Fancy pluck (Cowsynth: bagpipe-based synth)", "cowsynth_fancy_pluck.sfz", "melodic", "Synth leads", "C2-C6"),
            LibraryInstrument("cowsynth_fancy_organ", "Fancy organ (Cowsynth: bagpipe-based synth)", "cowsynth_fancy_organ.sfz", "melodic", "Organ and accordion", "C2-C6"),
            LibraryInstrument("cowsynth_lonely_pad", "Lonely pad (Cowsynth: bagpipe-based synth)", "cowsynth_lonely_pad.sfz", "melodic", "Synth pads", "C2-C6"),
            LibraryInstrument("cowsynth_lonely_pluck", "Lonely pluck (Cowsynth: bagpipe-based synth)", "cowsynth_lonely_pluck.sfz", "melodic", "Synth leads", "C2-C6"),
            LibraryInstrument("cowsynth_lonely_organ", "Lonely organ (Cowsynth: bagpipe-based synth)", "cowsynth_lonely_organ.sfz", "melodic", "Organ and accordion", "C2-C6"),
            LibraryInstrument("cowsynth_shifty_pad", "Shifty pad (Cowsynth: bagpipe-based synth)", "cowsynth_shifty_pad.sfz", "melodic", "Synth pads", "C2-C6"),
            LibraryInstrument("cowsynth_shifty_pluck", "Shifty pluck (Cowsynth: bagpipe-based synth)", "cowsynth_shifty_pluck.sfz", "melodic", "Synth leads", "C2-C6"),
            LibraryInstrument("cowsynth_shifty_organ", "Shifty organ (Cowsynth: bagpipe-based synth)", "cowsynth_shifty_organ.sfz", "melodic", "Organ and accordion", "C2-C6"),
            LibraryInstrument("cowsynth_wheezy_pad", "Wheezy pad (Cowsynth: bagpipe-based synth)", "cowsynth_wheezy_pad.sfz", "melodic", "Synth pads", "C2-C6"),
            LibraryInstrument("cowsynth_wheezy_pluck", "Wheezy pluck (Cowsynth: bagpipe-based synth)", "cowsynth_wheezy_pluck.sfz", "melodic", "Synth leads", "C2-C6"),
            LibraryInstrument("cowsynth_wheezy_organ", "Wheezy organ (Cowsynth: bagpipe-based synth)", "cowsynth_wheezy_organ.sfz", "melodic", "Organ and accordion", "C2-C6"),
            LibraryInstrument("cowsynth_baggy", "Baggy (Cowsynth: bagpipe-based synth)", "cowsynth_baggy.sfz", "melodic", "Synth leads", "C2-C6"),
        ),
    ),
    Library(
        "body_percussion", "Body percussion", "sfzinstruments (open source body percussion)", "CC0 1.0", "free",
        "https://github.com/sfzinstruments/body_percussion", _raw("sfzinstruments/body_percussion", "4ac9d8966679c648b62fa10a188179e186b97f24"),
        instruments=(LibraryInstrument("body_percussion", "Body percussion: small single sounds (36 heel L, 37 heel R, 38/39 half stomp, 40/41 stomp, 42/43 belly side, 44/45 belly centre, 46 chest thump, 47/48 chest side, 49/50 shoulder, 51 head, 52-55 cheek pops (mouth), 56/57 finger snap, 58/59 pinky snap, 60 finger clap, 61 hand clap)", "Programs/body.sfz", "drums", "Percussion", "keys 36-61"),),
    ),
)


def library(identifier: str) -> Library | None:
    return next((item for item in LIBRARIES if item.identifier == identifier), None)


def manifest(library_identifier: str) -> dict:
    """{"commit", "instruments": {instrument id: {"files": [[path, bytes], ...], "bytes": total}}}"""
    path = MANIFESTS / f"{library_identifier}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"instruments": {}}


def strictest(tags: list[str]) -> str:
    known = [tag for tag in tags if tag in TAG_ORDER]
    return max(known, key=TAG_ORDER.index) if known else "free"
