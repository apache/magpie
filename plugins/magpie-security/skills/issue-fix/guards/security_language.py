# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.

"""security-issue-fix public-PR scrubbing guard (skill-contributed).

Deterministically blocks a CVE id or security-fix language in the title or body
of a PUBLIC `gh pr create` / `gh pr edit` — per the ASF process, the security
nature of a fix must not appear in public content before the CVE is announced.

A pull request on a *private destination* is let through: the project's
security tracker (`tracker_repo`) or another repository the tracker lists in
`private_repos`. The exemption is deliberately narrow; when any rule fails, or
anything in it raises, the normal check runs:

- the command line is exactly one plain `gh pr create` / `gh pr edit`: no
  other segment, wrapper (`env`, `sudo`, `bash -c`, `eval`, ...), leading
  environment assignment, or any of ``$ ` { } * ? [ ] ~ < > ( ) \\ ; & |`` or
  a newline, so nothing is expanded, substituted, globbed or redirected;
- every argument is a flag from that subcommand's table below (with its value,
  ``--flag=value`` included), or for `edit` one PR number; any other flag,
  positional or URL disqualifies;
- exactly one ``--repo`` / ``-R``, naming ``owner/name``;
- the hook's environment sets none of ``GH_HOST``, ``GH_REPO``,
  ``GH_CONFIG_DIR``, which change where or as whom ``gh`` posts;
- GitHub (``gh api``, authenticated) reports the repository's
  ``visibility`` as ``private`` (not ``internal``);
- the tracker is ``tracker_repo`` of the manifest committed at HEAD of the
  checkout the command runs in (``git show``, never the working tree); with no
  such manifest there is no exemption. The tracker's own committed manifest
  on GitHub must name itself ``tracker_repo`` too. The repository is that
  tracker, or is listed in ``private_repos`` of that GitHub manifest. The target's manifest is never read, so a repository cannot name
  itself the tracker or list itself;
- it is not the framework repository ``apache/magpie``, the ``upstream_repo``,
  or a fork of it (same name under another owner) unless it sits under the
  tracker's own owner (a private mirror);
- every manifest cell used is wholly a list of ``owner/name`` slugs: a TODO
  note, an ``e.g.`` example or a placeholder declares nothing.

The tracker's manifest is `.apache-magpie-overrides/project.md` as GitHub
serves it from its default branch (a successful read is kept for the process),
so only a reviewed, merged change to the tracker can list a repository; a fetch
that fails means no exemption. The keyword scan runs first; GitHub is asked only when it found
something and the command qualifies on its own, and all lookups share one
``LOOKUP_BUDGET``: out of time, no exemption.

Scoped to PR create/edit (NOT comments) on purpose, so it does not collide with
the pr-management-triage `security_language_signal` warning comment, which
deliberately quotes the matched text back to the contributor. Discovered by the
agent-guard PreToolUse dispatcher; uses only ``ctx`` + the stdlib.
"""

import os
import re
import shlex
import threading

TRIGGERS = ["gh"]

CVE_RE = re.compile(r"\bCVE-\d{4}-\d{3,}\b", re.IGNORECASE)

# Curated subset of the canonical list in tools/skill-and-tool-validator
# (security_pattern check) — kept narrow to limit false positives.
SECURITY_KEYWORDS = (
    "sql injection",
    "xss",
    "csrf",
    "ssrf",
    "remote code execution",
    "arbitrary code execution",
    "path traversal",
    "directory traversal",
    "privilege escalation",
    "auth bypass",
    "authentication bypass",
    "buffer overflow",
    "heap overflow",
    "use-after-free",
    "security vulnerability",
    "security fix",
    "exploitable",
)

MANIFEST = "project.md"
FRAMEWORK_REPO = "apache/magpie"
_SLUG_RE = re.compile(r"[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._-]*")
_REPO_ARG_RE = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+")
_PR_NUMBER_RE = re.compile(r"[1-9][0-9]*")
# Characters that make the shell expand, substitute, glob, redirect or chain.
_UNSAFE_CHARS = frozenset("$`{}*?[]~<>()\\;&|\n\r")
# Variables that change where, or as whom, gh posts.
_GH_CONTEXT_ENV = ("GH_HOST", "GH_REPO", "GH_CONFIG_DIR")

