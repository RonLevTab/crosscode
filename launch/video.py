"""The demo video: words on the left, the product on the right. ``uv run --with pillow python launch/video.py``.

The screens in ``docs/img`` are captures of a demo repository and of this one. Every number comes from
``evals/results`` or from the table the evaluation writes into the README.
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).parent.parent
SCREENS, RESULTS = ROOT / "docs/img", ROOT / "evals/results"
WIDTH, HEIGHT, FPS = 1920, 1080, 30
LEFT, COLUMN = 80, 660  # the words
RIGHT, AREA, MIDDLE = 810, 1040, HEIGHT // 2  # the pictures
FADE_IN, FADE_OUT = 0.3, 0.25

BG, CARD, EDGE, FG, DIM = "#0d1117", "#161b22", "#30363d", "#ffffff", "#9198a1"
RED, GREEN, AMBER, BLUE = "#ff6a61", "#3fdd7a", "#ffc53d", "#58a6ff"
BOLD, PLAIN, MONO = "seguibl.ttf", "segoeui.ttf", "consola.ttf"

Visual = Callable[[Image.Image, float], None]


@dataclass(frozen=True)
class Scene:
    seconds: float
    label: str
    title: str
    points: tuple[str, ...]
    visual: Visual
    note: str = ""
    chimes: tuple[float, ...] = ()  # when a box lands, for the soundtrack
    counts: tuple[float, ...] = ()  # when a number starts counting up
    plain: bool = False  # the opening and closing screens: no bullets


def results(name: str) -> dict:
    return json.loads((RESULTS / name).read_text(encoding="utf-8"))


def measured() -> dict[str, list[str]]:
    """The evaluation's table as the README shows it: how Savant read the code, then reviewing and auditing."""
    block = (ROOT / "README.md").read_text(encoding="utf-8")
    block = block.split("<!-- results:start -->")[1].split("<!-- results:end -->")[0]
    rows = [[cell.strip() for cell in line.strip("|").split("|")] for line in block.splitlines() if line[:1] == "|"]
    return {row[0]: row[1:] for row in rows[2:]}


def reviews() -> list[dict]:
    """Every saved review of the whole 345K-token repository."""
    paths = [p for p in (RESULTS / "final").glob("*-whole-*.json") if not p.name.startswith("audit")]
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(paths)]


def ease(x: float) -> float:
    return 1 - (1 - min(max(x, 0.0), 1.0)) ** 3


@lru_cache
def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(f"C:/Windows/Fonts/{name}", size)


@lru_cache
def capture(name: str) -> Image.Image:
    return Image.open(SCREENS / name).convert("RGBA")


@lru_cache
def text(value: str, name: str, size: int, fill: str, width: int = 4000) -> Image.Image:
    """The words as a picture of their own, wrapped to ``width``; newlines and leading spaces are kept."""
    face, lines = font(name, size), []
    for paragraph in value.split("\n"):
        line = paragraph[: len(paragraph) - len(paragraph.lstrip(" "))]
        for word in paragraph.split():
            trial = f"{line} {word}" if line.strip() else line + word
            if line.strip() and face.getlength(trial) > width:
                lines.append(line)
                line = word
            else:
                line = trial
        lines.append(line)
    step = round(size * 1.3)
    image = Image.new("RGBA", (round(max(face.getlength(line) for line in lines)) + 8, step * len(lines) + 8))
    draw = ImageDraw.Draw(image)
    for number, line in enumerate(lines):
        draw.text((2, number * step), line, font=face, fill=fill)
    return image


def put(frame: Image.Image, sprite: Image.Image, x: int, y: int, t: float, at: float = 0.0) -> None:
    """Place a picture that fades and slides in from ``at``; at 0 it is simply there."""
    if t < at:
        return
    shown = ease((t - at) / 0.45) if at else 1.0
    if shown < 1:
        sprite = sprite.copy()
        sprite.putalpha(sprite.getchannel("A").point(lambda a: int(a * shown)))
    frame.alpha_composite(sprite, (x - round(24 * (1 - shown)), y))


