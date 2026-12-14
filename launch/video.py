"""The demo video: real GitHub screens, one short line each. ``uv run --with pillow python launch/video.py``.

The screens in ``docs/img`` are captures of a demo repository and of this one. Numbers come from ``evals/results``.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).parent.parent
SCREENS, RESULTS = ROOT / "docs/img", ROOT / "evals/results"
SIZE, FPS, WIDE, TALL = 1080, 30, 1000, 660
FADE_IN, FADE_OUT = 0.3, 0.25

BG, FG, DIM, EDGE = "#0d1117", "#ffffff", "#9198a1", "#30363d"
RED, GREEN, AMBER = "#ff6a61", "#3fdd7a", "#ffc53d"
BOLD, PLAIN, MONO = "seguibl.ttf", "segoeui.ttf", "consola.ttf"


@dataclass(frozen=True)
class Line:
    """One line of words, centred, appearing at ``at``. ``count`` fills ``{}`` with a number that counts up."""

    text: str
    y: int
    size: int = 64
    colour: str = FG
    at: float = 0.15
    font: str = BOLD
    count: int | None = None


@dataclass(frozen=True)
class Mark:
    """A box drawn round part of a screen, in the screen's own pixels."""

    box: tuple[int, int, int, int]
    colour: str
    at: float


@dataclass(frozen=True)
class Scene:
    seconds: float
    lines: tuple[Line, ...]
    screen: str | None = None
    marks: tuple[Mark, ...] = ()


def results(name: str) -> dict:
    return json.loads((RESULTS / name).read_text(encoding="utf-8"))


def step(seconds: float, title: str, under: str, screen: str, *marks: Mark, colour: str = FG) -> Scene:
    """One step of the story: a headline, the screen with its boxes, one sentence under it."""
    return Scene(seconds, (Line(title, 130, 64, colour), Line(under, 985, 40, DIM, 1.6, PLAIN)), screen, marks)


def scenes() -> list[Scene]:
    entries, own = results("entries.json"), results("own.json")
    ours = own["confirmed"] + own["second_startup"]["confirmed"]
    hook = Scene(
        4.5,
        (
            Line("Your CLAUDE.md says one thing.", 360, 62, at=0),
            Line("Your code does another.", 470, 62, at=0),
            Line("Says who?", 690, 150, GREEN, 1.4),
        ),
    )
    story = [
        step(
            5.5,
            "Your repo has rules.",
            "One of them: money is whole cents.",
            "rules.png",
            Mark((68, 176, 938, 216), AMBER, 1.2),
        ),
        step(
            7.0,
            "A pull request breaks one.",
            "SaysWho quotes the rule and the code.",
            "review-failed.png",
            Mark((34, 366, 1050, 447), AMBER, 1.4),
            Mark((34, 550, 1050, 692), RED, 3.0),
            colour=RED,
        ),
        step(
            5.5,
            "It suggests the fix.",
            "Right on the pull request.",
            "suggested-fix.png",
            Mark((94, 200, 890, 337), GREEN, 1.2),
        ),
        step(
            4.5,
            "Fixed. Now it passes.",
            "Checked again after every push.",
            "review-passed.png",
            Mark((22, 96, 340, 148), GREEN, 0.9),
            colour=GREEN,
        ),
        step(
            7.0,
            "Sometimes the doc is wrong.",
            "So it says which side to fix.",
            "doc-stale.png",
            Mark((34, 206, 1100, 278), RED, 1.4),
            Mark((34, 371, 1100, 444), GREEN, 3.0),
            colour=AMBER,
        ),
    ]
    whole = Scene(
        4.5,
        (
            Line("The whole repo.", 370, 96),
            Line("In one request.", 500, 96, GREEN, 0.9),
            Line("Up to 2.4M tokens so far,", 700, 46, DIM, 1.8, PLAIN),
            Line("with SubQ Savant.", 765, 46, DIM, 1.8, PLAIN),
        ),
    )
    ran = Scene(
        8.0,
        (
            Line("We ran it on", 130, 60),
            Line("{}", 320, 220, GREEN, 0.5, count=entries["entries"]),
            Line("products built for this contest", 490, 52, at=0.5),
            Line("{} real mismatches", 655, 80, RED, 2.2, count=entries["real"]),
            Line("between their README and their code", 745, 40, DIM, 2.2, PLAIN),
            Line(f"+ {ours} in our own 2 startups", 875, 52, at=3.6),
            Line(f"a second AI checked {entries['checked']} of the findings", 990, 32, DIM, 3.6, PLAIN),
        ),
    )
    close = Scene(
        5.0,
        (
            Line("SaysWho", 340, 170, GREEN, 0.1),
            Line("Who is wrong: code or docs?", 510, 56, at=0.6),
            Line("github.com/RonLevTab/sayswho", 700, 46, at=1.2, font=MONO),
            Line("Built on SubQ Savant  #BuiltWithSavant", 820, 36, DIM, 1.6, PLAIN),
        ),
    )
    return [hook, *story, whole, ran, close]


