"""Small invented repositories with known mismatches: quick checks, and the ground for the demo.

Each ``fake/<name>.toml`` holds the commits that make a repository and the answers it should get. The answers stay out
of the repository, so Crosscheck never sees them. A ``[site]`` is the project's website, checked with ``--claims``.
"""

from __future__ import annotations

import argparse
import tempfile
import tomllib
from pathlib import Path

from run import commit, git, new_repo

from crosscheck import check
from crosscheck.models import Finding
from crosscheck.savant import load_env

SPECS = Path(__file__).parent / "fake"


def write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


def build(spec: dict, root: Path) -> None:
    """``main`` is the repository; the demo's pull request, if the spec has one, is a branch off it."""
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise SystemExit(f"{root} is not empty")
    new_repo(root)
    for step in spec["commit"]:
        write(root, step["files"])
        commit(root, step["message"])
    if change := spec.get("change"):
        git(root, "checkout", "-qb", change["branch"])
        write(root, change["files"])
        commit(root, change["message"])
        git(root, "checkout", "-q", "main")


def score(expected: list[dict], findings: list[Finding]) -> list[str]:
    """One line per expected mismatch, then one per finding nobody expected."""
    left, lines = list(findings), []
    for want in expected:
        match = next(
            (f for f in left if want["rule"] in f.rule.text and want.get("file", f.code.path) == f.code.path), None
        )
        if match:
            left.remove(match)
        outcome = "missed" if not match else "right" if match.verdict == want["expect"] else f"said {match.verdict}"
        lines.append(f"{outcome:20} {want['expect']:14} {want['rule']} {want.get('file', '')}")
    return lines + [f"{'not expected':20} {f.verdict:14} {f.rule.path} vs {f.code.path}" for f in left]


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("names", nargs="*", default=sorted(p.stem for p in SPECS.glob("*.toml")))
    args.add_argument("--into", type=Path, help="keep the repositories here instead of a temporary folder")
    args.add_argument("--check", action="store_true", help="ask Savant about each and score the answers")
    args.add_argument("--env-file", type=Path)
    opts = args.parse_args()
    if opts.env_file:
        load_env(opts.env_file)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        for name in opts.names:
            spec = tomllib.loads((SPECS / f"{name}.toml").read_text(encoding="utf-8"))
            root = (opts.into or Path(tmp)) / name
            build(spec, root)
            print(f"{name}: built at {root}" if opts.into else f"{name}: built")
            asked = [(spec["expect"], None)]
            if website := spec.get("site"):
                build(website, root.parent / f"{name}-site")
                asked.append((website["expect"], str(root.parent / f"{name}-site")))
            for expected, claims in asked if opts.check else []:
                report = check(str(root), claims=claims)
                print(f"{name}, its website:" if claims else f"{name}, its rules:")
                print(*score(expected, report.findings), sep="\n")
                usage = report.usage
                print(f"${usage.cost_usd:.4f}, {usage.seconds:.0f}s, {report.unverified} unproven dropped\n")


if __name__ == "__main__":
    main()