def panel(width: int, height: int, edge: str = EDGE) -> Image.Image:
    image = Image.new("RGBA", (width, height))
    ImageDraw.Draw(image).rounded_rectangle((1, 1, width - 2, height - 2), 22, fill=CARD, outline=edge, width=3)
    return image


def words(frame: Image.Image, scene: Scene, t: float) -> None:
    """The left column: a small label, the headline, then the points one at a time."""
    title = text(scene.title, BOLD, 74, FG, COLUMN + 30)
    points = [text(point, PLAIN, 42, FG if scene.plain else DIM, COLUMN - 44) for point in scene.points]
    head = 66 if scene.label else 0
    y = MIDDLE - (head + title.height + 34 + sum(p.height + 22 for p in points)) // 2
    if scene.label:
        put(frame, text(scene.label, BOLD, 34, GREEN), LEFT, y, t, 0.0 if scene.plain else 0.05)
    put(frame, title, LEFT, y + head, t, 0.0 if scene.plain else 0.2)
    y += head + title.height + 34
    for number, point in enumerate(points):
        at = 1.5 + 1.1 * number
        if not scene.plain:
            dot = Image.new("RGBA", (16, 16))
            ImageDraw.Draw(dot).ellipse((0, 0, 15, 15), fill=GREEN)
            put(frame, dot, LEFT, y + 22, t, at)
        put(frame, point, LEFT + (0 if scene.plain else 44), y, t, at)
        y += point.height + 22
    if scene.note:
        note = text(scene.note, PLAIN, 28, DIM, COLUMN + 20)
        put(frame, note, LEFT, HEIGHT - 50 - note.height, t, 1.0)


