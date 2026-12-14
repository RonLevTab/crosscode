"""Write the results into ``site/index.html`` and the README from the saved answers: no number is typed by hand."""

from __future__ import annotations

import json
import re
import tempfile
import tomllib
from html import escape
from pathlib import Path
from textwrap import dedent

from bench import KINDS
from run import ARMS, SUITE, build_repo, chunks, correct, merged, plant_all, score

from crosscode.report import gist

ROOT = Path(__file__).parent.parent
RESULTS = ROOT / "evals/results"
ARM_NAMES = {
    "whole": "Whole repository, one request",
    "imports": "Changed files and their imports",
    "changed": "Changed files only",
    "chunked": "Repository split into 128K pieces",
}


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def right(cases: list[dict], findings: list[list[dict]]) -> str:
    """Correct answers out of all asked, or nothing when this was not run."""
    outcomes = [score(case, found, cases) for case, found in zip(cases, findings, strict=True)]
    return f"{sum(map(correct, outcomes))}/{len(outcomes)}" if outcomes else ""


def review_count(folder: Path, cases: list[dict], arm: str) -> str:
    """Only the (case, run) pairs every way of reading has answered, so a run cut short compares like with like."""
    asked = []
    for case in cases:
        runs = [{p.stem.rsplit("-", 1)[1] for p in folder.glob(f"{case['name']}-{a}-*.json")} for a in ARMS]
        for number in sorted(set.intersection(*runs)):
            asked.append((case, load(folder / f"{case['name']}-{arm}-{number}.json")["findings"]))
    return right([case for case, _ in asked], [found for _, found in asked])


def audit_count(folder: Path, planted: list[dict], pieces: int, arm: str) -> str:
    """Only runs where the whole request and every piece answered."""
    asked = []
    for path in sorted(folder.glob("audit-whole-*.json")):
        number = path.stem.rsplit("-", 1)[1]
        parts = [folder / f"audit-chunk{n}-{number}.json" for n in range(1, pieces + 1)]
        if all(part.exists() for part in parts):
            found = merged([load(p) for p in (parts if arm == "chunked" else [path])])
            asked += [(case, found) for case in planted]
    return right([case for case, _ in asked], [found for _, found in asked])


def table(folder: Path, cases: list[dict], planted: list[dict], pieces: int) -> list[list[str]]:
    rows = [["How Savant read the code", "Reviewing a change", "Auditing everything"]]
    for arm, name in ARM_NAMES.items():
        review = review_count(folder, cases, arm) if arm in ARMS else ""
        audit = audit_count(folder, planted, pieces, arm) if arm in ("whole", "chunked") else ""
        if review or audit:
            rows.append([name, review, audit])
    if not any(row[2] for row in rows[1:]):  # no complete audit: leave the column out
        rows = [row[:2] for row in rows]
    return rows


def markdown_table(rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join([lines[0], "|" + " --- |" * len(rows[0]), *lines[1:]])


def html_table(rows: list[list[str]]) -> str:
    head = "".join(f"<th>{escape(cell)}</th>" for cell in rows[0])
    body = "".join("<tr>" + "".join(f"<td>{escape(cell)}</td>" for cell in row) + "</tr>" for row in rows[1:])
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def benchmark(bench: dict) -> tuple[str, list[list[list[str]]]]:
    """The run on popular projects: one sentence, what was wrong, and whole against pieces where enough have both."""
    whole, compared = bench["whole"], bench["compared"]
    note = (
        f"Read whole, {whole['projects']} popular open-source projects gave {whole['reported']} disagreements between "
        f"their rules and their code. A second AI checked {whole['checked']} of them and found {whole['real']} real."
    )
    tables = [[["Kind of mismatch", "Confirmed"], *[[KINDS[kind], str(n)] for kind, n in bench["kinds"].items()]]]
    if compared["projects"] >= 10:  # fewer is too few to compare
        ways = [compared["whole"], compared["pieces"]]
        tables.append(
            [
                [f"The same {compared['projects']} projects", "Whole repository", "Cut into 128K pieces"],
                ["Disagreements reported", *[str(way["reported"]) for way in ways]],
                ["Real, of those checked", *[f"{way['real']}/{way['checked']}" for way in ways]],
            ]
        )
    return note, tables


def between(text: str, name: str, content: str) -> str:
    pattern = re.compile(rf"(<!-- {name}:start -->\n).*?(<!-- {name}:end -->)", re.DOTALL)
    if not pattern.search(text):
        raise SystemExit(f"no {name} markers")
    return pattern.sub(lambda m: m[1] + content + "\n" + m[2], text)


def prose(text: str) -> str:
    """Escaped, with the model's `names` set as code."""
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", escape(text))


def example(folder: Path) -> str:
    """A real finding whose proof is in another file than the change: the deprecated attribute."""
    for path in sorted(folder.glob("deprecated-attribute-whole-*.json")):
        for found in load(path)["findings"]:
            rule, code = found["rule"], found["code"]
            if "has_location" in code["text"]:
                return (
                    "<p>One from the evaluation. The change looks harmless; what it clashes with is declared in "
                    "another file.</p>\n"
                    f'<div class="card"><h3>&ne; Mismatch</h3><p>{prose(gist(found["reason"]))}</p>'
                    f'<p class="where">The doc says: <code>{escape(rule["path"])}</code> line {rule["line"]}</p>'
                    f"<pre>{escape(rule['text'])}</pre>"
                    f'<p class="where">The code does: <code>{escape(code["path"])}</code> line {code["line"]}</p>'
                    f"<pre>{escape(dedent(code['text']))}</pre></div>"
                )
    return ""


def fill(path: Path, **blocks: str) -> None:
    text = path.read_text(encoding="utf-8")
    for name, content in blocks.items():
        text = between(text, name, content)
    path.write_text(text, encoding="utf-8", newline="\n")


def main() -> None:
    cases = tomllib.loads((SUITE / "cases.toml").read_text(encoding="utf-8"))["case"]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        build_repo(Path(tmp), cases)
        planted = plant_all(Path(tmp), cases)
        pieces = len(chunks(Path(tmp)))
    final = RESULTS / "final"
    rows = table(final, cases, planted, pieces)
    if len(rows) == 1:
        raise SystemExit(f"no complete results in {final}")
    tokens = max(load(p)["usage"]["prompt"] for p in final.glob("*-whole-*.json"))
    note = (
        f"Correct answers on changes planted in pytest's source and two modules of ours ({tokens // 1000}K tokens): "
        "a mismatch flagged where one was planted, nothing where the change was fine. "
        f"Reviewing: one change at a time, {len(cases)} cases."
    )
    if len(rows[0]) == 3:
        runs = int(rows[1][2].split("/")[1]) // len(planted)
        note += (
            f" Auditing: {len(planted)} of them planted at once (the others edit the same lines), "
            f"with nothing saying where to look, {'one run' if runs == 1 else f'{runs} runs'}."
        )
    markdown = {"results": f"{note}\n\n{markdown_table(rows)}"}
    html = {"results": f"<p>{escape(note)}</p>\n{html_table(rows)}", "example": example(final)}
    if (RESULTS / "bench.json").exists():
        said, tables = benchmark(load(RESULTS / "bench.json"))
        markdown["bench"] = "\n\n".join([said, *map(markdown_table, tables)])
        html["bench"] = "\n".join([f"<p>{escape(said)}</p>", *map(html_table, tables)])
    fill(ROOT / "README.md", **markdown)
    fill(ROOT / "site/index.html", **html)
    print(*markdown.values(), sep="\n\n")


if __name__ == "__main__":
    main()
