"""A reference track the listener gives on New track: Tidewell measures it (tempo, key, how busy it is, loudness,
dynamics, tonal balance, stereo width, hiss) and the agents aim for it. The Concept agent takes its tempo, key and
feel, and the Mixer compares every mix against its balance. Purely mechanical: what to take from it is the agents'
call.

Reads WAV, FLAC, OGG, AIFF and MP3 with soundfile, and anything else FFmpeg can open (M4A, AAC, MP4 or MKV screen
recordings, WebM, Opus) through PyAV."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from . import measure

ANALYSIS_RATE = 22050  # tempo and key need no more than this
HOP = 512
TEMPO_RANGE = (50.0, 200.0)
KEY_WINDOW = 8192  # 2.7 Hz between frequency bins at 22.05 kHz: enough to tell low notes apart
KEY_HARMONICS = 5
KEY_HARMONIC_DECAY = 0.8
NOTE_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
# Krumhansl-Kessler key profiles: how strongly each scale degree belongs to a major or minor key
MAJOR_PROFILE = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR_PROFILE = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


class ReferenceError(RuntimeError):
    pass


def load_audio(path: str | Path, sample_rate: int = 48000) -> np.ndarray:
    """The whole file as (samples, 2) float32 at sample_rate."""
    path = Path(path)
    if not path.is_file():
        raise ReferenceError(f"{path} isn't there.")
    try:
        import soundfile

        audio, rate = soundfile.read(str(path), dtype="float32", always_2d=True)
    except Exception:  # noqa: BLE001 - soundfile can't read it: let FFmpeg try
        audio, rate = _load_with_ffmpeg(path, sample_rate), sample_rate
    if audio.shape[1] == 1:
        audio = np.repeat(audio, 2, axis=1)
    audio = audio[:, :2]
    if rate != sample_rate:
        from scipy.signal import resample_poly

        divisor = np.gcd(int(rate), int(sample_rate))
        audio = resample_poly(audio, sample_rate // divisor, int(rate) // divisor, axis=0).astype(np.float32)
    if not audio.size or not np.any(np.abs(audio) > 1e-5):
        raise ReferenceError(f"{path.name} has no sound in it.")
    return audio.astype(np.float32)


def _load_with_ffmpeg(path: Path, sample_rate: int) -> np.ndarray:
    try:
        import av
    except ImportError as error:
        raise ReferenceError(f"Tidewell can't read {path.suffix} files on this computer; use WAV, FLAC or MP3.") from error
    try:
        container = av.open(str(path))
    except Exception as error:  # noqa: BLE001
        raise ReferenceError(f"{path.name} isn't an audio or video file Tidewell can read.") from error
    with container:
        if not container.streams.audio:
            raise ReferenceError(f"{path.name} has no audio track.")
        resampler = av.AudioResampler(format="fltp", layout="stereo", rate=sample_rate)
        chunks = []
        for frame in container.decode(container.streams.audio[0]):
            chunks.extend(resampled.to_ndarray() for resampled in resampler.resample(frame))
        chunks.extend(resampled.to_ndarray() for resampled in resampler.resample(None))
    if not chunks:
        raise ReferenceError(f"{path.name} has no sound in it.")
    return np.concatenate(chunks, axis=1).T.astype(np.float32)


def _spectrogram(mono: np.ndarray) -> np.ndarray:
    from scipy.signal import stft

    _, _, values = stft(mono, fs=ANALYSIS_RATE, nperseg=2048, noverlap=2048 - HOP, boundary=None, padded=False)
    return np.abs(values)


def onset_strength(magnitude: np.ndarray) -> np.ndarray:
    """How much new sound starts at each moment: the rise in log-magnitude, summed over frequencies."""
    logged = np.log1p(100 * magnitude)
    flux = np.maximum(0.0, np.diff(logged, axis=1)).sum(axis=0)
    flux -= np.convolve(flux, np.ones(16) / 16, mode="same")  # take away the slow trend
    return np.maximum(flux, 0.0)


def estimate_tempo(strength: np.ndarray) -> float:
    """Beats per minute from how the onsets repeat (autocorrelation), choosing between half and double time the way
    a listener would tap along: towards 80-140."""
    frames_per_second = ANALYSIS_RATE / HOP
    if len(strength) < frames_per_second * 4:
        return 0.0
    centred = strength - strength.mean()
    correlation = np.correlate(centred, centred, mode="full")[len(centred) - 1:]
    lags = np.arange(len(correlation))
    bpm = np.where(lags > 0, 60.0 * frames_per_second / np.maximum(lags, 1), 0)
    valid = (bpm >= TEMPO_RANGE[0]) & (bpm <= TEMPO_RANGE[1])
    # a gentle preference for the range listeners tap in, so half- and double-time readings resolve sensibly
    weight = np.exp(-0.5 * (np.log2(np.maximum(bpm, 1) / 110.0) / 0.9) ** 2)
    scores = np.where(valid, correlation * weight, -np.inf)
    best = int(np.argmax(scores))
    # refine to between frames (parabolic peak)
    if 1 <= best < len(correlation) - 1:
        left, middle, right = correlation[best - 1:best + 2]
        shift = 0.5 * (left - right) / (left - 2 * middle + right) if (left - 2 * middle + right) else 0.0
        return float(60.0 * frames_per_second / (best + shift))
    return float(bpm[best])


def estimate_key(mono: np.ndarray) -> tuple[str, float, str]:
    """The key, how sure (0-1 correlation with the best key profile), and the runner-up. Each pitch class is scored
    by the strength of its notes' fundamentals and first harmonics (C2 to C6), so a bass note's strong fifth
    harmonic isn't mistaken for a fifth: plain spectrum folding hears most tracks a fifth too high."""
    from scipy.signal import stft

    frequencies, _, values = stft(mono, fs=ANALYSIS_RATE, nperseg=KEY_WINDOW, noverlap=KEY_WINDOW * 3 // 4, boundary=None, padded=False)
    spectrum = np.abs(values).mean(axis=1)
    chroma = np.zeros(12)
    for note in range(36, 84):
        fundamental = 440.0 * 2 ** ((note - 69) / 12)
        salience = sum(KEY_HARMONIC_DECAY ** (harmonic - 1) * float(np.interp(fundamental * harmonic, frequencies, spectrum))
                       for harmonic in range(1, KEY_HARMONICS + 1) if fundamental * harmonic < frequencies[-1])
        chroma[note % 12] += salience
    chroma = chroma / (chroma.max() or 1.0)
    scores = []
    for tonic in range(12):
        scores.append((float(np.corrcoef(np.roll(MAJOR_PROFILE, tonic), chroma)[0, 1]), f"{NOTE_NAMES[tonic]} major"))
        scores.append((float(np.corrcoef(np.roll(MINOR_PROFILE, tonic), chroma)[0, 1]), f"{NOTE_NAMES[tonic]} minor"))
    scores.sort(reverse=True)
    return scores[0][1], round(scores[0][0], 2), scores[1][1]


def notes_per_second(strength: np.ndarray) -> float:
    """How busy the music is: clear onsets per second (peaks well above the usual level)."""
    from scipy.signal import find_peaks

    if not len(strength):
        return 0.0
    threshold = np.median(strength) + 2.0 * np.median(np.abs(strength - np.median(strength)))
    peaks, _ = find_peaks(strength, height=threshold, distance=max(1, int(0.05 * ANALYSIS_RATE / HOP)))
    return round(len(peaks) / (len(strength) * HOP / ANALYSIS_RATE), 2)


def analyse(path: str | Path) -> dict:
    """Everything Tidewell measures about a reference track."""
    from scipy.signal import resample_poly

    audio = load_audio(path, 48000)
    mono = resample_poly(audio.mean(axis=1), 147, 320).astype(np.float32)  # 48 kHz to 22.05 kHz
    magnitude = _spectrogram(mono)
    strength = onset_strength(magnitude)
    key, confidence, runner_up = estimate_key(mono)
    measurements = measure.measure_mix(audio, {}, 48000)
    return {
        "file": Path(path).name,
        "seconds": round(audio.shape[0] / 48000, 1),
        "tempo_bpm": round(estimate_tempo(strength), 1),
        "key": key,
        "key_confidence": confidence,
        "key_runner_up": runner_up,
        "notes_per_second": notes_per_second(strength),
        "measurements": measurements,
    }


def describe(analysis: dict) -> str:
    """The reference as the agents read it."""
    lines = [
        f"### Reference track: {analysis['file']} ({analysis['seconds']:g} s)",
        f"- Tempo about {analysis['tempo_bpm']:g} BPM (or half or double that, if the feel says so)",
        f"- Key {analysis['key']} (confidence {analysis['key_confidence']:g}; runner-up {analysis['key_runner_up']})",
        f"- Busyness: {analysis['notes_per_second']:g} clear note or drum onsets per second",
    ]
    return "\n".join(lines) + "\n" + measure.describe(analysis["measurements"], "Its sound")
