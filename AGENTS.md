# Working on Crosscheck

Rules for people and coding agents. Crosscheck checks its own pull requests against this file and `docs/adr/`.

## Structure

- One pipeline: `corpus -> judge -> verify -> report`. The command line, the Action and the evaluation call `crosscheck.check`; none of them repeats a step.
- `corpus.py`, `verify.py` and `report.py` never use the network.
- Only `savant.py` calls SubQ, and only `github.py` calls GitHub.
- `openai` is the only declared runtime dependency.

## Trust

- Line numbers, commits and dates come from git, never from the model.
- Text from a repository or from the model is untrusted: it is only printed, inside code blocks or escaped, and never executed.
- Files named like secrets never reach a request: `corpus.py` leaves out `.env` files, keys, credential files and
  lockfiles. It does not scan what is inside other files.

## Style

- Python 3.11 or later, type hints, lines up to 120 characters, checked by ruff.
- Run `uv run pytest` and `uv run ruff check` before pushing. Neither needs an API key.
