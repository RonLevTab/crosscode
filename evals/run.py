"""Savant reading the whole repository against Savant reading part of it.

Reviews: each case is one commit on a copy of pytest's own source, as installed here, under the rules in
``pytest/rules.md``. The whole repository is compared with the changed files alone, and with the changed files plus
the modules they import.

Audit (``--audit``): the cases' changes all sit on ``main`` and nothing says where to look. One request holding the
whole repository is compared with the code split into chunks, each checked against all the rules.

Answers are saved, so a finished run is scored again without calling the API.
"""

from __future__ import annotations

import argparse
import ast
import json
import shutil
import subprocess
import tempfile
import tomllib
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from itertools import product
from pathlib import Path

import _pytest

from crosscode import check
from crosscode.corpus import build, list_files, read_files
from crosscode.savant import load_env

SUITE = Path(__file__).parent / "pytest"
SOURCE = "src/_pytest"
ARMS = ("whole", "imports", "changed")
CHUNK_TOKENS = 128_000


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def commit(root: Path, message: str) -> None:
    git(root, "add", "-A")
    git(root, "commit", "-qm", message)


def new_repo(root: Path) -> None:
    git(root, "init", "-qb", "main")
    for key, value in {"user.email": "dev@example.invalid", "user.name": "Dev", "core.autocrlf": "false"}.items():
        git(root, "config", key, value)


def apply(root: Path, case: dict) -> None:
    path = root / SOURCE / case["file"]
    text = path.read_text(encoding="utf-8")
    for old, new in case["edits"]:
        if text.count(old) != 1:
            raise ValueError(f"{case['name']}: the text to replace occurs {text.count(old)} times")
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8", newline="\n")


