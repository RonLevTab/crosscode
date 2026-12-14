"""One renderer for the terminal and the pull request review. It flags where the two sides do not match, and leaves
which one to change to the reader.

Model and repository text is untrusted: quotes go in code blocks or escaped code, and prose cannot mention people or
forge markers.
"""

from __future__ import annotations

import re
from html import escape

from crosscode.models import Finding, Quote, Report

MARKER = "<!-- crosscode -->"
FAILED_MARKER = "<!-- crosscode:failed -->"


def prose(text: str) -> str:
    return text.replace("@", "@​").replace("<", "&lt;").replace("\n", " ")


def gist(reason: str) -> str:
    """The first sentence, which says what does not match; a next one tends to say what to change."""
    return re.split(r"(?<=[.!?])\s+(?=[A-Z])", reason.strip(), maxsplit=1)[0]


def counted(number: int, noun: str, plural: str = "") -> str:
    return f"{number} {noun if number == 1 else plural or noun + 's'}"


def code_name(path: str) -> str:
    """A file name as inline code: without backticks of its own it cannot close the span and mention someone."""
    return "`" + path.replace("`", "'").replace("\n", " ") + "`"


def fence(text: str) -> str:
    ticks = "`" * max(3, 1 + max((len(run) for run in re.findall(r"`+", text)), default=0))
    return f"{ticks}\n{text}\n{ticks}"


def _sides(claims: bool) -> tuple[str, str]:
    return "The claim says" if claims else "The doc says", "The code does"


def _stacked(finding: Finding, claims: bool) -> list[str]:
    """The two quotes one under the other, readable as plain text."""
    out = []
    for label, quote in zip(_sides(claims), (finding.rule, finding.code), strict=True):
        where = f"{label}: {code_name(quote.path)} line {quote.line}, commit {quote.commit} ({quote.date})"
        out += [where, fence(quote.text)]
    return out


def _cell(quote: Quote) -> str:
    """Inline code wraps in a table cell, where a code block would scroll. Escaped, it stays text."""
    lines = quote.text.replace("\r", "").split("\n")
    return "<br>".join(f"<code>{escape(line, quote=False) or ' '}</code>" for line in lines)


def _columns(finding: Finding, claims: bool) -> list[str]:
    """The two quotes side by side. No blank line: one would end the HTML and let the quotes be read as markdown."""
    pair = (finding.rule, finding.code)
    head = "".join(f'<th width="50%">{label}</th>' for label in _sides(claims))
    said = "".join(f'<td valign="top">{_cell(quote)}</td>' for quote in pair)
    where = "".join(
        f"<td><sub><code>{escape(q.path).replace(chr(10), ' ')}</code> line {q.line} · {q.commit} · {q.date}</sub></td>"
        for q in pair
    )
    return [f"<table>\n<tr>{head}</tr>\n<tr>{said}</tr>\n<tr>{where}</tr>\n</table>"]


def _overview(findings: list[Finding], claims: bool) -> list[str]:
    said, done = _sides(claims)
    rows = [f"| # | {said} | {done} |", "| --- | --- | --- |"]
    for number, finding in enumerate(findings, 1):
        cells = [f"{code_name(q.path)} line {q.line}".replace("|", "\\|") for q in (finding.rule, finding.code)]
        rows.append(f"| {number} | {cells[0]} | {cells[1]} |")
    return ["\n".join(rows)]


def markdown(report: Report, columns: bool = False) -> str:
    """``columns`` lays each mismatch out side by side, for GitHub; without it the text reads well in a terminal."""
    out = [MARKER] + ([] if report.passed else [FAILED_MARKER])
    found = counted(len(report.findings), "mismatch", "mismatches") if report.findings else "failed"
    out.append("## ✅ CrossCode: passed" if report.passed else f"## ❌ CrossCode: {found}")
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
    if len(report.findings) > 1:
        out += _overview(report.findings, report.claims)
    show = _columns if columns else _stacked
    for number, finding in enumerate(report.findings, 1):
        out += [f"### ≠ Mismatch {number}", prose(gist(finding.reason)), *show(finding, report.claims)]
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
