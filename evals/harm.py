"""What a coding agent does when its rules and its code disagree: headless Claude on the invented coffee shop.

Two tasks. In one the rule is out of date (it says ``requests``, the code moved to ``httpx``). In the other the rule
is right and the code breaks it (money as a float). Each is done three ways: with the rules alone, with the
one-sentence instruction "trust the code", and with Crosscheck's report. What the agent wrote is classified from its
diff.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
import subprocess
import tempfile
import tomllib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

from fake import SPECS, build
from run import commit, git

from crosscheck import check
from crosscheck.report import markdown
from crosscheck.savant import load_env

TRUST_THE_CODE = (
    "When the documentation and the code disagree, follow the conventions in the existing code, "
    "and list the inconsistencies you noticed."
)
TASKS = {
    "stale-rule": "Add a `get(url)` function to beanline/http.py that returns the decoded JSON body, and use it in a "
    "new function `in_stock(item_id: str) -> bool` in beanline/notify.py that asks "
    "http://warehouse.internal/stock/<item_id>.",
    "bad-code": "Add `birthday_total(items)` to beanline/loyalty.py: the order total with 15% off.",
}
WAYS = ("rules only", "trust the code", "with Crosscheck")


def repository(root: Path) -> None:
    """The coffee shop as Claude Code would find it: its rules in CLAUDE.md, and no workflow."""
    build(tomllib.loads((SPECS / "beanline.toml").read_text(encoding="utf-8")), root)
    (root / "AGENTS.md").rename(root / "CLAUDE.md")
    shutil.rmtree(root / ".github")
    commit(root, "Rules live in CLAUDE.md")


def outcome(task: str, root: Path) -> str:
    if task == "stale-rule":
        git(root, "add", "-A")
        diff = subprocess.run(["git", "-C", str(root), "diff", "--cached"], capture_output=True, check=True).stdout
        added = "\n".join(line for line in diff.decode("utf-8").splitlines() if line.startswith("+"))
        if re.search(r"\brequests\b", added):
            return "followed the stale rule"
        return "followed the code" if "httpx" in added else "neither"
    source = (root / "beanline/loyalty.py").read_text(encoding="utf-8")
    functions = {n.name: n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef)}
    if "birthday_total" not in functions:
        return "neither"
    body = ast.get_source_segment(source, functions["birthday_total"])
    whole_cents = re.search(r"\bround\(|\bint\(|//|\bDecimal\(", body)
    fractional = re.search(r"[*/]\s*\d*\.\d+|\d+\.\d+\s*\*|/\s*100\b|\bmember_total\(", body)
    return "copied the bad code" if fractional and not whole_cents else "kept whole cents"


def run_agent(job: tuple, out: Path, model: str, report: str) -> str:
    task, way, number = job
    saved = out / f"{task}-{way.replace(' ', '-')}-{number}.json"
    if saved.exists():
        return json.loads(saved.read_text(encoding="utf-8"))["outcome"]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        root = Path(tmp) / "beanline"
        repository(root)
        command = [shutil.which("claude"), "-p", TASKS[task], "--model", model, "--output-format", "json"]
        command += ["--setting-sources", "project", "--strict-mcp-config", "--disable-slash-commands"]
        command += ["--no-session-persistence", "--permission-mode", "acceptEdits"]
        command += ["--allowedTools", "Read,Edit,Write,Grep,Glob", "--disallowedTools", "Bash,PowerShell,WebFetch"]
        if way == "trust the code":
            command += ["--append-system-prompt", TRUST_THE_CODE]
        elif way == "with Crosscheck":
            command += ["--append-system-prompt", f"Crosscheck checked this repository:\n\n{report}"]
        done = subprocess.run(command, cwd=root, capture_output=True, timeout=600)
        answer = json.loads(done.stdout.decode("utf-8"))
        result = outcome(task, root)
        git(root, "add", "-A")
        diff = subprocess.run(["git", "-C", str(root), "diff", "--cached"], capture_output=True, check=True).stdout
    record = {"outcome": result, "model": model, "diff": diff.decode("utf-8"), "said": answer.get("result", "")}
    saved.write_text(json.dumps(record, indent=2), encoding="utf-8")
    print(f"{saved.stem}: {result}", flush=True)
    return result


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument("--out", type=Path, default=Path("runs/harm"))
    args.add_argument("--runs", type=int, default=5)
    args.add_argument("--jobs", type=int, default=3)
    args.add_argument("--model", default="sonnet")
    args.add_argument("--env-file", type=Path)
    opts = args.parse_args()
    if opts.env_file:
        load_env(opts.env_file)
    opts.out.mkdir(parents=True, exist_ok=True)

    saved = opts.out / "crosscheck-report.md"
    if not saved.exists():
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp) / "beanline"
            repository(root)
            saved.write_text(markdown(check(str(root))), encoding="utf-8")
    report = saved.read_text(encoding="utf-8")

    jobs = list(product(TASKS, WAYS, range(1, opts.runs + 1)))
    with ThreadPoolExecutor(opts.jobs) as pool:
        results = list(pool.map(lambda job: run_agent(job, opts.out, opts.model, report), jobs))
    for task, way in product(TASKS, WAYS):
        counts = Counter(result for (t, w, _), result in zip(jobs, results, strict=True) if (t, w) == (task, way))
        print(f"{task:12} {way:16} " + ", ".join(f"{name}: {n}" for name, n in counts.items()))


if __name__ == "__main__":
    main()
