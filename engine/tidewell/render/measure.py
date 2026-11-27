"""Measures a finished mix the way an engineer listens to it, so the Mixer agent can hear the result: loudness and
dynamics, tonal balance, stereo width (and whether the low end is centred), how loud each part sits against the
mix, which parts crowd the same frequencies, steady hiss or noise, clipping, and how loud each section is.
The same measurements of a reference track (render/reference.py) give the agents a target. Purely mechanical."""

from __future__ import annotations

import numpy as np

BANDS = {
    "sub (20-60 Hz)": (20, 60),
    "bass (60-250 Hz)": (60, 250),
    "low mids (250-500 Hz)": (250, 500),
    "mids (500 Hz-2 kHz)": (500, 2000),
    "upper mids (2-4 kHz)": (2000, 4000),
    "presence (4-8 kHz)": (4000, 8000),
    "air (8-16 kHz)": (8000, 16000),
}
CROWDING_BANDS = {"low end (40-150 Hz)": (40, 150), "low mids (150-500 Hz)": (150, 500), "mids (500 Hz-2 kHz)": (500, 2000), "upper mids (2-5 kHz)": (2000, 5000)}
SILENCE_DB = -70.0


def _decibels(value: float) -> float:
    return float(20.0 * np.log10(max(float(value), 1e-12)))


def _power_spectrum(mono: np.ndarray, sample_rate: int, size: int = 8192) -> tuple[np.ndarray, np.ndarray]:
    """The average power spectrum over the whole signal (Welch's method)."""
    from scipy.signal import welch

    frequencies, power = welch(mono, fs=sample_rate, nperseg=min(size, len(mono)))
    return frequencies, power


def band_balance(audio: np.ndarray, sample_rate: int) -> dict[str, float]:
    """Each band's share of the energy between 20 Hz and 16 kHz, in dB (0 = all of it)."""
    frequencies, power = _power_spectrum(audio.mean(axis=1), sample_rate)
    total = power[(frequencies >= 20) & (frequencies < 16000)].sum() or 1e-20
    return {name: round(float(10 * np.log10(max(power[(frequencies >= low) & (frequencies < high)].sum(), 1e-20) / total)), 1) for name, (low, high) in BANDS.items()}


def loudness(audio: np.ndarray, sample_rate: int) -> float:
    import pyloudnorm

    value = pyloudnorm.Meter(sample_rate).integrated_loudness(audio.astype(np.float64))
    return round(float(value), 1) if np.isfinite(value) else SILENCE_DB


def short_term_loudness(audio: np.ndarray, sample_rate: int, seconds: float = 3.0) -> np.ndarray:
    """Loudness of every 3-second window, 1 second apart (in LUFS)."""
    import pyloudnorm

    meter = pyloudnorm.Meter(sample_rate, block_size=min(seconds, 0.4))
    window, hop = int(seconds * sample_rate), sample_rate
    values = []
    for start in range(0, max(1, audio.shape[0] - window + 1), hop):
        value = meter.integrated_loudness(audio[start:start + window].astype(np.float64))
        if np.isfinite(value):
            values.append(value)
    return np.array(values)


def stereo(audio: np.ndarray, sample_rate: int) -> dict[str, float]:
    """Side against mid in dB, overall and below 150 Hz (where it should be close to nothing)."""
    from scipy.signal import butter, sosfilt

    mid = (audio[:, 0] + audio[:, 1]) / 2
    side = (audio[:, 0] - audio[:, 1]) / 2
    low = butter(4, 150, btype="lowpass", fs=sample_rate, output="sos")

    def ratio(side_part: np.ndarray, mid_part: np.ndarray) -> float:
        return round(10 * float(np.log10(max(float((side_part ** 2).mean()), 1e-20) / max(float((mid_part ** 2).mean()), 1e-20))), 1)

    return {"width_db": ratio(side, mid), "low_end_width_db": ratio(sosfilt(low, side), sosfilt(low, mid))}


