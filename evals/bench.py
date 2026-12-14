"""Crosscheck on popular open-source projects: each read whole in one request, and again cut into 128K pieces.

Fixed before the first run:
- Projects: GitHub's most-starred Python, TypeScript, Go and Rust repositories pushed since 1 October 2026, in order of
  stars, keeping the first 50 that are MIT, Apache or BSD licensed, have an AGENTS.md, CLAUDE.md or similar, and are
  150K to 600K tokens.
- Both ways use the same model, effort and rules; the pieces each get every rule document.
- Counting: one stale document line is one disagreement however many files show it; a rule broken in two files is two.
- Order: every project whole first, then every project in pieces, so a run cut short still covers all of them whole.
  The two ways are compared on the projects both finished. Requests over about 450K tokens go last.
- Checking: up to 4 disagreements per project and way, picked with seed 0, go to a second AI that is not told which way
  found them. It also says whether the side named (code or document) is the right one to fix, and what was wrong;
  what was wrong is reported for the whole read, the one the tool uses.

Steps: ``pick``, ``run``, ``review`` (writes what the checker reads), ``score``. Project names stay in ``runs/``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import subprocess
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from crosscheck import check
from crosscheck.corpus import is_rule, is_skipped, list_files, read_files
from crosscheck.github import gh
from crosscheck.savant import SavantError, load_env

OUT = Path("runs/bench")
WANTED, LOW, HIGH, PIECE_TOKENS, PER_WAY = 50, 150_000, 600_000, 128_000, 4
LARGE = 450_000
LICENCES = {"MIT", "Apache-2.0", "BSD-3-Clause", "BSD-2-Clause"}
AGENT_FILES = {"agents.md", "claude.md", "gemini.md", "copilot-instructions.md"}
WAYS = ("whole", "pieces")
KINDS = {
    "gone": "Names a file, command or function that isn't there",
    "changed": "Describes how the code used to work",
    "broken": "The code breaks a stated rule",
    "numbers": "Counts, versions or limits are out of date",
    "other": "Something else",
}


def api(path: str) -> dict | None:
    for _ in range(4):
        try:
            return json.loads(gh(path))
        except subprocess.CalledProcessError as error:
            if b"rate limit" not in error.stderr.lower():
                return None
        time.sleep(65)
    return None


def qualify(name: str, repo: dict) -> dict | None:
    if (repo.get("license") or {}).get("spdx_id") not in LICENCES or repo["size"] > 400_000:
        return None
    tree = api(f"repos/{name}/git/trees/{repo['default_branch']}?recursive=1")
    if not tree or tree.get("truncated"):
        return None
    kept = [
        (t["path"], t.get("size", 0))
        for t in tree["tree"]
        if t["type"] == "blob" and t["mode"].startswith("100") and not is_skipped(t["path"]) and t["size"] <= 400_000
    ]
    rules = [path for path, _ in kept if is_rule(path)]
    tokens = sum(size for _, size in kept) // 4
    if not any(path.rsplit("/", 1)[-1].lower() in AGENT_FILES for path in rules) or not LOW <= tokens <= HIGH:
        return None
    head = api(f"repos/{name}/commits/{repo['default_branch']}")
    return {
        "name": name,
        "commit": head["sha"],
        "licence": repo["license"]["spdx_id"],
        "stars": repo["stargazers_count"],
        "tokens": tokens,
    }


def pick() -> None:
    repos: dict[str, dict] = {}
    for language in ("Python", "TypeScript", "Go", "Rust"):
        for page in range(1, 7):
            query = f"language:{language}+stars:>2000+pushed:>2026-10-01+archived:false"
            found = api(f"search/repositories?q={query}&sort=stars&per_page=100&page={page}") or {}
            repos |= {repo["full_name"]: repo for repo in found.get("items", [])}
            time.sleep(2)
    picked: list[dict] = []
    for name, repo in sorted(repos.items(), key=lambda item: -item[1]["stargazers_count"]):
        if entry := qualify(name, repo):
            picked.append(entry)
            print(f"{len(picked):>2}. {name} | ~{entry['tokens']:,} tokens", flush=True)
            (OUT / "repos.json").write_text(json.dumps(picked, indent=1), encoding="utf-8")
        if len(picked) == WANTED:
            break


def projects() -> list[dict]:
    return json.loads((OUT / "repos.json").read_text(encoding="utf-8"))


def clone(entry: dict, folder: Path) -> str:
    """The pinned commit and the history the request quotes. Nothing is checked out: Crosscheck reads git objects."""
    if not (folder / "HEAD-ready").exists():
        url = f"https://github.com/{entry['name']}.git"
        for command in (
            ["init", "-q", str(folder)],
            ["-C", str(folder), "fetch", "-q", "--depth", "200", url, entry["commit"]],
            ["-C", str(folder), "update-ref", "HEAD", entry["commit"]],
        ):
            subprocess.run(["git", *command], check=True, capture_output=True)
        (folder / "HEAD-ready").write_text("", encoding="utf-8")
    return str(folder)


def pieces(root: str) -> list[set[str]]:
    """The code in path order, cut where a 128K-token window would end."""
    texts = read_files(root, "HEAD", [p for p in list_files(root, "HEAD") if not is_rule(p)])
    cut, size = [set()], 0
    for path, text in texts.items():
        if cut[-1] and size + len(text) // 4 > PIECE_TOKENS:
            cut.append(set())
            size = 0
        cut[-1].add(path)
        size += len(text) // 4
    return cut


def spent() -> float:
    return sum(json.loads(p.read_text(encoding="utf-8"))["cost_usd"] for p in OUT.glob("answers/*.json"))


def ask(saved: Path, root: str, budget: float, only: set[str] | None = None) -> None:
    if saved.exists():
        return
    if spent() >= budget:
        raise SystemExit(f"stopped: the benchmark has spent ${spent():.2f} of its ${budget:.2f}")
    report = check(root, only=only)
    part = saved.with_suffix(".part")  # renamed when whole: another worker adds up the saved costs
    part.write_text(json.dumps(report.to_dict()), encoding="utf-8")
    part.replace(saved)
    print(f"{saved.stem}: {report.usage.prompt:,} tokens, {len(report.findings)} found, {report.usage.seconds:.0f}s")


def run(work: Path, budget: float, jobs: int) -> None:
    (OUT / "answers").mkdir(parents=True, exist_ok=True)
    order = sorted(enumerate(projects(), 1), key=lambda item: item[1]["tokens"] > LARGE)

    def one(way: str, number: int, entry: dict) -> None:
        whole = OUT / f"answers/{number:02}-whole.json"
        if way == "pieces" and not whole.exists():
            return
        try:
            root = clone(entry, work / f"{number:02}")
            if way == "whole":
                ask(whole, root, budget)
            else:
                parts = pieces(root)
                for piece, only in enumerate(parts, 1):
                    ask(OUT / f"answers/{number:02}-pieces{piece:02}.json", root, budget, only)
                (OUT / f"answers/{number:02}.done").write_text(str(len(parts)), encoding="utf-8")
        except (SavantError, ValueError, subprocess.CalledProcessError) as error:
            print(f"{number:02}: skipped {way}, {type(error).__name__}: {str(error)[:200]}")
        print(f"spent so far: ${spent():.2f}", flush=True)

    with ThreadPoolExecutor(jobs) as pool:
        for way in WAYS:  # every project whole before any in pieces
            list(pool.map(lambda item, way=way: one(way, *item), order))


def key(finding: dict) -> tuple:
    where = (finding["rule"]["path"], finding["rule"]["line"])
    if finding["verdict"] == "doc_is_stale":
        return where
    return (*where, finding["code"]["path"], finding["code"]["line"])


def compared(number: int) -> bool:
    return (OUT / f"answers/{number:02}.done").exists()


def found(number: int) -> dict[str, dict[tuple, dict]]:
    """One project's disagreements, for each way that finished it."""
    files = {"whole": ["whole"]}
    if compared(number):
        count = int((OUT / f"answers/{number:02}.done").read_text(encoding="utf-8"))
        files["pieces"] = [f"pieces{n:02}" for n in range(1, count + 1)]
    out: dict[str, dict[tuple, dict]] = {way: {} for way in files}
    for way, names in files.items():
        for name in names:
            report = json.loads((OUT / f"answers/{number:02}-{name}.json").read_text(encoding="utf-8"))
            for finding in report["findings"]:
                out[way].setdefault(key(finding), finding)
    return out


