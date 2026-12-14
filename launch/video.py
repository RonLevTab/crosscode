"""The demo video: animated text and real output, piped to ffmpeg. ``uv run --with pillow python launch/video.py``.

Every number comes from ``evals/results``; the example issues in ``launch/issues.json`` are written by hand from
findings the checker confirmed, with nothing that names a project.
"""

from __future__ import annotations

import argparse
import json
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
SIZE, FPS, EDGE = 1080, 30, 80
WIDE = SIZE - 2 * EDGE
BG, INK, DIM, GREEN, RED, CARD = "#141412", "#eeece6", "#a19e95", "#5fd3a6", "#ff8d7a", "#22211e"


def font(size: int, name: str = "segoeui.ttf") -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(f"C:/Windows/Fonts/{name}", size)


def bold(size: int) -> ImageFont.FreeTypeFont:
    return font(size, "segoeuib.ttf")


def mono(size: int) -> ImageFont.FreeTypeFont:
    return font(size, "consola.ttf")


def symbols(size: int) -> ImageFont.FreeTypeFont:
    return font(size, "seguisym.ttf")


def wrap(value: str, face: ImageFont.FreeTypeFont, width: float) -> list[str]:
    lines = []
    for paragraph in value.split("\n"):
        line = paragraph[: len(paragraph) - len(paragraph.lstrip(" "))]  # code keeps its indentation
        for word in paragraph[len(line) :].split(" "):
            trial = f"{line} {word}" if line.strip() else line + word
            if line.strip() and face.getlength(trial) > width:
                lines.append(line)
                line = word
            else:
                line = trial
        lines.append(line)
    return lines


def words(value: str, face: ImageFont.FreeTypeFont, fill: str = INK, width: int = WIDE) -> Image.Image:
    lines = wrap(value, face, width)
    step = int(face.size * 1.3)
    image = Image.new("RGBA", (WIDE, step * len(lines) + 8))
    draw = ImageDraw.Draw(image)
    for number, line in enumerate(lines):
        draw.text((0, number * step), line, font=face, fill=fill)
    return image


def card(value: str, face: ImageFont.FreeTypeFont | None = None, fill: str = INK) -> Image.Image:
    text = words(value, face or mono(30), fill, WIDE - 64)
    image = Image.new("RGBA", (WIDE, text.height + 44))
    ImageDraw.Draw(image).rounded_rectangle((0, 0, WIDE - 1, image.height - 1), 16, fill=CARD)
    image.alpha_composite(text.crop((0, 0, WIDE - 32, text.height)), (32, 22))
    return image


def rows(cells: list[list[str]], columns: list[int], size: int = 34) -> Image.Image:
    """A table with a header row; each cell wraps inside its column."""
    face = font(size)
    widths = [b - a - 24 for a, b in zip(columns, [*columns[1:], WIDE], strict=True)]
    drawn = [[wrap(cell, face, width) for cell, width in zip(row, widths, strict=True)] for row in cells]
    step = int(size * 1.3)
    heights = [step * max(len(lines) for lines in row) + 30 for row in drawn]
    image = Image.new("RGBA", (WIDE, sum(heights)))
    draw = ImageDraw.Draw(image)
    y = 0
    for number, (row, height) in enumerate(zip(drawn, heights, strict=True)):
        for lines, x in zip(row, columns, strict=True):
            for index, line in enumerate(lines):
                draw.text((x, y + index * step), line, font=face, fill=DIM if number == 0 else INK)
        y += height
        draw.line((0, y - 15, WIDE, y - 15), fill=CARD, width=2)
    return image


@dataclass
class Part:
    draw: Callable[[float], Image.Image]  # the picture, so many seconds after it appears
    at: float
    gap: int = 30


def still(image: Image.Image, at: float, gap: int = 30) -> Part:
    return Part(lambda _: image, at, gap)


def counter(total: int, label: str, at: float, fill: str = GREEN) -> Part:
    def draw(since: float) -> Image.Image:
        number = words(f"{round(total * ease(since / 1.1)):,}", bold(150), fill)
        below = words(label, font(40))
        image = Image.new("RGBA", (WIDE, number.height + below.height - 10))
        image.alpha_composite(number)
        image.alpha_composite(below, (0, number.height - 10))
        return image

    return Part(draw, at, 44)


def ease(x: float) -> float:
    return 1 - (1 - min(max(x, 0.0), 1.0)) ** 3


