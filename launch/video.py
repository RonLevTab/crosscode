"""The demo video: kinetic type and real output, piped to ffmpeg. ``uv run --with pillow python launch/video.py``.

Every number comes from ``evals/results``; the example issues in ``launch/issues.json`` are written by hand from
findings the checker confirmed, with nothing that names a project. A scene whose numbers are not there is left out.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from textwrap import dedent

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "evals"))

from bench import KINDS  # noqa: E402

from sayswho.models import CLAIM_VERDICTS  # noqa: E402

RESULTS = ROOT / "evals/results"
SIZE, FPS, EDGE = 1080, 30, 70
WIDE, MIDDLE = SIZE - 2 * EDGE, SIZE // 2
WIPE_S = 0.18


@dataclass(frozen=True)
class Theme:
    bg: str
    fg: str
    dim: str
    card: str
    green: str
    red: str


DARK = Theme("#000000", "#ffffff", "#9a9a9a", "#141414", "#2bff88", "#ff453a")
LIGHT = Theme("#ffffff", "#000000", "#666666", "#f2f2f2", "#009e42", "#e3261c")
Sprite = Callable[[float], Image.Image]  # the picture, so many seconds after it appears


@dataclass
class Item:
    sprite: Sprite
    y: float  # centre
    at: float
    move: str = "slam"  # slam, pop, rise, left, right
    until: float = 1e9  # when it flies out


def face(size: int, name: str = "seguibl.ttf") -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(f"C:/Windows/Fonts/{name}", size)


def body(size: int) -> ImageFont.FreeTypeFont:
    return face(size, "segoeui.ttf")


def mono(size: int) -> ImageFont.FreeTypeFont:
    return face(size, "consola.ttf")


def wrap(value: str, font: ImageFont.FreeTypeFont, width: float) -> list[str]:
    lines = []
    for paragraph in value.split("\n"):
        line = paragraph[: len(paragraph) - len(paragraph.lstrip(" "))]  # code keeps its indentation
        for word in paragraph[len(line) :].split(" "):
            trial = f"{line} {word}" if line.strip() else line + word
            if line.strip() and font.getlength(trial) > width:
                lines.append(line)
                line = word
            else:
                line = trial
        lines.append(line)
    return lines


def text(value: str, font: ImageFont.FreeTypeFont, fill: str, width: float = WIDE, centred: bool = True) -> Image.Image:
    lines = wrap(value, font, width)
    ascent, descent = font.getmetrics()
    step = int(font.size * 1.22)
    wide = int(max(font.getlength(line) for line in lines)) + 12
    image = Image.new("RGBA", (wide, step * (len(lines) - 1) + ascent + descent + 8))
    draw = ImageDraw.Draw(image)
    for number, line in enumerate(lines):
        x = (wide - font.getlength(line)) / 2 if centred else 4
        draw.text((x, number * step + 2), line, font=font, fill=fill)
    return image


def huge(value: str, fill: str, size: int = 170) -> Image.Image:
    """One line as large as asked, or as large as fits."""
    length = face(size).getlength(value)
    return text(value, face(min(size, int(size * WIDE / length))), fill, width=10**6)


def card(theme: Theme, label: str, content: str, size: int = 34, font: str = "consola.ttf") -> Image.Image:
    head = text(label, mono(26), theme.dim, WIDE - 80, centred=False)
    main = text(content, face(size, font), theme.fg, WIDE - 80, centred=False)
    image = Image.new("RGBA", (WIDE, head.height + main.height + 58))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((1, 1, WIDE - 2, image.height - 2), 22, fill=theme.card, outline=theme.fg, width=3)
    image.alpha_composite(head, (36, 22))
    image.alpha_composite(main, (36, 30 + head.height))
    return image


def still(image: Image.Image) -> Sprite:
    return lambda _: image


def counter(total: float, fill: str, size: int = 230, form: str = "{:,.0f}") -> Sprite:
    """A number that counts up, sized so that the final one fits."""
    size = min(size, int(size * WIDE / face(size).getlength(form.format(total))))
    return lambda since: text(form.format(total * cubic(since / 1.0)), face(size), fill, width=10**6)


def bars(theme: Theme, pairs: list[tuple[str, int]]) -> Sprite:
    top = max(count for _, count in pairs)

    def draw(since: float) -> Image.Image:
        image = Image.new("RGBA", (WIDE, 136 * len(pairs)))
        pen = ImageDraw.Draw(image)
        for row, (label, count) in enumerate(pairs):
            if since < 0.28 * row:
                break
            grown = cubic((since - 0.28 * row) / 0.7)
            y, end = 136 * row, 24 + (WIDE - 170) * grown * count / top
            pen.text((0, y), label, font=body(32), fill=theme.fg)
            pen.rounded_rectangle((0, y + 52, end, y + 108), 12, fill=theme.green)
            pen.text((end + 20, y + 44), f"{round(count * grown)}", font=face(52), fill=theme.fg)
        return image

    return draw


def column(rows: list[tuple], top: int | None = None) -> list[Item]:
    """Rows of (sprite, at, move[, gap after]) stacked and centred on the screen."""
    heights = [row[0](99).height for row in rows]
    gaps = [row[3] if len(row) > 3 else 30 for row in rows]
    y = (SIZE - sum(heights) - sum(gaps[:-1])) / 2 if top is None else top
    items = []
    for row, height, gap in zip(rows, heights, gaps, strict=True):
        items.append(Item(row[0], y + height / 2, row[1], row[2]))
        y += height + gap
    return items


def cubic(x: float) -> float:
    return 1 - (1 - min(max(x, 0.0), 1.0)) ** 3


def back(x: float) -> float:
    """Ease out past the target and settle."""
    x = min(max(x, 0.0), 1.0) - 1
    return 1 + 2.70158 * x**3 + 1.70158 * x**2


def entrance(move: str, since: float) -> tuple[float, float, float, float]:
    """Offset right and down, scale and opacity, so long after appearing."""
    if move == "slam":
        return 0, 0, 2.3 - 1.3 * cubic(since / 0.2), min(since / 0.08, 1)
    if move == "pop":
        return 0, 0, 0.3 + 0.7 * back(since / 0.35), min(since / 0.1, 1)
    if move == "rise":
        return 0, (1 - back(since / 0.42)) * 130, 1, min(since / 0.18, 1)
    side = -1 if move == "left" else 1
    return side * (1 - back(since / 0.45)) * 950, 0, 1, min(since / 0.1, 1)


def shake(items: list[Item], now: float) -> int:
    """The screen jolts when something slams into it."""
    for item in items:
        landed = now - item.at - 0.2
        if item.move == "slam" and 0 <= landed < 0.18:
            return round(16 * (1 - landed / 0.18) * math.sin(landed * 95))
    return 0


def render(items: list[Item], theme: Theme, seconds: float, now: float) -> Image.Image:
    frame = Image.new("RGB", (SIZE, SIZE), theme.bg)
    jolt = shake(items, now)
    for item in items:
        since = now - item.at
        if since < 0:
            continue
        dx, dy, scale, alpha = entrance(item.move, since)
        gone = cubic((now - item.until) / 0.22)
        dy, alpha = dy - gone * 260, alpha * (1 - gone)
        if alpha <= 0.01:
            continue
        picture = item.sprite(since)
        if abs(scale - 1) > 0.002:
            grown = (max(1, round(picture.width * scale)), max(1, round(picture.height * scale)))
            picture = picture.resize(grown, Image.Resampling.BILINEAR)
        mask = picture.getchannel("A")
        if alpha < 0.99:
            mask = mask.point(lambda a, shown=alpha: int(a * shown))
        where = (round(MIDDLE - picture.width / 2 + dx + jolt), round(item.y - picture.height / 2 + dy))
        frame.paste(picture, where, mask)
    creep = 1 + 0.035 * now / seconds  # everything drifts closer, so nothing ever sits still
    side = round(SIZE * creep)
    edge = (side - SIZE) // 2
    return frame.resize((side, side), Image.Resampling.BILINEAR).crop((edge, edge, edge + SIZE, edge + SIZE))


def wipe(frame: Image.Image, colour: str, way: int, done: float) -> None:
    """The next scene's background sweeps in from one side."""
    reach = round(SIZE * done**2)
    box = [(0, 0, reach, SIZE), (0, SIZE - reach, SIZE, SIZE), (SIZE - reach, 0, SIZE, SIZE), (0, 0, SIZE, reach)][way]
    if reach:
        ImageDraw.Draw(frame).rectangle(box, fill=colour)


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def cross_file_finding(folder: Path) -> dict:
    """A violation whose proof is in another file than the change, as Savant reported it."""
    for path in sorted(folder.glob("deprecated-attribute-whole-*.json")):
        for found in load(path)["findings"]:
            if "has_location" in found["code"]["text"]:
                return found
    raise SystemExit(f"no cross-file finding in {folder}")