def screens(seconds: float, *shots: tuple) -> Visual:
    """Captures stacked on the right. Each is (file, when it appears, boxes drawn as (box, colour, when))."""

    def draw(frame: Image.Image, t: float) -> None:
        opened = [capture(name).copy() for name, _, _ in shots]
        room = (860 - 34 * (len(shots) - 1)) // len(shots)
        scales = [min(AREA / s.width, room / s.height) for s in opened]
        heights = [round(s.height * k) for s, k in zip(opened, scales, strict=True)]
        y = MIDDLE - (sum(heights) + 34 * (len(shots) - 1)) // 2
        for picture, scale, height, (_, at, marks) in zip(opened, scales, heights, shots, strict=True):
            for box, colour, when in marks:
                if t < when:
                    continue
                layer = Image.new("RGBA", picture.size)
                grow = round(14 * (1 - ease((t - when) / 0.35)))  # the box settles onto its line
                around = (box[0] - grow, box[1] - grow, box[2] + grow, box[3] + grow)
                ImageDraw.Draw(layer).rounded_rectangle(around, 12, outline=colour, width=6)
                picture.alpha_composite(layer)
            drift = 1 + 0.02 * t / seconds
            size = (round(picture.width * scale * drift), round(height * drift))
            picture = picture.resize(size, Image.Resampling.LANCZOS)
            corners = Image.new("L", size)
            ImageDraw.Draw(corners).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), 18, fill=255)
            picture.putalpha(corners)
            ImageDraw.Draw(picture).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), 18, outline=EDGE, width=3)
            put(frame, picture, RIGHT + (AREA - size[0]) // 2, y - (size[1] - height) // 2, t, at)
            y += height + 34

    return draw


def flow(*steps: tuple[str, str, str]) -> Visual:
    """The pipeline, one box after another. Each step is (what, detail, edge colour)."""

    def draw(frame: Image.Image, t: float) -> None:
        y = MIDDLE - (len(steps) * 130 + (len(steps) - 1) * 44) // 2
        for number, (what, detail, edge) in enumerate(steps):
            at = 0.3 + 0.8 * number
            box = panel(760, 130, edge)
            box.alpha_composite(text(what, BOLD, 36, FG), (40, 18))
            box.alpha_composite(text(detail, PLAIN, 28, DIM), (40, 72))
            put(frame, box, RIGHT + 125, y, t, at)
            if number:
                arrow = Image.new("RGBA", (40, 36))
                ImageDraw.Draw(arrow).polygon([(6, 4), (34, 4), (20, 30)], fill=DIM)
                put(frame, arrow, RIGHT + 485, y - 40, t, at)
            y += 174

    return draw


def chart(groups: list[tuple[str, list[tuple[str, str, str]]]]) -> Visual:
    """Right answers as bars. Each group is (title, rows of (label, "right/asked", colour))."""

    def draw(frame: Image.Image, t: float) -> None:
        rows = sum(len(group) for _, group in groups)
        y = MIDDLE - (rows * 92 + len(groups) * 84) // 2
        at = 0.6
        for title, group in groups:
            put(frame, text(title, BOLD, 40, FG), RIGHT, y, t, at)
            y += 76
            for label, score, colour in group:
                right, asked = map(int, score.split("/"))
                put(frame, text(label, PLAIN, 32, DIM), RIGHT, y + 8, t, at)
                if t >= at:
                    grown = ease((t - at) / 0.9)
                    bar = Image.new("RGBA", (600, 52))
                    pen = ImageDraw.Draw(bar)
                    pen.rounded_rectangle((0, 0, 500, 52), 10, fill=CARD)
                    pen.rounded_rectangle((0, 0, max(20, round(500 * grown * right / asked)), 52), 10, fill=colour)
                    frame.alpha_composite(bar, (RIGHT + 340, y + 6))
                    put(frame, text(score, BOLD, 36, colour), RIGHT + 866, y + 4, t, at)
                y += 92
                at += 0.7
            y += 8

    return draw


def tiles(items: list[tuple[str, str, str]]) -> Visual:
    """Four numbers in a square. Each item is (number, what it is, colour)."""

    def draw(frame: Image.Image, t: float) -> None:
        for number, (figure, caption, colour) in enumerate(items):
            tile = panel(490, 370)
            big = text(figure, BOLD, 120, colour)
            small = text(caption, PLAIN, 36, DIM, 420)
            tile.alpha_composite(big, (40, 50))
            tile.alpha_composite(small, (40, 230))
            x, y = RIGHT + 510 * (number % 2), MIDDLE - 385 + 400 * (number // 2)
            put(frame, tile, x, y, t, 0.4 + 0.7 * number)

    return draw


def counted(rows: list[tuple[int, str, str, str]]) -> Visual:
    """Results, one card a row. Each row is (number to count up to, what follows it, caption, colour)."""

    def draw(frame: Image.Image, t: float) -> None:
        y = MIDDLE - (len(rows) * 250 + (len(rows) - 1) * 34) // 2
        for number, (total, after, caption, colour) in enumerate(rows):
            at = 0.5 + 1.6 * number
            # a fraction is shown whole: half counted, it would read as a wrong result
            figure = f"{total}{after}" if after else f"{round(total * ease((t - at) / 1.2))}"
            card = panel(AREA, 250)
            card.alpha_composite(text(figure, BOLD, 100, colour), (40, 52))
            label = text(caption, PLAIN, 42, FG, 540)
            card.alpha_composite(label, (470, (250 - label.height) // 2))
            put(frame, card, RIGHT, y, t, at)
            y += 284

    return draw


def snippets(cards: list[tuple[str, str]]) -> Visual:
    """How to start: each card is (heading, what to type)."""

    def draw(frame: Image.Image, t: float) -> None:
        made = []
        for heading, code in cards:
            size = 32
            while max(font(MONO, size).getlength(line) for line in code.split("\n")) > AREA - 90:
                size -= 1
            body = text(code, MONO, size, FG)
            card = panel(AREA, body.height + 130)
            card.alpha_composite(text(heading, BOLD, 36, GREEN), (40, 26))
            card.alpha_composite(body, (40, 96))
            made.append(card)
        y = MIDDLE - (sum(c.height for c in made) + 34 * (len(made) - 1)) // 2
        for number, card in enumerate(made):
            put(frame, card, RIGHT, y, t, 0.0 if number == 0 else 0.9)
            y += card.height + 34

    return draw


def scenes() -> list[Scene]:
    entries, own, bench = results("entries.json"), results("own.json"), results("bench.json")["whole"]
    table, saved = measured(), reviews()
    whole, imports = table["Whole repository, one request"], table["Changed files and their imports"]
    changed, pieces = table["Changed files only"], table["Repository split into 128K pieces"]
    seconds = statistics.median(r["usage"]["seconds"] for r in saved)
    cost = statistics.median(r["cost_usd"] for r in saved)
    cached = sum(r["usage"]["cached"] > 0.99 * r["usage"]["prompt"] for r in saved)
    ours = own["confirmed"] + own["second_startup"]["confirmed"]
    found = own["found"] + own["second_startup"]["found"]

    failed = ("review-failed.png", 0.0, [((34, 366, 1050, 447), AMBER, 1.4), ((34, 550, 1050, 692), RED, 2.8)])
    return [
        Scene(
            5.0,
            "SaysWho",
            "Your CLAUDE.md says one thing.\nYour code does another.",
            ("Says who? It reads both and tells you which is wrong.",),
            screens(5.0, ("review-failed.png", 0.0, [((34, 550, 1050, 692), RED, 0.9)])),
            plain=True,
        ),
        Scene(
            6.5,
            "STEP 1 OF 5",
            "Your repo\nhas rules",
            (
                "CLAUDE.md, AGENTS.md, ADRs, memory files",
                "Coding agents obey them",
                "The code moves on. They often don't.",
            ),
            screens(6.5, ("rules.png", 0.0, [((68, 176, 938, 216), AMBER, 1.6)])),
            chimes=(1.6,),
        ),
        Scene(
            7.5,
            "STEP 2 OF 5",
            "It reads the\nwhole repo",
            ("One request to SubQ Savant", "No chunks, no search index", "On a pull request, the diff comes too"),
            flow(
                ("Your repository", "read from git", EDGE),
                ("One bundle", "rules, every source file, recent history", EDGE),
                ("SubQ Savant", "one request, a strict answer format", GREEN),
                ("Proof check", "every quote is looked up in git", EDGE),
                ("Report", "terminal or pull request review", EDGE),
            ),
        ),
        Scene(
            7.5,
            "STEP 3 OF 5",
            "It proves the\nmismatch",
            (
                "Quotes the rule and the code",
                "Line numbers and commits come from git",
                "Answers it cannot prove are dropped",
            ),
            screens(7.5, failed),
            chimes=(1.4, 2.8),
        ),
        Scene(
            7.5,
            "STEP 4 OF 5",
            "Fix it, and\nit passes",
            (
                "It suggests the fix on the pull request",
                "Push, and it checks again",
                "Editing the rule does not pass it",
            ),
            screens(
                7.5,
                ("suggested-fix.png", 0.0, [((94, 200, 890, 337), GREEN, 1.4)]),
                ("review-passed.png", 3.2, [((22, 96, 340, 148), GREEN, 3.9)]),
            ),
            chimes=(1.4, 3.9),
        ),
        Scene(
            7.0,
            "STEP 5 OF 5",
            "It says who\nis wrong",
            (
                "The code breaks a rule, or the doc is stale",
                "When unsure, a person decides",
                "Here: the doc is out of date",
            ),
            screens(
                7.0, ("doc-stale.png", 0.0, [((34, 206, 1100, 278), RED, 1.6), ((34, 371, 1100, 444), GREEN, 2.8)])
            ),
            chimes=(1.6, 2.8),
        ),
        Scene(
            10.0,
            "PERFORMANCE",
            "Why read\neverything?",
            (
                "Changed files only: misses proof that sits elsewhere",
                "Cut into pieces: misses things too",
                "Following imports did as well, but cannot audit",
            ),
            chart(
                [
                    (
                        "Reviewing a change",
                        [
                            ("Whole repo", whole[0], GREEN),
                            ("+ imports", imports[0], BLUE),
                            ("Changed files", changed[0], RED),
                        ],
                    ),
                    ("Auditing everything", [("Whole repo", whole[1], GREEN), ("128K pieces", pieces[1], RED)]),
                ]
            ),
            "Right answers on changes planted in pytest's source and two modules of ours (345K tokens).",
        ),
        Scene(
            7.5,
            "SPEED AND COST",
            "Big context,\nsmall bill",
            ("The repo goes first, so SubQ caches it", "Repeat reviews reuse that cache"),
            tiles(
                [
                    (f"{seconds:.0f} s", "median review of a 345K-token repository", GREEN),
                    (f"${cost:.3f}", "median cost per review, mostly cached", GREEN),
                    (f"{cached}/{len(saved)}", "reviews took over 99% of input from cache", BLUE),
                    (f"{own['tokens'] / 1e6:.1f}M", f"tokens in one request, for ${own['cost_usd']:.2f}", BLUE),
                ]
            ),
        ),
        Scene(
            9.5,
            "RESULTS",
            "Tested on\nreal work",
            ("Findings checked by a second AI", "Only counts are shown, no names"),
            counted(
                [
                    (
                        entries["real"],
                        "",
                        f"real mismatches in {entries['entries']} products built for this contest",
                        RED,
                    ),
                    (ours, f"/{found}", "confirmed in our own 2 startups", GREEN),
                    (bench["real"], f"/{bench['checked']}", "confirmed in 50 popular open-source projects", GREEN),
                ]
            ),
            f"Contest products: {entries['checked']} findings checked, README against code.",
            counts=(0.5,),
        ),
        Scene(
            6.0,
            "",
            "SaysWho",
            (
                "Who is wrong: your code, or your docs?",
                "github.com/RonLevTab/sayswho",
                "Built on SubQ Savant #BuiltWithSavant",
            ),
            snippets(
                [
                    (
                        "On every pull request",
                        "- uses: RonLevTab/sayswho@main\n  with:\n    subq-api-key: ${{ secrets.SUBQ_API_KEY }}",
                    ),
                    ("On your machine", "uvx --from git+https://github.com/RonLevTab/sayswho sayswho check"),
                ]
            ),
            plain=True,
        ),
    ]


def render(scene: Scene, t: float, number: int) -> Image.Image:
    frame = Image.new("RGBA", (WIDTH, HEIGHT), BG)
    scene.visual(frame, t)
    words(frame, scene, t)
    alpha = min(1.0, (scene.seconds - t) / FADE_OUT, t / FADE_IN if number else 1.0)
    if alpha < 1:  # the first frame is the thumbnail, so the first scene does not fade in
        frame = Image.blend(Image.new("RGBA", frame.size, BG), frame, max(alpha, 0.0))
    return frame.convert("RGB")


def play(plan: list[Scene]) -> Iterator[Image.Image]:
    for number, scene in enumerate(plan):
        for index in range(round(scene.seconds * FPS)):
            yield render(scene, index / FPS, number)


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument("--out", type=Path, default=ROOT / "runs/video/sayswho-silent.mp4")
    args.add_argument("--stills", type=Path, help="write each scene's last full picture here instead of a video")
    opts = args.parse_args()
    plan = scenes()
    if opts.stills:
        opts.stills.mkdir(parents=True, exist_ok=True)
        for number, scene in enumerate(plan):
            render(scene, scene.seconds - FADE_OUT, number).save(opts.stills / f"scene{number:02}.png")
        return
    opts.out.parent.mkdir(parents=True, exist_ok=True)
    command = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}"]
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
