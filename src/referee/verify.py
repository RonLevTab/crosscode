"""Keep only the disagreements git can prove: both quotes exist, with their lines and last commits."""

from __future__ import annotations

from datetime import UTC, datetime

from referee.corpus import Corpus, git_text, read_files
from referee.models import Finding, Quote

MIN_QUOTE_CHARS = 8  # anything shorter matches by chance


def locate(text: str, quote: str) -> int:
    """The 1-based line where the quote starts, ignoring indentation; 0 when it is not there."""
    want = [line.strip() for line in quote.strip().splitlines()]
    have = [line.strip() for line in text.splitlines()]
    if len("".join(want)) < MIN_QUOTE_CHARS:
        return 0
    for at in range(len(have) - len(want) + 1):
        window = have[at : at + len(want)]
        if len(want) == 1:
            found = want[0] in window[0]
        else:  # the first and last line may be partial
            found = window[0].endswith(want[0]) and window[-1].startswith(want[-1]) and window[1:-1] == want[1:-1]
        if found:
            return at + 1
    return 0


def blamed(root: str, ref: str, path: str, text: str, line: int) -> Quote:
    """The quote with the commit that last touched its first line."""
    out = git_text(root, "blame", "--porcelain", "-L", f"{line},{line}", ref, "--", path).splitlines()
    when = next(int(row.split()[1]) for row in out if row.startswith("author-time "))
    return Quote(path, text.strip("\n"), line, out[0][:8], datetime.fromtimestamp(when, UTC).strftime("%Y-%m-%d"))


def verify(corpus: Corpus, raw: list[dict]) -> tuple[list[Finding], int]:
    """The proven findings, and how many were dropped. Rules are looked up where they were read, code at head."""
    rules = read_files(corpus.root, corpus.rules_ref, corpus.rules)
    code = read_files(corpus.root, corpus.head, sorted({item["code_file"] for item in raw}))
    found: dict[tuple, Finding] = {}
    dropped = 0
    for item in raw:
        rule_path, code_path = item["rule_file"], item["code_file"]
        rule_line = locate(rules.get(rule_path, ""), item["rule_quote"])
        code_line = locate(code.get(code_path, ""), item["code_quote"])
        if not rule_line or not code_line:
            dropped += 1
            continue
        found.setdefault(
            (rule_path, rule_line, code_path, code_line),
            Finding(
                rule=blamed(corpus.root, corpus.rules_ref, rule_path, item["rule_quote"], rule_line),
                code=blamed(corpus.root, corpus.head, code_path, item["code_quote"], code_line),
                verdict=item["verdict"],
                reason=item["reason"].strip(),
                fix=item["fix"].strip("\n"),
            ),
        )
    return list(found.values()), dropped
