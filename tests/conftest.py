"""A small repository with one broken rule, and a client that answers without the network."""

from __future__ import annotations

import json
import subprocess

import pytest

from crosscheck.models import Usage

AGENTS = "# Rules\n\n- Money is stored in integer cents, never floats.\n- Use the logger, never print.\n"
CLEAN = "def total(cents: list[int]) -> int:\n    return sum(cents)\n"
BROKEN = "def total(cents: list[int]) -> int:\n    return float(sum(cents)) / 100\n"


def git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def commit(root, message, files):
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8", newline="\n")
    git(root, "add", "-A")
    git(root, "commit", "-m", message)


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-b", "main")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    git(tmp_path, "config", "user.name", "Test")
    commit(tmp_path, "start", {"AGENTS.md": AGENTS, "pay.py": CLEAN, "other.py": "X = 1\n", ".env": "SECRET=1\n"})
    git(tmp_path, "checkout", "-b", "change")
    commit(tmp_path, "show totals in euros", {"pay.py": BROKEN})
    return tmp_path


def answer(*findings):
    """A client that returns these findings, and remembers what it was sent."""

    def client(messages, schema, **kwargs):
        client.sent = messages
        return json.dumps({"findings": list(findings)}), Usage(prompt=1000, cached=900, output=100)

    return client


BROKEN_CENTS = {
    "rule_file": "AGENTS.md",
    "rule_quote": "Money is stored in integer cents, never floats.",
    "code_file": "pay.py",
    "code_quote": "return float(sum(cents)) / 100",
    "verdict": "code_is_wrong",
    "reason": "The total is now a float.",
    "fix": "return sum(cents)",
}
