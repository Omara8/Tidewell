"""Turns a part's timeline into stereo audio: FluidSynth for soundfont instruments, the user's VST3/AU
plugins through pedalboard, and Tidewell's own synthesised textures."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np

from .. import paths
from .arrangement import PartTimeline
from .instruments import Instrument


class FluidSynthMissing(RuntimeError):
    """FluidSynth, which plays every built-in instrument, could not be loaded. The message is in plain words; the
    exact command that fixes it is in `command` (shown under "Details for troubleshooting")."""

    def __init__(self, message: str, command: str = "") -> None:
        super().__init__(message)
        self.command = command


def vendor_fluidsynth_folders(vendor_root: Path | None = None) -> list[Path]:
    """Every folder under engine/vendor/fluidsynth that holds the FluidSynth DLL. run.py unzips the official
    Windows build there, and the zip keeps its own top folder (fluidsynth-v2.6.1-win10-x64-cpp11/bin)."""
    root = vendor_root or paths.ENGINE_ROOT.parent / "vendor" / "fluidsynth"
    if not root.exists():
        return []
    return sorted({library.parent for library in root.rglob("*fluidsynth*.dll")})


def _prepare_fluidsynth_library() -> None:
    """Windows: find the FluidSynth DLL that run.py downloaded, wherever Tidewell was started from (the app,
    the command line, IntelliJ). Apple Silicon Macs: a non-Homebrew Python needs HOMEBREW_PREFIX for Homebrew's FluidSynth."""
    if sys.platform == "darwin" and not os.environ.get("HOMEBREW_PREFIX"):
        # Apple Silicon Python loads only Apple Silicon Homebrew's FluidSynth (/opt/homebrew); /usr/local is Intel Homebrew.
        import platform

        for prefix in ("/opt/homebrew",) if platform.machine() == "arm64" else ("/opt/homebrew", "/usr/local"):
            if Path(prefix, "lib", "libfluidsynth.dylib").exists():
                os.environ["HOMEBREW_PREFIX"] = prefix
                break
    if sys.platform == "win32":
        candidates = vendor_fluidsynth_folders()
        configured = os.environ.get("TIDEWELL_FLUIDSYNTH_BIN")
        if configured:
            candidates.insert(0, Path(configured))
        for folder in candidates:
            if folder.exists():
                os.add_dll_directory(str(folder))
                os.environ["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")


def load_fluidsynth():
    """Imports pyfluidsynth, turning its 'library not found' into a message that says how to fix it."""
    _prepare_fluidsynth_library()
    try:
        import fluidsynth
    except ImportError as error:
        # The message says it in plain words; the exact command goes under "Details for troubleshooting".
        plain, command = {
            "win32": ("Run Tidewell's setup again to reinstall it.", 'In the Tidewell folder, run: py run.py --setup (or: python run.py --setup)'),
            "darwin": ("Install FluidSynth with Homebrew, then start Tidewell again.", "In Terminal, run: brew install fluid-synth"),
        }.get(sys.platform, ("Install your system's FluidSynth library, then start Tidewell again.", "Debian and Ubuntu: sudo apt install libfluidsynth3 · Fedora: sudo dnf install fluidsynth-libs"))
        raise FluidSynthMissing(f"FluidSynth, the sound engine for the built-in instruments, could not be loaded. {plain}", command) from error
    return fluidsynth


