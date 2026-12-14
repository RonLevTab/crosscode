"""Referee: your coding agent's rules against your code.

``check`` is the whole pipeline; the command line, the Action and the evaluation all call it.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence

from referee import savant
from referee.corpus import build
from referee.judge import Client, judge
from referee.models import Report
from referee.verify import verify

__all__ = ["check"]


def check(
    root: str,
    base: str | None = None,
    head: str = "HEAD",
    *,
    scope: str = "repo",
    effort: str = "high",
    accept_rules: bool = False,
    exclude: Sequence[str] = (),
    only: Collection[str] | None = None,
    client: Client = savant.complete,
) -> Report:
    corpus = build(root, base, head, scope=scope, accept_rules=accept_rules, exclude=exclude, only=only)
    raw, usage = judge(corpus, effort=effort, client=client)
    findings, unverified = verify(corpus, raw)
    return Report(findings, unverified, corpus.rules_changed, usage)
