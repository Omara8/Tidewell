"""Turns a part's expression lines (pedal, level, bend, vibrato) into what each sound engine understands: sustain
pedal on and off times, a pitch curve in cents sampled finely enough to glide, and a volume curve for the audio.
Purely mechanical: the agents decided what to play."""

from __future__ import annotations

import math

import numpy as np

from .arrangement import PartTimeline, TimedControl

PITCH_STEP_SECONDS = 0.005  # a bend or vibrato is sent as a small pitch change every 5 ms: smooth to the ear
DEFAULT_VIBRATO_SPEED = 4.5
VIBRATO_DELAY_SECONDS = 0.18  # a player lets the note speak before the vibrato starts...
VIBRATO_FADE_IN_SECONDS = 0.35  # ...then lets it grow
VIBRATO_SPEED_DRIFT = 0.06  # a hand never wobbles at a perfectly even speed or depth
VIBRATO_DEPTH_DRIFT = 0.12


def pedal_changes(timeline: PartTimeline) -> list[tuple[float, int]]:
    """(seconds, 127 or 0): pedal down at each pedal line's start, up at its end; overlapping lines join."""
    spans = sorted((control.start_seconds, control.end_seconds) for control in timeline.controls if control.kind == "pedal")
    merged: list[list[float]] = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    changes = []
    for start, end in merged:
        changes.append((start, 127))
        changes.append((end, 0))
    return changes


def _pitch_controls(timeline: PartTimeline) -> list[TimedControl]:
    """Bends and vibratos. A bend that ends away from 0 is held there, like a finger keeping a string pushed, until
    the next bend starts or the notes it bent have ended."""
    bends = sorted((control for control in timeline.controls if control.kind == "bend"), key=lambda item: item.start_seconds)
    controls = [control for control in timeline.controls if control.kind == "vibrato"]
    for index, bend in enumerate(bends):
        controls.append(bend)
        held = bend.values[1]
        if not held:
            continue
        next_start = bends[index + 1].start_seconds if index + 1 < len(bends) else float("inf")
        sounding = [event.end_seconds for event in timeline.events if event.pitch is not None and event.start_seconds <= bend.end_seconds < event.end_seconds]
        hold_end = min(next_start, max(sounding, default=bend.end_seconds))
        if hold_end > bend.end_seconds:
            controls.append(TimedControl("bend", bend.end_seconds, hold_end, (held, held)))
    return controls


def cents_at(controls: list[TimedControl], seconds: float) -> float:
    """The part's pitch offset in cents at one moment: every bend and vibrato sounding then, added together."""
    total = 0.0
    for control in controls:
        if not control.start_seconds <= seconds < control.end_seconds:
            continue
        progress = (seconds - control.start_seconds) / max(control.end_seconds - control.start_seconds, 1e-6)
        if control.kind == "bend":
            start_value, end_value = control.values
            # a bend eases in and out like a finger pushing a string, not a straight ramp
            eased = 0.5 - 0.5 * math.cos(math.pi * progress)
            total += (start_value + (end_value - start_value) * eased) * 100.0
        else:
            total += _vibrato(control, seconds)
    return total


def _vibrato(control: TimedControl, seconds: float) -> float:
    """A player's vibrato in cents at one moment: it waits a moment, grows in, and its speed and depth drift a
    little (slow, repeatable waves seeded by when the vibrato starts), instead of a machine's perfect sine."""
    depth = control.values[0]
    speed = control.values[1] if len(control.values) > 1 else DEFAULT_VIBRATO_SPEED
    delay = min(VIBRATO_DELAY_SECONDS, 0.25 * (control.end_seconds - control.start_seconds))
    elapsed = seconds - control.start_seconds - delay
    if elapsed <= 0:
        return 0.0
    seed = math.sin(control.start_seconds * 12.9898) * 43758.5453
    speed_phase, depth_phase = (seed % 1.0) * 2 * math.pi, ((seed * 7.0) % 1.0) * 2 * math.pi
    speed_wave, depth_wave = 0.37, 0.23  # drifts per second
    # the speed drifts as speed × (1 + drift × sin(...)); the phase is its running total, worked out exactly
    phase = 2 * math.pi * speed * elapsed + (VIBRATO_SPEED_DRIFT * speed / speed_wave) * (math.cos(speed_phase) - math.cos(2 * math.pi * speed_wave * elapsed + speed_phase))
    current_depth = depth * (1 + VIBRATO_DEPTH_DRIFT * math.sin(2 * math.pi * depth_wave * elapsed + depth_phase))
    fade = min(1.0, elapsed / VIBRATO_FADE_IN_SECONDS)
    return current_depth * fade * math.sin(phase)


def pitch_changes(timeline: PartTimeline) -> list[tuple[float, float]]:
    """(seconds, cents) every 5 ms while a bend or vibrato is active, and a return to 0 cents after each one."""
    controls = _pitch_controls(timeline)
    if not controls:
        return []
    moments: set[float] = set()
    for control in controls:
        steps = max(1, int((control.end_seconds - control.start_seconds) / PITCH_STEP_SECONDS))
        moments.update(control.start_seconds + index * PITCH_STEP_SECONDS for index in range(steps))
        moments.add(control.end_seconds)
    changes = []
    last = None
    for moment in sorted(moments):
        value = round(cents_at(controls, moment), 1)
        if value != last:
            changes.append((moment, value))
            last = value
    return changes


def level_curve(timeline: PartTimeline, total_samples: int, sample_rate: int) -> np.ndarray | None:
    """The part's volume over time from its level lines (127 = as written, 0 = silent), shaped the way a MIDI
    expression pedal (CC11) is heard: level squared. None when the part has no level lines."""
    levels = [control for control in timeline.controls if control.kind == "level"]
    if not levels:
        return None
    curve = np.ones(total_samples, dtype=np.float32)
    for control in sorted(levels, key=lambda item: item.start_seconds):
        start = max(0, int(control.start_seconds * sample_rate))
        end = min(total_samples, int(control.end_seconds * sample_rate))
        if end <= start:
            continue
        start_value, end_value = control.values
        values = np.linspace(start_value, end_value, end - start, dtype=np.float32) / 127.0
        curve[start:end] = values ** 2
    # glide between neighbouring lines instead of stepping (a 20 ms smoothing, too short to blur a swell)
    smoothing = max(1, int(0.02 * sample_rate))
    kernel = np.ones(smoothing, dtype=np.float32) / smoothing
    from scipy.signal import oaconvolve

    return oaconvolve(curve, kernel, mode="same").astype(np.float32)


def midi_level_changes(timeline: PartTimeline) -> list[tuple[float, int]]:
    """CC11 (expression) values for the MIDI file: a step every 20 ms across each level line."""
    changes = []
    for control in sorted((item for item in timeline.controls if item.kind == "level"), key=lambda item: item.start_seconds):
        steps = max(1, int((control.end_seconds - control.start_seconds) / 0.02))
        start_value, end_value = control.values
        for index in range(steps + 1):
            moment = control.start_seconds + (control.end_seconds - control.start_seconds) * index / steps
            changes.append((moment, int(round(start_value + (end_value - start_value) * index / steps))))
    return changes