def render_soundfont(timeline: PartTimeline, instrument: Instrument, sample_rate: int, total_samples: int, soundfont: Path) -> np.ndarray:
    fluidsynth = load_fluidsynth()

    synth = fluidsynth.Synth(
        gain=0.6,
        samplerate=float(sample_rate),
        **{"synth.reverb.active": 0, "synth.chorus.active": 0, "synth.polyphony": 512},
    )
    soundfont_id = synth.sfload(str(soundfont))
    is_drums = instrument.kind == "drums"
    # Quarter-tone notes play on their own channel, bent by a fixed amount (pitch bend moves a whole channel).
    channels = {0: 9 if is_drums else 0}
    # A played kit never hits the same sample twice the same way: hits rotate over three drum channels tuned a few
    # cents apart (with the humanizer's velocity changes, each hit sounds a little different). A machine-exact part
    # keeps every hit identical, as a drum machine does.
    drum_channels = [(9, 0), (10, -7), (11, 6)] if is_drums and not timeline.exact else [(9, 0)] if is_drums else []
    if not is_drums:
        for cents in sorted({event.cents for event in timeline.events if event.pitch is not None and event.cents}):
            channels[cents] = len(channels) if len(channels) < 9 else len(channels) + 1  # skip channel 9, the drum channel
    from ..timing import pitch_bend_for_cents

    for cents, channel in [*channels.items(), *((detune, channel) for channel, detune in drum_channels[1:])]:
        synth.program_select(channel, soundfont_id, 128 if is_drums else instrument.bank, instrument.program)
        synth.cc(channel, 7, 110)
        synth.cc(channel, 11, 127)
        if cents:
            synth.pitch_bend(channel, pitch_bend_for_cents(cents))

    from . import expression

    # (sample, order, kind, channel, a, b): note-offs, then pedal and pitch changes, then note-ons at the same sample.
    schedule = []
    import random

    rotation = random.Random(f"{timeline.name}:drum-hits")
    last_channel: dict[int, int] = {}
    for event in timeline.events:
        if event.pitch is None:
            continue
        channel = channels[0 if is_drums else event.cents]
        if len(drum_channels) > 1:
            # a different channel from this drum's last hit, so two hits in a row never match
            choices = [item for item, _ in drum_channels if item != last_channel.get(event.pitch)]
            channel = rotation.choice(choices)
            last_channel[event.pitch] = channel
        start = int(round(event.start_seconds * sample_rate))
        end = max(start + 1, int(round(event.end_seconds * sample_rate)))
        schedule.append((start, 2, "on", channel, event.pitch, event.velocity))
        schedule.append((end, 0, "off", channel, event.pitch, 0))
    if not is_drums:
        for seconds, value in expression.pedal_changes(timeline):
            for channel in channels.values():
                schedule.append((int(round(seconds * sample_rate)), 1, "cc", channel, 64, value))
        for seconds, cents in expression.pitch_changes(timeline):
            for base, channel in channels.items():
                schedule.append((int(round(seconds * sample_rate)), 1, "bend", channel, pitch_bend_for_cents(base + cents), 0))
    schedule.sort()

    output = np.zeros((total_samples, 2), dtype=np.float32)
    cursor = 0
    write_float = _float_writer(fluidsynth)

    def pull(until: int) -> None:
        nonlocal cursor
        until = min(until, total_samples)
        while cursor < until:
            count = min(until - cursor, 65536)
            block = write_float(synth, count)
            output[cursor : cursor + len(block)] = block
            cursor += len(block)

    for sample, _, kind, channel, first, second in schedule:
        pull(sample)
        if kind == "on":
            synth.noteon(channel, first, second)
        elif kind == "off":
            synth.noteoff(channel, first)
        elif kind == "cc":
            synth.cc(channel, first, second)
        else:
            synth.pitch_bend(channel, first)
    pull(total_samples)
    synth.delete()
    return output


def _float_writer(fluidsynth):
    """FluidSynth's 32-bit float output (pyfluidsynth only wraps the 16-bit one): (synth, frames) -> (frames, 2)."""
    import ctypes

    function = fluidsynth._fl.fluid_synth_write_float
    function.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    function.restype = ctypes.c_int

    def write(synth, frames: int) -> np.ndarray:
        buffer = np.zeros(frames * 2, dtype=np.float32)
        pointer = buffer.ctypes.data_as(ctypes.c_void_p)
        function(synth.synth, frames, pointer, 0, 2, pointer, 1, 2)
        return buffer.reshape(-1, 2)

    return write


