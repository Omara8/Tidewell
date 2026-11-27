"""Measures a rendered track version so changes to the renderer can be checked with numbers, not guesses.

    python tools/measure_track.py <track version folder>               # e.g. ~/Tidewell/Tracks/0001-…/v1
    python tools/measure_track.py <folder> --plot spectrogram.png       # also draw the spectrogram and loudness

Reports: length, true sample peak, integrated loudness (LUFS), and for every stem the share of time it sounds,
its loud-moment level (95th percentile of 50 ms RMS), its brightness (spectral centroid) and its share of energy
above 2 kHz. Run from the engine folder with the engine's Python.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pyloudnorm
import soundfile


def level_db(value: float) -> float:
    return 20.0 * float(np.log10(value + 1e-12))


def describe(audio: np.ndarray, sample_rate: int) -> dict:
    mono = audio.mean(axis=1) if audio.ndim == 2 else audio
    sounding = np.abs(mono) > 1e-4
    window = int(0.05 * sample_rate)
    short_term = np.sqrt(np.convolve(mono**2, np.ones(window) / window, mode="same"))
    spectrum = np.abs(np.fft.rfft(mono))
    frequencies = np.fft.rfftfreq(len(mono), 1.0 / sample_rate)
    energy = spectrum**2
    return {
        "sounding_percent": 100.0 * float(sounding.mean()),
        "loud_moments_db": level_db(float(np.percentile(short_term, 95))),
        "centroid_hz": float((spectrum * frequencies).sum() / (spectrum.sum() + 1e-12)),
        "above_2k_percent": 100.0 * float(energy[frequencies > 2000].sum() / (energy.sum() + 1e-12)),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--plot", type=Path, help="write a spectrogram and loudness picture here")
    arguments = parser.parse_args()

    track_path = arguments.folder / "track.wav"
    if not track_path.exists():
        print(f"No track.wav in {arguments.folder}")
        return 1
    audio, sample_rate = soundfile.read(str(track_path))
    print(f"Length            {len(audio) / sample_rate:.2f} s")
    print(f"Peak              {level_db(float(np.max(np.abs(audio)))):.2f} dBFS")
    print(f"Loudness          {pyloudnorm.Meter(sample_rate).integrated_loudness(audio):.2f} LUFS")
    print()
    print(f"{'stem':14} {'sounding':>9} {'loud moments':>13} {'brightness':>11} {'>2 kHz':>8}")
    for stem_path in sorted((arguments.folder / "stems").glob("*.wav")):
        stem, _ = soundfile.read(str(stem_path))
        facts = describe(stem, sample_rate)
        print(
            f"{stem_path.stem:14} {facts['sounding_percent']:8.1f}% {facts['loud_moments_db']:10.1f} dB "
            f"{facts['centroid_hz']:8.0f} Hz {facts['above_2k_percent']:7.1f}%"
        )
    if arguments.plot:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as pyplot

        mono = audio.mean(axis=1)
        figure, axes = pyplot.subplots(2, 1, figsize=(14, 7))
        axes[0].specgram(mono, NFFT=4096, Fs=sample_rate, noverlap=2048, cmap="magma", vmin=-130)
        axes[0].set_ylim(0, 6000)
        axes[0].set_title("Spectrogram (0-6 kHz)")
        window = sample_rate // 2
        envelope = np.sqrt(np.convolve(mono**2, np.ones(window) / window, mode="same"))
        axes[1].plot(np.arange(len(mono))[::200] / sample_rate, 20 * np.log10(envelope[::200] + 1e-9))
        axes[1].set_ylim(-50, -5)
        axes[1].set_title("Loudness (dB RMS, 0.5 s)")
        pyplot.tight_layout()
        pyplot.savefig(arguments.plot, dpi=70)
        print(f"\nWrote {arguments.plot}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
