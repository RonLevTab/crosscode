"""Savant reading the whole repository against Savant reading only the changed files.

Each case is one commit on a copy of pytest's own source, as installed here, under the rules in ``pytest/rules.md``.
Answers are saved, so a finished run is scored again without calling the API.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
import tomllib
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

import _pytest

from referee import check
from referee.corpus import build
from referee.savant import load_env

SUITE = Path(__file__).parent / "pytest"
SOURCE = "src/_pytest"
SCOPES = ("repo", "changed")


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def commit(root: Path, message: str) -> None:
    git(root, "add", "-A")
    git(root, "commit", "-qm", message)


def new_repo(root: Path) -> None:
    git(root, "init", "-qb", "main")
    for key, value in {"user.email": "dev@example.invalid", "user.name": "Dev", "core.autocrlf": "false"}.items():
        git(root, "config", key, value)


def build_repo(root: Path, cases: list[dict]) -> None:
    """``main`` is pytest and its rules; each case is a branch with one commit."""
    shutil.copytree(Path(_pytest.__file__).parent, root / SOURCE, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(SUITE / "rules.md", root / "AGENTS.md")
    new_repo(root)
    commit(root, "Import pytest and its rules")
    for case in cases:
        git(root, "checkout", "-qb", case["name"], "main")
        path = root / SOURCE / case["file"]
        text = path.read_text(encoding="utf-8")
        for old, new in case["edits"]:
            if text.count(old) != 1:
                raise SystemExit(f"{case['name']}: the text to replace occurs {text.count(old)} times")
            text = text.replace(old, new)
        path.write_text(text, encoding="utf-8", newline="\n")
        commit(root, case["message"])


def score(case: dict, findings: list[dict]) -> str:
    stale = case["expect"] == "doc_is_stale"  # the doc is wrong wherever the code quote comes from
    about = [
        f
        for f in findings
        if case["rule"] in f["rule"]["text"] and (stale or f["code"]["path"] == f"{SOURCE}/{case['file']}")
    ]
    if case["expect"] == "none":
        return "false alarm" if about else "ok"
    if not about:
        return "missed"
    return "right" if any(f["verdict"] == case["expect"] for f in about) else "wrong side"


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--out", type=Path, default=Path("runs/eval"))
    args.add_argument("--runs", type=int, default=1)
    args.add_argument("--jobs", type=int, default=1, help="requests in flight at once")
    args.add_argument("--effort", default="high")
    args.add_argument("--env-file", type=Path)
    args.add_argument("--dry", action="store_true", help="build the cases and print their sizes, calling nothing")
    opts = args.parse_args()
    if opts.env_file:
        load_env(opts.env_file)
    cases = tomllib.loads((SUITE / "cases.toml").read_text(encoding="utf-8"))["case"]
    opts.out.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        build_repo(root, cases)
        if opts.dry:
            for case, scope in product(cases, SCOPES):
                corpus = build(str(root), "main", case["name"], scope=scope)
                print(f"{case['name']:26} {scope:8} ~{corpus.tokens:>8,} tokens")
            return

        def answer(job: tuple) -> dict:
            case, scope, number = job
            saved = opts.out / f"{case['name']}-{scope}-{number}.json"
            if not saved.exists():
                report = check(str(root), "main", case["name"], scope=scope, effort=opts.effort)
                saved.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
                print(f"{saved.stem}: {report.usage.seconds:.0f}s", flush=True)
            return json.loads(saved.read_text(encoding="utf-8"))

        jobs = list(product(cases, SCOPES, range(1, opts.runs + 1)))
        with ThreadPoolExecutor(opts.jobs) as pool:
            reports = list(pool.map(answer, jobs))

    table: dict[tuple, list[str]] = {}
    for (case, scope, _), report in zip(jobs, reports, strict=True):
        table.setdefault((case["name"], scope), []).append(score(case, report["findings"]))
    print(f"\n{'case':26} {'whole repository':28} changed files only")
    for case in cases:
        whole, changed = (", ".join(table[case["name"], scope]) for scope in SCOPES)
        print(f"{case['name']:26} {whole:28} {changed}")
    for scope in SCOPES:
        outcomes = [o for (_, s), found in table.items() if s == scope for o in found]
        cost = sum(r["cost_usd"] for job, r in zip(jobs, reports, strict=True) if job[1] == scope)
        good = sum(o in ("right", "ok") for o in outcomes)
        print(f"{scope}: {good}/{len(outcomes)} correct, ${cost:.2f}")


if __name__ == "__main__":
    main()