def play(parts: list[Part], seconds: float, footer: Image.Image | None) -> Iterator[Image.Image]:
    """One scene's frames: the parts stacked in the middle, each sliding in at its moment, all fading out."""
    heights = [part.draw(99).height for part in parts]
    top = (SIZE - sum(heights) - sum(part.gap for part in parts[:-1])) // 2
    for index in range(round(seconds * FPS)):
        now = index / FPS
        frame = Image.new("RGB", (SIZE, SIZE), BG)
        leaving = ease((seconds - now) / 0.3)
        y = top
        for part, height in zip(parts, heights, strict=True):
            arrived = ease((now - part.at) / 0.45)
            if arrived * leaving > 0:
                picture = part.draw(now - part.at)
                mask = picture.getchannel("A").point(lambda a, shown=arrived * leaving: int(a * shown))
                frame.paste(picture, (EDGE, y + int((1 - arrived) * 34)), mask)
            y += height + part.gap
        if footer:
            frame.paste(footer, (EDGE, SIZE - 70), footer)
        yield frame


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def cross_file_finding(folder: Path) -> dict:
    """A violation whose proof is in another file than the change, as Savant reported it."""
    for path in sorted(folder.glob("deprecated-attribute-whole-*.json")):
        for found in load(path)["findings"]:
            if "has_location" in found["code"]["text"]:
                return found
    raise SystemExit(f"no cross-file finding in {folder}")