Scene = Callable[[Theme], tuple[list[Item], float]]


def scenes(bench: dict, issues: list[str], final: Path) -> list[Scene]:
    found = cross_file_finding(final)
    said = next(f for f in load(RESULTS / "demo/website.json")["findings"] if "15% off" in f["rule"]["text"])
    own = load(RESULTS / "own.json")
    others = load(RESULTS / "entries.json") if (RESULTS / "entries.json").exists() else None  # counts, no names
    whole, compared = bench["whole"], bench["compared"]

    def hook(first: str, second: str) -> Scene:
        return lambda t: (
            column([(still(huge(first, t.fg)), 0.05, "slam"), (still(huge(second, t.fg)), 0.4, "slam")]),
            1.7,
        )

    def who(t: Theme) -> tuple[list[Item], float]:
        return column(
            [(still(huge("SAYS", t.green, 300)), 0.05, "slam", 0), (still(huge("WHO?", t.green, 300)), 0.3, "slam")]
        ), 1.8

    def stale(t: Theme) -> tuple[list[Item], float]:
        names = ["CLAUDE.md", "AGENTS.md", "docs/adr/", "plan.md", "memory.md"]
        rows = [
            (still(text(n, mono(56), t.fg)), 0.05 + 0.12 * i, "left" if i % 2 else "right", 6)
            for i, n in enumerate(names)
        ]
        rows[-1] = (*rows[-1][:3], 50)
        rows += [
            (still(huge("AGENTS CAN OBEY THEM.", t.fg)), 0.9, "rise"),
            (still(huge("EVEN WHEN STALE.", t.red)), 1.7, "slam", 36),
            (still(text("9 times in 10, on small projects in one 2026 preprint", body(36), t.dim)), 2.5, "rise"),
        ]
        return column(rows), 4.2

    def one_request(t: Theme) -> tuple[list[Item], float]:
        rows = [
            (still(huge("THE WHOLE REPO.", t.fg)), 0.05, "slam"),
            (still(huge("ONE REQUEST.", t.fg)), 0.5, "slam", 20),
            (counter(3.3, t.green, 260, "{:.1f}M"), 1.1, "pop", 0),
            (still(text("token limit per request, with SubQ Savant", body(44), t.fg)), 1.3, "rise", 40),
            (still(text("It says which side is wrong, and quotes both.", body(40), t.dim)), 2.4, "rise"),
        ]
        return column(rows), 4.4

    def harmless(t: Theme) -> tuple[list[Item], float]:
        rule, code = found["rule"], found["code"]
        rows = [
            (still(huge("LOOKS HARMLESS?", t.red)), 0.05, "slam", 40),
            (still(card(t, f"the change · {code['path']}", code["text"].strip())), 0.6, "left"),
            (still(card(t, f"{rule['path']}, line {rule['line']}", rule["text"].strip())), 1.5, "right", 40),
            (still(text("The proof is in a third file.", face(56), t.fg)), 3.0, "slam"),
        ]
        return column(rows), 5.4

    def action(t: Theme) -> tuple[list[Item], float]:
        items = column(
            [
                (still(huge("ON EVERY PULL REQUEST", t.fg)), 0.05, "rise", 70),
                (still(huge("FAILED", t.red, 280)), 0.5, "slam", 60),
                (
                    still(text("Red until the code is fixed, or a person accepts the new rule.", body(42), t.fg)),
                    1.2,
                    "rise",
                ),
            ]
        )
        items[1].until = 2.4
        items.append(Item(still(huge("PASSED", t.green, 280)), items[1].y, 2.5))
        return items, 4.2

    def website(t: Theme) -> tuple[list[Item], float]:
        rows = [
            (still(huge("YOUR WEBSITE", t.fg)), 0.05, "slam", 0),
            (still(huge("GOES STALE TOO.", t.fg)), 0.4, "slam", 36),
            (
                still(
                    card(
                        t,
                        "the website of an invented coffee shop",
                        re.sub(r"<[^>]+>", "", said["rule"]["text"]).strip(),
                    )
                ),
                1.1,
                "left",
            ),
            (
                still(card(t, "its code", dedent("\n".join(said["code"]["text"].rstrip().split("\n")[-2:])))),
                1.9,
                "right",
                40,
            ),
            (still(text(f"{CLAIM_VERDICTS[said['verdict']]}.", face(50), t.green)), 3.1, "slam"),
        ]
        return column(rows), 5.4

    def startup(t: Theme) -> tuple[list[Item], float]:
        both = [own, own["second_startup"]]
        tokens, found, real = (sum(each[key] for each in both) for key in ("tokens", "found", "confirmed"))
        confirmed = "All confirmed." if real == found else f"{real} confirmed."
        rows = [
            (still(huge("ON OUR 2 STARTUPS", t.fg)), 0.05, "slam"),
            (still(text("app, website and agent rules", body(44), t.dim)), 0.6, "rise", 20),
            (counter(tokens / 1e6, t.fg, 190, "{:.1f}M tokens"), 1.0, "pop", 30),
            (still(huge(f"{found} MISMATCHES", t.red)), 2.2, "slam", 16),
            (still(huge(confirmed.upper(), t.green, 110)), 3.0, "slam", 6),
            (still(text("by a second AI", body(40), t.dim)), 3.3, "rise"),
        ]
        return column(rows), 5.0

    def ran(t: Theme) -> tuple[list[Item], float]:
        rows = [
            (still(huge("AND WE RAN IT ON", t.fg)), 0.05, "rise", 0),
            (counter(whole["projects"], t.green, 440), 0.35, "pop", 0),
            (still(huge("POPULAR REPOS", t.fg)), 1.3, "slam"),
        ]
        return column(rows), 2.9

    def results(t: Theme) -> tuple[list[Item], float]:
        rows = [
            (counter(whole["reported"], t.fg, 250), 0.05, "pop", 0),
            (still(text("disagreements between their rules and their code", body(40), t.fg)), 0.3, "rise", 44),
            (counter(whole["real"], t.green, 250), 1.6, "pop", 0),
            (still(text(f"real, out of {whole['checked']} a second AI checked", body(40), t.fg)), 1.9, "rise", 30),
            (still(text(f"right side to fix: {whole['side_right']} of {whole['real']}", face(42), t.dim)), 3.2, "rise"),
        ]
        return column(rows), 5.0

    def kinds(t: Theme) -> tuple[list[Item], float]:
        pairs = [(KINDS[k], n) for k, n in sorted(bench["kinds"].items(), key=lambda item: -item[1])]
        return column([(still(huge("WHAT WAS WRONG", t.fg)), 0.05, "slam", 50), (bars(t, pairs), 0.6, "rise")]), 5.0

    def examples(t: Theme) -> tuple[list[Item], float]:
        rows = [
            (still(huge("FOR EXAMPLE", t.fg)), 0.05, "slam", 10),
            (still(text("in our words", body(34), t.dim)), 0.2, "rise", 34),
        ]
        rows += [
            (still(card(t, f"{n + 1}", issue, 40, "segoeui.ttf")), 0.5 + 1.5 * n, "left" if n % 2 == 0 else "right", 30)
            for n, issue in enumerate(issues)
        ]
        return column(rows), 2.2 + 1.7 * len(issues)

    def itself(t: Theme) -> tuple[list[Item], float]:
        ours = load(RESULTS / "self/rules-before.json")["findings"][0]
        rows = [
            (still(huge("WE RAN IT ON ITSELF.", t.fg)), 0.05, "slam", 24),
            (still(huge("IT CAUGHT US.", t.red)), 0.9, "slam", 36),
            (still(card(t, ours["code"]["path"], ours["code"]["text"].split("\n")[0], 44)), 1.7, "left", 24),
            (
                still(card(t, ours["rule"]["path"], ours["rule"]["text"].removeprefix("- ").replace("`", ""))),
                2.3,
                "right",
                32,
            ),
            (still(huge("FIXED.", t.green, 130)), 3.4, "slam"),
        ]
        return column(rows), 4.8

    def pieces(t: Theme) -> tuple[list[Item], float]:
        ways = [("whole repo", compared["whole"], t.green), ("cut into pieces", compared["pieces"], t.red)]
        rows = [(still(huge("ALL AT ONCE MATTERS?", t.fg)), 0.05, "slam", 40)]
        for i, (name, way, colour) in enumerate(ways):
            line = f"{way['real']}/{way['checked']} real"
            rows.append((still(text(name, body(44), t.dim)), 0.7 + i, "rise", 0))
            rows.append((still(huge(line, colour, 130)), 0.8 + i, "slam", 30))
        return column(rows), 5.0

    def entries(t: Theme) -> tuple[list[Item], float]:
        eyes = Image.new("RGBA", (180, 180))
        ImageDraw.Draw(eyes).text((10, 0), "👀", font=face(140, "seguiemj.ttf"), embedded_color=True)
        rows = [
            (still(huge("AND ON THIS CONTEST", t.fg)), 0.05, "slam", 0),
            (still(eyes), 0.6, "pop", 0),
            (counter(others["entries"], t.green, 210), 0.9, "pop", 0),
            (still(huge("ENTRIES", t.fg, 100)), 1.5, "slam", 24),
            (still(text("each README against its own code", body(40), t.dim)), 2.0, "rise", 30),
            (
                still(text(f"{others['real']} real mismatches, of {others['checked']} checked", body(46), t.fg)),
                2.6,
                "rise",
            ),
            (still(text("by a second AI", body(34), t.dim)), 2.9, "rise"),
        ]
        return column(rows), 5.5

    def closing(t: Theme) -> tuple[list[Item], float]:
        rows = [
            (still(huge("SaysWho", t.green, 240)), 0.05, "slam", 10),
            (still(text("Who is wrong: your code, or your docs?", face(46), t.fg)), 0.7, "rise", 60),
            (still(text("github.com/RonLevTab/sayswho", mono(46), t.fg)), 1.3, "rise", 26),
            (still(text("Built on SubQ Savant  #BuiltWithSavant", body(36), t.dim)), 1.8, "rise"),
        ]
        return column(rows), 4.4

    out = [hook("YOUR CLAUDE.md", "SAYS ONE THING."), hook("YOUR CODE", "DOES ANOTHER."), who, stale, one_request]
    out += [harmless, action, website, startup, ran, results, kinds, examples]
    if compared["projects"] >= 10:  # fewer is too few to compare
        out.append(pieces)
    if others:
        out.append(entries)
    return [*out, itself, closing]


