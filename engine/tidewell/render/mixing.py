"""The mix, the way an engineer builds one: every part shaped on its own channel (EQ, compression, tape-style
warmth, width, pan, level), then sent to ONE shared room and one tempo-synced delay so the band sounds like it
plays in the same space; sidechain ducking where the genre pumps; then the mix bus (tilt, glue compression, tape,
mono low end, width) before mastering. The Concept agent chooses the settings and the Mixer agent adjusts them;
this module only carries them out.

Concept fields (all optional; missing ones keep a neutral default):
    "room":   {"size": 0-1, "decay_seconds": 0.3-6, "damping": 0-1, "predelay_ms": 0-80}
    "master": {"tilt_db": -3..3, "glue": 0-1, "tape": 0-1, "mono_below_hz": 0-200, "width": 0.5-1.5}
    part "mix": {"volume_db", "pan", "reverb" (send to the room, 0-1), "delay" (send, 0-1), "lowpass_hz",
                 "eq": {"low_cut_hz": 20-500, "low_db": -12..12 (at 120 Hz), "mid_hz": 200-5000, "mid_db": -12..12,
                        "presence_db": -12..12 (at 3.5 kHz), "air_db": -12..12 (at 10 kHz)},
                 "compress": 0-1, "saturation": 0-1, "width": 0-1.5,
                 "sidechain": {"from": "<part>", "depth_db": 0-24}}
"""

from __future__ import annotations

import numpy as np

# Ranges the agents may use; values outside are clamped here and reported by the producer's checks.
RANGES = {
    "volume_db": (-36.0, 6.0),
    "pan": (-1.0, 1.0),
    "reverb": (0.0, 1.0),
    "delay": (0.0, 1.0),
    "lowpass_hz": (200.0, 20000.0),
    "compress": (0.0, 1.0),
    "saturation": (0.0, 1.0),
    "width": (0.0, 1.5),
}
EQ_RANGES = {
    "low_cut_hz": (20.0, 500.0),
    "low_db": (-12.0, 12.0),
    "mid_hz": (200.0, 5000.0),
    "mid_db": (-12.0, 12.0),
    "presence_db": (-12.0, 12.0),
    "air_db": (-12.0, 12.0),
}
ROOM_RANGES = {"size": (0.0, 1.0), "decay_seconds": (0.3, 6.0), "damping": (0.0, 1.0), "predelay_ms": (0.0, 80.0)}
MASTER_RANGES = {"tilt_db": (-3.0, 3.0), "glue": (0.0, 1.0), "tape": (0.0, 1.0), "mono_below_hz": (0.0, 200.0), "width": (0.5, 1.5)}
SIDECHAIN_DEPTH_RANGE = (0.0, 24.0)

ROOM_RETURN = 0.8  # the room and delay returns' fixed level; each part's send decides how much of it reaches the room
DELAY_RETURN = 0.6
DEFAULT_ROOM = {"size": 0.5, "decay_seconds": 1.8, "damping": 0.5, "predelay_ms": 20.0}
DEFAULT_MASTER = {"tilt_db": 0.0, "glue": 0.35, "tape": 0.0, "mono_below_hz": 120.0, "width": 1.0}