def scenes(bench: dict, issues: list[str], final: Path) -> list[tuple[list[Part], float]]:
    found = cross_file_finding(final)
    rule, code = found["rule"], found["code"]
    whole, compared = bench["whole"], bench["compared"]

    hook = [
        still(words("Your CLAUDE.md says one thing.", bold(56)), 0.1),
        still(words("Your code does another.", bold(56)), 1.0, 60),
        still(words("Says who?", bold(150), GREEN), 2.1),
    ]
    problem = [
        still(words("Coding agents do what these files say.", bold(48)), 0.1),
        still(card("CLAUDE.md   AGENTS.md   ADRs   plan.md   memory.md"), 0.8, 60),
        still(words("When one is out of date, the agent can follow it anyway.", font(44)), 2.0),
        still(words("In one 2026 preprint study, agents did so 9 times in 10.", font(36), DIM), 3.3),
    ]
    how = [
        still(words("SaysWho reads the whole repository in one request", bold(56)), 0.1, 50),
        still(card("every rule file + all the code + recent history", font(38)), 1.0, 24),
        still(words("↓  SubQ Savant, up to 3.3M tokens", font(38), GREEN), 1.9, 24),
        still(card("which side is wrong, with both lines quoted", font(38)), 2.8, 40),
        still(words("A quote that is not in git is never shown as proof.", font(34), DIM), 3.8),
    ]
    example = [
        still(words("This change looks harmless.", bold(56), RED), 0.1, 40),
        still(words(code["path"], mono(28), DIM), 0.8, 8),
        still(card(code["text"].strip()), 0.8, 40),
        still(words(f"{rule['path']}, line {rule['line']}", mono(28), DIM), 2.1, 8),
        still(card(rule["text"].strip()), 2.1, 40),
        still(words("The proof is in a third file, which marks this attribute as going away.", font(40)), 3.7),
    ]
    action = [
        still(words("As a GitHub Action", bold(56)), 0.1, 50),
        still(card("✗  SaysWho: failed", symbols(44), RED), 0.9, 30),
        still(
            words("The pull request stays red until the code is fixed, or a person accepts the new rule.", font(40)),
            1.8,
        ),
        still(card("✓  SaysWho: passed", symbols(44), GREEN), 3.3),
    ]
    said = load(RESULTS / "demo/website.json")["findings"][0]
    own = load(RESULTS / "own.json")
    confirmed = "all" if own["confirmed"] == own["found"] else own["confirmed"]
    ours = f"Our own app and website, {own['tokens'] / 1e6:.1f}M tokens in one request:\n"
    ours += f"{own['found']} claims the code contradicts, {confirmed} confirmed."
    website = [
        still(words("Your website goes stale too.", bold(56)), 0.1, 40),
        still(words("The website of an invented coffee shop", font(30), DIM), 0.8, 8),
        still(card(said["rule"]["text"].strip()), 0.8, 36),
        still(words("Its code", font(30), DIM), 1.8, 8),
        still(card(dedent(said["code"]["text"]).rstrip()), 1.8, 40),
        still(words(f"{CLAIM_VERDICTS[said['verdict']]}.", bold(44), GREEN), 3.0, 20),
        still(words(ours, font(34)), 4.4),
    ]
    ran = [
        still(words(f"We ran it on {whole['projects']} popular open-source projects.", bold(52)), 0.1, 50),
        counter(whole["reported"], "disagreements between their rules and their code", 0.9, INK),
        counter(whole["real"], f"real, out of {whole['checked']} that a second AI checked", 2.9),
        still(
            words(f"It named the right side to fix in {whole['side_right']} of those {whole['real']}.", font(34), DIM),
            4.9,
        ),
    ]
    kinds = sorted(bench["kinds"].items(), key=lambda item: -item[1])
    wrong = [
        still(words("What was wrong", bold(56)), 0.1, 40),
        still(rows([["Confirmed", ""], *[[str(n), KINDS[kind]] for kind, n in kinds]], [0, 220], 36), 0.8),
    ]
    examples = [still(words("For example", bold(56)), 0.1, 40)]
    examples += [still(card(text, font(36)), 0.7 + 1.5 * number, 28) for number, text in enumerate(issues)]
    closing = [
        still(words("SaysWho", bold(130), GREEN), 0.1),
        still(words("Your code and your rules disagree. It says who is wrong.", font(44)), 0.8, 60),
        still(words("github.com/RonLevTab/sayswho", mono(42)), 1.5, 30),
        still(words("Built on SubQ Savant  #BuiltWithSavant", font(36), DIM), 2.1),
    ]
    out = [
        (hook, 4.2),
        (problem, 6.3),
        (how, 6.3),
        (example, 8.0),
        (action, 5.5),
        (website, 8.0),
        (ran, 7.5),
        (wrong, 6.5),
    ]
    out.append((examples, 2.5 + 2.2 * len(issues)))
    if compared["projects"] >= 10:  # fewer is too few to compare
        ways = [["", "Whole repository", "Cut into pieces"]]
        ways.append(["Reported", *[str(compared[way]["reported"]) for way in ("whole", "pieces")]])
        ways.append(
            ["Real, of checked", *[f"{compared[w]['real']}/{compared[w]['checked']}" for w in ("whole", "pieces")]]
        )
        same = [
            still(words("Does reading it all at once matter?", bold(52)), 0.1, 50),
            still(rows(ways, [0, 360, 660], 36), 0.9, 40),
            still(words(f"The same {compared['projects']} projects, model and rules.", font(34), DIM), 1.7),
        ]
        out.append((same, 6.5))
    out.append((closing, 5.0))
    return out


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument("--bench", type=Path, default=RESULTS / "bench.json")
    args.add_argument("--issues", type=Path, default=ROOT / "launch/issues.json")
    args.add_argument("--final", type=Path, default=RESULTS / "final")
    args.add_argument("--out", type=Path, default=ROOT / "runs/video/sayswho-demo.mp4")
    args.add_argument("--stills", type=Path, help="write each scene's last full frame here instead of a video")
    opts = args.parse_args()
    footer = words("SaysWho  ·  built on SubQ Savant", font(26), DIM)
    plan = scenes(load(opts.bench), load(opts.issues), opts.final)
    footers = [footer] * (len(plan) - 1) + [None]
    if opts.stills:
        opts.stills.mkdir(parents=True, exist_ok=True)
        for number, ((parts, seconds), foot) in enumerate(zip(plan, footers, strict=True)):
            frames = list(play(parts, seconds, foot))
            frames[-FPS // 2].save(opts.stills / f"scene{number}.png")
        return
    opts.out.parent.mkdir(parents=True, exist_ok=True)
    command = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{SIZE}x{SIZE}"]
    command += ["-r", str(FPS), "-i", "-", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-crf", "20"]
    command += ["-movflags", "+faststart", str(opts.out)]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as ffmpeg:
        for (parts, seconds), foot in zip(plan, footers, strict=True):
            for frame in play(parts, seconds, foot):
                ffmpeg.stdin.write(frame.tobytes())
    if ffmpeg.returncode:
        raise SystemExit(ffmpeg.returncode)
    print(f"{opts.out}: {sum(seconds for _, seconds in plan):.0f}s")


if __name__ == "__main__":
    main()
