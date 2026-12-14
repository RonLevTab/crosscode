"""Crosscheck: your coding agent's rules against your code.

``check`` is the whole pipeline; the command line, the Action and the evaluation all call it.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence

from crosscheck import savant
from crosscheck.corpus import build
from crosscheck.judge import Client, judge
from crosscheck.models import Report, Usage
from crosscheck.verify import verify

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
    claims: str | None = None,
    client: Client = savant.complete,
) -> Report:
    corpus = build(root, base, head, scope=scope, accept_rules=accept_rules, exclude=exclude, only=only, claims=claims)
    if base and not corpus.change:  # nothing readable changed: nothing to ask
        raw, usage = [], Usage()
    else:
        raw, usage = judge(corpus, effort=effort, client=client)
    findings, unverified = verify(corpus, raw)
    return Report(
        findings, unverified, corpus.rules_changed, usage, corpus.not_read, corpus.left_out, claims=bool(claims)
    )
