from __future__ import annotations

import json
import os
import threading
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from conftest import BROKEN, BROKEN_CENTS, answer, commit, git

from crosscheck import check, cli, github, savant
from crosscheck.corpus import build, is_excluded, is_rule, is_skipped
from crosscheck.report import FAILED_MARKER, markdown
from crosscheck.savant import load_env
from crosscheck.verify import find_quote, locate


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
    assert not report.passed and report.unverified == 1
    assert "nothing is proven either way" in markdown(report)


def test_editing_the_rule_does_not_pass_the_change(repo):
    commit(repo, "allow floats", {"AGENTS.md": "# Rules\n\n- Floats are fine.\n"})
    client = answer()
    report = check(str(repo), "main", client=client)
    assert report.rules_changed == ["AGENTS.md"] and not report.passed
    assert "integer cents" in client.sent[1]["content"]  # still judged against the base rule
    assert check(str(repo), "main", accept_rules=True, client=answer()).passed


def test_review_text_cannot_mention_people_or_forge_markers(repo):
    hostile = BROKEN_CENTS | {"reason": "@everyone <!-- crosscheck:failed --> ok"}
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


def test_suggestions_never_overlap(repo):
    commit(repo, "greet", {"greet.py": "def greet():\n    print(1)\n"})
    base = {
        "code_file": "greet.py",
        "rule_file": "AGENTS.md",
        "verdict": "code_is_wrong",
        "reason": "r",
        "fix": "x = 1",
    }
    both = base | {"rule_quote": "Use the logger, never print.", "code_quote": "def greet():\n    print(1)"}
    one = base | {"rule_quote": "Money is stored in integer cents, never floats.", "code_quote": "    print(1)"}
    findings = check(str(repo), "main", client=answer(both, one)).findings
    assert len(findings) == 2
    assert len(github.suggestions(str(repo), github.PullRequest("o/r", 1, "main", "HEAD", False), findings)) == 1


def test_the_label_accepts_rules_only_on_the_run_it_starts():
    def read(**event):
        pr = {"number": 7, "base": {"sha": "a"}, "head": {"sha": "b"}}
        return github.from_event({"pull_request": pr} | event, "o/r")

    accepted = read(action="labeled", label={"name": "rules-ok"})
    assert accepted.accept_rules and not accepted.unrelated_label
    assert not read(action="synchronize").accept_rules
    other = read(action="labeled", label={"name": "bug"})
    assert other.unrelated_label and not other.accept_rules


def test_after_three_failed_rounds_the_loop_stops_but_a_fix_still_passes(repo, monkeypatch):
    posted = []
    pr = github.PullRequest("o/r", 1, "main", "HEAD", False)
    monkeypatch.setattr(github, "current", lambda: pr)
    monkeypatch.setattr(github, "failed_rounds", lambda _: github.MAX_ROUNDS)
    monkeypatch.setattr(github, "post_review", lambda _, body, comments=None: posted.append((body, comments)))
    for findings, code in (([BROKEN_CENTS], 1), ([], 0)):
        monkeypatch.setattr(cli, "check", partial(check, client=answer(*findings)))
        assert cli.main(["check", "--repo", str(repo), "--github"]) == code
    assert "a person should take it" in posted[0][0] and posted[0][1] == []
    assert "a person should take it" not in posted[1][0]


def test_only_the_bots_reviews_count(monkeypatch):
    queries = []
    monkeypatch.setattr(github, "gh", lambda *args, **kwargs: queries.append(args[-1]) or "")
    pr = github.PullRequest("o/r", 1, "a", "b", False)
    assert github.failed_rounds(pr) == 0 and github.last_verdict(pr) is None
    assert all('.user.login == "github-actions[bot]"' in query for query in queries)


def test_a_change_cannot_hide_from_its_own_review(repo):
    commit(repo, "hide", {".gitattributes": "* -diff\n"})
    assert "float(sum(cents))" in build(str(repo), "main").change
    commit(repo, "pad", {"pay.py": BROKEN + "#" * 500_000 + "\n"})
    report = check(str(repo), "main", client=answer())
    assert report.not_read == ["pay.py"] and not report.passed and "Not reviewed: `pay.py`" in markdown(report)


def test_nothing_readable_changed_means_no_request(repo):
    commit(repo, "lock", {"uv.lock": "x\n"})

    def never(*args, **kwargs):
        raise AssertionError("asked")

    report = check(str(repo), "HEAD~1", client=never)
    assert report.passed and report.left_out == 1


def test_a_rule_that_cannot_be_read_is_an_error_not_a_pass(repo):
    (repo / "AGENTS.md").write_text("- Money is stored in integer cents.\n", encoding="utf-16")
    commit(repo, "utf-16 rules", {})
    assert "integer cents" in build(str(repo)).repo
    commit(repo, "huge rules", {"AGENTS.md": "- rule\n" * 80_000})
    with pytest.raises(ValueError, match="cannot read the rule document"):
        build(str(repo))