def render_plugin(timeline: PartTimeline, instrument: Instrument, sample_rate: int, total_samples: int) -> np.ndarray:
    import mido
    from pedalboard import load_plugin

    from ..timing import pitch_bend_for_cents
    from . import expression

    plugin = load_plugin(instrument.plugin_path)
    if instrument.preset_path:
        plugin.load_preset(instrument.preset_path)
    output = np.zeros((total_samples, 2), dtype=np.float32)
    # Quarter-tone notes are played in their own pass with a fixed pitch bend, since a bend moves every sounding note.
    for cents in sorted({event.cents for event in timeline.events if event.pitch is not None}):
        messages = [mido.Message("pitchwheel", pitch=pitch_bend_for_cents(cents), time=0.0)] if cents else []
        for event in timeline.events:
            if event.pitch is None or event.cents != cents:
                continue
            messages.append(mido.Message("note_on", note=event.pitch, velocity=event.velocity, time=event.start_seconds))
            messages.append(mido.Message("note_off", note=event.pitch, velocity=0, time=event.end_seconds))
        for seconds, value in expression.pedal_changes(timeline):
            messages.append(mido.Message("control_change", control=64, value=value, time=seconds))
        for seconds, bend in expression.pitch_changes(timeline):
            messages.append(mido.Message("pitchwheel", pitch=pitch_bend_for_cents(cents + bend), time=seconds))
        messages.sort(key=lambda message: message.time)
        plugin.reset()
        audio = plugin(messages, duration=total_samples / sample_rate, sample_rate=sample_rate, num_channels=2)
        audio = np.asarray(audio, dtype=np.float32).T
        if audio.shape[0] < total_samples:
            audio = np.pad(audio, ((0, total_samples - audio.shape[0]), (0, 0)))
        output += audio[:total_samples]
    return output


def render_sfz(timeline: PartTimeline, instrument: Instrument, sample_rate: int, total_samples: int, sfizz: Path,
               guitar: dict | None = None) -> np.ndarray:
    """Plays a part through an SFZ program with the sfizz library, in 32-bit float. Every bend, slide, vibrato and
    quarter tone is scaled to the program's own bend range (one guitar bends two semitones, another a full octave).
    Quarter-tone notes get their own pass with a fixed bend (a bend moves every sounding note); on a program that only
    bends up, a quarter tone down is played as the semitone below bent up. Then Tidewell's guitar amp runs when the
    instrument asks for one."""
    from .. import sfz
    from ..timing import pitch_wheel
    from . import expression, sfizz_player

    bend_up, bend_down = sfz.bend_range(instrument.sfz_path)
    output = np.zeros((total_samples, 2), dtype=np.float32)
    groups = sorted({0 if instrument.drums else event.cents for event in timeline.events if event.pitch is not None})
    for cents in groups:
        semitone_shift, tuning = 0, cents
        if tuning < 0 and bend_down >= 0 and bend_up >= 100 + tuning:
            semitone_shift, tuning = -1, 100 + tuning  # E half-flat = E-flat bent up a quarter tone
        notes = [
            (event.start_seconds, event.end_seconds, min(127, max(0, event.pitch + instrument.transpose + semitone_shift)), event.velocity)
            for event in timeline.events
            if event.pitch is not None and (instrument.drums or event.cents == cents)
        ]
        if not notes:
            continue
        controls = []
        if not instrument.drums:
            controls += [(int(round(seconds * sample_rate)), "cc", 64, value) for seconds, value in expression.pedal_changes(timeline)]
            controls += [(int(round(seconds * sample_rate)), "bend", 0, pitch_wheel(tuning + bend, bend_up, bend_down)) for seconds, bend in expression.pitch_changes(timeline)]
        try:
            output += sfizz_player.render(sfizz, instrument.sfz_path, notes, sample_rate, total_samples, pitch_wheel(tuning, bend_up, bend_down), controls)
        except sfizz_player.SfizzError as error:
            raise RuntimeError(f"sfizz could not play {instrument.display}: {error}") from error
    if instrument.amp:
        guitar = guitar or {}
        output = guitar_amp(output, sample_rate, instrument.amp, guitar.get("amp", "classic"), int(guitar.get("cabinet", 1)))
    return output


AMP_SETTINGS = {
    # a clean jazz or soul amp: no drive to speak of, warm speaker band, a little compression
    "clean": {"drive_db": 3.0, "high_pass_hz": 70.0, "low_pass_hz": 7000.0, "presence_db": 1.0},
    # drive in dB, then a cabinet-like band: rock amps cut lows under ~90 Hz and highs over ~5-6 kHz
    "crunch": {"drive_db": 18.0, "high_pass_hz": 90.0, "low_pass_hz": 6000.0, "presence_db": 2.0},
    "high_gain": {"drive_db": 34.0, "high_pass_hz": 100.0, "low_pass_hz": 5200.0, "presence_db": 3.0},
}


