"""The audit of ``run.py --audit`` in a repository of about 2.6 million tokens.

SubQ counted 2,641,550 tokens for the whole repository; the estimate from file sizes that ``--dry`` prints is lower.
The same planted changes sit in pytest's source (345K tokens), but the repository also holds other real Python packages
(the ones installed here: pydantic, pygments, anyio and others) under ``packages/``, code the rules do not concern.
Nothing says where to look. Three ways to read it, each checked against all the rules:

* whole: one request holding the whole repository;
* chunked: the code cut into pieces of 128K tokens, one request each;
* retrieval: for each rule, the files that best match its words (BM25), up to 100K tokens, one request each.

Answers are saved, so a finished run is scored again without calling the API.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import sysconfig
import tempfile
import tomllib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import _pytest
from run import SOURCE, SUITE, chunks, commit, correct, merged, new_repo, plant_all, score

from crosscode import check
from crosscode.corpus import build, list_files, read_files
from crosscode.savant import load_env

PACKAGES = ("pydantic", "anyio", "packaging", "httpx2", "httpcore2", "h11", "pluggy", "pygments")
RETRIEVED_TOKENS = 100_000
ARMS = ("whole", "chunked", "retrieval")


def build_repo(root: Path, cases: list[dict]) -> list[dict]:
    """pytest, its rules and other packages in one commit, with every case's change on top of it."""
    shutil.copytree(Path(_pytest.__file__).parent, root / SOURCE, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(SUITE / "extra", root / SOURCE, dirs_exist_ok=True)
    shutil.copy(SUITE / "rules.md", root / "AGENTS.md")
    site = Path(sysconfig.get_paths()["purelib"])

    def only_python(folder: str, names: list[str]) -> set[str]:
        return {n for n in names if not n.endswith(".py") and not (Path(folder) / n).is_dir()}

    for package in PACKAGES:
        shutil.copytree(site / package, root / "packages" / package, ignore=only_python)
    new_repo(root)
    commit(root, "Import pytest, other packages and the rules")
    return plant_all(root, cases)


def words(text: str) -> list[str]:
    return re.findall(r"[a-z_][a-z0-9_]+", text.lower())


def rank(texts: dict[str, str], query: str) -> list[str]:
    """The paths, best match first: BM25 over whole files, the way a plain keyword retriever would rank them."""
    counts = {path: Counter(words(path + " " + text)) for path, text in texts.items()}
    length = {path: sum(c.values()) for path, c in counts.items()}
    average = sum(length.values()) / len(length)
    holding = Counter(word for c in counts.values() for word in c)
    n = len(texts)

    def bm25(path: str) -> float:
        total = 0.0
        for word in set(words(query)):
            tf = counts[path].get(word, 0)
            if tf:
                idf = math.log(1 + (n - holding[word] + 0.5) / (holding[word] + 0.5))
                total += idf * tf * 2.5 / (tf + 1.5 * (0.25 + 0.75 * length[path] / average))
        return total

    return sorted(texts, key=bm25, reverse=True)


def retrieved(rule: str, texts: dict[str, str]) -> set[str]:
    picked, size = set(), 0
    for path in rank(texts, rule):
        tokens = len(texts[path]) // 4
        if size + tokens > RETRIEVED_TOKENS:
            continue
        picked.add(path)
        size += tokens
    return picked


def rules_of(root: Path) -> list[str]:
    return [line[2:] for line in (root / "AGENTS.md").read_text(encoding="utf-8").splitlines() if line.startswith("- ")]


def ask(saved: Path, root: Path, effort: str, **request) -> dict:
    """The saved answer, or a new one."""
    if not saved.exists():
        report = check(str(root), effort=effort, **request)
        saved.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
        print(f"{saved.stem}: {report.usage.seconds:.0f}s, {report.usage.prompt:,} prompt tokens", flush=True)
    return json.loads(saved.read_text(encoding="utf-8"))


def table(planted: list[dict], results: dict[str, list[tuple[list[dict], float]]]) -> None:
    arms = [arm for arm, runs in results.items() if runs]
    print(f"\n{'planted':28}" + "".join(f"{arm:24}" for arm in arms))
    for case in planted:
        cells = [", ".join(score(case, found, planted) for found, _ in results[arm]) for arm in arms]
        print(f"{case['name']:28}" + "".join(f"{cell:24}" for cell in cells))
    for arm in arms:
        runs = results[arm]
        good = sum(correct(score(case, found, planted)) for found, _ in runs for case in planted)
        findings = ", ".join(str(len(found)) for found, _ in runs)
        cost = sum(c for _, c in runs)
        print(f"{arm}: {good}/{len(planted) * len(runs)} correct, findings per run: {findings}, ${cost:.2f}")


def score_saved(opts: argparse.Namespace, cases: list[dict]) -> None:
    """Score the answers already saved, calling nothing. A run of an arm counts only when all its requests are saved."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        shutil.copytree(Path(_pytest.__file__).parent, root / SOURCE, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(SUITE / "extra", root / SOURCE, dirs_exist_ok=True)
        shutil.copy(SUITE / "rules.md", root / "AGENTS.md")
        new_repo(root)
        commit(root, "Import pytest and the rules")
        planted = plant_all(root, cases)  # which cases apply does not depend on the other packages
    expected = {"whole": 1, "chunked": opts.pieces, "retrieval": opts.retrievals}
    prefix = {"whole": "whole", "chunked": "chunk", "retrieval": "retrieval"}
    results: dict[str, list[tuple[list[dict], float]]] = {arm: [] for arm in opts.arms}
    for arm in opts.arms:
        for number in range(1, opts.runs + 1):
            names = [
                f"{prefix[arm]}{n}-{number}.json" if arm != "whole" else f"whole-{number}.json"
                for n in range(1, expected[arm] + 1)
            ]
            saved = [opts.out / name for name in names if (opts.out / name).exists()]
            if len(saved) < expected[arm]:
                print(f"{arm} run {number}: {len(saved)} of {expected[arm]} requests saved, not scored")
                continue
            parts = [json.loads(path.read_text(encoding="utf-8")) for path in saved]
            found = parts[0]["findings"] if arm == "whole" else merged(parts)
            results[arm].append((found, sum(p["cost_usd"] for p in parts)))
    table(planted, results)


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument("--out", type=Path, default=Path("evals/results/scale"))
    args.add_argument("--runs", type=int, default=2)
    args.add_argument("--jobs", type=int, default=4, help="chunk and retrieval requests in flight at once")
    args.add_argument("--effort", default="high")
    args.add_argument("--arms", nargs="+", choices=ARMS, default=list(ARMS))
    args.add_argument("--env-file", type=Path)
    args.add_argument("--dry", action="store_true", help="build the repository and print its sizes, calling nothing")
    args.add_argument("--score-only", action="store_true", help="score the saved answers, calling nothing")
    args.add_argument("--pieces", type=int, default=21, help="requests per run in the chunked arm (see --dry)")
    args.add_argument("--retrievals", type=int, default=9, help="requests per run in the retrieval arm")
    opts = args.parse_args()
    if opts.env_file:
        load_env(opts.env_file)
    cases = tomllib.loads((SUITE / "cases.toml").read_text(encoding="utf-8"))["case"]
    opts.out.mkdir(parents=True, exist_ok=True)
    if opts.score_only:
        score_saved(opts, cases)
        return

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        planted = build_repo(root, cases)
        pieces = chunks(root)
        paths = [p for p in list_files(str(root), "main") if p != "AGENTS.md"]
        texts = read_files(str(root), "main", paths)
        rules = rules_of(root)
        sets = [retrieved(rule, texts) for rule in rules]
        whole = build(str(root)).tokens
        print(
            f"{len(planted)} changes planted; whole ~{whole:,} tokens in {len(paths)} files; {len(pieces)} chunks; "
            f"{len(rules)} retrieval requests"
        )
        for case in planted:
            file = f"{SOURCE}/{case['file']}"
            hit = [i + 1 for i, found in enumerate(sets) if file in found]
            print(f"  {case['name']:28} file in retrieved set of rule(s): {hit or 'none'}")
        if opts.dry:
            return

        results: dict[str, list[tuple[list[dict], float]]] = {arm: [] for arm in opts.arms}
        with ThreadPoolExecutor(1) as slow, ThreadPoolExecutor(opts.jobs) as pool:
            jobs: dict[tuple[str, int], list] = {}
            for number in range(1, opts.runs + 1):
                if "whole" in opts.arms:
                    jobs["whole", number] = [slow.submit(ask, opts.out / f"whole-{number}.json", root, opts.effort)]
                if "chunked" in opts.arms:
                    jobs["chunked", number] = [
                        pool.submit(ask, opts.out / f"chunk{n}-{number}.json", root, opts.effort, only=piece)
                        for n, piece in enumerate(pieces, 1)
                    ]
                if "retrieval" in opts.arms:
                    jobs["retrieval", number] = [
                        pool.submit(ask, opts.out / f"retrieval{n}-{number}.json", root, opts.effort, only=found)
                        for n, found in enumerate(sets, 1)
                    ]
            for (arm, _), futures in jobs.items():
                parts = [f.result() for f in futures]
                found = parts[0]["findings"] if arm == "whole" else merged(parts)
                results[arm].append((found, sum(p["cost_usd"] for p in parts)))

        table(planted, results)


if __name__ == "__main__":
    main()
