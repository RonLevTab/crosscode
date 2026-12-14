# SaysWho

**Your CLAUDE.md says one thing. Your code does another. Says who?**

Your coding agent's rules against your code: who is wrong, with proof. Built on [SubQ Savant](https://subq.ai).

Coding agents obey `CLAUDE.md`, `AGENTS.md`, ADRs, `plan.md` and memory files. Code moves and those files don't, or an
agent breaks a rule and nobody notices. SaysWho reads the whole repository in one request, finds every place the two
disagree, and says which side to fix:

> ### The doc is out of date
> ADR 0002 replaces `requests` with `httpx`, and `beanline/http.py` already uses `httpx` consistently.
>
> Rule: `CLAUDE.md` line 7, commit 5391bc33
> ```
> - Call other services with `requests`, through `beanline/http.py`.
> ```
> Code: `beanline/http.py` line 5, commit ecfce0b8
> ```
> httpx.post(url, json=body, timeout=10).raise_for_status()
> ```

Every quote is looked up in git before you see it. Line numbers, commits and dates come from git, not from the model.

## Why "who is wrong" matters

A 2026 preprint, not yet peer reviewed, found that two coding agents followed an out-of-date instruction file over the
code in 90.1% of choices (649 of 720, on 40 small Python projects), and that one added sentence telling them to follow
the existing code turned that around ([Xu and Wu, arXiv 2610.30571](https://arxiv.org/abs/2610.30571)).

That sentence assumes the code is right, and sometimes the code is the mistake. SaysWho decides case by case, for the
whole repository, before anyone acts.

## Use it on pull requests

Add your SubQ key as the repository secret `SUBQ_API_KEY`, then add `.github/workflows/sayswho.yml`:

```yaml
name: sayswho
on:
  pull_request:
    types: [opened, synchronize, reopened, labeled]
permissions:
  contents: read
  pull-requests: write
jobs:
  sayswho: # no `if:` here: GitHub counts a skipped job as a pass
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          ref: ${{ github.event.pull_request.head.sha }}
          fetch-depth: 0
      - uses: RonLevTab/sayswho@main
        with:
          subq-api-key: ${{ secrets.SUBQ_API_KEY }}
          # exclude: tests/fixtures  *.sql
```

What happens (real reviews from a demo repository are in [`evals/results/demo`](evals/results/demo/reviews.md)):

- A coding agent pushes and opens a pull request. SaysWho reviews it and fails the check if rules and code disagree.
- Where the wrong lines are ones the pull request wrote, the fix is a one-click suggestion.
- The agent fixes and pushes; SaysWho checks again. After three failed rounds it stops offering fixes and asks for a
  person. A push that satisfies the rules still passes.
- When it cannot tell, it does not pass: a changed file too large to read, or an answer it cannot prove, fails.
- The rules are read from the **base** branch, so a pull request cannot pass by editing them. Accepting a rule change
  takes a person adding the `rules-ok` label.

## Use it on your machine

```bash
uvx --from git+https://github.com/RonLevTab/sayswho sayswho check --dry-run      # what would be sent
uvx --from git+https://github.com/RonLevTab/sayswho sayswho check                # the whole repository
uvx --from git+https://github.com/RonLevTab/sayswho sayswho check --base main    # just your change
```

It exits 0 when rules and code agree, 1 when they don't, 2 when it could not check.

## How it uses Savant

- **One request holds everything:** every rule document, every source file, recent history and, for a review, the diff.
  Nothing is chunked, ranked or summarised, so a rule can be checked against code a thousand files away, and "is this
  rule still true?" can be answered from how the whole codebase does the thing.
- **The repository comes first and does not change between review rounds,** so SubQ serves it from cache: in the
  evaluation, 343,808 of 344,358 input tokens were cached after the first request.
- **Strict JSON schema** for the answer, `reasoning_effort` high, streamed, retried when the stream stalls.
- **Quotes are verified** against git afterwards. An answer whose quotes are not found is dropped and counted, and if
  nothing else was found the check fails instead of passing.

```
git  →  corpus  →  Savant  →  verify quotes in git  →  review / terminal
```

## On popular projects

<!-- bench:start -->
<!-- bench:end -->

The projects are the most-starred Python, TypeScript, Go and Rust repositories on GitHub that have an MIT, Apache or
BSD licence, an `AGENTS.md`, `CLAUDE.md` or similar, and 150K to 600K tokens. Up to four findings per project, picked
with a fixed seed, went to a second AI (Claude) that was not told which way of reading had found them. The list was
fixed and its fingerprint committed before the run, and names are not published. The whole protocol is in
[`evals/bench.py`](evals/bench.py).

## Does reading everything matter?

<!-- results:start -->
<!-- results:end -->

The cases are in [`evals/pytest/cases.toml`](evals/pytest/cases.toml). In the two stale-rule cases the document was
already out of date before the change, so any code that shows it counts as right. When all the changes are planted at
once, some sit on neighbouring lines: a quote that holds both a violation and its harmless neighbour counts for the
violation. (The first scoring counted two such quotes as false alarms.)

## What a coding agent does about it

We tried to reproduce the problem and could not. On a small invented service, headless Claude Sonnet did two tasks,
five times each way:

| What the agent had | Out-of-date rule | Code breaking a rule |
| --- | --- | --- |
| The rules only | 5/5 right | 5/5 right |
| Plus "follow the existing code" | 5/5 right | 5/5 right |
| Plus SaysWho's report | 5/5 right | 5/5 right |

It noticed the conflicts by itself. The repository is small enough for the agent to read what matters, so this says
nothing about larger ones, and we do not claim SaysWho prevents this harm. Every diff and reply is in
[`evals/results/harm`](evals/results/harm).

Outputs saved in `evals/results` before 14 December call the tool by its first name, Referee.

## Limits

- Reports are AI-generated. The quotes are verified; which side is wrong is the model's judgement. Read before acting.
- The evaluation uses changes planted in real code (pytest) and small invented repositories. It is not a study of how
  often these mistakes happen in practice.
- A suggested fix can be incomplete: in one report it moved a query into a helper it did not write.
- One request holds about 3.3 million tokens. Use `--exclude` to leave folders out of a larger repository.
- Your code is sent to SubQ's API. Not sent: untracked files, files named like secrets (`.env`, keys, credential
  files), lockfiles, binaries, `vendor/`, `dist/`, `build/` and minified files. Contents are not scanned for secrets.
- Repository text is part of the request, so text written to steer the model may succeed. A finding has to quote
  real lines; nothing can prove that one was not left out.
- Pull requests from forks get no secrets, so the check fails on them.
- Someone who can edit the workflow or add labels can get round the check. Branch protection with a required human
  review is the real lock.

## Develop

```bash
uv run pytest && uv run ruff check                       # no key needed
uv run python evals/fake.py --check --env-file .env      # two small invented repositories with known answers
uv run python evals/run.py --runs 3 --env-file .env      # reviews: whole repository vs part of it
uv run python evals/run.py --audit --runs 3 --env-file .env
uv run python evals/harm.py --env-file .env              # needs the `claude` CLI
```

## Credits

The evaluation plants changes in the source of [pytest](https://github.com/pytest-dev/pytest) (MIT), taken from the
installed package. SaysWho's one dependency is the [openai](https://github.com/openai/openai-python) client
(Apache-2.0). SaysWho is MIT licensed.