AMP_MODELS = ("classic", "cabinet")
CABINETS = (1, 2, 3, 4)  # Voxengo IM Reverbs' "Direct Cabinet N1" to "N4": four recorded guitar speaker cabinets
# The cabinet amp's gain stages for each drive: a boost pedal into two tube-like stages (dB before each stage).
CABINET_STAGES = {"clean": (2.0, 0.0), "crunch": (12.0, 6.0), "high_gain": (22.0, 14.0)}


def guitar_amp(audio: np.ndarray, sample_rate: int, amp: str, model: str = "classic", cabinet: int = 1) -> np.ndarray:
    """Tidewell's amp for clean DI guitar samples, in two models the producer picks per part:
    - classic: pre-gain clipping, then the speaker's band limits as filters; darker and smoother.
    - cabinet: a boost pedal (low cut and a mid hump), two tube-like gain stages (the first slightly asymmetric),
      the amp's tone stack, then a real recorded guitar speaker cabinet (one of the four in render/rooms.py);
      brighter and more aggressive. Without the room pack it falls back to classic."""
    from pedalboard import Compressor, Distortion, HighpassFilter, LowpassFilter, PeakFilter, Pedalboard

    if model == "cabinet":
        played = _cabinet_amp(audio, sample_rate, amp, cabinet)
        if played is not None:
            return played
    settings = AMP_SETTINGS[amp]
    board = Pedalboard([
        HighpassFilter(cutoff_frequency_hz=80.0),  # tighten the lows before the clipping, like a tube screamer
        Distortion(drive_db=settings["drive_db"]),
        HighpassFilter(cutoff_frequency_hz=settings["high_pass_hz"]),
        PeakFilter(cutoff_frequency_hz=2500.0, gain_db=settings["presence_db"], q=0.8),
        LowpassFilter(cutoff_frequency_hz=settings["low_pass_hz"]),
        LowpassFilter(cutoff_frequency_hz=settings["low_pass_hz"] * 1.3),  # steeper cabinet roll-off
        Compressor(threshold_db=-18.0, ratio=3.0, attack_ms=5.0, release_ms=120.0),
    ])
    return board(audio.T.copy(), sample_rate).T.astype(np.float32)


def _cabinet_amp(audio: np.ndarray, sample_rate: int, amp: str, cabinet: int) -> np.ndarray | None:
    from pedalboard import (Compressor, Convolution, Gain, HighpassFilter, HighShelfFilter, LowpassFilter, LowShelfFilter,
                            PeakFilter, Pedalboard)

    from . import rooms

    recording = rooms.find(f"direct cabinet n{cabinet if cabinet in CABINETS else 1}")
    if recording is None:
        return None
    first_db, second_db = CABINET_STAGES[amp]
    signal = Pedalboard([
        HighpassFilter(cutoff_frequency_hz=110.0),                  # the boost pedal tightens the lows
        PeakFilter(cutoff_frequency_hz=720.0, gain_db=6.0, q=0.7),  # and pushes the mids into the amp
        Gain(gain_db=first_db),
    ])(audio.T.copy(), sample_rate)
    signal = (np.tanh(signal) + 0.15 * np.tanh(signal) ** 2).astype(np.float32)  # first stage, slightly asymmetric
    if second_db > 0:
        signal = Pedalboard([HighpassFilter(cutoff_frequency_hz=60.0), Gain(gain_db=second_db)])(signal, sample_rate)
        signal = np.tanh(signal).astype(np.float32)  # second stage
    signal = Pedalboard([
        LowShelfFilter(cutoff_frequency_hz=120.0, gain_db=3.0),         # the amp's tone stack: bass,
        PeakFilter(cutoff_frequency_hz=500.0, gain_db=-4.0, q=0.8),     # mids scooped a little,
        HighShelfFilter(cutoff_frequency_hz=2500.0, gain_db=2.0),       # treble
        Convolution(str(recording), mix=1.0),                           # a real speaker cabinet, recorded
        HighpassFilter(cutoff_frequency_hz=70.0),
        LowpassFilter(cutoff_frequency_hz=11000.0),
        Compressor(threshold_db=-16.0, ratio=2.5, attack_ms=8.0, release_ms=120.0),
    ])(signal, sample_rate)
    return signal.T.astype(np.float32)