def ease(x: float) -> float:
    return 1 - (1 - min(max(x, 0.0), 1.0)) ** 3


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(f"C:/Windows/Fonts/{name}", size)


def words(frame: Image.Image, line: Line, now: float) -> None:
    since = now - line.at
    if since < 0:
        return
    shown = 1.0 if line.at == 0 else ease(since / 0.4)
    value = line.text if line.count is None else line.text.format(round(line.count * ease(since / 1.2)))
    face = font(line.font, line.size)
    while face.getlength(value) > WIDE:
        face = font(line.font, face.size - 2)
    layer = Image.new("RGBA", frame.size)
    where = (SIZE / 2, line.y + (1 - shown) * 24)
    ImageDraw.Draw(layer).text(where, value, font=face, fill=line.colour, anchor="mm")
    if shown < 1:
        layer.putalpha(layer.getchannel("A").point(lambda a: int(a * shown)))
    frame.alpha_composite(layer)


def screen(frame: Image.Image, scene: Scene, shot: Image.Image, now: float) -> None:
    """The capture with its boxes, drifting a little closer."""
    picture = shot.copy()
    for mark in scene.marks:
        if now < mark.at:
            continue
        layer = Image.new("RGBA", picture.size)
        grow = round(14 * (1 - ease((now - mark.at) / 0.35)))  # the box settles onto its line
        box = (mark.box[0] - grow, mark.box[1] - grow, mark.box[2] + grow, mark.box[3] + grow)
        ImageDraw.Draw(layer).rounded_rectangle(box, 12, outline=mark.colour, width=6)
        picture.alpha_composite(layer)
    scale = min(WIDE / picture.width, TALL / picture.height) * (1 + 0.035 * now / scene.seconds)
    picture = picture.resize((round(picture.width * scale), round(picture.height * scale)), Image.Resampling.LANCZOS)
    x, y = (SIZE - picture.width) // 2, 560 - picture.height // 2
    edge = (x - 3, y - 3, x + picture.width + 2, y + picture.height + 2)
    ImageDraw.Draw(frame).rounded_rectangle(edge, 20, outline=EDGE, width=3)
    corners = Image.new("L", picture.size)
    ImageDraw.Draw(corners).rounded_rectangle((0, 0, picture.width - 1, picture.height - 1), 18, fill=255)
    frame.paste(picture, (x, y), corners)


def load(scene: Scene) -> Image.Image | None:
    return Image.open(SCREENS / scene.screen).convert("RGBA") if scene.screen else None


def render(scene: Scene, shot: Image.Image | None, now: float, first: bool = False) -> Image.Image:
    frame = Image.new("RGBA", (SIZE, SIZE), BG)
    if shot:
        screen(frame, scene, shot, now)
    for line in scene.lines:
        words(frame, line, now)
    alpha = min(1.0, (scene.seconds - now) / FADE_OUT, 1.0 if first else now / FADE_IN)
    if alpha < 1:  # the first frame is the thumbnail, so the first scene does not fade in
        frame = Image.blend(Image.new("RGBA", frame.size, BG), frame, max(alpha, 0.0))
    return frame.convert("RGB")


def play(plan: list[Scene]) -> Iterator[Image.Image]:
    for number, scene in enumerate(plan):
        shot = load(scene)
        for index in range(round(scene.seconds * FPS)):
            yield render(scene, shot, index / FPS, first=number == 0)


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument("--out", type=Path, default=ROOT / "runs/video/sayswho-silent.mp4")
    args.add_argument("--stills", type=Path, help="write each scene's last full picture here instead of a video")
    opts = args.parse_args()
    plan = scenes()
    if opts.stills:
        opts.stills.mkdir(parents=True, exist_ok=True)
        for number, scene in enumerate(plan):
            render(scene, load(scene), scene.seconds - FADE_OUT).save(opts.stills / f"scene{number:02}.png")
        return
    opts.out.parent.mkdir(parents=True, exist_ok=True)
    command = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{SIZE}x{SIZE}"]
    command += ["-r", str(FPS), "-i", "-", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-crf", "18"]
    command += ["-movflags", "+faststart", str(opts.out)]
    total = 0
    with subprocess.Popen(command, stdin=subprocess.PIPE) as ffmpeg:
        for frame in play(plan):
            ffmpeg.stdin.write(frame.tobytes())
            total += 1
    if ffmpeg.returncode:
        raise SystemExit(ffmpeg.returncode)
    print(f"{opts.out}: {total / FPS:.0f}s")


if __name__ == "__main__":
    main()