# gh's own flags for the two subcommands: (long, short) -> takes a value.
_PR_FLAGS = {
    "create": {
        ("--repo", "-R"): True,
        ("--title", "-t"): True,
        ("--body", "-b"): True,
        ("--body-file", "-F"): True,
        ("--base", "-B"): True,
        ("--head", "-H"): True,
        ("--label", "-l"): True,
        ("--assignee", "-a"): True,
        ("--reviewer", "-r"): True,
        ("--milestone", "-m"): True,
        ("--project", "-p"): True,
        ("--template", "-T"): True,
        ("--recover", None): True,
        ("--draft", "-d"): False,
        ("--no-maintainer-edit", None): False,
        ("--dry-run", None): False,
    },
    "edit": {
        ("--repo", "-R"): True,
        ("--title", "-t"): True,
        ("--body", "-b"): True,
        ("--body-file", "-F"): True,
        ("--base", "-B"): True,
        ("--milestone", "-m"): True,
        ("--add-label", None): True,
        ("--remove-label", None): True,
        ("--add-assignee", None): True,
        ("--remove-assignee", None): True,
        ("--add-reviewer", None): True,
        ("--remove-reviewer", None): True,
        ("--add-project", None): True,
        ("--remove-project", None): True,
        ("--remove-milestone", None): False,
    },
}
# Names `gh` reads the body from standard input under.
_STDIN_PATHS = ("-", "/dev/stdin", "/dev/fd/0")
# `--fill` and its variants, or `-f` alone or grouped with other switches.
_FILL_RE = re.compile(r"--fill(-first|-verbose)?(=true)?|-[dew]*f[dew]*")
_MANIFESTS = {}
# Seconds all GitHub lookups of one command may take together.
LOOKUP_BUDGET = 4.0


def _flag_table(sub):
    table = {}
    for (long, short), takes_value in _PR_FLAGS[sub].items():
        table[long] = (long, takes_value)
        if short:
            table[short] = (long, takes_value)
    return table


def _explicit_repo(ctx):
    """The one repository a plain, single `gh pr create|edit` line names, or None.

    Tokenised here from the whole command line, so nothing the agent-guard
    engine skips or normalises can widen the exemption."""
    seg = ctx.seg
    if seg.wrapped or seg.env:
        return None
    line = getattr(seg, "command", "") or ""
    if not line.strip() or any(c in _UNSAFE_CHARS for c in line):
        return None
    tokens = shlex.split(line, posix=True)
    if len(tokens) < 3 or tokens[:2] != ["gh", "pr"] or tokens[2] not in _PR_FLAGS:
        return None
    sub = tokens[2]
    table = _flag_table(sub)
    repos = []
    positionals = []
    i = 3
    while i < len(tokens):
        tok = tokens[i]
        if tok.startswith("--") and "=" in tok:
            name, _, value = tok.partition("=")
            spec = table.get(name)
            if spec is None or not spec[1]:
                return None
        elif tok.startswith("-") and tok != "-":
            spec = table.get(tok)
            if spec is None:
                return None
            value = None
            if spec[1]:
                if i + 1 >= len(tokens):
                    return None
                i += 1
                value = tokens[i]
        else:
            positionals.append(tok)
            i += 1
            continue
        if spec[0] == "--repo":
            repos.append(value)
        i += 1
    if sub == "create" and positionals:
        return None
    if sub == "edit" and (len(positionals) > 1 or any(not _PR_NUMBER_RE.fullmatch(p) for p in positionals)):
        return None
    repo = repos[0] if len(repos) == 1 else None
    if repo is None or not _REPO_ARG_RE.fullmatch(repo):
        return None
    return repo.lower()


def _cell(text, key):
    """The value cell of the `` | `key` | value | `` row of a manifest text, or None."""
    for line in (text or "").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[0] == f"`{key}`":
            return cells[1]
    return None


def _cell_slugs(cell):
    """The ``owner/name`` slugs of a cell that holds nothing else (backticked or
    not, comma or whitespace separated); any other word declares nothing."""
    tokens = [t for t in re.split(r"[\s,]+", (cell or "").replace("`", " ").lower()) if t]
    if tokens and all(_SLUG_RE.fullmatch(t) for t in tokens):
        return set(tokens)
    return set()


def _manifest(ctx, repo):
    """``repo``'s committed manifest from its default branch, or None if unreadable.
    Only a successful read is kept for the rest of the process."""
    if repo not in _MANIFESTS:
        text = ctx.run(
            [
                "gh",
                "api",
                f"repos/{repo}/contents/.apache-magpie-overrides/{MANIFEST}",
                "-H",
                "Accept: application/vnd.github.raw",
            ]
        )
        if text is None:
            return None
        _MANIFESTS[repo] = text
    return _MANIFESTS[repo]


def _github_private(ctx, repo):
    """GitHub's ``visibility`` is ``private``: an ``internal`` repository on
    GitHub Enterprise also reports ``private: true``, and is not private."""
    return (ctx.run(["gh", "api", f"repos/{repo}", "--jq", ".visibility"]) or "").strip() == "private"


def _is_public_side(repo, upstreams, tracker, *, forks=True):
    """The framework repository, an upstream, or (with ``forks``) a fork of one:
    the same name under another owner, except under the tracker's own owner."""
    if repo == FRAMEWORK_REPO or repo in upstreams:
        return True
    owner, name = repo.split("/", 1)
    if not forks or owner == tracker.split("/", 1)[0]:
        return False
    return any(name == up.split("/", 1)[1] for up in upstreams)