# ---------------- textures ----------------
def _pink_noise(samples: int, generator: np.random.Generator) -> np.ndarray:
    from scipy.signal import lfilter

    white = generator.standard_normal(samples).astype(np.float64)
    # Paul Kellet's economy pink filter as a single IIR.
    b = [0.049922035, -0.095993537, 0.050612699, -0.004408786]
    a = [1, -2.494956002, 2.017265875, -0.522189400]
    pink = lfilter(b, a, white)
    return (pink / (np.max(np.abs(pink)) + 1e-9)).astype(np.float32)


def _band(signal: np.ndarray, low: float | None, high: float | None, sample_rate: int) -> np.ndarray:
    from scipy.signal import butter, sosfilt

    if low and high:
        sos = butter(2, [low, high], btype="bandpass", fs=sample_rate, output="sos")
    elif high:
        sos = butter(2, high, btype="lowpass", fs=sample_rate, output="sos")
    else:
        sos = butter(2, low, btype="highpass", fs=sample_rate, output="sos")
    return sosfilt(sos, signal).astype(np.float32)


def _swell_envelope(length: int, shape: str) -> np.ndarray:
    position = np.linspace(0.0, 1.0, length, dtype=np.float32)
    if shape == "wave":
        # rise for 45%, break at the crest, long wash back
        rise = np.clip(position / 0.45, 0, 1) ** 1.6
        fall = np.clip((1.0 - position) / 0.55, 0, 1) ** 1.3
        return np.minimum(rise, np.where(position < 0.45, 1.0, fall)).astype(np.float32)
    # clip: sin(pi) is a hair below zero in floating point, and a negative number to the power 1.5 is NaN
    return (np.clip(np.sin(np.pi * position), 0.0, 1.0) ** 1.5).astype(np.float32)


# ---------------- ocean waves ----------------
# Each `swell` the Arranger writes is one wave. A wave is modelled the way surf behaves:
#   approach  a low rumble that swells and brightens as the water rises
#   break     the crash at the crest: a short broadband burst with a low thump under it
#   wash      the water pulling back: bubbly, fizzing spray that thins out and darkens
# Real waves are never identical, so every wave gets its own size, crest point, crash strength, wash length and
# stereo path, and some waves bring a smaller follow-up wave. Under it all, a distant surf bed rises and falls slowly.
WAVE_BANDS = {  # band name: (low Hz, high Hz)
    "sub": (None, 220.0),
    "low": (220.0, 650.0),
    "mid": (650.0, 1700.0),
    "high": (1700.0, 5200.0),
}


