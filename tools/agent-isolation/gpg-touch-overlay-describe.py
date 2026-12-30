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
"""What the touch overlay says a touch is *for*.

The window used to print the command that was blocked, verbatim. That is
the wrong thing to put in front of somebody deciding whether to touch a
key: an agent's command is routinely a `cd` chain, a heredoc and a pipe,
and the part that matters, *which commit is being signed* or *what is
being pushed where*, is buried in it or not in it at all (a rebase names
none of the commits it re-signs). This module turns the command, the
directory it runs in and, when the signing wrapper saw it, the object git
handed to the signer into one sentence of what is happening:

    Sign commit "Fix the release vote tally" on main in magpie
    Push fix/tally to origin (github.com:potiuk/magpie)
    Push fix/tally to pull request #3112 (apache/magpie:docs/principles)

The command itself is never shown. When nothing here recognises it, the
sentence says only that a git operation needs the key, which is still
better than a wall of shell the person has to parse under time pressure.

Imported by both overlay windows (by path: they run with ``python -I``,
which keeps their own directory off ``sys.path``) and runnable on its own
for the tests and for a quick look:

    gpg-touch-overlay-describe.py '<command>' [<cwd>] [<object summary>]

Only the standard library, and git as a subprocess with a short timeout:
the window must come up in well under a second, and a git that hangs on a
network filesystem must cost a less specific sentence, never the window.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
import unicodedata
from collections.abc import Set as AbstractSet

#: What is said when nothing more specific can be.
GENERIC = "A git operation is waiting for your security key"

#: Seconds any one git query may take before its answer is given up on.
GIT_TIMEOUT = 1.5

_SEPARATORS = {"&&", "||", ";", "|", "&", "|&", ";;", "(", ")", "{", "}", "!"}

#: git's global options that take their value as the next word.
_GIT_VALUE_OPTIONS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}

_SSH_PROGRAMS = {"ssh", "scp", "sftp", "sshfs", "rsync"}


# ------------------------------------------------------------ helpers ---


def _git(cwd: str, *args: str) -> str:
    """One line of git's answer, or "" on any failure or timeout."""
    if not cwd or not os.path.isdir(cwd):
        return ""
    try:
        out = subprocess.run(
            ["git", "-C", cwd, *args],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if out.returncode != 0:
        return ""
    return out.stdout.strip().splitlines()[0] if out.stdout.strip() else ""


def _quote(text: str, limit: int = 72) -> str:
    text = " ".join(text.split())
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return f"\u201c{text}\u201d"


def remote_label(url: str) -> str:
    """``host:path`` for a remote URL, never a credential.

    ``git@github.com:apache/magpie.git``, ``ssh://git@github.com/apache/magpie``
    and ``https://user:token@github.com/apache/magpie.git`` all come out as
    ``github.com:apache/magpie``.
    """
    url = url.strip()
    m = re.match(r"^[a-z][a-z0-9+.-]*://(?:[^@/]*@)?([^/:]+)(?::\d+)?/(.*)$", url, re.I)
    if not m:
        m = re.match(r"^(?:[^@/]+@)?([^/:]+):(.*)$", url)
    if not m:
        return url
    host, path = m.group(1), m.group(2)
    path = re.sub(r"\.git/?$", "", path.strip("/"))
    return f"{host}:{path}" if path else host


def _repo_name(cwd: str) -> str:
    """The repository's name: the main checkout's, even from a linked worktree.

    A worktree's own directory is usually a scratch name
    (``/tmp/fixup-3068``); the repository it belongs to is what tells two
    windows apart.
    """
    common = _git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if common:
        common = common.rstrip("/")
        base = os.path.basename(common)
        if base == ".git":
            return os.path.basename(os.path.dirname(common))
        return base.removesuffix(".git")
    top = _git(cwd, "rev-parse", "--show-toplevel")
    return os.path.basename(top) if top else ""


def _short_ref(ref: str) -> str:
    for prefix in ("refs/heads/", "refs/tags/", "refs/"):
        if ref.startswith(prefix):
            return ref[len(prefix) :]
    return ref


def _refspec(spec: str) -> str:
    """``main``, ``HEAD as fix/x`` or ``tag v1``, from a push refspec."""
    spec = spec.lstrip("+")
    if spec in {"--tags", "--all"}:
        return spec.lstrip("-")
    src, sep, dst = spec.partition(":")
    if not sep or _short_ref(src) == _short_ref(dst):
        return _short_ref(src)
    return f"{_short_ref(src)} as {_short_ref(dst)}"


def _branch(cwd: str) -> str:
    return _git(cwd, "branch", "--show-current")


def _where(cwd: str, branch: bool = True) -> str:
    """`` on <branch> in <repo>``, as much of it as git can answer."""
    parts = []
    if branch:
        b = _branch(cwd)
        if b:
            parts.append(f"on {b}")
    repo = _repo_name(cwd)
    if repo:
        parts.append(f"in {repo}")
    return (" " + " ".join(parts)) if parts else ""


def _remote_with_url(cwd: str, remote: str) -> str:
    """``origin (github.com:owner/repo)``, or the bare name or URL."""
    if re.match(r"^[a-z][a-z0-9+.-]*://|^[^/\s]+@[^/\s]+:", remote, re.I):
        return remote_label(remote)
    url = _git(cwd, "remote", "get-url", "--push", remote) or _git(cwd, "remote", "get-url", remote)
    return f"{remote} ({remote_label(url)})" if url else remote


def _default_remote(cwd: str, branch: str) -> str:
    if branch:
        for key in (f"branch.{branch}.pushRemote", "remote.pushDefault", f"branch.{branch}.remote"):
            value = _git(cwd, "config", "--get", key)
            if value:
                return value
    return "origin"


def _read_first_line(path: str, cwd: str) -> str:
    if not path or path == "-":
        return ""
    full = path if os.path.isabs(path) else os.path.join(cwd or ".", path)
    try:
        with open(full, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.strip() and not line.startswith("#"):
                    return line.strip()
    except OSError:
        return ""
    return ""


# ------------------------------------------------------- the command ---


def _split(command: str) -> list[list[str]]:
    """The command's simple commands, each as its words, quotes removed."""
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        words = list(lexer)
    except ValueError:
        words = command.split()
    segments: list[list[str]] = [[]]
    skip_next = False
    for word in words:
        if skip_next:
            skip_next = False
            continue
        if set(word) <= set("&|;()<>") and ("<" in word or ">" in word):
            # A redirection, `2>&1` or `> out.log` or `<<'EOF'`: neither
            # the operator, its target nor the descriptor number before it
            # is an argument of the command.
            if segments[-1] and segments[-1][-1].isdigit():
                segments[-1].pop()
            skip_next = True
            continue
        if word in _SEPARATORS or set(word) <= set("&|;()"):
            segments.append([])
        else:
            segments[-1].append(word)
    return [s for s in segments if s]


def _strip_prefixes(words: list[str]) -> list[str]:
    """Drop leading ``VAR=value`` words and ``env`` / ``command`` / ``exec``."""
    i = 0
    while i < len(words):
        w = words[i]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w):
            i += 1
        elif w in {"env", "command", "exec", "nohup", "time", "sudo"}:
            i += 1
        else:
            break
    return words[i:]


def _name(word: str) -> str:
    return word.rsplit("/", 1)[-1]


def _git_parts(words: list[str], cwd: str) -> tuple[str, str, list[str]] | None:
    """(cwd, subcommand, its arguments) for a git command, honouring ``-C``."""
    i = 1
    while i < len(words):
        w = words[i]
        if w == "-C" and i + 1 < len(words):
            target = words[i + 1]
            cwd = target if os.path.isabs(target) else os.path.join(cwd or ".", target)
            i += 2
        elif w in _GIT_VALUE_OPTIONS and i + 1 < len(words):
            i += 2
        elif w.startswith("-"):
            i += 1
        else:
            return cwd, w, words[i + 1 :]
    return None


def _positionals(args: list[str], value_options: AbstractSet[str] = frozenset()) -> list[str]:
    out, i = [], 0
    while i < len(args):
        a = args[i]
        if a == "--":
            out.extend(args[i + 1 :])
            break
        if a.startswith("-"):
            if a in value_options and i + 1 < len(args):
                i += 1
        else:
            out.append(a)
        i += 1
    return out


def _option_value(args: list[str], *names: str) -> str:
    for i, a in enumerate(args):
        for n in names:
            if a == n and i + 1 < len(args):
                return args[i + 1]
            if n.startswith("--") and a.startswith(n + "="):
                return a[len(n) + 1 :]
            if not n.startswith("--") and a.startswith(n) and len(a) > len(n):
                return a[len(n) :]
    return ""


def _describe_git(cwd: str, sub: str, args: list[str]) -> str:
    if sub == "commit":
        subject = ""
        message = _option_value(args, "-m", "--message")
        if message:
            subject = message.splitlines()[0] if message.strip() else ""
        else:
            subject = _read_first_line(_option_value(args, "-F", "--file"), cwd)
        verb = "Sign the amended commit" if "--amend" in args else "Sign a commit"
        if subject:
            return f"Sign commit {_quote(subject)}{_where(cwd)}"
        return f"{verb}{_where(cwd)}"
    if sub == "tag":
        names = _positionals(args, {"-m", "--message", "-F", "--file", "-u", "--local-user", "--cleanup"})
        return f"Sign tag {names[0]}{_where(cwd, branch=False)}" if names else f"Sign a tag{_where(cwd, branch=False)}"
    if sub in {"rebase", "cherry-pick", "revert", "am", "merge"}:
        return f"Sign the commits git {sub} writes{_where(cwd)}"
    if sub == "push":
        pos = _positionals(args, {"--repo", "--push-option", "-o", "--receive-pack", "--exec"})
        branch = _branch(cwd)
        remote = pos[0] if pos else _default_remote(cwd, branch)
        refs = pos[1:]
        if "--delete" in args or "-d" in args or any(r.startswith(":") for r in refs):
            what = ", ".join(_short_ref(r.lstrip(":")) for r in refs) or "a branch"
            return f"Delete {what} on {_remote_with_url(cwd, remote)}"
        what = ", ".join(_refspec(r) for r in refs) if refs else (branch or "the current branch")
        if "--tags" in args:
            what += " and tags" if refs or branch else "tags"
        force = any(a in {"-f", "--force"} or a.startswith("--force-with-lease") for a in args)
        verb = "Force-push" if force else "Push"
        return f"{verb} {what} to {_remote_with_url(cwd, remote)}"
    if sub in {"fetch", "pull"}:
        pos = _positionals(args, {"--depth", "--shallow-since", "--upload-pack", "-j", "--jobs"})
        branch = _branch(cwd)
        remote = pos[0] if pos else (_git(cwd, "config", "--get", f"branch.{branch}.remote") if branch else "") or "origin"
        if sub == "pull":
            return f"Pull into {branch or 'the current branch'} from {_remote_with_url(cwd, remote)}"
        return f"Fetch from {_remote_with_url(cwd, remote)}"
    if sub == "clone":
        pos = _positionals(args, {"-b", "--branch", "--depth", "-o", "--origin", "-c", "--config", "--reference"})
        return f"Clone {remote_label(pos[0])}" if pos else "Clone a repository"
    if sub in {"ls-remote", "remote", "submodule", "archive", "send-pack", "fetch-pack", "lfs", "subtree", "svn", "maintenance", "request-pull"}:
        return f"Contact a remote for git {sub}{_where(cwd, branch=False)}"
    return ""


#: Options of ``uv run`` / ``uvx`` that take a value, so the word after
#: them is not the program.
_UV_VALUE_OPTIONS = frozenset({"--project", "--from", "--with", "--python", "-p", "--directory", "--package"})


def _vetted_git_index(words: list[str]) -> int:
    """Where ``vetted-op-git`` sits when it is the program being run, else -1.

    Only as the program: bare, behind the launcher (``…/launcher/vetted-op
    vetted-op-git``), or started by ``uv run --project X`` / ``uvx --from X``.
    A ``vetted-op-git`` that is only an argument -- ``echo vetted-op-git
    git-push-pr-head …`` -- must not dress another command up as a vetted
    push in the window.
    """
    prog = _name(words[0])
    if prog == "vetted-op-git":
        return 0
    if prog == "vetted-op" and len(words) > 1 and words[1] == "vetted-op-git":
        return 1
    if prog in {"uv", "uvx"}:
        i = 1
        if prog == "uv":
            if len(words) < 2 or words[1] != "run":
                return -1
            i = 2
        while i < len(words) and words[i].startswith("-"):
            i += 1 if "=" in words[i] or words[i] not in _UV_VALUE_OPTIONS else 2
        if i < len(words) and words[i] == "vetted-op-git":
            return i
    return -1


def _describe_vetted_git(words: list[str], cwd: str) -> str:
    """The vetted git operations, by their fixed positional shapes."""
    i = _vetted_git_index(words)
    if i < 0:
        return ""
    rest = words[i + 1 :]
    pos, j = [], 0
    while j < len(rest):
        if rest[j] in {"--caller", "--policy-from", "--config"} and j + 1 < len(rest):
            j += 2
            continue
        if not rest[j].startswith("-"):
            pos.append(rest[j])
        j += 1
    if not pos:
        return ""
    op, a = pos[0], pos[1:]
    repo = os.path.basename(a[0].rstrip("/")) if a else ""
    in_repo = f" in {repo}" if repo else ""
    if op == "git-push-pr-head" and len(a) >= 5:
        return f"Push {a[1]} to pull request #{a[2]} ({a[3]}:{a[4]})"
    if op == "git-push-branch" and len(a) >= 4:
        return f"Push {a[1]} to {a[2]}/{a[3]}"
    if op == "git-delete-fork-branch" and len(a) >= 2:
        return f"Delete branch {a[1]} on your fork"
    if op == "git-commit":
        subject = _read_first_line(a[1], cwd) if len(a) >= 2 else ""
        return f"Sign commit {_quote(subject)}{in_repo}" if subject else f"Sign a commit{in_repo}"
    if op == "git-fast-forward-pr" and len(a) >= 2:
        return f"Push pull request #{a[1]} to its release test branch on upstream"
    if op in {"git-rebase", "git-cherry-pick", "git-backport-pick", "git-merge-upstream"}:
        return f"Sign the commits {op.removeprefix('git-')} writes{in_repo}"
    if op in {"git-fetch", "git-worktree-sync"}:
        return f"Fetch{' ' + a[1] if len(a) >= 2 else ''}{in_repo}"
    # Local operations, but they may first ask upstream's branch what its
    # agent configuration is; that is what the key is for.
    before = {
        "git-worktree-add": "adding a worktree",
        "git-switch": "switching branch",
        "git-switch-create": "creating a branch",
    }.get(op)
    if before:
        return f"Check upstream before {before}{in_repo}"
    if op == "git-pr-create":
        return f"Open a pull request{' for ' + a[1] if len(a) >= 2 else ''}"
    return f"Run the vetted git operation {op}{in_repo}"


def _describe_gh(words: list[str]) -> str:
    pos = [w for w in words[1:] if not w.startswith("-")]
    if pos[:2] == ["repo", "clone"] and len(pos) >= 3:
        return f"Clone {pos[2]}"
    if pos[:2] in (["repo", "fork"], ["repo", "create"], ["repo", "sync"]):
        return f"gh repo {pos[1]}: reach GitHub over ssh"
    if (pos[:2] in (["pr", "checkout"], ["pr", "co"]) and len(pos) >= 3) or (pos[:1] == ["co"] and len(pos) >= 2):
        number = pos[2] if pos[0] == "pr" else pos[1]
        return f"Fetch pull request #{number.lstrip('#')}"
    if pos[:2] == ["pr", "create"]:
        return "Push the branch for a new pull request"
    return ""


def _describe_ssh(words: list[str]) -> str:
    prog = _name(words[0])
    pos = _positionals(words[1:], {"-p", "-P", "-i", "-l", "-o", "-F", "-J", "-e", "-S", "-b", "-c", "-L", "-R", "-D", "-W"})
    remote = next((p for p in pos if ":" in p and not p.startswith("/")), "")
    host = (remote.split(":", 1)[0] if remote else (pos[0] if pos else "")).split("@")[-1]
    if prog == "ssh":
        return f"Log in to {host} over ssh" if host else "Open an ssh connection"
    return f"Copy files over ssh with {host}" if host else f"Copy files over ssh ({prog})"


def describe_command(command: str, cwd: str = "") -> str:
    """The sentence for a command, or "" when nothing in it is recognised."""
    return _join(_operations(command, cwd))


def _join(operations: list[str]) -> str:
    """One line for one operation; several are counted and listed in order.

    The window is a consent prompt: naming only the first of `git commit
    && git push other` would put "Sign commit" over a touch the push asks
    for. The count leads, so a line the window has to cut still says that
    there is more than one thing waiting.
    """
    if len(operations) <= 1:
        return operations[0] if operations else ""
    return f"{len(operations)} operations: " + "; then ".join(operations)


def _operations(command: str, cwd: str = "") -> list[str]:
    """What each simple command in ``command`` that reaches a key does, in order.

    A ``cd`` before a command moves the directory every git question after
    it is asked in. Repeats are listed once.
    """
    found: list[str] = []
    for text in _each_operation(command, cwd):
        if text and text not in found:
            found.append(text)
    return found


def _each_operation(command: str, cwd: str):
    for words in _split(command):
        words = _strip_prefixes(words)
        if not words:
            continue
        prog = _name(words[0])
        if prog == "cd" and len(words) >= 2:
            target = os.path.expanduser(words[1])
            cwd = target if os.path.isabs(target) else os.path.join(cwd or ".", target)
            continue
        if prog in {"git", "git\"", "git'"}:
            parts = _git_parts(words, cwd)
            if parts:
                yield _describe_git(*parts)
            continue
        if _vetted_git_index(words) >= 0:
            yield _describe_vetted_git(words, cwd)
            continue
        if prog == "gh":
            yield _describe_gh(words)
            continue
        if prog in _SSH_PROGRAMS:
            yield _describe_ssh(words)
        elif prog in {"gpg", "gpg2"}:
            yield "Sign with gpg"
        elif prog == "ssh-keygen" and "sign" in words:
            yield "Sign with ssh-keygen"
        elif prog == "ssh-add":
            yield "List or use the keys in your ssh agent"


# ------------------------------------------------- the signed object ---


def describe_object(summary: str) -> str:
    """The sentence for what the wrapper saw git hand the signer.

    ``summary`` is ``<kind>\\t<detail>``: ``commit`` and its subject,
    ``tag`` and its name, or ``push`` for a signed push certificate.
    """
    kind, _, detail = summary.partition("\t")
    detail = detail.strip()
    if kind == "commit":
        return f"Sign commit {_quote(detail)}" if detail else "Sign a commit"
    if kind == "tag":
        return f"Sign tag {detail}" if detail else "Sign a tag"
    if kind == "push":
        return "Sign the push certificate"
    return ""


def describe(command: str, cwd: str = "", signed: str = "") -> str:
    """One sentence for the window: what the touch is for, never the command."""
    from_object = describe_object(signed) if signed else ""
    operations = _operations(command, cwd) if command else []
    if not from_object:
        return _clean(_join(operations)) or GENERIC
    # The object names what is being signed, so it stands in for the
    # command's signing operations; whatever else the command does -- a
    # push after the commit -- is still listed.
    signing = [op for op in operations if op.startswith("Sign")]
    others = [op for op in operations if not op.startswith("Sign")]
    where = _where(cwd) if cwd else ""
    signed_text = f"{from_object}{where}"
    if len(signing) == 1 and signing[0].startswith("Sign the commits "):
        verb = signing[0].split(" writes", 1)[0].removeprefix("Sign the commits ")
        signed_text = f"{from_object} ({verb}){where}"
    return _clean(_join([signed_text, *others]))


#: Unicode categories that never belong in the window: control characters
#: and format characters, which include the bidirectional overrides that can
#: make a branch name or commit subject render as different text.
_HIDDEN_CATEGORIES = frozenset({"Cc", "Cf", "Co", "Cs"})


def _clean(text: str) -> str:
    """Drop control, format and bidi characters and collapse whitespace.

    Every field in the sentence -- a subject, a branch, a remote, a tag --
    comes from the repository or the command, which the agent may have
    written. What reaches the window is plain, single-line, left-to-right
    text, so it reads as what it is.
    """
    text = "".join(c for c in text if unicodedata.category(c) not in _HIDDEN_CATEGORIES or c in "\t\n")
    return " ".join(text.split())


def main(argv: list[str]) -> int:
    command = argv[1] if len(argv) > 1 else ""
    cwd = argv[2] if len(argv) > 2 else ""
    signed = argv[3] if len(argv) > 3 else ""
    print(describe(command, cwd, signed))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
