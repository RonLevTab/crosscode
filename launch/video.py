"""The demo video: still frames of real output, joined by ffmpeg. ``uv run --with pillow python launch/video.py``."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import textwrap
import tomllib
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "evals"))

from page import RESULTS, table  # noqa: E402
from run import SUITE, build_repo, chunks, plant_all  # noqa: E402

SIZE = (1280, 720)
BG, INK, DIM, GREEN, RED, CARD = "#141412", "#eeece6", "#a19e95", "#5fd3a6", "#ff8d7a", "#1f1e1b"
FONTS = Path("C:/Windows/Fonts")


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / name), size)


TITLE, BODY, MONO = font("segoeuib.ttf", 54), font("segoeui.ttf", 30), font("consola.ttf", 24)


class Frame:
    def __init__(self) -> None:
        self.image = Image.new("RGB", SIZE, BG)
        self.draw = ImageDraw.Draw(self.image)
        self.y = 70

    def text(self, value: str, face=BODY, fill: str = INK, width: int = 80, gap: int = 14) -> Frame:
        for line in value.split("\n"):
            for piece in textwrap.wrap(line, width, subsequent_indent="  ") or [""]:
                self.draw.text((80, self.y), piece, font=face, fill=fill)
                self.y += int(face.size * 1.35)
        self.y += gap
        return self

    def code(self, value: str, limit: int = 6) -> Frame:
        lines = [line[:86] for line in value.split("\n")][:limit]
        height = len(lines) * 32 + 28
        self.draw.rounded_rectangle((80, self.y, SIZE[0] - 80, self.y + height), 10, fill=CARD)
        for number, line in enumerate(lines):
            self.draw.text((100, self.y + 14 + number * 32), line, font=MONO, fill=INK)
        self.y += height + 18
        return self


def finding(title: str, reason: str, rule: tuple[str, str], code: tuple[str, str]) -> Frame:
    frame = Frame().text(title, TITLE, RED, 40).text(reason, BODY, INK, 78)
    return frame.text(rule[0], MONO, DIM, gap=4).code(rule[1], 2).text(code[0], MONO, DIM, gap=4).code(code[1], 4)


def real_cross_file_finding() -> Frame:
    for path in sorted((RESULTS / "final").glob("deprecated-attribute-whole-*.json")):
        for found in json.loads(path.read_text(encoding="utf-8"))["findings"]:
            if "has_location" in found["code"]["text"]:
                rule, code = found["rule"], found["code"]
                reason = "The proof is in another file: deprecated.py marks this attribute as going away."
                return finding(
                    "A change that looks harmless",
                    reason,
                    (f"{rule['path']} line {rule['line']}", rule["text"]),
                    (f"{code['path']} line {code['line']}", code["text"].strip()),
                )
    raise SystemExit("no cross-file finding in the results")


def results_frame() -> Frame:
    cases = tomllib.loads((SUITE / "cases.toml").read_text(encoding="utf-8"))["case"]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        build_repo(Path(tmp), cases)
        planted = plant_all(Path(tmp), cases)
        pieces = len(chunks(Path(tmp)))
    frame = Frame().text("Does reading everything matter?", TITLE, INK, 40, 30)
    for number, row in enumerate(table(RESULTS / "final", cases, planted, pieces)):
        face, fill = (MONO, DIM) if number == 0 else (BODY, GREEN if number == 1 else INK)
        for x, cell in zip((80, 640, 920), row, strict=True):
            frame.draw.text((x, frame.y), cell, font=face, fill=fill)
        frame.y += 56
    frame.y += 20
    return frame.text("Right answers on changes planted in pytest's source.", BODY, DIM)


def frames() -> list[tuple[Frame, float]]:
    opening = Frame()
    opening.y = 180
    opening.text("Your CLAUDE.md says one thing.", TITLE).text("Your code does another.", TITLE)
    opening.text("Says who?", TITLE, GREEN, 40, 30)
    opening.text("SaysWho reads the whole repository in one request and says who is wrong.", BODY, DIM)
    stale = finding(
        "The doc is out of date",
        "ADR 0002 replaced requests with httpx. The agent's rules never heard.",
        ("CLAUDE.md line 7", "- Call other services with `requests`, through `beanline/http.py`."),
        ("beanline/http.py line 5", "httpx.post(url, json=body, timeout=10).raise_for_status()"),
    )
    broken = finding(
        "The code breaks the rule",
        "Money became a float. Telling the agent to copy the code would spread it.",
        ("CLAUDE.md line 5", "- Money is an integer number of cents. Never use a float for an amount."),
        ("beanline/loyalty.py line 8", "return total * 0.9"),
    )
    closing = Frame()
    closing.y = 200
    closing.text("SaysWho", TITLE, GREEN).text("A GitHub Action that fails a pull request until rules and code agree.")
    closing.text("github.com/RonLevTab/sayswho", MONO, INK, gap=30).text(
        "Built on SubQ Savant  #BuiltWithSavant", BODY, DIM
    )
    return [(opening, 4), (stale, 7), (broken, 7), (real_cross_file_finding(), 8), (results_frame(), 8), (closing, 5)]


def main() -> None:
    out = ROOT / "runs/video"
    out.mkdir(parents=True, exist_ok=True)
    listing = []
    for number, (frame, seconds) in enumerate(frames()):
        path = out / f"frame{number}.png"
        frame.image.save(path)
        listing += [f"file '{path.name}'", f"duration {seconds}"]
    listing.append(listing[-2])  # ffmpeg drops the last duration unless the file is named again
    (out / "frames.txt").write_text("\n".join(listing), encoding="utf-8")
    command = ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", "frames.txt"]
    command += ["-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-movflags", "+faststart", "sayswho-demo.mp4"]
    subprocess.run(command, cwd=out, check=True)
    print(out / "sayswho-demo.mp4")


if __name__ == "__main__":
    main()
