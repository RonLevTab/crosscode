"""Ask Savant for the disagreements, as strict JSON."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from crosscheck import savant
from crosscheck.corpus import Corpus
from crosscheck.models import VERDICTS, Usage

PROMPT = Path(__file__).with_name("prompt.md")
CLAIMS_PROMPT = PROMPT.with_name("claims.md")
TEXT_FIELDS = ("rule_file", "rule_quote", "code_file", "code_quote", "reason", "fix")

_ITEM = {
    "type": "object",
    "additionalProperties": False,
    "required": [*TEXT_FIELDS, "verdict"],
    "properties": {name: {"type": "string"} for name in TEXT_FIELDS}
    | {"verdict": {"type": "string", "enum": list(VERDICTS)}},
}
SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["findings"],
    "properties": {"findings": {"type": "array", "items": _ITEM}},
}

Client = Callable[..., tuple[str, Usage]]


def messages(corpus: Corpus) -> list[dict[str, str]]:
    """Instructions and repository first and unchanged, so they are cached; the task last."""
    task = f"Review this change.\n{corpus.change}" if corpus.change else "Check the whole repository."
    prompt = CLAIMS_PROMPT if corpus.claims else PROMPT
    return [
        {"role": "system", "content": prompt.read_text(encoding="utf-8")},
        {"role": "user", "content": corpus.repo},
        {"role": "user", "content": task},
    ]


def judge(corpus: Corpus, *, effort: str = "high", client: Client = savant.complete) -> tuple[list[dict], Usage]:
    answer, usage = client(messages(corpus), SCHEMA, cache_key=corpus.cache_key, effort=effort)
    return json.loads(answer)["findings"], usage
