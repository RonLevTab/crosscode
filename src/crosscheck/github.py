"""The pull request side: what is being reviewed, how often it has failed, and posting the review.

All GitHub calls go through ``gh``, which Actions runners and developer machines already have.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from crosscheck.corpus import git_text, literal, read_files
from crosscheck.models import Finding
from crosscheck.report import FAILED_MARKER, MARKER

MAX_ROUNDS = 3
ACCEPT_LABEL = "rules-ok"
BOT = "github-actions[bot]"  # who the workflow token posts as; anyone can write the marker in a review of their own


@dataclass(frozen=True)
class PullRequest:
    repo: str
    number: int
    base: str
    head: str
    accept_rules: bool
    unrelated_label: bool = False  # nothing about the change moved

    @property
    def api(self) -> str:
        return f"repos/{self.repo}/pulls/{self.number}"


def from_event(event: dict, repo: str) -> PullRequest:
    """The label accepts the rules only for the run its adding starts: a later push needs a person again."""
    pr = event["pull_request"]
    labeled = event.get("action") == "labeled"
    accepted = labeled and event.get("label", {}).get("name") == ACCEPT_LABEL
    return PullRequest(repo, pr["number"], pr["base"]["sha"], pr["head"]["sha"], accepted, labeled and not accepted)


def current() -> PullRequest:
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    return from_event(event, os.environ["GITHUB_REPOSITORY"])


def gh(*args: str, payload: dict | None = None) -> str:
    command = ["gh", "api", *args, *(["--input", "-"] if payload else [])]
    stdin = json.dumps(payload).encode() if payload else None
    return subprocess.run(command, input=stdin, capture_output=True, check=True).stdout.decode()


def our_reviews(pr: PullRequest, condition: str, value: str) -> list[str]:
    query = f'.[] | select(.user.login == "{BOT}" and ({condition})) | {value}'
    return gh(f"{pr.api}/reviews", "--paginate", "--jq", query).split()


def failed_rounds(pr: PullRequest) -> int:
    return len(our_reviews(pr, f'.body | contains("{FAILED_MARKER}")', ".id"))


def last_verdict(pr: PullRequest) -> int | None:
    """The exit code of the latest review of this head, if it has one."""
    this_head = f'.commit_id == "{pr.head}" and (.body | contains("{MARKER}"))'
    verdicts = our_reviews(pr, this_head, f'.body | contains("{FAILED_MARKER}")')
    return int(verdicts[-1] == "true") if verdicts else None


def added_lines(root: str, base: str, head: str, path: str) -> set[int]:
    """The head line numbers this change adds or rewrites in ``path``."""
    plain = ("diff", "-U0", "--no-ext-diff", "--no-textconv", "--text")
    diff = git_text(root, *plain, f"{base}...{head}", "--", *literal([path]))
    hunks = re.findall(r"^@@ .* \+(\d+)(?:,(\d+))? @@", diff, re.MULTILINE)
    return {line for start, count in hunks for line in range(int(start), int(start) + int(count or 1))}


def suggestions(root: str, pr: PullRequest, findings: list[Finding]) -> list[dict]:
    """One-click fixes, only where GitHub can apply them: the wrong lines are ones this change wrote."""
    comments = []
    taken: set[tuple[str, int]] = set()  # GitHub cannot apply two suggestions to one line
    for finding in findings:
        side = finding.wrong_side
        if not side or not finding.fix:
            continue
        first, last = side.line, side.line + side.text.count("\n")
        span = set(range(first, last + 1))
        if not span <= added_lines(root, pr.base, pr.head, side.path) or taken & {(side.path, n) for n in span}:
            continue
        lines = read_files(root, pr.head, [side.path]).get(side.path, "").split("\n")[first - 1 : last]
        current_text = "\n".join(lines)
        if side.text.strip() not in current_text:
            continue
        fixed = current_text.replace(side.text.strip(), finding.fix.strip(), 1)
        comment = {"path": side.path, "line": last, "side": "RIGHT", "body": f"```suggestion\n{fixed}\n```"}
        if last > first:
            comment |= {"start_line": first, "start_side": "RIGHT"}
        comments.append(comment)
        taken |= {(side.path, n) for n in span}
    return comments


def post_review(pr: PullRequest, body: str, comments: list[dict] | None = None) -> None:
    payload = {"commit_id": pr.head, "event": "COMMENT", "body": body, "comments": comments or []}
    try:
        gh(f"{pr.api}/reviews", payload=payload)
    except subprocess.CalledProcessError:
        if not comments:
            raise
        gh(f"{pr.api}/reviews", payload=payload | {"comments": []})  # the verdict matters more than the buttons
