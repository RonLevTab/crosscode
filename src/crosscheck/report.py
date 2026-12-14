"""One renderer: the terminal and the pull request review read the same markdown.

Model and repository text is untrusted: quotes go in code blocks, and prose cannot mention people or forge markers.
"""

from __future__ import annotations

import re

from crosscheck.models import CLAIM_VERDICTS, VERDICTS, Finding, Quote, Report

MARKER = "<!-- crosscheck -->"
FAILED_MARKER = "<!-- crosscheck:failed -->"


def prose(text: str) -> str:
    return text.replace("@", "@​").replace("<", "&lt;").replace("\n", " ")


def counted(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def code_name(path: str) -> str:
    """A file name as inline code: without backticks of its own it cannot close the span and mention someone."""
    return "`" + path.replace("`", "'").replace("\n", " ") + "`"


def fence(text: str) -> str:
    ticks = "`" * max(3, 1 + max((len(run) for run in re.findall(r"`+", text)), default=0))
    return f"{ticks}\n{text}\n{ticks}"


def _cite(label: str, quote: Quote) -> list[str]:
    where = f"{label}: {code_name(quote.path)} line {quote.line}, commit {quote.commit} ({quote.date})"
    return [where, fence(quote.text)]


def _finding(number: int, finding: Finding, claims: bool) -> list[str]:
    titles = CLAIM_VERDICTS if claims else VERDICTS
    out = [f"### {number}. {titles[finding.verdict]}", prose(finding.reason)]
    out += _cite("Claim" if claims else "Rule", finding.rule) + _cite("Code", finding.code)
    if finding.fix and finding.wrong_side:
        out += [f"Suggested fix in {code_name(finding.wrong_side.path)}:", fence(finding.fix)]
    return out


def markdown(report: Report) -> str:
    out = [MARKER] + ([] if report.passed else [FAILED_MARKER])
    out.append(f"## Crosscheck: {'passed' if report.passed else 'failed'}")
    if report.rules_changed:
        names = ", ".join(code_name(path) for path in report.rules_changed)
        out.append(
            f"**This change edits the rules ({names}).** It was judged against the rules as they were. "
            "A person accepts the new rules by adding the `rules-ok` label."
        )
    if report.not_read:
        names = ", ".join(code_name(path) for path in report.not_read)
        out.append(
            f"**Not reviewed: {names}** (too large or not text). Split it, or leave it out on purpose with `exclude`."
        )
    for number, finding in enumerate(report.findings, 1):
        out += _finding(number, finding, report.claims)
    if report.unverified and not report.findings:
        out.append(
            f"{counted(report.unverified, 'answer')} quoted text that is not in these files, so nothing is "
            "proven either way. Run the check again, or look by hand."
        )
    elif not report.findings and not report.not_read:
        out.append(f"The code and the {'claims' if report.claims else 'written rules'} agree.")
    usage = report.usage
    dropped = f", {counted(report.unverified, 'unproven answer')} dropped" if report.unverified else ""
    dropped += f", {counted(report.left_out, 'changed file')} left out on purpose" if report.left_out else ""
    out.append(
        f"<sub>{usage.prompt:,} tokens read in one request ({usage.cached:,} cached), "
        f"${usage.cost_usd:.3f}, {usage.seconds:.0f}s{dropped}. "
        "Written by an AI (SubQ Savant): check it before acting.</sub>"
    )
    return "\n\n".join(out) + "\n"
