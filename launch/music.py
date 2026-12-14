"""An original soundtrack for the demo video, synthesised here: a beat, a tune, and a hit where each thing lands.

``uv run --with pillow python launch/music.py`` adds it to the silent render from ``video.py``. Nothing is sampled.
"""

from __future__ import annotations

import math
import random
import subprocess
import wave
from array import array

import video

RATE, BEAT = 44_100, 0.5  # 120 beats a minute
BASS = (55.0, 43.65, 65.41, 49.0)  # one note a bar: A, F, C, G
CHORD = (220.0, 261.63, 329.63, 440.0)
TUNE = (  # the notes of each bar's chord, high enough to sing over the bass
    (440.0, 523.25, 659.25, 880.0),
    (349.23, 440.0, 523.25, 698.46),
    (523.25, 659.25, 783.99, 1046.5),
    (392.0, 493.88, 587.33, 783.99),
)
RIFF = (0, 2, 1, 3, 2, 1, 3, 2)  # which of them, one an eighth note


def tone(seconds: float, pitch: float, decay: float, drop: float = 0.0, grit: float = 0.0) -> list[float]:
    """A sine that fades. ``drop`` starts it higher and lets it fall; ``grit`` adds the octave above."""
    out, phase = [], 0.0
    for i in range(int(seconds * RATE)):
        t = i / RATE
        phase += 2 * math.pi * pitch * (1 + drop * math.exp(-30 * t)) / RATE
        attack = min(1.0, t * 400)
        out.append((math.sin(phase) + grit * math.sin(2 * phase)) * math.exp(-decay * t) * attack)
    return out


def noise(seconds: float, decay: float, low: float, high: float, swell: bool = False) -> list[float]:
    """Filtered noise, its brightness sweeping from ``low`` to ``high``; ``swell`` rises and falls."""
    rng, out, held = random.Random(7), [], 0.0
    count = int(seconds * RATE)
    for i in range(count):
        t = i / RATE
        held += (low + (high - low) * i / count) * (rng.uniform(-1, 1) - held)
        out.append(held * (math.sin(math.pi * i / count) if swell else math.exp(-decay * t)))
    return out


def add(track: array, at: float, sound: list[float], gain: float) -> None:
    start = max(0, int(at * RATE))
    for i, value in enumerate(sound[: len(track) - start]):
        track[start + i] += value * gain


def timeline() -> tuple[list[tuple[float, float, list]], float]:
    """When each scene starts, how long it lasts and what moves in it, as the video draws them."""
    bench, issues = video.load(video.RESULTS / "bench.json"), video.load(video.ROOT / "launch/issues.json")
    out, start = [], 0.0
    for scene in video.scenes(bench, issues, video.RESULTS / "final"):
        items, seconds = scene(video.DARK)
        seconds = round(seconds * video.FPS) / video.FPS
        out.append((start, seconds, items))
        start += seconds
    return out, start


def compose() -> array:
    plan, total = timeline()
    track = array("f", bytes(4 * int(total * RATE)))
    kick, boom = tone(0.25, 50, 16, drop=2.5), tone(0.6, 41, 6, drop=3.0, grit=0.3)
    hat, clap = noise(0.05, 90, 0.9, 0.9), noise(0.14, 32, 0.45, 0.45)
    whoosh, swish = noise(0.3, 0, 0.02, 0.5, swell=True), noise(0.18, 0, 0.1, 0.35, swell=True)
    bass = {pitch: tone(0.24, pitch, 9, grit=0.45) for pitch in BASS}
    pluck = {pitch: tone(0.22, pitch, 16, grit=0.3) for bar in TUNE for pitch in bar}

    drop, last = plan[2][0], plan[-1][0]  # the beat comes in on "says who?" and leaves for the closing card
    for beat in range(int((last - drop) / BEAT)):
        at, note = drop + beat * BEAT, BASS[beat // 4 % len(BASS)]
        add(track, at, kick, 0.55)
        add(track, at + BEAT / 2, hat, 0.16)
        if beat % 2:
            add(track, at, clap, 0.3)
        add(track, at, bass[note], 0.2)
        add(track, at + BEAT / 2, bass[note], 0.26)
        for half in (0, 1):
            pitch = TUNE[beat // 4 % len(TUNE)][RIFF[(beat * 2 + half) % len(RIFF)]]
            add(track, at + half * BEAT / 2, pluck[pitch], 0.13)
            add(track, at + half * BEAT / 2 + 0.375, pluck[pitch], 0.045)  # its echo

    for number, (start, seconds, items) in enumerate(plan):
        for item in items:
            at = start + item.at
            if item.move == "slam":
                add(track, at + 0.18, boom, 0.6)
            elif item.move == "pop":  # a number counting up: ticks that climb
                for tick in range(14):
                    add(track, at + tick * 0.07, tone(0.04, 500 + 55 * tick, 60), 0.1)
            else:
                add(track, at, swish, 0.22)
        if number < len(plan) - 1:
            add(track, start + seconds - video.WIPE_S - 0.1, whoosh, 0.45)

    for pitch in CHORD:
        add(track, last + 0.2, tone(total - last, pitch, 0.7, grit=0.2), 0.11)
    return track


def main() -> None:
    silent = video.ROOT / "runs/video/sayswho-silent.mp4"
    out = silent.with_name("sayswho-demo.mp4")
    sound = out.with_suffix(".wav")
    track = compose()
    fade = int(1.5 * RATE)
    for i in range(fade):
        track[-1 - i] *= i / fade
    with wave.open(str(sound), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes(array("h", (int(29_000 * math.tanh(value)) for value in track)).tobytes())
    command = ["ffmpeg", "-y", "-v", "error", "-i", str(silent), "-i", str(sound), "-c:v", "copy"]
    command += ["-af", "pan=stereo|c0=c0|c1=c0", "-ar", "48000"]  # both sides at full level
    command += ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)]
    subprocess.run(command, check=True)
    print(out)


if __name__ == "__main__":
    main()
