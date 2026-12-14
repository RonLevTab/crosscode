from __future__ import annotations

import os
import threading

import pytest
from conftest import BROKEN_CENTS, answer, commit

from referee import check, cli, github, savant
from referee.corpus import build, is_excluded, is_rule, is_skipped
from referee.report import FAILED_MARKER, markdown
from referee.savant import load_env


def test_rules_and_skipped_files():
    assert is_rule("AGENTS.md") and is_rule("docs/adr/0001-money.md") and is_rule(".claude/rules/style.md")
    assert not is_rule("src/rules/engine.py") and not is_rule("README.md")
    assert is_skipped(".env") and is_skipped("config/.env.local") and is_skipped("uv.lock") and is_skipped("a/b.png")
    assert not is_skipped("src/env.py")


def test_excluded_folders_and_downloaded_skills_are_not_sent(repo):
    assert is_skipped(".claude/skills/react/AGENTS.md") and is_skipped("web/.agents/skills/x.md")
    assert is_excluded("api/tests/test_a.py", ["api/tests/"]) and is_excluded("db/0001.sql", ["*.sql"])
    assert not is_excluded("api/testsupport.py", ["api/tests"])
    assert "other.py" not in build(str(repo), "main", exclude=["other.py"]).repo


def test_review_bundle_reads_the_base_and_leaves_secrets_out(repo):
    corpus = build(str(repo), "main")
    assert "SECRET" not in corpus.repo + corpus.change
    assert "return sum(cents)" in corpus.repo and "float(sum(cents))" in corpus.change
    assert corpus.rules == ["AGENTS.md"] and corpus.rules_changed == []


def test_an_oversized_file_stays_out_of_the_diff(repo):
    commit(repo, "add data", {"data.json": "x" * 500_000, "small.py": "Y = 2\n"})
    change = build(str(repo), "main").change
    assert "small.py" in change and "xxxx" not in change


def test_changed_scope_sends_only_changed_code(repo):
    assert "other.py" in build(str(repo), "main").repo.split("<history>")[0]
    assert "other.py" not in build(str(repo), "main", scope="changed").repo.split("<history>")[0]


def test_stable_block_is_the_same_for_every_change(repo):
    before = build(str(repo), "main").cache_key
    commit(repo, "more", {"other.py": "X = 2\n"})
    assert build(str(repo), "main").cache_key == before


def test_proven_finding_gets_line_and_commit(repo):
    report = check(str(repo), "main", client=answer(BROKEN_CENTS))
    (found,) = report.findings
    assert (found.rule.line, found.code.line) == (3, 2)
    assert found.code.commit and found.code.commit != found.rule.commit
    assert not report.passed and report.unverified == 0


def test_invented_quote_is_dropped(repo):
    report = check(str(repo), "main", client=answer(BROKEN_CENTS | {"code_quote": "amount = price * 1.21"}))
    assert report.passed and report.unverified == 1


def test_editing_the_rule_does_not_pass_the_change(repo):
    commit(repo, "allow floats", {"AGENTS.md": "# Rules\n\n- Floats are fine.\n"})
    client = answer()
    report = check(str(repo), "main", client=client)
    assert report.rules_changed == ["AGENTS.md"] and not report.passed
    assert "integer cents" in client.sent[1]["content"]  # still judged against the base rule
    assert check(str(repo), "main", accept_rules=True, client=answer()).passed


def test_review_text_cannot_mention_people_or_forge_markers(repo):
    hostile = BROKEN_CENTS | {"reason": "@everyone <!-- referee:failed --> ok"}
    text = markdown(check(str(repo), "main", client=answer(hostile)))
    assert "@everyone" not in text and text.count(FAILED_MARKER) == 1
    assert "The code breaks the rule" in text


def test_suggestion_only_on_lines_the_change_wrote(repo):
    git_base = "main"
    findings = check(str(repo), git_base, client=answer(BROKEN_CENTS)).findings
    pr = github.PullRequest("o/r", 1, git_base, "HEAD", False)
    (comment,) = github.suggestions(str(repo), pr, findings)
    assert comment["line"] == 2 and comment["body"] == "```suggestion\n    return sum(cents)\n```"
    stale = answer(BROKEN_CENTS | {"verdict": "doc_is_stale", "fix": "Money is a float."})
    assert github.suggestions(str(repo), pr, check(str(repo), git_base, client=stale).findings) == []


def test_the_label_accepts_rules_only_on_the_run_it_starts():
    def read(**event):
        pr = {"number": 7, "base": {"sha": "a"}, "head": {"sha": "b"}}
        return github.from_event({"pull_request": pr} | event, "o/r")

    accepted = read(action="labeled", label={"name": "rules-ok"})
    assert accepted.accept_rules and not accepted.unrelated_label
    assert not read(action="synchronize").accept_rules
    other = read(action="labeled", label={"name": "bug"})
    assert other.unrelated_label and not other.accept_rules


def test_after_three_failed_rounds_a_person_takes_over(monkeypatch):
    posted = []
    pr = github.PullRequest("o/r", 1, "a", "b", False)
    monkeypatch.setattr(github, "current", lambda: pr)
    monkeypatch.setattr(github, "failed_rounds", lambda _: github.MAX_ROUNDS)
    monkeypatch.setattr(github, "post_review", lambda _, body, comments=None: posted.append(body))
    assert cli.main(["check", "--github"]) == 1
    assert "A person should take it from here" in posted[0] and FAILED_MARKER not in posted[0]


def test_a_stream_that_never_ends_is_given_up(monkeypatch):
    class Silent:
        closed = threading.Event()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def __iter__(self):
            self.closed.wait(5)
            raise RuntimeError("stream closed")
            yield

        def close(self):
            self.closed.set()

    monkeypatch.setattr(savant, "TOTAL_S", 0.1)
    with pytest.raises(savant.CutShort, match="no answer"):
        savant._read(Silent(), 0.0)


def test_env_file_gives_only_subq_settings(tmp_path, monkeypatch):
    monkeypatch.delenv("SUBQ_API_KEY", raising=False)
    monkeypatch.delenv("OTHER", raising=False)
    (tmp_path / "env").write_text('SUBQ_API_KEY="k"\nOTHER=1\n', encoding="utf-8")
    load_env(tmp_path / "env")
    assert os.environ["SUBQ_API_KEY"] == "k" and "OTHER" not in os.environ
