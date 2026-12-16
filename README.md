# CrossCode

**Your CLAUDE.md says one thing. Your code does another. CrossCode flags where they don't match.**

Coding agents obey `CLAUDE.md`, `AGENTS.md`, ADRs, `plan.md` and memory files. Code moves and those files don't, or an
agent breaks a rule and nobody notices. CrossCode finds those places, with proof. Built on [SubQ Savant](https://subq.ai).

- **Repository scale, long context.** The whole repository goes into one request: 2.6 million tokens in our largest
  test, 686 files. No chunking, no RAG. On that repository (pytest's source with eight other public Python packages
  added), auditing 11 planted changes this way got 22 of 22 right in two runs; with the code cut into 21 pieces of 128K,
  15 of 22, and with keyword search picking the files, 13 of 22 ([details](#at-26-million-tokens)). It has also read 50
  popular open-source projects.
- **Inside the agent's workflow.** A CI check in your coding agent's loop: the agent pushes, the check fails, it reads the
  review, makes them match and pushes again, until it is green.
- **Documents against code.** Rules, ADRs and plans, and also
  [your website or docs](#across-repositories-your-website-and-docs) in another repository. Both lines are quoted and
  verified in git. Which one to change is yours to decide.

On a pull request, here on a demo shop, it looks like this:

![CrossCode's review: what the doc says beside what the code does](docs/img/review-failed.png)

Every quote is looked up in git before you see it. Line numbers, commits and dates come from git, not from the model.

## Why flag it

A 2026 preprint, not yet peer reviewed, found that two coding agents followed an out-of-date instruction file over the
code in 90.1% of choices (649 of 720, on 40 small Python projects), and that one added sentence telling them to follow
the existing code turned that around ([Xu and Wu, arXiv 2610.30571](https://arxiv.org/abs/2610.30571)).

That sentence assumes the code is right, and sometimes the code is the mistake. CrossCode does not choose: it shows both
lines, from anywhere in the repository, so a person sees the conflict before an agent picks a side.

## How it uses Savant

- **One request holds everything:** every rule document, every source file, recent history and, for a review, the diff.
  Nothing is chunked, ranked or summarised, so a rule can be checked against code a thousand files away. The largest
  request so far was 2,641,550 tokens.
- **The repository comes first and does not change between review rounds,** so SubQ serves it from cache: in the
  evaluation, 37 of 39 reviews of the same 345K-token repository took over 99% of their input from cache.
- **Strict JSON schema** for the answer, `reasoning_effort` high, streamed, retried when the stream stalls.
- **Quotes are verified** against git afterwards. An answer whose quotes are not found is dropped and counted, and if
  nothing else was found the check fails instead of passing.

```
git  →  corpus  →  Savant  →  verify quotes in git  →  review / terminal
```

## Does reading everything matter?

<!-- results:start -->
Correct answers on changes planted in pytest's source and two modules of ours (345K tokens): a mismatch flagged where one was planted, nothing where the change was fine. Reviewing: one change at a time, 13 cases. Auditing: 11 of them planted at once (the others edit the same lines), with nothing saying where to look, 2 runs.

| How Savant read the code | Reviewing a change | Auditing everything |
| --- | --- | --- |
| Whole repository, one request | 39/39 | 22/22 |
| Changed files and their imports | 39/39 |  |
| Changed files only | 29/39 |  |
| Repository split into 128K pieces |  | 18/22 |
<!-- results:end -->

- **Changed files only** missed two broken rules in every run, because the proof was in a file the change did not
  touch, and raised false alarms on changes that were fine.
- **Following the changed files' imports did as well as reading everything** on these cases. It needs a change to start
  from, so it cannot audit a repository.
- **Auditing all the changes at once** (two runs), reading everything got all 11 right both times, and the code cut into
  three pieces missed the same two both times. The pieces also reported more outside the planted changes, 10 and 16
  findings to 2, and some of those look like real breaks that the whole read did not mention. An earlier audit was
  discarded because the history it sent named the changed files ([those answers](evals/results/audit-with-history-leak)).
- The reviews and this audit cost $0.82 (125 requests). Every answer is in [`evals/results/final`](evals/results/final).

### At 2.6 million tokens

The same 11 changes (8 real mismatches and 3 look-alikes that are fine), planted in pytest's source with eight other
public Python packages added: 686 files, 2,641,550 tokens by SubQ's count. The rules are the same nine bullets, and
nothing says where to look. This is not one natural project; the packages were added to reach the size.

| How Savant read the code | Correct answers out of 22 (2 runs of 11) | Findings per run | Cost, 2 runs |
| --- | --- | --- | --- |
| Whole repository, one request | 22/22 | 8 and 8 | $0.57 |
| Split into 21 pieces of 128K | 15/22 | 15 and 14 | $0.67 |
| Keyword search picks the files, one request per rule | 13/22 | 30 and 32 | $0.38 |

- **The whole read flagged all 8 real mismatches, quoted the right side of each, and stayed silent on the 3
  look-alikes,** in both runs. A request took about 30 minutes in the first run.
- **The pieces missed 7 of the 16 real mismatches** (8 in each run). Three were missed in both runs: a command line
  option that no plugin registers, a use of something marked deprecated in another file, and an event that is not in
  the list of events. A collection hook that writes to the terminal through a helper was missed in the first run. These
  are the mismatches whose proof sits in another file. The pieces also reported nearly twice as many findings.
- **Keyword search missed 9 of the 16.** For each of the nine rules it sent the best-matching whole files, up to 100K
  tokens ([BM25](https://en.wikipedia.org/wiki/Okapi_BM25), ranking by words in common). It missed the ini setting, the
  option, the deprecated attribute and the working-directory change in both runs, and the helper in the second. A
  keyword search is a weak retriever; a search by meaning might do better, and we did not try one. It also reported
  about four times as many findings as the whole read.
- All three stayed silent on the 3 look-alikes. Every answer is in [`evals/results/scale`](evals/results/scale), and
  [`evals/scale.py`](evals/scale.py) scores them without calling the API (`--score-only`).

The cases are in [`evals/pytest/cases.toml`](evals/pytest/cases.toml). In the two stale-rule cases the document was
already out of date before the change, so any code that shows it counts as right. When all the changes are planted at
once, some sit on neighbouring lines: a quote that holds both a violation and its harmless neighbour counts for the
violation. The prompt was adjusted while the first eight cases were being run
([earlier answers](evals/results/prompt-v1)); the other five were added after its last change.

## Use it on pull requests

Add your SubQ key as the repository secret `SUBQ_API_KEY`, then add `.github/workflows/crosscode.yml`:

```yaml
name: crosscode
on:
  pull_request:
    types: [opened, synchronize, reopened, labeled]
permissions:
  contents: read
  pull-requests: write
jobs:
  crosscode: # no `if:` here: GitHub counts a skipped job as a pass
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          ref: ${{ github.event.pull_request.head.sha }}
          fetch-depth: 0
      - uses: RonLevTab/crosscode@main
        with:
          subq-api-key: ${{ secrets.SUBQ_API_KEY }}
          # exclude: tests/fixtures  *.sql
```

Besides the review above, the changed line gets a note, and the same pull request passes once the two match:

![The note on the changed line, naming the rule it does not match](docs/img/line-flag.png)

![The same pull request once they match: passed](docs/img/review-passed.png)

What happens (earlier reviews from a demo repository are in [`evals/results/demo`](evals/results/demo/reviews.md)):

- A coding agent pushes and opens a pull request. CrossCode reviews it and fails the check if rules and code disagree.
- Where the pull request wrote one of the two lines, that line gets a note naming the other one.
- The author changes whichever side was meant to change and pushes; CrossCode checks again. After three failed rounds it
  stops adding notes and asks for a person. A push that satisfies the rules still passes.
- When it cannot tell, it does not pass: a changed file too large to read, or an answer it cannot prove, fails.
- The rules are read from the **base** branch, so a pull request cannot pass by editing them. Accepting a rule change
  takes a person adding the `rules-ok` label.

## Use it on your machine

```bash
uvx --from git+https://github.com/RonLevTab/crosscode crosscode check --dry-run      # what would be sent
uvx --from git+https://github.com/RonLevTab/crosscode crosscode check                # the whole repository
uvx --from git+https://github.com/RonLevTab/crosscode crosscode check --base main    # just your change
```

It exits 0 when rules and code agree, 1 when they don't, 2 when it could not check. Anything but `--dry-run` needs a
SubQ key: set `SUBQ_API_KEY`, or add `--env-file .env`. The commands need [uv](https://docs.astral.sh/uv/), and a key
comes from [SubQ](https://subq.ai).

## Across repositories: your website and docs

What you say about a product goes stale the same way. Point `--claims` at the repository of your website or docs, and
CrossCode checks what it says against the code, both in one request:

```bash
uvx --from git+https://github.com/RonLevTab/crosscode crosscode check --repo ../product --claims ../website
```

On an invented coffee shop ([its spec](evals/fake/beanline.toml)) the [real report](evals/results/demo/website.md)
catches three false lines on the page, such as 15% off promised where the code gives 10%. Across that site and a second invented one ([its spec](evals/fake/taskdeck.toml)) it found all six
planted false lines in each of three runs and reported none of the other eight ([the runs](evals/results/website.txt)).
One of those eight is debatable: the first page promises an emailed receipt, and nothing in the code sends one. Both
projects are invented for this test, and the claims instructions were changed once after the 15% line had drawn
different verdicts, so that line is not an independent check. `--claims` checks whole repositories only, has its own instructions
([`claims.md`](src/crosscode/claims.md)), and is not part of the measurements below.

On our own product and its website (2.4 million tokens in one request, $0.29) it found five claims the code
contradicts. A second AI confirmed all five.
On a second startup's code and agent rules (1.1 million tokens, with tests and data left out and names replaced) it
found two more, also confirmed ([counts](evals/results/own.json); the code is private).

## On popular projects

<!-- bench:start -->
Read whole, 50 popular open-source projects gave 139 disagreements between their rules and their code. A second AI checked 109 of them and found 91 real.

| Kind of mismatch | Confirmed |
| --- | --- |
| Describes how the code used to work | 32 |
| The code breaks a stated rule | 25 |
| Names a file, command or function that isn't there | 15 |
| Counts, versions or limits are out of date | 11 |
| Something else | 8 |
<!-- bench:end -->

The projects are the most-starred Python, TypeScript, Go and Rust repositories on GitHub that have an MIT, Apache or
BSD licence, an `AGENTS.md`, `CLAUDE.md` or similar, and 150K to 600K tokens (estimated from file sizes; some came out
larger). Up to four findings per project, picked with a fixed seed, went to a second AI (Claude). The list was fixed and
its fingerprint committed before the run, and names are not published. The protocol in
[`evals/bench.py`](evals/bench.py) also has each project read again in 128K pieces; that part ran on one project and is
not part of these counts.

## On other contest entries

We also checked other entries in this contest, each one's README against its own code. It read 58 public repositories,
and a second AI checked 84 of the mismatches it reported and found 63 real ([counts](evals/results/entries.json); no
names). Five more were not read: three were too big to send and two fell past the spend limit.

## On itself

Run on this repository, it found one real mismatch: `savant.py` imported `httpx2`, while the project's rules say
`openai` is the only declared dependency ([the report](evals/results/self/rules-before.md)). The import turned out to be
unneeded, since the SDK raises its own error when a stream breaks, and it is gone. With `--claims`,
[the web page](evals/results/self/page.md) and [this README](evals/results/self/readme.md), as they stood then, passed.

## What a coding agent does about it

A test on an invented service: headless Claude Sonnet did two tasks, five times each way:

| What the agent had | Out-of-date rule | Code breaking a rule |
| --- | --- | --- |
| The rules only | 5/5 right | 5/5 right |
| Plus "follow the existing code" | 5/5 right | 5/5 right |
| Plus CrossCode's report | 5/5 right | 5/5 right |

In all three set-ups the agent was right in every run; it noticed the conflicts by itself. That report was an earlier
one, which also named the side it thought wrong. The service is small enough for the agent to read what matters, so the
test says nothing about larger repositories. Every diff and reply is in [`evals/results/harm`](evals/results/harm).

Outputs saved in `evals/results` are from before the current layout and name: they call the tool Referee or SaysWho,
name a side and suggest a fix. [`prompt.md`](src/crosscode/prompt.md) still asks the model for both (they are in
`--json`, never in the review) and keeps the old name, as does [`claims.md`](src/crosscode/claims.md): the numbers above
were measured with that wording, so it has not been edited.

## Limits

- Reports are AI-generated. The quotes are verified; that they conflict is the model's judgement. Read before acting.
- The tests use changes planted in real code (pytest) and invented repositories with known answers; the 50-project run
  shows what it reports on real repositories.
- A plan that describes how things were before a change can be reported as out of date. Use `--exclude` for finished
  plans.
- One request holds about 3.3 million tokens. Use `--exclude` to leave folders out of a larger repository.
- It does not find everything: a report with no findings is not proof that code and rules agree.
- Files over 400 KB are left out of a whole-repository check, which does not name them.
- A first check of 100K tokens or more took about five minutes in the middle case and fifteen at the slowest.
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
installed package. CrossCode's one dependency is the [openai](https://github.com/openai/openai-python) client
(Apache-2.0). CrossCode is MIT licensed.