def _static_target(ctx):
    """The target, when the command qualifies without asking GitHub anything, else None."""
    if any(os.environ.get(name) for name in _GH_CONTEXT_ENV):
        return None
    repo = _explicit_repo(ctx)
    if not repo or repo == FRAMEWORK_REPO:
        return None
    return repo


def _local_manifest(ctx):
    """The manifest committed at HEAD of the checkout the command runs in (never
    the working tree), or None. The tracker's identity comes from here only."""
    return ctx.run(["git", "show", f"HEAD:.apache-magpie-overrides/{MANIFEST}"])


def _is_private_destination(ctx, repo):
    """Whether ``repo`` is the adopter's tracker, or a repository that tracker lists
    as private (asks git and GitHub). The target's own manifest is never read: a
    repository cannot name itself the tracker."""
    local = _local_manifest(ctx)
    if local is None:
        return False
    trackers = _cell_slugs(_cell(local, "tracker_repo"))
    if len(trackers) != 1:
        return False
    tracker = next(iter(trackers))
    upstreams = _cell_slugs(_cell(local, "upstream_repo"))
    # The tracker's own committed manifest on GitHub (default branch) must name
    # itself the tracker, in both cases; the private_repos listing comes only
    # from it.
    text = _manifest(ctx, tracker)
    if text is None or _cell_slugs(_cell(text, "tracker_repo")) != {tracker}:
        return False
    upstreams |= _cell_slugs(_cell(text, "upstream_repo"))
    if repo == tracker:
        allowed = not _is_public_side(repo, upstreams, tracker, forks=False)
    else:
        allowed = repo in _cell_slugs(_cell(text, "private_repos")) and not _is_public_side(
            repo, upstreams, tracker
        )
    return allowed and _github_private(ctx, repo)


def _exempt(ctx):
    """The exemption, never failing open: any error in it means no exemption.

    The GitHub lookups run only for a command that already qualifies on its own,
    in a daemon thread under one wall-clock budget (``LOOKUP_BUDGET``): a hook
    timeout must never be reached, since some harnesses let the command through
    when a hook times out. Out of budget, the exemption is refused."""
    try:
        repo = _static_target(ctx)
        if repo is None:
            return False
        answer = []

        def _lookup():
            try:
                answer.append(_is_private_destination(ctx, repo) is True)
            except Exception:
                answer.append(False)

        worker = threading.Thread(target=_lookup, daemon=True)
        worker.start()
        worker.join(LOOKUP_BUDGET)
        return bool(answer) and answer[0] is True
    except Exception:
        return False


def _unseen_text(ctx):
    """Where ``gh`` takes a title or body from that this check cannot read, or None:
    standard input, or the commit messages of ``--fill``."""
    if ctx.opt("-F", "--body-file") in _STDIN_PATHS:
        return "a body read from standard input"
    if ctx.gh_subcommand() != ("pr", "create"):
        return None
    if ctx.opt("-t", "--title") and (ctx.opt("-b", "--body") or ctx.opt("-F", "--body-file")):
        return None  # gh prefers both over the commit messages
    words = ctx.argv[: ctx.argv.index("--")] if "--" in ctx.argv else ctx.argv
    if any(_FILL_RE.fullmatch(word) for word in words):
        return "a title or body `--fill` takes from the commit messages"
    return None


def guard(ctx):
    if ctx.gh_subcommand() not in (("pr", "create"), ("pr", "edit")):
        return None
    if ctx.override("MAGPIE_ALLOW_SECURITY_LANG"):
        return None
    unseen = _unseen_text(ctx)
    if unseen and not _exempt(ctx):
        return (
            f"agent-guard[security-language]: this pull request has {unseen}, so it cannot be "
            "checked for a CVE id or security-fix language. Write the text to a file and pass "
            "`--title` and `--body-file <path>`. Override: MAGPIE_ALLOW_SECURITY_LANG=1."
        )
    text = ctx.gh_body(include_title=True, read_files=True)
    if not text:
        return None
    lowered = text.lower()
    hits = []
    cve = CVE_RE.search(text)
    if cve:
        hits.append(cve.group(0))
    hits.extend(kw for kw in SECURITY_KEYWORDS if kw in lowered)
    if hits and _exempt(ctx):
        return None
    if hits:
        return (
            "agent-guard[security-language]: this public PR title/body contains "
            f"security-fix language {sorted(set(hits))}. Per the ASF process, the "
            "security nature of a fix must not appear in public content before the CVE "
            "is announced — neutralise the wording. If disclosure is already public, "
            "override with MAGPIE_ALLOW_SECURITY_LANG=1. A plain `gh pr create|edit "
            "--repo <owner/name>` on the private tracker, or on a private repository "
            "the tracker's committed project.md lists in private_repos, passes."
        )
    return None