def finished() -> list[int]:
    """The projects read whole."""
    return sorted(int(path.stem.split("-")[0]) for path in OUT.glob("answers/*-whole.json"))


def sample(number: int) -> dict[str, list[tuple]]:
    picker = random.Random(f"0-{number}")
    return {way: picker.sample(sorted(all_), min(PER_WAY, len(all_))) for way, all_ in found(number).items()}


def identity(finding: dict) -> str:
    """The same two places and verdict get one id. Other evidence for a shared disagreement is judged on its own."""
    rule, code = finding["rule"], finding["code"]
    seen = (rule["path"], rule["line"], code["path"], code["line"], finding["verdict"])
    return hashlib.sha256(repr(seen).encode()).hexdigest()[:10]


def verdicts(number: int) -> dict[str, dict]:
    """What the checker said so far: ``runs/bench/verdicts/NN*.json``, ``{id: {"verdict": ..., "kind": ...}}``."""
    paths = sorted(OUT.glob(f"verdicts/{number:02}*.json"))
    return {i: v for path in paths for i, v in json.loads(path.read_text(encoding="utf-8")).items()}


def review() -> None:
    """One file per project for the checker: the unjudged sampled disagreements, merged, shuffled, unlabelled."""
    (OUT / "review").mkdir(parents=True, exist_ok=True)
    total = 0
    for number in finished():
        everything, chosen, judged = found(number), sample(number), verdicts(number)
        merged = {identity(everything[way][k]): everything[way][k] for way in chosen for k in chosen[way]}
        items = [
            {"id": i, **{name: f[name] for name in ("rule", "code", "verdict", "reason")}}
            for i, f in merged.items()
            if i not in judged
        ]
        random.Random(number).shuffle(items)
        (OUT / f"review/{number:02}.json").write_text(json.dumps(items, indent=1), encoding="utf-8")
        total += len(items)
    print(f"{total} disagreements to check, from {len(finished())} projects")


