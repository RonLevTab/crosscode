"""Write the results into ``site/index.html`` and the README from the saved answers: no number is typed by hand."""

from __future__ import annotations

import json
import re
import tempfile
import tomllib
from html import escape
from pathlib import Path

from run import ARMS, SUITE, build_repo, merged, plant_all, score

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
    """Right answers out of all asked, or nothing when this was not run."""
    outcomes = [score(case, found) for case, found in zip(cases, findings, strict=True)]
    return f"{sum(o in ('right', 'ok') for o in outcomes)}/{len(outcomes)}" if outcomes else ""


def review_count(folder: Path, cases: list[dict], arm: str) -> str:
    asked = [(c, load(p)["findings"]) for c in cases for p in sorted(folder.glob(f"{c['name']}-{arm}-*.json"))]
    return right([case for case, _ in asked], [found for _, found in asked])


def audit_count(folder: Path, planted: list[dict], arm: str) -> str:
    asked = []
    for path in sorted(folder.glob("audit-whole-*.json")):
        number = path.stem.rsplit("-", 1)[1]
        parts = [path] if arm == "whole" else sorted(folder.glob(f"audit-chunk*-{number}.json"))
        found = merged([load(p) for p in parts])
        asked += [(case, found) for case in planted]
    return right([case for case, _ in asked], [found for _, found in asked])


def table(folder: Path, cases: list[dict], planted: list[dict]) -> list[list[str]]:
    rows = [["How Savant read the code", "Reviewing a change", "Auditing everything"]]
    for arm, name in ARM_NAMES.items():
        review = review_count(folder, cases, arm) if arm in ARMS else ""
        audit = audit_count(folder, planted, arm) if arm in ("whole", "chunked") else ""
        if review or audit:
            rows.append([name, review, audit])
    return rows


def markdown_table(rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join([lines[0], "|" + " --- |" * len(rows[0]), *lines[1:]])


def html_table(rows: list[list[str]]) -> str:
    head = "".join(f"<th>{escape(cell)}</th>" for cell in rows[0])
    body = "".join("<tr>" + "".join(f"<td>{escape(cell)}</td>" for cell in row) + "</tr>" for row in rows[1:])
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def between(text: str, name: str, content: str) -> str:
    pattern = re.compile(rf"(<!-- {name}:start -->\n).*?(<!-- {name}:end -->)", re.DOTALL)
    if not pattern.search(text):
        raise SystemExit(f"no {name} markers")
    return pattern.sub(lambda m: m[1] + content + "\n" + m[2], text)


def example(folder: Path) -> str:
    """A real finding whose proof is in another file than the change: the deprecated attribute."""
    for path in sorted(folder.glob("deprecated-attribute-whole-*.json")):
        for found in load(path)["findings"]:
            rule, code = found["rule"], found["code"]
            if "has_location" in code["text"]:
                return (
                    "<p>One from the evaluation. The change looks harmless; what makes it wrong is declared in "
                    "another file.</p>\n"
                    f'<div class="card"><h3>The code breaks the rule</h3><p>{escape(found["reason"])}</p>'
                    f'<p class="where">Rule: <code>{escape(rule["path"])}</code> line {rule["line"]}</p>'
                    f"<pre>{escape(rule['text'])}</pre>"
                    f'<p class="where">Code: <code>{escape(code["path"])}</code> line {code["line"]}</p>'
                    f"<pre>{escape(code['text'])}</pre></div>"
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
    final = RESULTS / "final"
    rows = table(final, cases, planted)
    tokens = max(load(p)["usage"]["prompt"] for p in final.glob("*-whole-*.json"))
    note = (
        f"Right answers on changes planted in pytest's source and two modules of ours ({tokens // 1000}K tokens). "
        "Reviewing: one change at a time. Auditing: all of them at once, with nothing saying where to look."
    )
    markdown = f"{note}\n\n{markdown_table(rows)}"
    fill(ROOT / "README.md", results=markdown)
    fill(ROOT / "site/index.html", results=f"<p>{escape(note)}</p>\n{html_table(rows)}", example=example(final))
    print(markdown)


if __name__ == "__main__":
    main()
