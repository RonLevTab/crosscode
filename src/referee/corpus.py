"""A repository as one text bundle: the rule documents, the code, the history and, in a review, the change.

Only git-tracked files are read, and secrets, lockfiles, binaries and vendored code are left out.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import PurePosixPath

MAX_TOKENS = 3_300_000  # Savant's window is 4M; the rest is room for its reasoning and answer
MAX_FILE_BYTES = 400_000
HISTORY_COMMITS = 200
HISTORY_CHARS = 60_000

RULE_NAMES = {
    "agents.md", "claude.md", "gemini.md", "context.md", "memory.md", "plan.md", "conventions.md",
    "architecture.md", "contributing.md", "copilot-instructions.md", ".cursorrules",
}  # fmt: skip
RULE_DIRS = {"adr", "adrs", "decisions", "memory", "rules"}
SKIP_DIRS = {"node_modules", "vendor", "third_party", "dist", "build", ".venv", "__pycache__"}
SKIP_DIRS |= {".playwright-mcp", ".impeccable"}  # what tools leave behind
SKILL_DIRS = (".claude/skills/", ".agents/skills/")  # downloaded instructions for agents, not this team's rules
SKIP_NAMES = re.compile(
    r"^\.env($|\.)|^id_(rsa|ed25519)|^(credentials|secrets?)\.|\.(pem|key|p12|pfx|keystore)$"
    r"|\.lock$|^(package-lock\.json|pnpm-lock\.yaml|go\.sum)$|\.min\.(js|css)$|\.map$"
    r"|\.(png|jpe?g|gif|webp|ico|pdf|zip|gz|tar|woff2?|ttf|mp4|mp3|bin|exe|dll|so|pyc|parquet)$",
    re.IGNORECASE,
)


def is_rule(path: str) -> bool:
    p = PurePosixPath(path)
    if p.name.lower() in RULE_NAMES:
        return True
    return p.suffix.lower() in {".md", ".mdc"} and any(part.lower() in RULE_DIRS for part in p.parts[:-1])


def is_skipped(path: str) -> bool:
    p = PurePosixPath(path)
    if any(folder in f"{path}" for folder in SKILL_DIRS):
        return True
    return "\n" in path or any(part in SKIP_DIRS for part in p.parts[:-1]) or bool(SKIP_NAMES.search(p.name))


def is_excluded(path: str, patterns: Sequence[str]) -> bool:
    """A pattern is a folder (``api/tests``), a file, or a glob (``*.sql``)."""
    return any(path.startswith(f"{p.rstrip('/')}/") or fnmatch(path, p) for p in patterns)


def is_left_out(path: str, exclude: Sequence[str]) -> bool:
    return is_skipped(path) or is_excluded(path, exclude)


def git(root: str, *args: str, stdin: bytes | None = None) -> bytes:
    command = ["git", "-C", root, "-c", "core.quotepath=off", *args]  # non-English file names stay readable
    return subprocess.run(command, input=stdin, capture_output=True, check=True).stdout


def git_text(root: str, *args: str) -> str:
    return git(root, *args).decode("utf-8", errors="replace")


def list_files(root: str, ref: str, exclude: Sequence[str] = ()) -> list[str]:
    """Every readable regular file at ``ref``: no submodules, symlinks, skipped or excluded names."""
    entries = (e.partition("\t") for e in git_text(root, "ls-tree", "-r", "-z", ref).split("\0") if e)
    return [path for meta, _, path in entries if meta.startswith("100") and not is_left_out(path, exclude)]


def read_files(root: str, ref: str, paths: list[str]) -> dict[str, str]:
    """The text of each path at ``ref``, in one git process. Missing, binary and oversized files are left out."""
    wanted = [p for p in paths if not is_skipped(p)]
    if not wanted:
        return {}
    out = git(root, "cat-file", "--batch", stdin="".join(f"{ref}:{p}\n" for p in wanted).encode())
    texts: dict[str, str] = {}
    at = 0
    for path in wanted:
        end = out.index(b"\n", at)
        header, at = out[at:end].split(), end + 1
        if header[-1] == b"missing":
            continue
        size = int(header[-1])
        blob, at = out[at : at + size], at + size + 1
        if size <= MAX_FILE_BYTES and b"\0" not in blob:
            texts[path] = blob.decode("utf-8", errors="replace").replace("\r\n", "\n")
    return texts


def literal(paths: list[str]) -> list[str]:
    """Pathspecs that match these files exactly, so a name like ``app/[id]/page.tsx`` is not a glob."""
    return [f":(literal){p}" for p in paths]


@dataclass
class Corpus:
    repo: str  # the stable block: the same bytes on every review of a base, so SubQ caches it
    change: str  # what a review proposes; empty when the whole repository is checked
    root: str
    rules_ref: str  # where the rules are read
    head: str  # where evidence is looked for
    rules: list[str] = field(default_factory=list)
    rules_changed: list[str] = field(default_factory=list)

    @property
    def tokens(self) -> int:
        """A guess: code runs about four characters to a token, Hebrew and other scripts about one."""
        text = self.repo + self.change
        other = len(text) - len(text.encode("ascii", "ignore"))
        return (len(text) - other) // 4 + other

    @property
    def cache_key(self) -> str:
        return "referee-" + hashlib.sha256(self.repo.encode()).hexdigest()[:16]


def _blocks(texts: dict[str, str]) -> str:
    return "".join(f'<file path="{path}">\n{text.rstrip()}\n</file>\n' for path, text in texts.items())


def _history(root: str, ref: str, exclude: Sequence[str]) -> str:
    """Recent commits with the files each touched; names that are left out are not mentioned either."""
    log = git_text(
        root, "log", f"-n{HISTORY_COMMITS}", "--date=short", "--format=commit %h %ad %s", "--name-status", ref
    )
    kept = (line for line in log.splitlines() if "\t" not in line or not is_left_out(line.split("\t")[-1], exclude))
    return "\n".join(kept)[:HISTORY_CHARS]


def _change(root: str, base: str, head: str, paths: list[str]) -> str:
    log = git_text(root, "log", "--format=%h %s%n%b", f"{base}..{head}")
    at_head = set(list_files(root, head))
    # Text files of a sensible size only: at head, or at base for the ones the change deletes.
    text = read_files(root, head, paths) | read_files(root, base, [p for p in paths if p not in at_head])
    shown = [p for p in paths if p in text]
    plain = ("diff", "-U20", "--no-renames", "--no-ext-diff", "--no-textconv", f"{base}...{head}", "--")
    diff = "".join(  # in batches: a command line has a length limit
        git_text(root, *plain, *literal(shown[i : i + 100])) for i in range(0, len(shown), 100)
    )
    return f"<commits>\n{log}</commits>\n<diff>\n{diff}</diff>\n"


def build(
    root: str,
    base: str | None = None,
    head: str = "HEAD",
    *,
    scope: str = "repo",
    accept_rules: bool = False,
    exclude: Sequence[str] = (),
    only: Collection[str] | None = None,
) -> Corpus:
    """Without ``base``, the repository at ``head``. With it, the repository at ``base`` plus the change to ``head``;
    the rules then come from ``base``, so a change cannot pass by editing them (unless ``accept_rules``).

    ``scope="changed"`` and ``only`` send part of the code beside the rules: the baselines the evaluation compares with.
    """
    if scope == "changed" and not base:
        raise ValueError("--scope changed needs --base")
    repo_ref = base or head
    changed: list[str] = []
    if base:
        names = git_text(root, "diff", "--name-only", "--no-renames", "-z", f"{base}...{head}").split("\0")
        changed = [p for p in names if p and not is_left_out(p, exclude)]
    rules_ref = head if accept_rules else repo_ref
    rules = [p for p in list_files(root, rules_ref, exclude) if is_rule(p)]
    code = [p for p in list_files(root, repo_ref, exclude) if not is_rule(p) and (scope == "repo" or p in changed)]
    code = [p for p in code if only is None or p in only]
    repo = (
        f"<rules>\n{_blocks(read_files(root, rules_ref, rules))}</rules>\n"
        f"<code>\n{_blocks(read_files(root, repo_ref, code))}</code>\n"
        f"<history>\n{_history(root, repo_ref, exclude)}\n</history>\n"
    )
    corpus = Corpus(
        repo=repo,
        change=_change(root, base, head, changed) if base and changed else "",
        root=root,
        rules_ref=rules_ref,
        head=head,
        rules=rules,
        rules_changed=[] if accept_rules else [p for p in changed if is_rule(p)],
    )
    if not rules:
        raise ValueError("no rule documents found (AGENTS.md, CLAUDE.md, plan.md, memory/, docs/adr/ ...)")
    if corpus.tokens > MAX_TOKENS:
        limit = f"about {corpus.tokens:,} tokens, over the {MAX_TOKENS:,} limit of one request"
        raise ValueError(f"{limit}; leave folders out with --exclude")
    return corpus