def counts(numbers: list[int], way: str) -> dict[str, int]:
    """What one way reported in these projects, how much was checked, how much is real, and of that how much named
    the right side to fix."""
    total = {"reported": 0, "checked": 0, "real": 0, "side_right": 0}
    for number in numbers:
        everything, chosen, judged = found(number)[way], sample(number)[way], verdicts(number)
        said = [judged[identity(everything[k])] for k in chosen]
        real = [v for v in said if v["verdict"] == "REAL"]
        total["reported"] += len(everything)
        total["checked"] += len(said)
        total["real"] += len(real)
        total["side_right"] += sum(v.get("side") == "right" for v in real)
    return total


def kinds(numbers: list[int]) -> dict[str, int]:
    """What sort of thing was wrong, for what the whole read reported and the checker confirmed."""
    total: Counter[str] = Counter()
    for number in numbers:
        everything, chosen, judged = found(number)["whole"], sample(number)["whole"], verdicts(number)
        said = [judged[identity(everything[k])] for k in chosen]
        total.update(v["kind"] for v in said if v["verdict"] == "REAL")
    return dict(total.most_common())


def all_judged(number: int) -> bool:
    everything, judged = found(number), verdicts(number)
    return all(identity(everything[way][k]) in judged for way, keys in sample(number).items() for k in keys)


def score() -> None:
    read = finished()
    both = [number for number in read if compared(number) and all_judged(number)]  # compare only what was checked
    result = {
        "whole": {"projects": len(read), **counts(read, "whole")},
        "kinds": kinds(read),
        "compared": {"projects": len(both), **{way: counts(both, way) for way in WAYS}},
        "cost_usd": round(spent(), 2),
    }
    print(json.dumps(result, indent=2))
    Path("evals/results/bench.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument("step", choices=["pick", "run", "review", "score"])
    args.add_argument("--work", type=Path, help="run: where to clone the projects")
    args.add_argument("--budget", type=float, default=6.0, help="run: stop before spending more than this (USD)")
    args.add_argument("--jobs", type=int, default=1, help="run: projects asked about at the same time")
    args.add_argument("--env-file", type=Path)
    args.add_argument("--out", type=Path, default=OUT, help="where the list and answers live")
    opts = args.parse_args()
    if opts.step == "run" and not opts.work:
        args.error("run needs --work, a folder to clone into")
    globals()["OUT"] = opts.out
    OUT.mkdir(parents=True, exist_ok=True)
    if opts.env_file:
        load_env(opts.env_file)
    if opts.step == "run":
        run(opts.work, opts.budget, opts.jobs)
    else:
        {"pick": pick, "review": review, "score": score}[opts.step]()


if __name__ == "__main__":
    main()