def _clamp(value, limits: tuple[float, float], default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not np.isfinite(number):
        return default
    return max(limits[0], min(limits[1], number))


def _gain(decibels: float) -> float:
    return float(10.0 ** (decibels / 20.0))


def _board(effects: list, audio: np.ndarray, sample_rate: int) -> np.ndarray:
    from pedalboard import Pedalboard

    if not effects:
        return audio
    return Pedalboard(effects)(audio.T.copy(), sample_rate).T.astype(np.float32)


def _filter(audio: np.ndarray, kind: str, frequency: float, sample_rate: int, order: int = 4, zero_phase: bool = False) -> np.ndarray:
    """A steep Butterworth high or low cut (order 4 = 24 dB per octave, like an engineer's low cut). zero_phase runs
    it forwards and backwards, so what it keeps can be subtracted from the original exactly (a clean crossover)."""
    from scipy.signal import butter, sosfilt, sosfiltfilt

    frequency = min(frequency, sample_rate * 0.45)
    sections = butter(order, frequency, btype=kind, fs=sample_rate, output="sos")
    return (sosfiltfilt if zero_phase else sosfilt)(sections, audio, axis=0).astype(np.float32)


def _saturate(audio: np.ndarray, amount: float) -> np.ndarray:
    """Tape-style warmth: a soft, level-matched curve that rounds peaks and adds gentle harmonics."""
    if amount <= 0:
        return audio
    drive = 1.0 + 5.0 * amount
    peak = float(np.max(np.abs(audio))) or 1.0
    normalised = audio / peak
    shaped = np.tanh(normalised * drive) / np.tanh(drive)
    blended = (1.0 - 0.6 * amount) * normalised + 0.6 * amount * shaped
    return (blended * peak).astype(np.float32)


def _set_width(audio: np.ndarray, width: float) -> np.ndarray:
    """Stereo width: 0 = mono, 1 = as recorded, up to 1.5 = wider."""
    if abs(width - 1.0) < 1e-6:
        return audio
    mid = (audio[:, 0] + audio[:, 1]) * 0.5
    side = (audio[:, 0] - audio[:, 1]) * 0.5 * width
    return np.stack([mid + side, mid - side], axis=1).astype(np.float32)


def channel(audio: np.ndarray, mix: dict, sample_rate: int) -> np.ndarray:
    """One part's channel strip: EQ, compression, warmth, lowpass, width, pan and level (sends are taken after)."""
    from pedalboard import Compressor, HighShelfFilter, LowShelfFilter, PeakFilter

    eq = mix.get("eq") or {}
    effects = []
    low_cut = _clamp(eq.get("low_cut_hz"), EQ_RANGES["low_cut_hz"], 20.0)
    low = _clamp(eq.get("low_db"), EQ_RANGES["low_db"], 0.0)
    if low:
        effects.append(LowShelfFilter(cutoff_frequency_hz=120.0, gain_db=low, q=0.7))
    mid = _clamp(eq.get("mid_db"), EQ_RANGES["mid_db"], 0.0)
    if mid:
        effects.append(PeakFilter(cutoff_frequency_hz=_clamp(eq.get("mid_hz"), EQ_RANGES["mid_hz"], 1000.0), gain_db=mid, q=1.0))
    presence = _clamp(eq.get("presence_db"), EQ_RANGES["presence_db"], 0.0)
    if presence:
        effects.append(PeakFilter(cutoff_frequency_hz=3500.0, gain_db=presence, q=0.8))
    air = _clamp(eq.get("air_db"), EQ_RANGES["air_db"], 0.0)
    if air:
        effects.append(HighShelfFilter(cutoff_frequency_hz=10000.0, gain_db=air, q=0.7))
    compress = _clamp(mix.get("compress"), RANGES["compress"], 0.0)
    if compress > 0:
        # more amount: a lower threshold and a firmer ratio; quick enough to hold a part steady, slow enough to keep its attack
        effects.append(Compressor(threshold_db=-10.0 - 20.0 * compress, ratio=1.5 + 4.5 * compress, attack_ms=12.0, release_ms=160.0))
    lowpass = _clamp(mix.get("lowpass_hz"), RANGES["lowpass_hz"], 20000.0)
    processed = _filter(audio, "highpass", low_cut, sample_rate) if low_cut > 25 else audio
    processed = _board(effects, processed, sample_rate)
    processed = _saturate(processed, _clamp(mix.get("saturation"), RANGES["saturation"], 0.0))
    if lowpass < 19000:
        processed = _filter(processed, "lowpass", lowpass, sample_rate, order=2)
    processed = _set_width(processed, _clamp(mix.get("width"), RANGES["width"], 1.0))
    processed = processed * _gain(_clamp(mix.get("volume_db", -6), RANGES["volume_db"], -6.0))
    pan = _clamp(mix.get("pan"), RANGES["pan"], 0.0)
    angle = (pan + 1.0) * np.pi / 4.0
    processed[:, 0] *= np.cos(angle) * np.sqrt(2.0)
    processed[:, 1] *= np.sin(angle) * np.sqrt(2.0)
    return processed.astype(np.float32)


def envelope(audio: np.ndarray, sample_rate: int, attack_ms: float = 5.0, release_ms: float = 150.0) -> np.ndarray:
    """A level follower (0..1) like a compressor's detector: rises within a few ms of each hit, falls back slowly.
    Worked out on 1 ms steps, then spread back over the samples."""
    step = max(1, sample_rate // 1000)
    frames = -(-audio.shape[0] // step)
    level = np.zeros(frames * step, dtype=np.float32)
    level[: audio.shape[0]] = np.abs(audio).max(axis=1)
    level = level.reshape(frames, step).max(axis=1)
    attack = np.exp(-1.0 / max(attack_ms, 0.1))
    release = np.exp(-1.0 / max(release_ms, 0.1))
    follower = np.empty(frames, dtype=np.float32)
    current = 0.0
    for index, value in enumerate(level):
        coefficient = attack if value > current else release
        current = coefficient * current + (1.0 - coefficient) * value
        follower[index] = current
    top = float(np.percentile(follower, 99.5)) or 1.0
    return np.clip(np.repeat(follower / top, step)[: audio.shape[0]], 0.0, 1.0).astype(np.float32)


def apply_sidechains(channels: dict[str, np.ndarray], parts: list[dict], sample_rate: int) -> dict[str, np.ndarray]:
    """Ducks a part under another (pads and bass pumping under the kick in house, a bass making room for the kick)."""
    result = dict(channels)
    for part in parts:
        sidechain = (part.get("mix") or {}).get("sidechain") or {}
        source = sidechain.get("from")
        if not source or source not in channels or part["name"] not in channels:
            continue
        depth = _clamp(sidechain.get("depth_db"), SIDECHAIN_DEPTH_RANGE, 6.0)
        follower = envelope(channels[source], sample_rate)
        result[part["name"]] = (channels[part["name"]] * (10.0 ** (-depth * follower / 20.0))[:, None]).astype(np.float32)
    return result


def room(sends: np.ndarray, settings: dict, sample_rate: int) -> np.ndarray:
    """The one room every part is sent to: pre-delay, then the reverb (a real room recording when settings["space"]
    names one, else an algorithmic room), with its lows cut so the bass stays clean."""
    from pedalboard import HighpassFilter, LowpassFilter, Reverb

    values = {key: _clamp(settings.get(key), limits, DEFAULT_ROOM[key]) for key, limits in ROOM_RANGES.items()}
    predelay = int(values["predelay_ms"] / 1000.0 * sample_rate)
    if predelay:
        sends = np.concatenate([np.zeros((predelay, 2), dtype=np.float32), sends[:-predelay]])
    # A real room recording when the concept names one (see rooms.py); otherwise the algorithmic room below.
    from . import rooms

    recording = rooms.find(settings.get("space"))
    if recording is not None:
        from pedalboard import Convolution

        return _board([
            Convolution(str(recording), mix=1.0),
            HighpassFilter(cutoff_frequency_hz=180.0),
            LowpassFilter(cutoff_frequency_hz=12000.0 - 6000.0 * values["damping"]),
        ], sends, sample_rate)
    # a longer decay needs a bigger virtual room; the size chooses how close the early reflections are
    room_size = float(np.clip(0.25 + 0.12 * values["decay_seconds"] + 0.2 * values["size"], 0.1, 0.98))
    return _board([
        Reverb(room_size=room_size, damping=values["damping"], wet_level=1.0, dry_level=0.0, width=1.0),
        HighpassFilter(cutoff_frequency_hz=180.0),
        LowpassFilter(cutoff_frequency_hz=11000.0 - 6000.0 * values["damping"]),
    ], sends, sample_rate)


def delay(sends: np.ndarray, tempo: float, sample_rate: int) -> np.ndarray:
    """A tempo-synced dotted-eighth delay, darkened and thinned so its echoes sit behind the music."""
    from pedalboard import Delay, HighpassFilter, LowpassFilter

    return _board([
        Delay(delay_seconds=60.0 / tempo * 0.75, feedback=0.35, mix=1.0),
        HighpassFilter(cutoff_frequency_hz=300.0),
        LowpassFilter(cutoff_frequency_hz=5000.0),
    ], sends, sample_rate)


def mix(parts_audio: dict[str, np.ndarray], parts: list[dict], concept: dict, tempo: float, sample_rate: int) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Every part through its channel, sidechains, then its sends to the shared room and delay. Returns the summed
    mix (before the mix bus) and one stem per part: its channel plus its own share of the room and the delay. The
    room and delay are linear, so the stems add up exactly to the mix."""
    by_name = {part["name"]: part for part in parts}
    channels = {name: channel(audio, (by_name.get(name) or {}).get("mix") or {}, sample_rate) for name, audio in parts_audio.items()}
    channels = apply_sidechains(channels, parts, sample_rate)
    room_settings = concept.get("room") or {}
    stems: dict[str, np.ndarray] = {}
    for name, audio in channels.items():
        settings = (by_name.get(name) or {}).get("mix") or {}
        stem = audio.copy()
        reverb_send = _clamp(settings.get("reverb"), RANGES["reverb"], 0.0)
        if reverb_send:
            stem += room(audio * reverb_send, room_settings, sample_rate)[: audio.shape[0]] * ROOM_RETURN
        delay_send = _clamp(settings.get("delay"), RANGES["delay"], 0.0)
        if delay_send:
            stem += delay(audio * delay_send, tempo, sample_rate)[: audio.shape[0]] * DELAY_RETURN
        stems[name] = stem.astype(np.float32)
    length = max(audio.shape[0] for audio in stems.values())
    mixed = np.zeros((length, 2), dtype=np.float32)
    for audio in stems.values():
        mixed[: audio.shape[0]] += audio
    return mixed, stems


def mix_bus(mixed: np.ndarray, settings: dict, sample_rate: int) -> np.ndarray:
    """The mix bus before loudness: tilt EQ (darker or brighter), glue compression, tape, mono low end, width."""
    from pedalboard import Compressor, HighShelfFilter, HighpassFilter, LowShelfFilter

    values = {key: _clamp(settings.get(key), limits, DEFAULT_MASTER[key]) for key, limits in MASTER_RANGES.items()}
    effects = [HighpassFilter(cutoff_frequency_hz=30.0)]
    if values["tilt_db"]:
        # a tilt pivots around 1 kHz: lows up and highs down for a darker mix, the reverse for a brighter one
        effects += [LowShelfFilter(cutoff_frequency_hz=300.0, gain_db=-values["tilt_db"] / 2, q=0.5),
                    HighShelfFilter(cutoff_frequency_hz=3000.0, gain_db=values["tilt_db"] / 2, q=0.5)]
    if values["glue"]:
        effects.append(Compressor(threshold_db=-12.0 - 14.0 * values["glue"], ratio=1.5 + 1.5 * values["glue"], attack_ms=30.0, release_ms=300.0))
    result = _board(effects, mixed, sample_rate)
    result = _saturate(result, values["tape"] * 0.7)
    if values["mono_below_hz"] > 0:
        side = (result[:, 0] - result[:, 1]) * 0.5
        low_side = _filter(side[:, None], "lowpass", values["mono_below_hz"], sample_rate, zero_phase=True)[:, 0]
        side = side - low_side
        mid = (result[:, 0] + result[:, 1]) * 0.5
        result = np.stack([mid + side, mid - side], axis=1).astype(np.float32)
    return _set_width(result, values["width"])