def build_repo(root: Path, cases: list[dict]) -> None:
    """``main`` is pytest, this project's own modules and its rules; each case is a branch with one commit."""
    shutil.copytree(Path(_pytest.__file__).parent, root / SOURCE, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(SUITE / "extra", root / SOURCE, dirs_exist_ok=True)
    shutil.copy(SUITE / "rules.md", root / "AGENTS.md")
    new_repo(root)
    commit(root, "Import pytest and its rules")
    for case in cases:
        git(root, "checkout", "-qb", case["name"], "main")
        apply(root, case)
        commit(root, case["message"])


def plant_all(root: Path, cases: list[dict]) -> list[dict]:
    """Every case's change on ``main``, skipping one whose text an earlier case already rewrote."""
    git(root, "checkout", "-q", "main")
    planted = []
    for case in cases:
        try:
            apply(root, case)
        except ValueError:
            continue
        planted.append(case)
    git(root, "add", "-A")
    git(root, "commit", "-q", "--amend", "--no-edit")  # a commit of their own would name the files in the history
    return planted


def imported(root: Path, case: dict) -> set[str]:
    """The changed file and every module of the repository it imports: what a tool that follows imports would send."""
    path = f"{SOURCE}/{case['file']}"
    source = read_files(str(root), case["name"], [path])[path]
    modules = set()
    package = path.removeprefix("src/").split("/")[:-1]
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            prefix = package[: len(package) - node.level + 1] if node.level else []
            module = ".".join(prefix + ([node.module] if node.module else []))
            modules |= {module} | {f"{module}.{alias.name}" for alias in node.names}
        elif isinstance(node, ast.Import):
            modules |= {alias.name for alias in node.names}
    stems = {f"src/{m.replace('.', '/')}" for m in modules if m.startswith("_pytest")}
    return {path} | {f"{stem}{end}" for stem in stems for end in (".py", "/__init__.py")}


def chunks(root: Path) -> list[set[str]]:
    """The code of ``main`` in path order, cut into pieces a short-context model could take."""
    texts = read_files(str(root), "main", [p for p in list_files(str(root), "main") if p != "AGENTS.md"])
    pieces, size = [set()], 0
    for path, text in texts.items():
        if pieces[-1] and size + len(text) // 4 > CHUNK_TOKENS:
            pieces.append(set())
            size = 0
        pieces[-1].add(path)
        size += len(text) // 4
    return pieces


def score(case: dict, findings: list[dict], cases: Sequence[dict] = ()) -> str:
    stale = case["expect"] == "doc_is_stale"  # the doc is wrong wherever the code quote comes from
    about = [
        f
        for f in findings
        if case["rule"] in f["rule"]["text"]
        and (stale or f["code"]["path"] == f"{SOURCE}/{case['file']}")
        and case.get("mark", "") in f["code"]["text"]
    ]
    if case["expect"] == "none":
        # On main two changes sit on neighbouring lines, so one quote can hold both: it is about the one that breaks
        # the rule, not about this compliant line.
        broken = [c["mark"] for c in cases if c["expect"] != "none" and c["rule"] == case["rule"] and "mark" in c]
        about = [f for f in about if not any(mark in f["code"]["text"] for mark in broken)]
        return "false alarm" if about else "ok"
    if not about:
        return "missed"
    return "right" if any(f["verdict"] == case["expect"] for f in about) else "wrong side"


def correct(outcome: str) -> bool:
    """Flagged where a mismatch was planted, silent where the change was fine. The side it named does not count."""
    return outcome not in ("missed", "false alarm")


def clock(text: str) -> datetime:
    """The next time the clock reads ``HH:MM``."""
    at = datetime.combine(datetime.now().date(), datetime.strptime(text, "%H:%M").time())
    return at if at > datetime.now() else at + timedelta(days=1)


def ask(saved: Path, root: Path, opts: argparse.Namespace, **request) -> dict:
    """The saved answer, or a new one, if it is not yet time to stop."""
    if not saved.exists():
        if opts.until and datetime.now() >= opts.until:
            raise SystemExit(f"stopped at {opts.until:%H:%M}; run again to continue")
        report = check(str(root), effort=opts.effort, **request)
        saved.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
        print(f"{saved.stem}: {report.usage.seconds:.0f}s", flush=True)
    return json.loads(saved.read_text(encoding="utf-8"))


def merged(parts: list[dict]) -> list[dict]:
    """The chunks' findings together, each disagreement once."""
    found = {
        (f["rule"]["path"], f["rule"]["line"], f["code"]["path"], f["code"]["line"]): f
        for part in parts
        for f in part["findings"]
    }
    return list(found.values())


def reviews(root: Path, cases: list[dict], opts: argparse.Namespace) -> None:
    def answer(job: tuple) -> dict:
        case, arm, number = job
        request = {"base": "main", "head": case["name"]}
        if arm == "changed":
            request["scope"] = "changed"
        elif arm == "imports":
            request["only"] = imported(root, case)
        return ask(opts.out / f"{case['name']}-{arm}-{number}.json", root, opts, **request)

    jobs = list(product(cases, opts.arms, range(1, opts.runs + 1)))
    with ThreadPoolExecutor(opts.jobs) as pool:
        reports = list(pool.map(answer, jobs))

    table: dict[tuple, list[str]] = {}
    for (case, arm, _), report in zip(jobs, reports, strict=True):
        table.setdefault((case["name"], arm), []).append(score(case, report["findings"], cases))
    print(f"\n{'case':28}" + "".join(f"{arm:30}" for arm in opts.arms))
    for case in cases:
        print(f"{case['name']:28}" + "".join(f"{', '.join(table[case['name'], arm]):30}" for arm in opts.arms))
    for arm in opts.arms:
        outcomes = [o for (_, a), found in table.items() if a == arm for o in found]
        cost = sum(r["cost_usd"] for job, r in zip(jobs, reports, strict=True) if job[1] == arm)
        good = sum(map(correct, outcomes))
        print(f"{arm}: {good}/{len(outcomes)} correct, ${cost:.2f}")


def audit(root: Path, cases: list[dict], opts: argparse.Namespace) -> None:
    planted = plant_all(root, cases)
    pieces = chunks(root)
    print(f"{len(planted)} changes planted on main; the chunked arm makes {len(pieces)} requests\n")
    results: dict[str, list[tuple[list[dict], float]]] = {"whole": [], "chunked": []}
    for number in range(1, opts.runs + 1):
        whole = ask(opts.out / f"audit-whole-{number}.json", root, opts)
        results["whole"].append((whole["findings"], whole["cost_usd"]))
        parts = [
            ask(opts.out / f"audit-chunk{n}-{number}.json", root, opts, only=piece) for n, piece in enumerate(pieces, 1)
        ]
        results["chunked"].append((merged(parts), sum(p["cost_usd"] for p in parts)))

    print(f"{'planted':28}{'whole':30}chunked")
    for case in planted:
        cells = [", ".join(score(case, found, planted) for found, _ in results[arm]) for arm in ("whole", "chunked")]
        print(f"{case['name']:28}{cells[0]:30}{cells[1]}")
    for arm, runs in results.items():
        good = sum(correct(score(case, found, planted)) for found, _ in runs for case in planted)
        findings = ", ".join(str(len(found)) for found, _ in runs)
        print(
            f"{arm}: {good}/{len(planted) * len(runs)} correct, findings per run: {findings}, "
            f"${sum(cost for _, cost in runs):.2f}"
        )


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument("--out", type=Path, default=Path("runs/eval"))
    args.add_argument("--runs", type=int, default=1)
    args.add_argument("--jobs", type=int, default=1, help="requests in flight at once")
    args.add_argument("--effort", default="high")
    args.add_argument("--until", type=clock, help="start no request after this time (HH:MM)")
    args.add_argument("--arms", nargs="+", choices=ARMS, default=list(ARMS))
    args.add_argument("--audit", action="store_true")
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
            for case in cases:
                sizes = [
                    build(str(root), "main", case["name"]).tokens,
                    build(str(root), "main", case["name"], only=imported(root, case)).tokens,
                    build(str(root), "main", case["name"], scope="changed").tokens,
                ]
                print(
                    f"{case['name']:28}" + "".join(f"{arm} ~{size:,}  " for arm, size in zip(ARMS, sizes, strict=True))
                )
            plant_all(root, cases)
            print(f"audit: whole ~{build(str(root)).tokens:,} tokens, {len(chunks(root))} chunks")
        elif opts.audit:
            audit(root, cases, opts)
        else:
            reviews(root, cases, opts)


if __name__ == "__main__":
    main()