def hiss(audio: np.ndarray, sample_rate: int) -> dict[str, float]:
    """Steady noise between 4 and 12 kHz: its level against the whole mix, and how steady it is (a constant hiss
    barely changes from moment to moment; hi-hats and crackle come and go)."""
    mono = audio.mean(axis=1)
    frames = mono[: len(mono) // 1024 * 1024].reshape(-1, 1024)
    if not len(frames):
        return {"level_db": SILENCE_DB, "steadiness": 0.0}
    spectrum = np.abs(np.fft.rfft(frames * np.hanning(1024), axis=1)) ** 2
    frequencies = np.fft.rfftfreq(1024, 1 / sample_rate)
    high = spectrum[:, (frequencies > 4000) & (frequencies < 12000)].sum(axis=1)
    total = spectrum.sum(axis=1)
    sounding = total > total.max() * 1e-6
    if not np.any(sounding):
        return {"level_db": SILENCE_DB, "steadiness": 0.0}
    quiet_floor = float(np.percentile(high[sounding], 20))
    return {
        "level_db": round(float(10 * np.log10(max(quiet_floor, 1e-20) / max(float(np.median(total[sounding])), 1e-20))), 1),
        "steadiness": round(float(1.0 / (1.0 + high[sounding].std() / max(high[sounding].mean(), 1e-20))), 2),
    }


def crowding(stems: dict[str, np.ndarray], sample_rate: int) -> list[str]:
    """Parts fighting for the same frequencies: in each region, every pair of parts within 4 dB of each other that
    both carry a real share of that region's energy."""
    energies: dict[str, dict[str, float]] = {}
    for name, audio in stems.items():
        frequencies, power = _power_spectrum(audio.mean(axis=1), sample_rate, 4096)
        energies[name] = {region: float(power[(frequencies >= low) & (frequencies < high)].sum()) for region, (low, high) in CROWDING_BANDS.items()}
    findings = []
    for region in CROWDING_BANDS:
        total = sum(values[region] for values in energies.values()) or 1e-20
        strong = sorted(((values[region], name) for name, values in energies.items() if values[region] / total > 0.2), reverse=True)
        for index, (energy, name) in enumerate(strong):
            for other_energy, other in strong[index + 1:]:
                if 10 * np.log10(energy / max(other_energy, 1e-20)) < 4:
                    findings.append(f"{name} and {other} crowd the {region} (within {10 * np.log10(energy / max(other_energy, 1e-20)):.1f} dB of each other)")
    return findings


def measure_mix(master: np.ndarray, stems: dict[str, np.ndarray], sample_rate: int, section_times: list[dict] | None = None) -> dict:
    """Everything the Mixer agent reads about one mix. stems are the parts as they sit in the mix (same gain)."""
    mix_loudness = loudness(master, sample_rate)
    peak = float(np.max(np.abs(master))) if master.size else 0.0
    short = short_term_loudness(master, sample_rate)
    result = {
        "loudness_lufs": mix_loudness,
        "peak_dbfs": round(_decibels(peak), 1),
        "peak_to_loudness_db": round(_decibels(peak) - mix_loudness, 1),
        "loudness_range_lu": round(float(np.percentile(short, 95) - np.percentile(short, 10)), 1) if len(short) > 2 else 0.0,
        "clipped_samples": int(np.sum(np.abs(master) >= 0.999)),
        "band_balance_db": band_balance(master, sample_rate),
        "stereo": stereo(master, sample_rate),
        "hiss": hiss(master, sample_rate),
        "parts": {},
        "crowding": crowding(stems, sample_rate) if len(stems) > 1 else [],
        "sections": [],
    }
    for name, audio in stems.items():
        part_loudness = loudness(audio, sample_rate)
        mid = (audio[:, 0] + audio[:, 1]) / 2
        left, right = float(np.sqrt((audio[:, 0] ** 2).mean())), float(np.sqrt((audio[:, 1] ** 2).mean()))
        bands = band_balance(audio, sample_rate)
        result["parts"][name] = {
            "against_mix_lu": round(part_loudness - mix_loudness, 1) if part_loudness > SILENCE_DB else None,
            "position": round((right - left) / max(right + left, 1e-12), 2),  # -1 hard left, 0 centre, 1 hard right
            "strongest_band": max(bands, key=bands.get),
            "width_db": stereo(audio, sample_rate)["width_db"] if float((mid ** 2).mean()) > 1e-12 else None,
        }
    for section in section_times or []:
        start, end = int(section["start_seconds"] * sample_rate), int(section["end_seconds"] * sample_rate)
        if end - start > sample_rate:
            result["sections"].append({"name": section["name"], "loudness_lufs": loudness(master[start:end], sample_rate)})
    return result


def describe(measurements: dict, title: str = "Measured mix") -> str:
    """The measurements as the plain text the agents read."""
    lines = [
        f"### {title}",
        f"- Loudness {measurements['loudness_lufs']} LUFS, peak {measurements['peak_dbfs']} dBFS, peak-to-loudness "
        f"{measurements['peak_to_loudness_db']} dB (under 8 sounds squashed, over 14 thin), loudness range "
        f"{measurements['loudness_range_lu']} LU, clipped samples {measurements['clipped_samples']}",
        "- Tonal balance (share of energy): " + ", ".join(f"{band} {value:g} dB" for band, value in measurements["band_balance_db"].items()),
        f"- Stereo: side {measurements['stereo']['width_db']} dB against mid (about -6 is wide, -15 narrow); below 150 Hz "
        f"{measurements['stereo']['low_end_width_db']} dB (should be under -20)",
        f"- Steady hiss between 4 and 12 kHz: {measurements['hiss']['level_db']} dB against the music, steadiness "
        f"{measurements['hiss']['steadiness']} (near 1 = a constant noise, under 0.5 = clicks and hi-hats that come and go)",
    ]
    if measurements.get("parts"):
        lines.append("- Parts (loudness against the whole mix, position, strongest band, own width):")
        for name, part in measurements["parts"].items():
            loud = f"{part['against_mix_lu']:+g} LU" if part["against_mix_lu"] is not None else "silent"
            lines.append(f"  - {name}: {loud}, position {part['position']:+g}, strongest in {part['strongest_band']}"
                         + (f", width {part['width_db']} dB" if part.get("width_db") is not None else ""))
    if measurements.get("crowding"):
        lines.append("- Crowding: " + "; ".join(measurements["crowding"]))
    if measurements.get("sections"):
        lines.append("- Section loudness: " + ", ".join(f"{item['name']} {item['loudness_lufs']} LUFS" for item in measurements["sections"]))
    return "\n".join(lines)
