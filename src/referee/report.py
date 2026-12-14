"""One renderer: the terminal and the pull request review read the same markdown.

Model and repository text is untrusted: quotes go in code blocks, and prose cannot mention people or forge markers.
"""

from __future__ import annotations

import re

from referee.models import VERDICTS, Finding, Quote, Report

MARKER = "<!-- referee -->"
FAILED_MARKER = "<!-- referee:failed -->"


def prose(text: str) -> str:
    return text.replace("@", "@​").replace("<", "&lt;").replace("\n", " ")


def fence(text: str) -> str:
    ticks = "`" * max(3, 1 + max((len(run) for run in re.findall(r"`+", text)), default=0))
    return f"{ticks}\n{text}\n{ticks}"


def _cite(label: str, quote: Quote) -> list[str]:
    return [f"{label}: `{quote.path}` line {quote.line}, commit {quote.commit} ({quote.date})", fence(quote.text)]


def _finding(number: int, finding: Finding) -> list[str]:
    out = [f"### {number}. {VERDICTS[finding.verdict]}", prose(finding.reason)]
    out += _cite("Rule", finding.rule) + _cite("Code", finding.code)
    if finding.fix and finding.wrong_side:
        out += [f"Suggested fix in `{finding.wrong_side.path}`:", fence(finding.fix)]
    return out


def markdown(report: Report) -> str:
    out = [MARKER] + ([] if report.passed else [FAILED_MARKER])
    out.append(f"## Referee: {'passed' if report.passed else 'failed'}")
    if report.rules_changed:
        names = ", ".join(f"`{path}`" for path in report.rules_changed)
        out.append(
            f"**This change edits the rules ({names}).** It was judged against the rules as they were. "
            "A person accepts the new rules by adding the `rules-ok` label."
        )
    if not report.findings:
        out.append("The code and the written rules agree.")
    for number, finding in enumerate(report.findings, 1):
        out += _finding(number, finding)
    usage = report.usage
    dropped = f", {report.unverified} unproven answers dropped" if report.unverified else ""
    out.append(
        f"<sub>{usage.prompt:,} tokens read in one request ({usage.cached:,} cached), "
        f"${usage.cost_usd:.3f}, {usage.seconds:.0f}s{dropped}. "
        "Written by an AI (SubQ Savant): check it before acting.</sub>"
    )
    return "\n\n".join(out) + "\n"
