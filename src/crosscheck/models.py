"""The data every module passes around."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

VERDICTS = {
    "code_is_wrong": "The code breaks the rule",
    "doc_is_stale": "The doc is out of date",
    "unsure": "Unclear: a person should decide",
}
CLAIM_VERDICTS = VERDICTS | {
    "code_is_wrong": "The code does not do what is claimed",
    "doc_is_stale": "The claim is wrong",
}
USD_PER_M = {"input": 0.10, "cached": 0.01, "output": 0.50}  # SubQ list price for Savant


@dataclass(frozen=True)
class Quote:
    path: str
    text: str
    line: int = 0
    commit: str = ""
    date: str = ""


@dataclass(frozen=True)
class Finding:
    rule: Quote
    code: Quote
    verdict: str
    reason: str
    fix: str = ""

    @property
    def wrong_side(self) -> Quote | None:
        return {"code_is_wrong": self.code, "doc_is_stale": self.rule}.get(self.verdict)


@dataclass(frozen=True)
class Usage:
    prompt: int = 0
    cached: int = 0
    output: int = 0
    seconds: float = 0.0

    @property
    def cost_usd(self) -> float:
        fresh = self.prompt - self.cached
        total = fresh * USD_PER_M["input"] + self.cached * USD_PER_M["cached"] + self.output * USD_PER_M["output"]
        return total / 1_000_000


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    unverified: int = 0  # answers dropped because a quote was not found in git
    rules_changed: list[str] = field(default_factory=list)  # rule docs the change edits, not yet accepted
    usage: Usage = field(default_factory=Usage)
    not_read: list[str] = field(default_factory=list)  # changed files that could not be reviewed
    left_out: int = 0  # changed files left out on purpose
    claims: bool = False  # another repository's statements were checked, not this one's rules

    @property
    def passed(self) -> bool:
        """Anything found, unproven, unread or rewritten fails: a gate that cannot tell does not say yes."""
        return not (self.findings or self.unverified or self.not_read or self.rules_changed)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self) | {"cost_usd": round(self.usage.cost_usd, 4), "passed": self.passed}