def play(plan: list[Scene]) -> Iterator[tuple[int, float, float, Image.Image]]:
    """Every frame, black and white taking turns: (scene, seconds into it, its length, picture)."""
    for number, scene in enumerate(plan):
        theme, after = (DARK, LIGHT) if number % 2 == 0 else (LIGHT, DARK)
        items, seconds = scene(theme)
        for index in range(round(seconds * FPS)):
            now = index / FPS
            frame = render(items, theme, seconds, now)
            if number < len(plan) - 1 and now > seconds - WIPE_S:
                wipe(frame, after.bg, number % 4, (now - (seconds - WIPE_S)) / WIPE_S)
            yield number, now, seconds, frame


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument("--bench", type=Path, default=RESULTS / "bench.json")
    args.add_argument("--issues", type=Path, default=ROOT / "launch/issues.json")
    args.add_argument("--final", type=Path, default=RESULTS / "final")
    args.add_argument("--out", type=Path, default=ROOT / "runs/video/sayswho-silent.mp4")
    args.add_argument("--stills", type=Path, help="write one full picture per scene here instead of a video")
    opts = args.parse_args()
    plan = scenes(load(opts.bench), load(opts.issues), opts.final)
    if opts.stills:
        opts.stills.mkdir(parents=True, exist_ok=True)
        for number, now, seconds, frame in play(plan):
            if round((seconds - now) * FPS) == round(2 * WIPE_S * FPS):
                frame.save(opts.stills / f"scene{number:02}.png")
        return
    opts.out.parent.mkdir(parents=True, exist_ok=True)
    command = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{SIZE}x{SIZE}"]
    command += ["-r", str(FPS), "-i", "-", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-crf", "19"]
    command += ["-movflags", "+faststart", str(opts.out)]
    total = 0
    with subprocess.Popen(command, stdin=subprocess.PIPE) as ffmpeg:
        for _, _, _, frame in play(plan):
            ffmpeg.stdin.write(frame.tobytes())
            total += 1
    if ffmpeg.returncode:
        raise SystemExit(ffmpeg.returncode)
    print(f"{opts.out}: {total / FPS:.0f}s")


if __name__ == "__main__":
    main()
