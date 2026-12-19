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
- ``ctx.private_destination`` (the agent-guard engine's one implementation
  of the trust rule) accepts the repository: it is the tracker that the
  manifest committed at HEAD of the checkout names, and whose own manifest on
  GitHub's default branch names itself, or a repository that GitHub manifest
  lists in ``private_repos``; it is not the framework repository, an
  ``upstream_repo`` or a fork of one outside the tracker's owner; GitHub
  reports it ``private``; and every lookup finishes within the engine's one
  wall-clock budget. The target's own manifest is never read, so a repository
  cannot name itself the tracker or list itself.

The keyword scan runs first; git and GitHub are asked only when it found
something and the command qualifies on its own.

Scoped to PR create/edit (NOT comments) on purpose, so it does not collide with
the pr-management-triage `security_language_signal` warning comment, which
deliberately quotes the matched text back to the contributor. Discovered by the
agent-guard PreToolUse dispatcher; uses only ``ctx`` + the stdlib.
"""

import os
import re
import shlex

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


def _static_target(ctx):
    """The target, when the command qualifies without asking GitHub anything, else None."""
    if any(os.environ.get(name) for name in _GH_CONTEXT_ENV):
        return None
    return _explicit_repo(ctx)


def _exempt(ctx):
    """The exemption, never failing open: any error in it means no exemption.
    ``ctx.private_destination`` asks git and GitHub only for a command that
    already qualifies on its own."""
    try:
        repo = _static_target(ctx)
        return repo is not None and ctx.private_destination(repo) is True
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
