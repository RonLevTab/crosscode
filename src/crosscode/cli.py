"""``crosscode check``: exit 0 when code and rules agree, 1 when they don't, 2 when it could not check."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from crosscode import check, github
from crosscode.corpus import build
from crosscode.report import counted, markdown
from crosscode.savant import SavantError, load_env


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="crosscode", description="Your coding agent's rules against your code.")
    run = top.add_subparsers(dest="command", required=True).add_parser("check", help="check a repository or a change")
    run.add_argument("--repo", default=".", help="path to the git repository")
    run.add_argument("--base", help="review the change from this ref, instead of the whole repository")
    run.add_argument("--head", default="HEAD")
    run.add_argument("--scope", choices=["repo", "changed"], default="repo", help="changed: the evaluation baseline")
    run.add_argument("--effort", choices=["low", "high", "max"], default="high")
    run.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="PATTERN",
        help="leave out a folder or glob (from both repositories with --claims)",
    )
    run.add_argument("--claims", metavar="REPO", help="check what another repository (a website, docs) says about it")
    run.add_argument("--dry-run", action="store_true", help="show what would be sent, and send nothing")
    run.add_argument("--json", type=Path, help="also write the report as JSON")
    run.add_argument("--env-file", type=Path, help="read SUBQ_* settings from this file")
    run.add_argument("--github", action="store_true", help="in an Action: review the pull request")
    return top


def review_pull_request(args: argparse.Namespace) -> int:
    pr = github.current()
    if pr.unrelated_label and (verdict := github.last_verdict(pr)) is not None:
        return verdict
    if args.claims:
        raise ValueError("--claims checks whole repositories, not pull requests")
    report = check(args.repo, pr.base, pr.head, effort=args.effort, accept_rules=pr.accept_rules, exclude=args.exclude)
    body = markdown(report, columns=True)
    # Past the limit the check still runs, so a person can get it green; the fix loop is what stops.
    spent = not report.passed and github.failed_rounds(pr) >= github.MAX_ROUNDS
    if spent:
        body += f"\n**More than {github.MAX_ROUNDS} failed rounds. Agents stop here; a person should take it.**\n"
    print(body)
    github.post_review(pr, body, [] if spent else github.flags(args.repo, pr, report.findings))
    return 0 if report.passed else 1


def dry_run(args: argparse.Namespace) -> int:
    corpus = build(args.repo, args.base, args.head, scope=args.scope, exclude=args.exclude, claims=args.claims)
    kind = "claim file" if args.claims else "rule document"
    print(f"about {corpus.tokens:,} tokens would be sent; {counted(len(corpus.rules), kind)}:")
    print(*corpus.rules, sep="\n")
    return 0


def check_locally(args: argparse.Namespace) -> int:
    if args.dry_run:
        return dry_run(args)
    report = check(
        args.repo,
        args.base,
        args.head,
        scope=args.scope,
        effort=args.effort,
        exclude=args.exclude,
        claims=args.claims,
    )
    print(markdown(report))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    return 0 if report.passed else 1


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to a code page
    try:
        if args.env_file:
            load_env(args.env_file)
        return review_pull_request(args) if args.github else check_locally(args)
    except subprocess.CalledProcessError as error:
        print(f"crosscode: {error.stderr.decode(errors='replace').strip()}", file=sys.stderr)
    except (SavantError, ValueError, OSError) as error:
        print(f"crosscode: {error}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
