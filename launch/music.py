"""An original soundtrack for the demo video, synthesised here: warm chords, a slow tune, a chime where a box lands.

``uv run --with pillow python launch/music.py`` adds it to the silent render from ``video.py``. Nothing is sampled.
"""

from __future__ import annotations

import math
import random
import subprocess
import wave
from array import array

import video

RATE, BEAT = 44_100, 0.625  # 96 beats a minute
BARS = (  # root, then the chord above it: A minor, F, C, G
    (55.0, (220.0, 261.63, 329.63)),
    (43.65, (174.61, 220.0, 261.63)),
    (65.41, (196.0, 261.63, 329.63)),
    (49.0, (196.0, 246.94, 293.66)),
)
RIFF = (0, 1, 2, 1)  # which note of the chord, one a beat, an octave up


def tone(seconds: float, pitch: float, decay: float, drop: float = 0.0, soft: float = 0.01) -> list[float]:
    """A sine that fades. ``drop`` starts it higher and lets it fall; ``soft`` is how long it takes to arrive."""
    out, phase = [], 0.0
    for i in range(int(seconds * RATE)):
        t = i / RATE
        phase += 2 * math.pi * pitch * (1 + drop * math.exp(-30 * t)) / RATE
        fade = min(1.0, t / soft) * min(1.0, (seconds - t) / 0.05)
        out.append(math.sin(phase) * math.exp(-decay * t) * fade)
    return out


def swish(seconds: float) -> list[float]:
    """Soft noise that rises and falls, for a change of screen."""
    rng, out, held = random.Random(7), [], 0.0
    count = int(seconds * RATE)
    for i in range(count):
        held += (0.03 + 0.25 * i / count) * (rng.uniform(-1, 1) - held)
        out.append(held * math.sin(math.pi * i / count))
    return out


def add(track: array, at: float, sound: list[float], gain: float) -> None:
    start = max(0, int(at * RATE))
    for i, value in enumerate(sound[: len(track) - start]):
        track[start + i] += value * gain


def compose() -> array:
    plan = video.scenes()
    lengths = [round(scene.seconds * video.FPS) / video.FPS for scene in plan]
    total = sum(lengths)
    track = array("f", bytes(4 * int(total * RATE)))
    kick, tick = tone(0.3, 52, 14, drop=2.0), tone(0.05, 2600, 80)
    change = swish(0.45)
    pads = {pitch: tone(4 * BEAT + 0.4, pitch, 0.35, soft=0.6) for _, chord in BARS for pitch in chord}
    lows = {root: tone(2 * BEAT, root * 2, 1.6, soft=0.03) for root, _ in BARS}
    plucks = {pitch: tone(0.5, pitch * 2, 7) for _, chord in BARS for pitch in chord}

    closing = total - lengths[-1]
    for beat in range(int(closing / BEAT)):
        at = beat * BEAT
        root, chord = BARS[beat // 4 % len(BARS)]
        if beat % 4 == 0:
            for pitch in chord:
                add(track, at, pads[pitch], 0.09)
        if beat % 2 == 0:
            add(track, at, lows[root], 0.16)
        if at >= lengths[0]:  # the pulse starts with the story
            if beat % 2 == 0:
                add(track, at, kick, 0.34)
            add(track, at + BEAT / 2, tick, 0.035)
            add(track, at, plucks[chord[RIFF[beat % len(RIFF)]]], 0.11)
            add(track, at + 0.75 * BEAT, plucks[chord[RIFF[beat % len(RIFF)]]], 0.035)  # its echo

    start = 0.0
    for scene, seconds in zip(plan, lengths, strict=True):
        if start:
            add(track, start - 0.22, change, 0.28)
        for mark in scene.marks:
            add(track, start + mark.at, tone(0.6, 1046.5, 7), 0.16)
            add(track, start + mark.at + 0.07, tone(0.6, 1567.98, 7), 0.1)
        for line in scene.lines:
            if line.count is not None:  # a number counting up: ticks that climb
                for step in range(12):
                    add(track, start + line.at + step * 0.095, tone(0.05, 600 + 60 * step, 60), 0.09)
        start += seconds

    for pitch in (110.0, 220.0, 261.63, 329.63, 440.0):
        add(track, closing, tone(total - closing, pitch, 0.45, soft=0.08), 0.1)
    return track


def main() -> None:
    silent = video.ROOT / "runs/video/sayswho-silent.mp4"
    out = silent.with_name("sayswho-demo.mp4")
    sound = out.with_suffix(".wav")
    track = compose()
    fade = int(1.5 * RATE)
    for i in range(fade):
        track[-1 - i] *= i / fade
    loudest = max(abs(value) for value in track)
    with wave.open(str(sound), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes(array("h", (int(26_000 * value / loudest) for value in track)).tobytes())
    command = ["ffmpeg", "-y", "-v", "error", "-i", str(silent), "-i", str(sound), "-c:v", "copy"]
    command += ["-af", "pan=stereo|c0=c0|c1=c0", "-ar", "48000"]  # both sides at full level
    command += ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)]
    subprocess.run(command, check=True)
    print(out)


if __name__ == "__main__":
    main()