def test_secret_files_stay_out_and_code_about_secrets_stays_in():
    for name in ("prod.env", ".envrc", ".npmrc", "id_ecdsa", "gcp-service-account.json", "app-secrets.yaml"):
        assert is_skipped(name), name
    for name in ("app/secrets.py", "src/credentials.ts", ".claude/rules/secrets.md", "docs/adr/0004-secrets.md"):
        assert not is_skipped(name), name


def test_quotes_are_found_as_git_counts_lines():
    text = "a = '\x0c'\nb = 1\nreturn float(total)\neval(x)\n"
    assert locate(text, "return float(total)") == 3
    assert find_quote(text, "+return float(total)") == (3, "return float(total)")
    assert locate(text, "eval(x)") == 4 and locate(text, "b =") == 0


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


def test_a_stream_that_breaks_is_asked_again(monkeypatch):
    head = {"id": "a", "object": "chat.completion.chunk", "created": 0, "model": "m"}
    said = head | {"choices": [{"index": 0, "delta": {"content": "ok"}, "finish_reason": "stop"}]}
    events = [f"data: {json.dumps(said)}\n\n".encode(), b"data: [DONE]\n\n", b""]
    whole = b"".join(f"{len(event):x}\r\n".encode() + event + b"\r\n" for event in events)
    bodies = [b"40\r\ndata: {", whole]  # the first breaks off inside a chunk

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self):
            self.rfile.read(int(self.headers["content-length"]))
            self.send_response(200)
            for name, value in [("content-type", "text/event-stream"), ("transfer-encoding", "chunked")]:
                self.send_header(name, value)
            self.send_header("connection", "close")
            self.end_headers()
            self.wfile.write(bodies.pop(0))

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("SUBQ_API_KEY", "test")
    monkeypatch.setenv("SUBQ_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setattr(savant.time, "sleep", lambda _: None)
    try:
        text, _ = savant.complete([{"role": "user", "content": "x"}], {}, cache_key="k")
    finally:
        server.shutdown()
        server.server_close()
    assert text == "ok" and not bodies


def test_env_file_gives_only_subq_settings(tmp_path, monkeypatch):
    monkeypatch.delenv("SUBQ_API_KEY", raising=False)
    monkeypatch.delenv("OTHER", raising=False)
    (tmp_path / "env").write_text('SUBQ_API_KEY="k"\nOTHER=1\n', encoding="utf-8")
    load_env(tmp_path / "env")
    assert os.environ["SUBQ_API_KEY"] == "k" and "OTHER" not in os.environ


def new_site(tmp_path_factory, files):
    site = tmp_path_factory.mktemp("site")
    git(site, "init", "-b", "main")
    git(site, "config", "user.email", "test@example.invalid")
    git(site, "config", "user.name", "Test")
    commit(site, "page", files)
    return site


def test_claims_can_be_one_folder_of_a_repository(repo, tmp_path_factory):
    mono = new_site(tmp_path_factory, {"README.md": "The wrong file.\n", "docs/README.md": "The page to check.\n"})
    sent = build(str(repo), claims=str(mono / "docs")).repo
    assert "The page to check." in sent and "The wrong file." not in sent


def test_a_claim_page_that_cannot_be_read_does_not_pass(repo, tmp_path_factory):
    site = new_site(tmp_path_factory, {"index.html": "<p>word</p>\n" * 40_000, "about.html": "<p>About us.</p>\n"})
    report = check(str(repo), claims=str(site), client=answer())
    assert report.not_read == ["index.html"] and not report.passed
    assert "Not reviewed: `index.html`" in markdown(report)


def test_claims_of_another_repository_are_checked_against_the_code(repo, tmp_path_factory):
    files = {"index.html": "<p>Totals are shown in cents, never euros.</p>\n", "logo.png": "x"}
    site = new_site(tmp_path_factory, files)
    said = BROKEN_CENTS | {"rule_file": "index.html", "rule_quote": "Totals are shown in cents, never euros."}
    client = answer(said | {"verdict": "doc_is_stale"})
    report = check(str(repo), claims=str(site), client=client)
    (found,) = report.findings
    assert (found.rule.path, found.rule.line, found.code.path) == ("index.html", 1, "pay.py")
    system, sent = client.sent[0]["content"], client.sent[1]["content"]
    assert "what is said about the product" in system and sent.startswith("<claims>")
    assert "AGENTS.md" in sent.split("<code>")[1] and "logo.png" not in sent  # here the rule files are just files
    text = markdown(report)
    assert "The claim is wrong" in text and "Claim: `index.html` line 1" in text
    with pytest.raises(ValueError, match="whole repositories"):
        build(str(repo), "main", claims=str(site))