def _pan_gains(position: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    angle = (np.clip(position, -1.0, 1.0) + 1.0) * np.pi / 4.0
    return np.cos(angle).astype(np.float32), np.sin(angle).astype(np.float32)


def _bubbles(length: int, sample_rate: int, density_start: float, density_end: float, generator: np.random.Generator) -> np.ndarray:
    """A grain envelope of tiny bubble pops whose density thins out over the length."""
    from scipy.signal import fftconvolve

    seconds = length / sample_rate
    expected = (density_start + density_end) / 2.0 * seconds
    count = max(1, int(generator.poisson(expected)))
    # thinning: raising uniform positions to a power above 1 packs more pops early and fewer late
    thinning = 1.0 + min(2.0, density_start / max(density_end, 1e-3) / 6.0)
    positions = generator.random(count) ** thinning
    impulses = np.zeros(length, dtype=np.float32)
    indexes = np.clip((positions * length).astype(int), 0, length - 1)
    impulses[indexes] = generator.uniform(0.3, 1.0, count).astype(np.float32)
    grain = np.hanning(max(8, int(sample_rate * generator.uniform(0.004, 0.012)))).astype(np.float32)
    return np.clip(fftconvolve(impulses, grain, mode="same").astype(np.float32), 0.0, None)


def _render_ocean_waves(timeline: PartTimeline, sample_rate: int, total_samples: int, generator: np.random.Generator) -> np.ndarray:
    output = np.zeros((total_samples, 2), dtype=np.float32)
    # independent noise per channel so the sea sounds wide; each band filtered once for the whole track
    bands = []
    for _ in range(2):
        pink = _pink_noise(total_samples, generator)
        white = generator.standard_normal(total_samples).astype(np.float32)
        bands.append({
            "sub": _band(pink, None, WAVE_BANDS["sub"][1], sample_rate),
            "low": _band(pink, *WAVE_BANDS["low"], sample_rate),
            "mid": _band(pink, *WAVE_BANDS["mid"], sample_rate),
            "high": _band(white, *WAVE_BANDS["high"], sample_rate) * 0.35,
        })

    # the waves: the Arranger's swells plus the occasional smaller follow-up wave
    waves = []
    for event in timeline.events:
        start = int(event.start_seconds * sample_rate)
        length = int((event.end_seconds - event.start_seconds) * sample_rate)
        if length < sample_rate // 2:
            continue
        size = event.velocity / 127.0 * generator.uniform(0.75, 1.12)
        waves.append((start, length, size))
        if generator.random() < 0.45:
            follow_start = start + int(length * generator.uniform(0.38, 0.6))
            follow_length = int(length * generator.uniform(0.45, 0.7))
            waves.append((follow_start, follow_length, size * generator.uniform(0.3, 0.5)))

    for start, length, size in waves:
        if start >= total_samples:
            continue
        end = min(total_samples, start + length)
        span = end - start
        position = np.arange(span, dtype=np.float32) / length
        crest = generator.uniform(0.36, 0.52)  # where in the wave it breaks
        crash_seconds = generator.uniform(0.5, 1.3)
        wash_power = generator.uniform(1.4, 2.6)  # how fast the wash fades

        approach = np.where(position < crest, (position / crest) ** 2.2, 0.0).astype(np.float32)
        after = np.clip((position - crest) / (1.0 - crest), 0.0, 1.0)
        wash = np.where(position >= crest, (1.0 - after) ** wash_power, 0.0).astype(np.float32)
        since_crest = (position - crest) * length / sample_rate
        crash = np.where(since_crest >= 0, np.exp(-np.clip(since_crest, 0, None) / (crash_seconds / 3.0)), 0.0).astype(np.float32)
        attack = np.clip(since_crest / 0.03 + 1.0, 0.0, 1.0).astype(np.float32)  # 30 ms rise into the crash
        crash = crash * attack
        bubbles = _bubbles(span, sample_rate, generator.uniform(120, 220), generator.uniform(8, 25), generator)
        bubbles = bubbles / (bubbles.max() or 1.0) * wash

        # rising water: rumble and low band grow; the brightness rises with it (more mid near the crest)
        weights = {
            "sub": 0.9 * approach + 0.8 * crash + 0.5 * wash,
            "low": 0.7 * approach**1.3 + 1.0 * crash + 0.7 * wash**1.2,
            "mid": 0.25 * approach**3 + 0.9 * crash + 0.35 * wash**1.6,
            "high": 0.55 * crash**1.5 + 0.6 * bubbles + 0.12 * wash**2,
        }
        # each wave rolls in from one side and spreads; the wash drifts back a little
        side = generator.uniform(-0.6, 0.6)
        drift = generator.uniform(-0.35, 0.35)
        pan_path = side + drift * np.sin(np.pi * position)
        left_gain, right_gain = _pan_gains(pan_path)
        for channel, channel_gain in enumerate((left_gain, right_gain)):
            # a few milliseconds of difference between the ears keeps the wave wide
            offset = int(sample_rate * generator.uniform(0.0, 0.006)) * channel
            source_start = min(total_samples - span, start + offset) if total_samples > span else 0
            mixed = np.zeros(span, dtype=np.float32)
            for band_name, weight in weights.items():
                mixed += bands[channel][band_name][source_start : source_start + span] * weight
            output[start:end, channel] += mixed * size * channel_gain * np.sqrt(2.0)

    # a distant surf bed that never sits still: slow random rise and fall over 8-20 seconds
    steps = max(2, int(total_samples / sample_rate / generator.uniform(8, 20)) + 2)
    from scipy.interpolate import CubicSpline

    knots = np.linspace(0, total_samples, steps)
    levels = generator.uniform(0.06, 0.16, steps)
    bed_level = np.clip(CubicSpline(knots, levels)(np.arange(total_samples)), 0.03, 0.2).astype(np.float32)
    for channel in range(2):
        output[:, channel] += (bands[channel]["sub"] + 0.5 * bands[channel]["low"]) * bed_level
    return output


def _render_vinyl(timeline: PartTimeline, sample_rate: int, total_samples: int, generator: np.random.Generator) -> np.ndarray:
    """A record playing under the music: mostly tiny dust ticks, now and then a louder pop, a faint hiss and a low
    rumble, with the crackle thickening once per turn of the record (33 rpm: every 1.8 seconds). Real vinyl is clicks
    and pops over near-silence, not a wall of noise."""
    seconds = total_samples / sample_rate
    rotation = 0.5 + 0.5 * np.sin(2 * np.pi * (33.333 / 60.0) * np.arange(total_samples) / sample_rate + generator.uniform(0, 6.28))
    envelope = np.zeros(total_samples, dtype=np.float32)
    for event in timeline.events:
        start = int(event.start_seconds * sample_rate)
        end = min(total_samples, int(event.end_seconds * sample_rate))
        envelope[start:end] = np.maximum(envelope[start:end], event.velocity / 127.0)
    output = np.zeros((total_samples, 2), dtype=np.float32)
    rumble = _band(generator.standard_normal(total_samples).astype(np.float32), 20.0, 60.0, sample_rate) * 0.02
    for channel in range(2):
        ticks = np.zeros(total_samples, dtype=np.float32)
        count = int(seconds * 12)
        positions = generator.integers(0, total_samples, count)
        keep = generator.uniform(0, 1, count) < (0.35 + 0.65 * rotation[positions])  # denser on one side of the record
        positions = positions[keep]
        # most ticks are faint, a few stand out (a long-tailed spread, like real dust)
        ticks[positions] = (generator.choice([-1.0, 1.0], len(positions)) * generator.pareto(3.0, len(positions)).clip(0, 3) * 0.15).astype(np.float32)
        ticks = _band(ticks, 1500.0, 9000.0, sample_rate)
        pops = np.zeros(total_samples, dtype=np.float32)
        pop_positions = generator.integers(0, total_samples, int(seconds * 0.4))
        pops[pop_positions] = generator.choice([-1.0, 1.0], len(pop_positions)) * generator.uniform(0.08, 0.2, len(pop_positions))
        decay = np.exp(-np.arange(int(0.004 * sample_rate)) / (0.0008 * sample_rate)).astype(np.float32)
        pops = _band(np.convolve(pops, decay)[:total_samples].astype(np.float32), 300.0, 4000.0, sample_rate)
        hiss = _band(generator.standard_normal(total_samples).astype(np.float32), 4000.0, 11000.0, sample_rate) * 0.0008
        output[:, channel] = (ticks + pops + hiss + rumble) * envelope
    return output


RECORDINGS_FOLDER = paths.ASSETS_ROOT / "recordings"
RECORDING_CROSSFADE_SECONDS = 3.0  # joins between stretches of a recording blend over this long (equal power)
RECORDING_FADE_SECONDS = 1.5  # a swell fades the recording in and out over this long
_RECORDINGS: dict[tuple[str, int], np.ndarray] = {}


def _recording(name: str, sample_rate: int) -> np.ndarray:
    """A recording from assets/recordings as stereo float32 at the track's sample rate (kept for the session)."""
    from math import gcd

    import soundfile
    from scipy.signal import resample_poly

    key = (name, sample_rate)
    if key not in _RECORDINGS:
        audio, rate = soundfile.read(RECORDINGS_FOLDER / name, dtype="float32", always_2d=True)
        if audio.shape[1] == 1:
            audio = np.repeat(audio, 2, axis=1)
        if rate != sample_rate:
            common = gcd(int(rate), int(sample_rate))
            audio = resample_poly(audio, sample_rate // common, int(rate) // common, axis=0).astype(np.float32)
        _RECORDINGS[key] = audio[:, :2]
    return _RECORDINGS[key]


def _recording_bed(recording: np.ndarray, total_samples: int, sample_rate: int, generator: np.random.Generator) -> np.ndarray:
    """The recording laid end to end for the whole track: each stretch starts at a different point of the recording
    and blends into the next with an equal-power crossfade, so a long track never hears an obvious loop."""
    fade = min(int(RECORDING_CROSSFADE_SECONDS * sample_rate), len(recording) // 4)
    output = np.zeros((total_samples, 2), dtype=np.float32)
    position = 0
    while position < total_samples:
        length = int(min(len(recording), max(fade * 3, generator.uniform(0.5, 1.0) * len(recording))))
        start = int(generator.integers(0, max(1, len(recording) - length + 1)))
        piece = recording[start:start + length].copy()
        if position > 0 and fade:
            curve = np.linspace(0.0, np.pi / 2, fade, dtype=np.float32)
            piece[:fade] *= np.sin(curve)[:, None]
            output[position:position + fade] *= np.cos(curve)[:min(fade, total_samples - position), None]
        end = min(total_samples, position + len(piece))
        output[position:end] += piece[:end - position]
        position = end - fade if end < total_samples else end
    return output


def _render_recorded_texture(timeline: PartTimeline, instrument: Instrument, sample_rate: int, total_samples: int,
                             generator: np.random.Generator) -> np.ndarray:
    """A real recording (rain, the sea) under the music: it sounds while the part's notes do, at each note's
    velocity, fading in and out at the edges."""
    from scipy.signal import fftconvolve

    bed = _recording_bed(_recording(instrument.recording, sample_rate), total_samples, sample_rate, generator)
    envelope = np.zeros(total_samples, dtype=np.float32)
    for event in timeline.events:
        start = int(event.start_seconds * sample_rate)
        end = min(total_samples, int(event.end_seconds * sample_rate))
        if end > start:
            envelope[start:end] = np.maximum(envelope[start:end], event.velocity / 127.0)
    smoothing = max(1, int(RECORDING_FADE_SECONDS * sample_rate))
    kernel = np.hanning(smoothing * 2 + 1).astype(np.float32)
    envelope = np.clip(fftconvolve(envelope, kernel / kernel.sum(), mode="same"), 0.0, None).astype(np.float32)  # FFT: fast at any length
    return bed * envelope[:, None]


def render_texture(timeline: PartTimeline, instrument: Instrument, sample_rate: int, total_samples: int, seed: int) -> np.ndarray:
    generator = np.random.default_rng(seed)
    output = np.zeros((total_samples, 2), dtype=np.float32)
    if instrument.recording:
        output = _render_recorded_texture(timeline, instrument, sample_rate, total_samples, generator)
    elif instrument.identifier == "ocean_waves":
        output = _render_ocean_waves(timeline, sample_rate, total_samples, generator)
    elif instrument.identifier == "rain":
        for channel in range(2):
            hiss = _band(generator.standard_normal(total_samples).astype(np.float32), 1500.0, 8000.0, sample_rate)
            drops = np.zeros(total_samples, dtype=np.float32)
            count = int(total_samples / sample_rate * 120)
            positions = generator.integers(0, total_samples, count)
            drops[positions] = generator.uniform(0.2, 1.0, count).astype(np.float32)
            drops = _band(drops, 2000.0, 10000.0, sample_rate) * 3.0
            bed = hiss * 0.4 + drops
            envelope = np.zeros(total_samples, dtype=np.float32)
            for event in timeline.events:
                start = int(event.start_seconds * sample_rate)
                end = min(total_samples, int(event.end_seconds * sample_rate))
                if end - start > 16:
                    envelope[start:end] = np.maximum(envelope[start:end], _swell_envelope(end - start, "swell") * event.velocity / 127.0)
            output[:, channel] = bed * envelope
    elif instrument.identifier == "vinyl":
        output = _render_vinyl(timeline, sample_rate, total_samples, generator)
    peak = float(np.max(np.abs(output))) or 1.0
    return output / peak * 0.5
