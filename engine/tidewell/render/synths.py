"""Synths Tidewell makes itself, in code (no recordings, no download, Free tier).

They exist because the General MIDI pads and synths sound like a toy: a single static waveform. These ones move
the way a real analog synth does: several slightly detuned oscillators per note (so the sound breathes and widens),
a filter that drifts slowly, envelopes with real attack and release, gentle saturation, and voices spread across
the stereo field. Each note follows the part's bends and vibrato like any other instrument.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.signal import sosfilt, sosfilt_zi

from . import expression
from .arrangement import PartTimeline

BLOCK = 512  # samples between filter updates (about 10 ms)


@dataclass(frozen=True)
class Patch:
    oscillator: str  # saw | square | triangle | sine | fm | pluck
    voices: int = 1  # oscillators per note, spread in pitch and stereo
    detune_cents: float = 0.0  # spread between the outermost voices
    sub: float = 0.0  # level of a sine one octave below
    attack: float = 0.01
    decay: float = 0.2
    sustain: float = 1.0
    release: float = 0.3
    cutoff_hz: float = 4000.0
    cutoff_envelope_hz: float = 0.0  # extra cutoff at the start of a note, falling away with the decay
    drift_hz: float = 0.0  # how far the filter wanders (a slow wave per note, different each note)
    drive: float = 0.0  # soft saturation
    width: float = 0.6  # stereo spread of the voices
    velocity_brightness: float = 0.5  # how much harder notes open the filter
    fm_ratio: float = 1.0
    fm_index: float = 0.0


PATCHES = {
    "tidewell_warm_pad": Patch("saw", voices=5, detune_cents=18, attack=1.2, decay=1.0, sustain=0.85, release=2.2,
                               cutoff_hz=1400, cutoff_envelope_hz=500, drift_hz=500, drive=0.15, width=0.9),
    "tidewell_glass_pad": Patch("triangle", voices=4, detune_cents=10, sub=0.15, attack=1.6, decay=1.5, sustain=0.8,
                                release=2.8, cutoff_hz=5200, drift_hz=1200, width=1.0, velocity_brightness=0.2),
    "tidewell_string_machine": Patch("saw", voices=6, detune_cents=24, attack=0.45, decay=0.6, sustain=0.9, release=1.2,
                                     cutoff_hz=2600, drift_hz=400, drive=0.1, width=1.0),
    "tidewell_dark_drone": Patch("saw", voices=3, detune_cents=12, sub=0.4, attack=2.5, decay=2.0, sustain=0.9, release=3.5,
                                 cutoff_hz=600, drift_hz=350, drive=0.2, width=0.8),
    "tidewell_analog_bass": Patch("saw", voices=2, detune_cents=6, sub=0.6, attack=0.004, decay=0.35, sustain=0.55,
                                  release=0.12, cutoff_hz=380, cutoff_envelope_hz=1800, drive=0.35, width=0.15),
    "tidewell_sub_bass": Patch("sine", sub=0.0, attack=0.006, decay=0.2, sustain=0.9, release=0.15, cutoff_hz=900,
                               drive=0.25, width=0.0, velocity_brightness=0.0),
    "tidewell_soft_lead": Patch("saw", voices=2, detune_cents=7, attack=0.03, decay=0.4, sustain=0.75, release=0.35,
                                cutoff_hz=2200, cutoff_envelope_hz=1600, drift_hz=250, drive=0.15, width=0.35),
    "tidewell_square_lead": Patch("square", voices=2, detune_cents=5, attack=0.01, decay=0.25, sustain=0.7, release=0.25,
                                  cutoff_hz=3000, cutoff_envelope_hz=1500, drive=0.1, width=0.3),
    "tidewell_soft_keys": Patch("fm", attack=0.003, decay=1.6, sustain=0.0, release=0.5, cutoff_hz=6000,
                                fm_ratio=1.0, fm_index=2.2, width=0.4),
    "tidewell_pluck": Patch("pluck", attack=0.001, decay=1.2, sustain=0.0, release=0.3, cutoff_hz=5000, width=0.5),
}

DISPLAY = {
    "tidewell_warm_pad": ("Warm analog pad — made by Tidewell (detuned saws, slow-moving filter)", "C2-C6", "Synth pads"),
    "tidewell_glass_pad": ("Glassy airy pad — made by Tidewell (soft, wide, shimmering)", "C3-C7", "Synth pads"),
    "tidewell_string_machine": ("String machine pad — made by Tidewell (70s ensemble strings)", "C2-C6", "Synth pads"),
    "tidewell_dark_drone": ("Dark drone pad — made by Tidewell (low, slowly evolving)", "C1-C4", "Synth pads"),
    "tidewell_analog_bass": ("Analog synth bass — made by Tidewell (punchy, filter pluck)", "C1-C4", "Basses"),
    "tidewell_sub_bass": ("Sub bass — made by Tidewell (deep, clean sine)", "C1-C3", "Basses"),
    "tidewell_soft_lead": ("Soft analog lead — made by Tidewell", "C3-C7", "Synth leads"),
    "tidewell_square_lead": ("Square lead — made by Tidewell (hollow, retro)", "C3-C7", "Synth leads"),
    "tidewell_soft_keys": ("Soft FM electric keys — made by Tidewell", "C2-C7", "Keys"),
    "tidewell_pluck": ("Synth pluck — made by Tidewell (short, bright, decays)", "C3-C7", "Synth leads"),
}


def _frequency(pitch: float) -> float:
    return 440.0 * 2.0 ** ((pitch - 69) / 12.0)


def _poly_blep(phase: np.ndarray, step: np.ndarray) -> np.ndarray:
    """The correction that removes the harsh aliasing of a naive saw or square."""
    out = np.zeros_like(phase)
    low = phase < step
    t = phase[low] / step[low]
    out[low] = t + t - t * t - 1.0
    high = phase > 1.0 - step
    t = (phase[high] - 1.0) / step[high]
    out[high] = t * t + t + t + 1.0
    return out


def _oscillator(kind: str, frequency: np.ndarray, sample_rate: int, start_phase: float) -> np.ndarray:
    step = np.clip(frequency / sample_rate, 1e-6, 0.49)
    phase = (start_phase + np.cumsum(step)) % 1.0
    if kind == "saw":
        return (2.0 * phase - 1.0) - _poly_blep(phase, step)
    if kind == "square":
        square = np.where(phase < 0.5, 1.0, -1.0) + _poly_blep(phase, step) - _poly_blep((phase + 0.5) % 1.0, step)
        return square * 0.8
    if kind == "triangle":
        return 2.0 * np.abs(2.0 * phase - 1.0) - 1.0
    return np.sin(2 * np.pi * phase)


def _envelope(patch: Patch, held: int, total: int, sample_rate: int) -> np.ndarray:
    attack = max(1, int(patch.attack * sample_rate))
    decay = max(1, int(patch.decay * sample_rate))
    envelope = np.empty(total, dtype=np.float64)
    index = np.arange(total)
    rising = np.minimum(index / attack, 1.0)
    falling = patch.sustain + (1.0 - patch.sustain) * np.exp(-np.maximum(index - attack, 0) / (decay / 4.0))
    envelope[:] = np.where(index < attack, rising, falling)
    release = max(1, int(patch.release * sample_rate))
    if held < total:
        level = envelope[held - 1] if held > 0 else 0.0
        after = index[held:] - held
        envelope[held:] = level * np.exp(-after / (release / 5.0))
    return envelope


def _pluck(frequency: float, length: int, sample_rate: int, generator: np.random.Generator, brightness: float) -> np.ndarray:
    """A plucked string (Karplus-Strong): a burst of noise fed back through a delay as long as one period."""
    period = max(2, int(round(sample_rate / frequency)))
    buffer = generator.uniform(-1.0, 1.0, period)
    out = np.empty(length)
    damping = 0.4994 + 0.0005 * brightness
    position = 0
    for start in range(0, length, period):
        chunk = min(period, length - start)
        out[start:start + chunk] = buffer[:chunk]
        buffer = damping * (buffer + np.roll(buffer, -1))
        position += chunk
    return out


def _lowpass_sos(frequency: float, sample_rate: int) -> np.ndarray:
    """A 2-pole low-pass (the audio cookbook's biquad, Q 0.707) as one second-order section; much cheaper than
    designing it with scipy for every block."""
    omega = 2 * np.pi * frequency / sample_rate
    alpha = np.sin(omega) / (2 * 0.7071)
    cosine = np.cos(omega)
    a0 = 1 + alpha
    b = np.array([(1 - cosine) / 2, 1 - cosine, (1 - cosine) / 2]) / a0
    a = np.array([1.0, -2 * cosine / a0, (1 - alpha) / a0])
    return np.concatenate([b, a])[None, :]


def _filter(signal: np.ndarray, cutoff: np.ndarray, sample_rate: int) -> np.ndarray:
    """A low-pass whose cutoff moves over time (updated every BLOCK samples)."""
    out = np.empty_like(signal)
    state = None
    for start in range(0, signal.shape[0], BLOCK):
        end = min(start + BLOCK, signal.shape[0])
        sos = _lowpass_sos(float(np.clip(cutoff[start], 40.0, sample_rate * 0.45)), sample_rate)
        if state is None:
            state = sosfilt_zi(sos) * signal[start]
        out[start:end], state = sosfilt(sos, signal[start:end], zi=state)
    return out


def render_synth(timeline: PartTimeline, identifier: str, sample_rate: int, total_samples: int, seed: int = 1) -> np.ndarray:
    """Plays a part on one of Tidewell's code-made synths. Returns (total_samples, 2) float32 audio."""
    patch = PATCHES[identifier]
    generator = np.random.default_rng(seed)
    output = np.zeros((total_samples, 2), dtype=np.float64)
    controls = expression._pitch_controls(timeline)
    for event in timeline.events:
        if event.pitch is None:
            continue
        start = int(event.start_seconds * sample_rate)
        held = max(1, int((event.end_seconds - event.start_seconds) * sample_rate))
        length = min(held + int(patch.release * sample_rate * 1.2) + 1, total_samples - start)
        if length <= 0:
            continue
        seconds = event.start_seconds + np.arange(length) / sample_rate
        if controls:
            moments = seconds[::BLOCK]
            bends = np.array([expression.cents_at(controls, moment) for moment in moments])
            cents = np.interp(seconds, moments, bends) + event.cents
        else:
            cents = np.full(length, float(event.cents))
        base = _frequency(event.pitch) * 2.0 ** (cents / 1200.0)
        velocity = event.velocity / 127.0
        envelope = _envelope(patch, min(held, length), length, sample_rate)
        left = np.zeros(length)
        right = np.zeros(length)
        voices = max(1, patch.voices)
        for voice in range(voices):
            spread = 0.0 if voices == 1 else voice / (voices - 1) * 2.0 - 1.0  # -1 .. 1
            frequency = base * 2.0 ** (spread * patch.detune_cents / 2.0 / 1200.0)
            if patch.oscillator == "pluck":
                wave = _pluck(float(frequency[0]), length, sample_rate, generator, velocity)
            elif patch.oscillator == "fm":
                modulator = np.sin(2 * np.pi * np.cumsum(frequency * patch.fm_ratio) / sample_rate)
                index = patch.fm_index * (0.4 + velocity) * np.exp(-np.arange(length) / (0.35 * sample_rate))
                wave = np.sin(2 * np.pi * np.cumsum(frequency) / sample_rate + index * modulator)
            else:
                wave = _oscillator(patch.oscillator, frequency, sample_rate, generator.uniform(0, 1))
            position = spread * patch.width
            left += wave * np.sqrt(0.5 * (1 - position))
            right += wave * np.sqrt(0.5 * (1 + position))
        if patch.sub:
            sub = np.sin(2 * np.pi * np.cumsum(base / 2.0) / sample_rate) * patch.sub
            left += sub * np.sqrt(0.5)
            right += sub * np.sqrt(0.5)
        # the filter: a base cutoff, opened by velocity and by the note's start, wandering slowly
        drift_rate = generator.uniform(0.05, 0.18)
        drift = patch.drift_hz * np.sin(2 * np.pi * drift_rate * np.arange(length) / sample_rate + generator.uniform(0, 2 * np.pi))
        opening = patch.cutoff_envelope_hz * np.exp(-np.arange(length) / max(1.0, patch.decay * sample_rate / 3.0))
        cutoff = patch.cutoff_hz * (1.0 + patch.velocity_brightness * (velocity - 0.5)) + opening + drift
        left = _filter(left, cutoff, sample_rate)
        right = _filter(right, cutoff, sample_rate)
        scale = envelope * (0.35 + 0.65 * velocity) / np.sqrt(voices + patch.sub)
        left *= scale
        right *= scale
        if patch.drive:
            gain = 1.0 + 4.0 * patch.drive
            left = np.tanh(left * gain) / np.tanh(gain)
            right = np.tanh(right * gain) / np.tanh(gain)
        output[start:start + length, 0] += left
        output[start:start + length, 1] += right
    return output.astype(np.float32)
