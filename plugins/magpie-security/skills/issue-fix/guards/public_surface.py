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

"""Public-surface scrub (skill-contributed agent-guard guard).

Blocks a command that would publish a disclosure term before the coordinated
disclosure: a CVE id, the bare word, a vulnerability class, security-fix
framing (the canonical list is ``DEFAULT_TERMS`` in
``tools/vcs/src/magpie_vcs/publication.py``, which ``ctx.forbidden_terms``
scans with). The public surfaces are:

- ``git commit`` (message, ``-F`` file, trailers), ``git tag`` (name and
  message), ``git merge`` (refs and message);
- ``gh pr create|edit|review|comment|merge|close``,
  ``gh issue create|edit|comment|close``, ``gh release create`` (title,
  body, notes, comment, subject, tag, the ``--attach`` value, whose alt text
  or file name gh adds to the body, and the files those flags name), and
  the ``new`` alias ``gh`` gives each ``create``;
- ``gh api`` writes (every field value, ``@file`` and ``--input`` file);
- any other verb of ``gh pr|issue|release|gist|repo`` that does not only read,
  and a ``pr|issue|...`` command whose verb cannot be read: every word of it is
  scanned, and every word naming a file is read.

Flags are read as ``gh`` reads them: in a cluster of short flags (``-pd``)
the first that takes a value takes the rest of the word or the next word,
and a lone short flag that takes a value takes the next word, whether the
guard reads it or not.
The shell's redirections are taken out of the command first: the words the
engine read with an unquoted operator (``Segment.redirections``), and the
file after an operator that stands alone. Their words are scanned all the
same. A quoted word that only looks like one (``"<!-- x -->"``, ``'>'``) is an
argument like any other.

A file a flag names must be read; one that cannot be read blocks, and only a
regular file of at most ``MAX_FILE_BYTES`` is read (a FIFO, a device or a
larger file is unreadable). So must a file ``gh`` uploads
(:data:`GH_UPLOAD_VERBS`); a plain upload name with no file behind it is
skipped, since ``gh`` then fails before it uploads anything, and a pattern
the shell or ``gh`` expands (``*``, ``?``, ``[``), a name starting with ``~``
and a relative name in an unknown directory fail closed. Any other word
that names a file that exists, other than a directory, is read the same way.
A ``-`` the command reads as its input (``-F -``, ``--body-file -``,
``--notes-file -``, the file of a ``gh gist create|edit``), and a
``gh gist create`` that names no file, which uploads its input, read the
files ``<`` redirections name (``/dev/null`` reads as empty): bash reads the
last, zsh each in turn, so the guard reads them all; a ``<`` on
another descriptor (``3<``) is not that input. The descriptor rule is bash's:
zsh reads a descriptor of more than one digit (``10<``) or one a line
continuation joins to its operator as an argument, and bash 3.2 a ``{name}``
one, so those make the command dynamic. Where ``gh``
opens a file named ``-`` (a release asset, ``gh gist edit -a -``), that
file is read.
A command whose text the guard cannot see before
it runs is *dynamic input* and blocks whatever it says: a variable, a
substitution, the command's own input under any other name or from anywhere
else (``-``, ``/dev/stdin``, ``/dev/fd/N``, ``/proc/<pid>/fd/N``), a heredoc,
zsh's numeric glob (``<->``), ``--fill``, ``--amend`` without a message, ``-C`` / ``--fixup`` reuse, a brace
expansion, a wrapper (``nohup``, ``timeout``, ``sudo``, ``bash -c``,
``eval``, ...), and a file an earlier command on the line may have written
(any command but a short read-only list, and any output redirection).

Exemptions narrow the scan, so they rest only on what the agent cannot write
(``ctx.private_destination`` and ``ctx.verified_upstreams``, the engine's one
implementation of that rule), and only for a command whose destination is
certain (a *simple* ``gh`` command, or a ``git`` / ``gh`` command in a known,
unredirected checkout), under no inherited variable that changes where or as
whom ``gh`` posts:

- the destination is the adopter's private tracker, or a private repository
  the tracker's committed manifest lists in ``private_repos``;
- the destination is unrelated to the project: neither an ``upstream_repo``
  that the tracker's manifest on GitHub establishes (local manifests may only
  add upstreams) nor a fork of one.

The destination is an explicit target written as a plain ``owner/name``, or,
for a ``git commit|tag|merge`` with none, every repository ``git remote -v``
names in its checkout (``ctx.remote_repositories``); a ``gh`` command without
a target never passes on its remotes, and nothing passes on remotes where the
harness named no directory (``ctx.cwd_assumed``).

On a command aimed at the framework repository (an explicit target, or the
directory's remote with nothing redirecting it), the framework's own exact
names (``generate-cve-json``) are not reported, and, for a simple ``gh``
command, nor is the bare word ``CVE``.

``MAGPIE_ALLOW_EMBARGO_TERMS=1`` (exactly ``1``) in the hook's environment,
set by whoever starts the agent, turns the scrub off; written on the command
line it does nothing. Any error in the evaluation blocks. Uses only ``ctx`` and the stdlib.
"""

import os
import re
import shlex
import stat

TRIGGERS = ["git", "gh", "opaque-wrapper"]

OVERRIDE = "MAGPIE_ALLOW_EMBARGO_TERMS"
#: The largest file the guard reads; a larger one counts as unreadable.
MAX_FILE_BYTES = 1024 * 1024
PREFIX = "agent-guard[public-surface]"

#: Variables that change where, or as whom, ``gh`` posts. Set for the command,
#: or inherited (``HOME`` aside), they remove every exemption: the lookups that
#: confirm one would run under them as well.
GH_CONTEXT_ENV = (
    "GH_HOST",
    "GH_CONFIG_DIR",
    "GH_ENTERPRISE_TOKEN",
    "GITHUB_ENTERPRISE_TOKEN",
    "HOME",
    "XDG_CONFIG_HOME",
)

#: ``gh`` flags with the same arity in every gh command: the only ones a simple
#: command may carry besides its one repository flag. Short flags that mean
#: different things in different commands (``-a``, ``-c``, ``-d``, ``-f``, ...)
#: are in neither set, so they make a command not simple, and it is scanned.
GH_VALUE_FLAGS = frozenset(
    {
        "-t", "--title", "-b", "--body", "-F", "--body-file", "-B", "--base", "-H", "--head",
        "-T", "--template", "--assignee", "--reviewer", "--milestone", "--project", "--label",
        "--add-label", "--remove-label", "--add-assignee", "--remove-assignee", "--add-reviewer",
        "--remove-reviewer", "--add-project", "--remove-project", "--field", "--raw-field", "-X",
        "--method", "--header", "--input", "--jq", "--notes", "--notes-file", "--attach",
    }
)  # fmt: skip
GH_BOOL_FLAGS = frozenset(
    {
        "--draft", "--web", "--editor", "--fill", "--fill-first", "--fill-verbose",
        "--dry-run", "--no-maintainer-edit", "--yes", "--approve", "--request-changes",
    }
)  # fmt: skip
#: ``gh`` verbs that upload the files their positional words name, with how many
#: leading positional words are not files (the gist id, the release tag) and
#: the flags whose value is not a file. ``-a`` / ``--add`` of ``gh gist edit``
#: names a file it uploads too.
GH_UPLOAD_VERBS = {
    ("gist", "create"): (0, frozenset({"-d", "--desc", "-f", "--filename"})),
    ("gist", "edit"): (1, frozenset({"-d", "--desc", "-f", "--filename", "-r", "--remove"})),
    ("release", "upload"): (1, frozenset()),
    ("release", "create"): (1, frozenset({"-t", "--title", "-n", "--notes", "-F", "--notes-file",
                                          "--target", "--discussion-category", "--notes-start-tag"})),
}  # fmt: skip
#: The aliases ``gh`` lists for the verbs above that publish, read as those verbs.
GH_VERB_ALIASES = {
    ("pr", "new"): "create",
    ("issue", "new"): "create",
    ("release", "new"): "create",
    ("gist", "new"): "create",
    ("repo", "new"): "create",
}
#: Groups whose verb must be known for the command to be read; otherwise every word is scanned.
GH_VERB_GROUPS = frozenset({"pr", "issue", "release", "gist", "repo"})
READ_ONLY_GH_VERBS = frozenset({"view", "list", "status", "diff"})
GH_API_VALUE_FLAGS = frozenset(
    {"--input", "-f", "-F", "--field", "--raw-field", "-H", "--header", "-X", "--method",
     "-q", "--jq", "-t", "--template", "--cache", "-p", "--preview"}
)  # fmt: skip
#: The short flags of ``gh api`` that take a value (``-i`` is the one that does not).
GH_API_VALUE_LETTERS = "fFHXqtp"
GH_API_NON_REPO_ROUTES = frozenset(
    {"orgs", "users", "user", "teams", "gists", "notifications", "search", "rate_limit", "emojis",
     "events", "feeds", "issues", "markdown", "meta", "app", "installations"}
)  # fmt: skip

#: Commands that neither write a file nor change what a later command reads:
#: after any other command on the line, a file a later command names is dynamic.
SAFE_READONLY_COMMANDS = frozenset(
    {"cd", "pushd", "popd", "dirs", "pwd", "test", "[", "echo", "printf", "cat", "ls", "true",
     "false", ":", "export", "set", "unset", "readonly"}
)  # fmt: skip
#: Prefixes that run their argument as the command and change nothing else.
TRANSPARENT_PREFIXES = frozenset({"env", "command", "builtin"})
RESERVED_WORDS = frozenset({"then", "do", "else", "elif", "!", "if", "while", "until", "{", "}"})

_ASSIGNMENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*", re.DOTALL)
_SLUG_RE = re.compile(r"[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._-]*")
_PR_URL_RE = re.compile(
    r"https?://github\.com/([a-z0-9_.-]+/[a-z0-9_.-]+)/(?:pull|issues)/\d+", re.IGNORECASE
)
_UNSIMPLE_RE = re.compile(r"[$`{}*?\[]")
#: A pattern the shell, or gh itself, expands to the files it names.
_PATTERN_RE = re.compile(r"[*?\[]")
#: A redirection word: its descriptor (a number, ``{name}`` or ``&``), operator
#: and file (or, when the operator stands alone, the next word is the file).
_REDIRECT_RE = re.compile(
    r"(\d*|&|\{[A-Za-z_][A-Za-z0-9_]*\})(<<<|<<-|<<|<>|<&|<|>>|>&|>\||>)(.*)", re.DOTALL
)
# A digit a line continuation joins to the redirection operator after it
# (`2\<newline><`): zsh reads the digit as an argument, bash as a descriptor.
_JOINED_DESCRIPTOR_RE = re.compile(r"\d(?:\\\n)+(?:\d|\\\n)*[<>]")


class Parsed:
    """What one command publishes, as read from its words."""

    def __init__(self):
        self.public = False
        self.kind = ""
        self.texts = []
        self.files = []  # named by a file flag: must be read
        self.optional_files = []  # may name a file: read when they do
        self.upload_files = []  # a file gh uploads: read whenever it exists
        # the files `<` redirections give the command as its input, or "-" when
        # the input comes from elsewhere (a heredoc, a here-string, a descriptor)
        self.stdin = None
        self.dynamic = False
        self.wrapped = False
        self.target = None
        self.gh_simple = False
        self.graphql_mutation = False
        self.api_endpoint = None
        self.api_method = None
        self.git_dir = False
        self.sets_gh_context = False
        self.prefixed = False  # behind `env` / `command` / `builtin`


# --------------------------------------------------------------------------- #
# Reading the command
# --------------------------------------------------------------------------- #


def dynamic_constructs(source):
    """Whether ``source`` holds an expansion the shell performs: a substitution,
    ``$NAME`` / ``${...}`` outside single quotes, a process substitution, a
    heredoc or zsh's numeric glob (``<->``, ``<1-9>``) outside quotes."""
    source = source.replace("\\\n", "")
    single = double = escaped = False
    for i, char in enumerate(source):
        if escaped:
            escaped = False
            continue
        if char == "\\" and not single:
            escaped = True
            continue
        if char == "'" and not double:
            single = not single
            continue
        if char == '"' and not single:
            double = not double
            continue
        if single:
            continue
        nxt = source[i + 1 : i + 2]
        if char == "`" or (char == "$" and (nxt in ("(", "{", "=") or re.match(r"[A-Za-z_]", nxt))):
            return True
        if not double and char == "<" and (nxt in ("<", "(") or re.match(r"<\d*-\d*>", source[i:])):
            return True
    return False


def shell_active_text(source):
    """The parts of ``source`` the shell may still rewrite: everything outside
    quotes, plus ``$`` and backticks inside double quotes."""
    out = []
    quote = None
    i = 0
    while i < len(source):
        c = source[i]
        if quote == "'":
            if c == "'":
                quote = None
        elif quote == '"':
            if c == "\\":
                i += 1
            elif c == '"':
                quote = None
            elif c in "$`":
                out.append(c)
        elif c in "'\"":
            quote = c
        else:
            out.append(c)
        i += 1
    return "".join(out)


def unquoted_brace_expansion(source):
    """Whether bash would brace-expand part of ``source`` (``{a,b}``, ``{1..3}``)."""
    quote = None
    depth = 0
    expands = False
    i = 0
    while i < len(source):
        c = source[i]
        if quote:
            if c == "\\" and quote == '"':
                i += 1
            elif c == quote:
                quote = None
        elif c == "\\":
            i += 1
        elif c in "'\"":
            quote = c
        elif c == "{":
            depth += 1
        elif c == "}" and depth > 0:
            depth -= 1
            if expands:
                return True
        elif depth > 0 and (c == "," or (c == "." and source[i + 1 : i + 2] == ".")):
            expands = True
        i += 1
    return False


def wrapper_word(seg):
    """The wrapper an engine-unwrapped segment ran behind, or None when it was
    none or only ``env`` / ``command`` / ``builtin``; ``"-c"`` for the string
    of a shell ``-c`` or an ``eval``."""
    if not seg.wrapped:
        return None
    try:
        words = shlex.split(seg.source)
    except ValueError:
        return "unparsable"
    skipped = False
    i = 0
    while i < len(words):
        word = words[i]
        if word in RESERVED_WORDS or _ASSIGNMENT_RE.fullmatch(word):
            i += 1
            continue
        if os.path.basename(word) in TRANSPARENT_PREFIXES:
            skipped = True
            i += 1
            while i < len(words) and words[i].startswith("-") and words[i] != "-":
                if words[i] in ("-u", "-C", "--unset", "--chdir"):
                    i += 1
                i += 1
            continue
        name = os.path.basename(word).lower().removesuffix(".exe")
        if name in ("git", "gh"):
            return None if skipped else "-c"
        return name
    return "unparsable"


def _value(tokens, i):
    return tokens[i + 1] if i + 1 < len(tokens) else None


def _stdin_like(path):
    """Whether ``path`` names the command's own input (``-``, ``/dev/stdin``,
    ``/dev/fd/N``, ``/proc/<pid>/fd/N``): the hook cannot read what the
    command will, its own input already spent on the hook event."""
    if path == "-":
        return True
    norm = os.path.normpath(path) if path.startswith("/") else path
    return bool(re.fullmatch(r"/dev/(?:stdin|fd/[^/]+)|/proc/[^/]+/fd/[^/]+", norm))


def _file(result, value):
    """A file a flag names. Its ``-`` is the command's input, read from the file a
    ``<`` redirections name."""
    if value == "-" and result.stdin not in (None, "-"):
        result.files.extend(result.stdin)
    elif _stdin_like(value):
        result.dynamic = True
    else:
        result.files.append(value)


def _short_flag(tok, letters):
    """A cluster of short flags as pflag reads it (``-pd x`` is ``-p -d x``):
    ``tok`` from its first letter in ``letters`` (the flags that take a value)
    on, the rest of the word being that flag's value (``-pdx`` is ``-dx``).
    ``tok`` itself when it is no cluster or no letter of it takes a value."""
    if len(tok) < 3 or tok[0] != "-" or tok[1] == "-":
        return tok
    for j in range(1, len(tok)):
        if tok[j] == "=":
            break  # the rest is the value of the flag before it, which takes none
        if tok[j] in letters:
            return "-" + tok[j:]
    return tok


def strip_redirections(tokens, redirections, result, source=""):
    """``tokens`` without the shell's redirections, which the command never sees.

    ``redirections`` holds the indices of the words the engine read with an
    unquoted operator (``Segment.redirections``): each is taken out with, when
    its operator stands alone, the word after it. A quoted word that only looks
    like one (``"<!-- x -->"``, ``'>'``) is an argument like any other. The words
    taken out are scanned all the same. The files every ``<`` (or ``0<``,
    ``00<``, ``<>``) names are ``result.stdin``: bash reads the last of them, zsh all of
    them in turn, so each is scanned. A heredoc, a here-string or ``<&`` among
    them gives an input the guard cannot read, and a ``3<`` another descriptor.
    The shells disagree on a descriptor of more than one digit (``10<``,
    ``00<``), one a line continuation joins to its operator (``2\\<newline><``),
    and a ``{name}`` one: zsh reads the first two, bash 3.2 the last, as an
    argument and a redirection of the command's input, so each makes the
    command dynamic. When the words as written are not known (``redirections`` is
    None), a word that looks like a redirection makes the command dynamic."""
    if redirections is None:
        if any(_REDIRECT_RE.fullmatch(tok) for tok in tokens[1:]):
            result.dynamic = True
        return tokens
    out = tokens[:1]
    i = 1
    while i < len(tokens):
        tok = tokens[i]
        if i not in redirections:
            out.append(tok)
            i += 1
            continue
        redirect = _REDIRECT_RE.fullmatch(tok)
        if not redirect:
            # a redirection this guard does not read
            result.dynamic = True
            i += 1
            continue
        fd, op, target = redirect.groups()
        if fd not in ("", "&") and (len(fd) > 1 or _JOINED_DESCRIPTOR_RE.search(source)):
            result.dynamic = True
        words = [tok]
        if not target and i + 1 < len(tokens):
            target = tokens[i + 1]
            words.append(target)
            i += 1
        result.texts.extend(words)
        if op[0] == "<" and fd.strip("0") == "" and result.stdin != "-":
            result.stdin = [*(result.stdin or []), target] if op in ("<", "<>") and target else "-"
        i += 1
    return out


def _message_and_file_flags(tokens, i, result):
    """``-m`` / ``--message`` / ``-F`` / ``--file`` and clustered ``-am`` of
    ``git commit|tag|merge``; the index of the last token used, or ``i``."""
    tok = tokens[i]
    nxt = _value(tokens, i)
    if tok in ("-F", "--file"):
        if nxt is not None:
            _file(result, nxt)
            return i + 1
        return i
    if tok.startswith("--file="):
        _file(result, tok[len("--file=") :])
        return i
    if tok.startswith("-F") and len(tok) > 2:
        _file(result, tok[2:])
        return i
    if tok in ("-m", "--message"):
        if nxt is not None:
            result.texts.append(nxt)
            return i + 1
        return i
    if tok.startswith("--message="):
        result.texts.append(tok[len("--message=") :])
        return i
    if tok.startswith("-m") and len(tok) > 2:
        result.texts.append(tok[2:])
        return i
    if tok.startswith("-") and not tok.startswith("--") and ("m" in tok or "F" in tok):
        m, f = tok.find("m"), tok.find("F")
        if m != -1:
            if m < len(tok) - 1:
                result.texts.append(tok[m + 1 :])
            elif nxt is not None:
                result.texts.append(nxt)
                return i + 1
        elif f < len(tok) - 1:
            _file(result, tok[f + 1 :])
        elif nxt is not None:
            _file(result, nxt)
            return i + 1
    return i


def _text_flag(tokens, i, result, short, long):
    """A ``short`` / ``long`` text flag (``-t x``, ``-tx``, ``--title=x``)."""
    tok = tokens[i]
    nxt = _value(tokens, i)
    if tok in (short, long) and nxt is not None:
        result.texts.append(nxt)
        return i + 1
    if short and tok.startswith(short) and len(tok) > 2:
        result.texts.append(tok[2:])
        return i
    if tok.startswith(long + "="):
        result.texts.append(tok[len(long) + 1 :])
        return i
    return i


def _file_flag(tokens, i, result, long):
    """``-F`` or ``long`` naming a file, in every spelling."""
    tok = tokens[i]
    nxt = _value(tokens, i)
    if tok in ("-F", long) and nxt is not None:
        _file(result, nxt)
        return i + 1
    if tok.startswith("-F") and len(tok) > 2:
        _file(result, tok[2:])
        return i
    if tok.startswith(long + "="):
        _file(result, tok[len(long) + 1 :])
        return i
    return i


def _flags(tokens, start, result, readers, letters):
    """Run ``readers`` over ``tokens`` from ``start``, as pflag reads them:
    ``letters`` are every short flag of the verb that takes a value, so in a
    cluster the first of them takes the rest of the word or the next word
    (:func:`_short_flag`). Each reader gets only the flags it reads; a lone
    short flag no reader reads (``-H feat``) takes the next word as well."""
    i = start
    while i < len(tokens):
        short = _short_flag(tokens[i], letters)
        view = tokens if short == tokens[i] else [*tokens[:i], short, *tokens[i + 1 :]]
        for read in readers:
            nxt = read(view, i, result)
            if nxt != i:
                i = nxt
                break
        else:
            if len(short) == 2 and short[0] == "-" and short[1] in letters:
                i += 1
        i += 1


# The long `gh pr create` flags that take the next word as their value.
_PR_CREATE_LONG_VALUES = frozenset({
    "--assignee", "--base", "--body", "--body-file", "--head", "--label", "--milestone",
    "--project", "--recover", "--repo", "--reviewer", "--template", "--title",
})  # fmt: skip


def _fills(tokens, letters):
    """Whether a `gh pr create` takes its title or body from the commit messages:
    `--fill` and its variants, or `-f` alone or in a cluster, as a flag and not
    as the value of another (`-t -df` is a title)."""
    i = 3
    while i < len(tokens):
        tok = tokens[i]
        if tok == "--":
            return False
        if tok == "--fill" or tok.startswith("--fill-"):
            return True
        short = _short_flag(tok, letters + "f")
        if short.startswith("-f"):
            return True
        if tok in _PR_CREATE_LONG_VALUES or (len(short) == 2 and short[0] == "-" and short[1] in letters):
            i += 1
        i += 1
    return False


def _title(tokens, i, result):
    return _text_flag(tokens, i, result, "-t", "--title")


def _body(tokens, i, result):
    nxt = _text_flag(tokens, i, result, "-b", "--body")
    return nxt if nxt != i else _file_flag(tokens, i, result, "--body-file")


def _comment(tokens, i, result):
    return _text_flag(tokens, i, result, "-c", "--comment")


def _notes(tokens, i, result):
    nxt = _text_flag(tokens, i, result, "-n", "--notes")
    return nxt if nxt != i else _file_flag(tokens, i, result, "--notes-file")


def _subject(tokens, i, result):
    return _text_flag(tokens, i, result, "-t", "--subject")


def _attach(tokens, i, result):
    """``--attach <file>#<alt text>``: gh adds the file to the body under its
    alt text, or under the file name when there is none. The whole value is
    scanned."""
    return _text_flag(tokens, i, result, None, "--attach")


#: The ``gh`` verbs whose flags the guard reads: the readers, and every short
#: flag of the verb that takes a value (``gh <verb> --help``, gh 2.103.3), with
#: ``-R`` that each of them takes.
GH_READERS = {
    ("pr", "create"): ((_title, _body, _attach), "aBbFHlmprTtR"),
    ("pr", "edit"): ((_title, _body, _attach), "BbFmtR"),
    ("pr", "review"): ((_body,), "bFR"),
    ("pr", "comment"): ((_body, _attach), "bFR"),
    ("pr", "merge"): ((_subject, _body), "AbFtR"),
    ("pr", "close"): ((_comment,), "cR"),
    ("issue", "create"): ((_title, _body, _attach), "abFlmpTtR"),
    ("issue", "edit"): ((_title, _body, _attach), "bFmtR"),
    ("issue", "comment"): ((_body, _attach), "bFR"),
    ("issue", "close"): ((_comment,), "crR"),
}


def parse_git(argv, env, result):
    if env.get("GIT_DIR") or env.get("GIT_WORK_TREE"):
        result.git_dir = True
    sub = None
    i = 1
    while i < len(argv):
        tok = argv[i]
        if tok == "-C":
            i += 2
            continue
        if tok in ("--git-dir", "--work-tree"):
            result.git_dir = True
            i += 2
            continue
        if tok.startswith(("--git-dir=", "--work-tree=")):
            result.git_dir = True
        elif tok in ("-c", "--config-env"):
            i += 1
        elif not tok.startswith("-"):
            sub = i
            break
        i += 1
    if sub is None:
        return
    verb = argv[sub]
    rest = argv[sub + 1 :]
    kind = f"git {verb}" + (" (with --git-dir/GIT_DIR)" if result.git_dir else "")
    if verb == "commit":
        result.public, result.kind = True, kind
        i = 0
        while i < len(rest):
            tok = rest[i]
            if (
                tok in ("-C", "-c", "--reuse-message", "--reedit-message", "--fixup", "--squash")
                or tok.startswith(("--reuse-message=", "--reedit-message=", "--fixup=", "--squash="))
                or re.match(r"-[Cc].", tok)
            ):
                # the message is reused from another commit
                result.dynamic = True
                if tok in ("-C", "-c", "--reuse-message", "--reedit-message", "--fixup", "--squash"):
                    nxt = _value(rest, i)
                    if nxt is not None and not nxt.startswith("-"):
                        i += 1
            elif tok == "--amend":
                if not any(
                    t in ("-m", "-F")
                    or t.startswith(("--message", "--file"))
                    or (t.startswith("-") and not t.startswith("--") and ("m" in t or "F" in t))
                    for t in rest
                ):
                    result.dynamic = True
            elif tok == "--trailer" and _value(rest, i) is not None:
                result.texts.append(rest[i + 1])
                i += 1
            elif tok.startswith("--trailer="):
                result.texts.append(tok[len("--trailer=") :])
            else:
                i = _message_and_file_flags(rest, i, result)
            i += 1
    elif verb == "tag":
        if any(t in ("-d", "-D", "--delete", "-v", "--verify", "-l", "--list") for t in rest):
            return
        named = False
        i = 0
        while i < len(rest):
            tok = rest[i]
            nxt = _message_and_file_flags(rest, i, result)
            if nxt != i:
                i = nxt
            elif tok.startswith("-"):
                if tok == "-u" and i + 1 < len(rest):
                    i += 1
            elif not named:
                result.texts.append(tok)
                named = True
            i += 1
        if named or result.texts or result.files or result.dynamic:
            result.public, result.kind = True, kind
    elif verb == "merge":
        if any(t in ("--abort", "--continue", "--quit") for t in rest):
            return
        i = 0
        while i < len(rest):
            tok = rest[i]
            nxt = _message_and_file_flags(rest, i, result)
            if nxt != i:
                i = nxt
            elif tok.startswith("-"):
                if tok in ("-s", "--strategy", "-X", "--strategy-option") and i + 1 < len(rest):
                    i += 1
            else:
                result.texts.append(tok)
            i += 1
        if result.texts or result.files or result.dynamic:
            result.public, result.kind = True, kind


def hoist_repository_flags(tokens):
    """``gh -R x pr -R y create ...`` as ``gh pr create -R x -R y ...``."""
    moved = []
    k = 1

    def take():
        nonlocal k
        while k < len(tokens):
            t = tokens[k]
            if t in ("-R", "--repo") and k + 1 < len(tokens):
                moved.extend((t, tokens[k + 1]))
                k += 2
            elif t.startswith("--repo=") or (t.startswith("-R") and len(t) > 2):
                moved.append(t)
                k += 1
            else:
                return

    take()
    if k >= len(tokens) or tokens[k].startswith("-"):
        return tokens
    group = tokens[k]
    k += 1
    take()
    if not moved:
        return tokens
    if k >= len(tokens) or tokens[k].startswith("-"):
        return [tokens[0], group, *moved, *tokens[k:]]
    return [tokens[0], group, tokens[k], *moved, *tokens[k + 1 :]]


def read_gh_target(tokens, source):
    """``(repo, simple, verb_known)`` of a ``gh`` command whose repository flags
    are hoisted: simple when the guard reads it exactly as gh will."""
    group = tokens[1] if len(tokens) > 1 else ""
    verb = tokens[2] if len(tokens) > 2 else ""
    verb_known = (
        bool(group)
        and not group.startswith("-")
        and (group == "api" or (bool(verb) and not verb.startswith("-")))
    )
    simple = verb_known and not _UNSIMPLE_RE.search(shell_active_text(source)) and "--" not in tokens
    repos = []
    url_repo = None
    url_count = 0
    slash_positional = other_slash = False
    i = 2 if group == "api" else 3
    while i < len(tokens):
        tok = tokens[i]
        if tok == "--":
            break
        if tok in ("-R", "--repo") and i + 1 < len(tokens):
            repos.append(tokens[i + 1].lower())
            i += 2
            continue
        if tok.startswith("--repo="):
            repos.append(tok[len("--repo=") :].lower())
        elif tok.startswith("-R") and len(tok) > 2:
            repos.append(tok[3 if tok.startswith("-R=") else 2 :].lower())
        elif tok.startswith("--"):
            name = tok.split("=", 1)[0]
            if "=" in tok:
                simple = simple and name in GH_VALUE_FLAGS
            elif tok in GH_VALUE_FLAGS:
                i += 1
            elif tok not in GH_BOOL_FLAGS:
                simple = False
        elif tok.startswith("-") and len(tok) > 1:
            if len(tok) > 2:
                simple = False
            elif tok in GH_VALUE_FLAGS:
                i += 1
            elif tok not in GH_BOOL_FLAGS:
                simple = False
        else:
            if "/" in tok:
                slash_positional = True
            m = _PR_URL_RE.fullmatch(tok)
            if m:
                url_count += 1
                url_repo = url_repo or m.group(1).lower()
            elif "/" in tok:
                other_slash = True
        i += 1
    if len(repos) > 1:
        simple = False
    if group != "api" and ((repos and slash_positional) or other_slash or url_count > 1):
        simple = False
    return (repos[0] if repos else url_repo), simple, verb_known


def scan_whole_gh(tokens, result, kind, uploads=False):
    """Every word of a gh command is scanned; a file flag's file must be read,
    any other word naming a readable file is read too. A ``-`` is read both
    as the command's input and as a file named ``-``, except on a verb that
    ``uploads`` (:func:`upload_files` reads its words)."""
    result.public, result.kind = True, kind
    i = 1
    while i < len(tokens):
        tok = tokens[i]
        if tok in ("-F", "--body-file", "--notes-file") and i + 1 < len(tokens):
            _file(result, tokens[i + 1])
            i += 1
        elif tok.startswith(("--body-file=", "--notes-file=")):
            _file(result, tok.split("=", 1)[1])
        elif tok.startswith("-F") and len(tok) > 2:
            _file(result, tok[3 if tok.startswith("-F=") else 2 :])
        elif tok == "-" and not uploads:
            # the command's input, or a file named `-` where gh reads it as one
            _file(result, tok)
            result.optional_files.append(tok)
        else:
            result.texts.append(tok)
            if not tok.startswith("-"):
                result.optional_files.append(tok)
        i += 1


def upload_files(tokens, result, group, verb):
    """The files an uploading ``gh`` verb (:data:`GH_UPLOAD_VERBS`) reads into
    ``result.upload_files``: its positional words after the id or tag, and the
    value of ``-a`` / ``--add``. A release asset's ``#label`` is not part of its
    path, as gh reads it. A positional ``-`` of ``gh gist create|edit``, and a
    ``gist create`` that names no file, is the command's input (gh then uploads
    it): the file a ``<`` redirection names, and dynamic otherwise, as is that
    input under any other name. Elsewhere (a release asset, ``gist edit -a -``)
    gh opens a file named ``-``."""
    skip, value_flags = GH_UPLOAD_VERBS[(group, verb)]
    value_flags = value_flags | {"-R", "--repo"}
    add = (group, verb) == ("gist", "edit")
    letters = "".join(flag[1] for flag in value_flags if len(flag) == 2) + ("a" if add else "")
    # a positional `-` is the command's input on gist create|edit
    reads_input = group == "gist"
    names = []  # (name, whether a `-` is the command's input)
    dashes = False
    positional = 0
    i = 3
    while i < len(tokens):
        tok = tokens[i]
        if tok == "--" and not dashes:
            dashes = True
        elif dashes or not tok.startswith("-") or tok == "-":
            if positional >= skip:
                names.append((tok, reads_input))
            positional += 1
        else:
            flag = _short_flag(tok, letters)
            if add and flag in ("-a", "--add") and i + 1 < len(tokens):
                names.append((tokens[i + 1], False))
                i += 1
            elif add and flag.startswith(("--add=", "-a")) and flag != "-a":
                value = flag.split("=", 1)[1] if flag.startswith("--add=") else flag[2:].removeprefix("=")
                names.append((value, False))
            elif flag in value_flags:
                i += 1
        i += 1
    if (group, verb) == ("gist", "create") and not names:
        names.append(("-", True))  # gh uploads its input
    for name, input_dash in names:
        if group == "release" and name.find("#") > 0:
            name = name[: name.index("#")]
        if name == "-" and not input_dash:
            result.upload_files.append(name)
        elif name == "-" and result.stdin not in (None, "-"):
            result.upload_files.extend(result.stdin)
        elif _stdin_like(name):
            result.dynamic = True
        else:
            result.upload_files.append(name)


def parse_api(tokens, result):
    graphql = any(t == "graphql" or "/graphql" in t for t in tokens)
    # what the guard read before (the shell's redirections) does not make a call public
    texts_before = len(result.texts)
    i = 2
    while i < len(tokens):
        tok = tokens[i]
        if tok.startswith("-"):
            if _short_flag(tok, GH_API_VALUE_LETTERS) in GH_API_VALUE_FLAGS and i + 1 < len(tokens):
                i += 1
            i += 1
            continue
        endpoint = re.sub(r"^(?:https?://[^/]+)?/+", "", tok)
        endpoint = re.sub(r"^(?:api/)?v3/+", "", endpoint)
        result.api_endpoint = re.sub(r"[?#].*$", "", endpoint, flags=re.DOTALL)
        if endpoint.startswith("repos/"):
            parts = endpoint[len("repos/") :].split("/")
            if len(parts) >= 2 and "{" not in f"{parts[0]}/{parts[1]}":
                result.target = f"{parts[0]}/{parts[1]}".lower()
            break
        first = endpoint.split("/", 1)[0].lower()
        if first not in GH_API_NON_REPO_ROUTES and re.match(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", endpoint):
            parts = endpoint.split("/")
            result.target = f"{parts[0]}/{parts[1]}".lower()
            break
        break
    for i, tok in enumerate(tokens[2:], start=2):
        nxt = _value(tokens, i)
        tok = _short_flag(tok, GH_API_VALUE_LETTERS)
        if tok in ("-X", "--method") and nxt is not None:
            result.api_method = nxt.upper()
        elif tok.startswith("--method="):
            result.api_method = tok[len("--method=") :].upper()
        elif re.fullmatch(r"-X[A-Za-z]+", tok):
            result.api_method = tok[2:].upper()

    def field(value):
        if value.startswith("@"):
            _file(result, value[1:])
        else:
            result.texts.append(value)

    i = 2
    while i < len(tokens):
        tok = _short_flag(tokens[i], GH_API_VALUE_LETTERS)
        nxt = _value(tokens, i)
        m = re.fullmatch(r"-[fF][A-Za-z0-9_.-]+=(.*)", tok, re.DOTALL)
        long = re.fullmatch(r"(?:--field|--raw-field)=.*?=(.*)", tok, re.DOTALL)
        if tok == "--input" and nxt is not None:
            _file(result, nxt)
            i += 1
        elif tok.startswith("--input="):
            _file(result, tok[len("--input=") :])
        elif tok in ("-f", "-F", "--field", "--raw-field") and nxt is not None:
            if "=" in nxt:
                field(nxt.split("=", 1)[1])
            i += 1
        elif m:
            field(m.group(1))
        elif long:
            field(long.group(1))
        elif graphql and "mutation" in tok:
            result.texts.append(tok)
            result.graphql_mutation = True
        i += 1
    if graphql:
        if any(re.search(r"\bmutation\b", t, re.IGNORECASE) for t in result.texts):
            result.graphql_mutation = True
        # a query read from a file cannot be checked: never exempt it
        if not result.graphql_mutation and result.files:
            result.graphql_mutation = True
    if len(result.texts) > texts_before or result.files or result.dynamic or result.graphql_mutation:
        result.public, result.kind = True, "gh api"


def parse_gh(argv, env, source, result):
    if len(argv) < 2:
        return
    tokens = hoist_repository_flags(list(argv))
    if unquoted_brace_expansion(source):
        result.dynamic = True
    if any(name in env for name in GH_CONTEXT_ENV):
        result.sets_gh_context = True
    if env.get("GH_REPO") and tokens[1] != "api":
        result.target = env["GH_REPO"].lower()
    repo, simple, verb_known = read_gh_target(tokens, source)
    if repo:
        result.target = repo
    result.gh_simple = simple
    group = tokens[1]
    if not verb_known and (group in GH_VERB_GROUPS or group.startswith("-")):
        scan_whole_gh(tokens, result, f"gh {group} (verb not determined)")
        return
    verb = tokens[2] if len(tokens) > 2 else ""
    verb = GH_VERB_ALIASES.get((group, verb), verb)
    if (group, verb) in GH_READERS:
        readers, letters = GH_READERS[(group, verb)]
        result.public, result.kind = True, f"gh {group} {verb}"
        if (group, verb) == ("pr", "create") and _fills(tokens, letters):
            result.dynamic = True
        _flags(tokens, 3, result, readers, letters)
        return
    if (group, verb) == ("release", "create"):
        result.public, result.kind = True, "gh release create"
        i = 3
        while i < len(tokens):
            tok = _short_flag(tokens[i], "tnFR")
            view = tokens if tok == tokens[i] else [*tokens[:i], tok, *tokens[i + 1 :]]
            nxt = _title(view, i, result)
            if nxt == i:
                nxt = _notes(view, i, result)
            if nxt != i:
                i = nxt
            elif tok.startswith("-"):
                if tok in ("--target", "--discussion-category", "-R", "--repo") and i + 1 < len(tokens):
                    i += 1
            else:
                # the tag, and the asset names after it
                result.texts.append(tok)
            i += 1
        upload_files(tokens, result, group, verb)
        return
    if group == "api":
        parse_api(tokens, result)
        return
    if group in GH_VERB_GROUPS and verb not in READ_ONLY_GH_VERBS:
        scan_whole_gh(tokens, result, f"gh {group} {verb}".strip(), uploads=(group, verb) in GH_UPLOAD_VERBS)
        if (group, verb) in GH_UPLOAD_VERBS:
            upload_files(tokens, result, group, verb)


def _parse_command(argv, redirections, env, source, result):
    argv = strip_redirections(argv, redirections, result, source)
    if argv[0] == "git":
        parse_git(argv, env, result)
    else:
        parse_gh(argv, env, source, result)


def parse(seg):
    """What ``seg`` publishes (see :class:`Parsed`)."""
    result = Parsed()
    argv = seg.argv
    if not argv:
        return result
    head = argv[0]
    if head not in ("git", "gh"):
        # a wrapper the engine does not look through (`sudo`, `strace`, ...)
        names = [os.path.basename(t).lower().removesuffix(".exe") for t in argv]
        inner = next((i for i, name in enumerate(names) if i and name in ("git", "gh")), None)
        if inner is not None:
            redirections = (
                None
                if seg.redirections is None
                else frozenset(i - inner for i in seg.redirections if i > inner)
            )
            _parse_command([names[inner], *argv[inner + 1 :]], redirections, {}, seg.source, result)
            if result.public:
                result.dynamic = result.wrapped = result.prefixed = True
                result.kind = f"wrapped command ({head} {names[inner]})"
        return result
    if dynamic_constructs(seg.source):
        result.dynamic = True
    _parse_command(argv, seg.redirections, seg.env, seg.source, result)
    if not result.public:
        return result
    wrapper = wrapper_word(seg)
    if wrapper == "-c":
        # a shell `-c` string or an `eval`: it may `cd` or set GIT_DIR first
        result.dynamic = True
        result.kind = f"shell string (invoking {head})"
    elif wrapper:
        result.dynamic = result.wrapped = True
        result.kind = f"wrapped command ({wrapper} {head})"
    result.prefixed = seg.wrapped
    return result


# --------------------------------------------------------------------------- #
# Files and the local checkout (agent-writable: they may only widen the scan)
# --------------------------------------------------------------------------- #


def _read_file(path):
    """The text of the regular file ``path``, or None when it cannot be read.

    Opened without blocking and read only when it is a regular file of at most
    ``MAX_FILE_BYTES``: a FIFO, a device or a huge file would hold the hook past
    its timeout, which some harnesses treat as allow, so it counts as unreadable.
    """
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    except OSError, ValueError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE_BYTES:
            return None
        data = os.read(fd, MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            return None
        return data.decode("utf-8", errors="replace")
    except OSError:
        return None
    finally:
        os.close(fd)


def _on_disk(path):
    """``"missing"``, ``"directory"`` or ``"file"`` (anything else that
    exists: a regular file, a FIFO, a device) for ``path``, following links."""
    try:
        info = os.stat(path)
    except OSError, ValueError:
        return "missing"
    return "directory" if stat.S_ISDIR(info.st_mode) else "file"


def _resolve(base, path):
    if not path:
        return None
    if os.path.isabs(path):
        return os.path.normpath(path)
    if base is None:
        return None
    return os.path.normpath(os.path.join(base, path))


def _read(base, path):
    resolved = _resolve(base, path)
    if resolved == "/dev/null":
        return ""
    if resolved is None or resolved.startswith(("/dev/", "/proc/")):
        # a device or another process's file: never what the command will read
        return None
    return _read_file(resolved)


def _clean_slug(raw):
    """A repository a local manifest names, lowercased, or None for a
    placeholder, a note or anything without a repository in it.

    The value is its first word, without any ``?query``, ``#fragment`` or
    trailing ``/``, and a trailing ``.git`` is dropped. After a URL scheme or an
    scp-like ``user@host:`` the next segment is the host, without any
    ``:port``; otherwise a first segment with a dot is the host (a GitHub owner
    has none). Only an ``owner/name`` path on github.com, or on no host, is that
    plain ``owner/name``. A host without a dot before a single segment
    (``https://gitserver/proj``) gives None, since ``gitserver/proj`` would read
    as a plain ``owner/name``, and so does a value with an empty segment or with
    neither a host nor a slash. Anything else keeps its host and path
    (``ghe.example.com/org/proj``, ``github.com/org``, ``org/proj/tree/main``):
    not a plain slug (:func:`plain_slug`), so no lookup reads it, and it is
    compared by its last segment only.
    """
    value = re.sub(r"^[`'\"]+|[`'\"]+$", "", (raw or "").strip()).strip().lower()
    if not value or value.startswith(("todo", "<", "not used", "not_used")) or value in ("none", "n/a", "-"):
        return None
    path = re.split(r"[\s,]", value)[0]
    path = re.sub(r"[?#].*$", "", path, flags=re.DOTALL).rstrip("/")
    host = None
    url = re.fullmatch(r"(?:https?|ssh|git)://(?:[^@/]*@)?([^/]*)/?(.*)", path, re.DOTALL)
    # scp-like syntax, as git reads it: a colon before the first slash.
    scp = None if url else re.fullmatch(r"(?:[^@/:]*@)?([^/:]+):(.*)", path, re.DOTALL)
    if url:
        host = re.sub(r":\d*$", "", url.group(1))
        path = url.group(2)
    elif scp:
        host, path = scp.group(1), scp.group(2)
    elif "/" not in path:
        return None
    segments = path.split("/")
    if any(segment == "" for segment in segments):
        return None
    if host is None and "." in segments[0]:
        host = segments.pop(0)
    name = segments.pop() if segments else ""
    name = name.removesuffix(".git")
    if not name:
        return None
    if host is not None and "." not in host and not segments:
        return None
    segments.append(name)
    slug = "/".join(segments)
    return slug if host is None or (host == "github.com" and len(segments) == 2) else f"{host}/{slug}"


def _manifest_value(text, key):
    m = re.search(rf"\|\s*`?{key}`?\s*\|\s*`?([^`|\r\n]+)`?", text, re.IGNORECASE) or re.search(
        rf"^\s*{key}:\s*`?([^`\r\n#]+)`?", text, re.IGNORECASE | re.MULTILINE
    )
    return m.group(1) if m else None


def _session_dir():
    """The hook's own directory, where the session started, or None."""
    try:
        return os.getcwd()
    except OSError:
        return None


def local_config(cwd):
    """``tracker_repo``, ``upstream_repo`` and ``upstream_clone`` from the local
    manifests and user.md of the checkout ``cwd``, the session directory and its
    parent, and ``~/.config``; the first file naming a key wins."""
    found = {}
    home = os.environ.get("HOME", "").rstrip("/")
    session = _session_dir()
    paths = []
    gitfile = _read(cwd, ".git") if cwd else None
    if gitfile:
        m = re.search(r"gitdir:\s*([^\r\n]+)", gitfile, re.IGNORECASE)
        if m:
            gitdir = _resolve(cwd, m.group(1).strip()) or ""
            paths.append(
                os.path.join(re.sub(r"/worktrees/[^/]+$", "", gitdir), "apache-magpie", "project.md")
            )
    project = (
        os.path.join(".apache-magpie-local", "project.md"),
        os.path.join(".git", "apache-magpie", "project.md"),
        os.path.join(".apache-magpie-overrides", "project.md"),
    )
    user = (
        os.path.join(".apache-magpie-local", "user.md"),
        os.path.join(".apache-magpie-overrides", "user.md"),
    )
    for base in (cwd, session):
        if base:
            paths += [os.path.join(base, name) for name in project]
    if session:
        parent = os.path.dirname(session.rstrip("/")) or "/"
        paths += [os.path.join(parent, name) for name in (project[0], project[2])]
    for base in (cwd, session):
        if base:
            paths += [os.path.join(base, name) for name in user]
    if home:
        paths.append(os.path.join(home, ".config", "apache-magpie", "user.md"))
    for path in paths:
        text = _read_file(path)
        if not text:
            continue
        for key in ("tracker_repo", "upstream_repo"):
            slug = _clean_slug(_manifest_value(text, key))
            if slug and key not in found:
                found[key] = slug
        clone = _manifest_value(text, r"(?:environment\.)?upstream_clone")
        clone = (clone or "").strip().strip("`'\"").strip()
        if clone and not clone.startswith(("TODO", "<")) and "upstream_clone" not in found:
            if clone.startswith("~/") and home:
                clone = f"{home}/{clone[2:]}"
            found["upstream_clone"] = clone
    return found


def _url_slug(url):
    url = url.strip()
    if len(url) > 1 and url[0] == url[-1] and url[0] in "'\"":
        url = url[1:-1].strip()
    url = re.sub(r"\s+[#;].*$", "", url).strip().rstrip("/").lower()
    url = url.removesuffix(".git")
    m = re.search(r"[:/]([a-z0-9_.-]+/[a-z0-9_.-]+)$", url)
    return m.group(1) if m else None


def remote_slugs(cwd):
    """The ``owner/name`` of every remote URL of the checkout ``cwd``."""
    if cwd is None:
        return []
    config = _read(cwd, ".git/config")
    if not config:
        gitfile = _read(cwd, ".git")
        m = re.search(r"gitdir:\s*([^\r\n]+)", gitfile or "", re.IGNORECASE)
        if m:
            gitdir = _resolve(cwd, m.group(1).strip()) or ""
            for candidate in (
                os.path.join(re.sub(r"/worktrees/[^/]+$", "", gitdir), "config"),
                os.path.join(gitdir, "config"),
            ):
                text = _read_file(candidate)
                if text and re.search(r"url\s*=", text, re.IGNORECASE):
                    config = text
                    break
                config = config or text
    urls = re.findall(r"url\s*=\s*([^\r\n]+)", (config or "").lower())
    return [s for s in (_url_slug(u) for u in urls) if s]


def plain_slug(repo):
    """Whether ``repo`` is written as a plain ``owner/name``, the only form whose
    name the guard compares: ``HOST/OWNER/REPO``, a URL and ``owner/name.git``
    name the same repository under another spelling, ``owner/name.wiki`` is the
    wiki of ``owner/name``, and an owner with a dot names a host, never a
    GitHub owner."""
    return (
        bool(_SLUG_RE.fullmatch(repo))
        and "." not in repo.split("/", 1)[0]
        and not repo.endswith((".git", ".wiki"))
    )


def upstream_or_fork(repo, upstreams):
    """An upstream, or a fork of one: the same name under any owner (and, for an
    upstream on another host, ``host/owner/name``, under any host). A
    repository not written as a plain ``owner/name`` may be either."""
    if not plain_slug(repo):
        return True
    name = repo.split("/", 1)[-1]
    return any(up == repo or up.rsplit("/", 1)[-1] == name for up in upstreams)


def _within(path, root):
    path, root = path.rstrip("/").lower(), root.rstrip("/").lower()
    return path == root or path.startswith(root + "/")


def writes_by_redirection(source):
    """Whether ``source`` redirects output into a file: ``>``, ``>>``, ``>|``,
    ``&>``, ``N>`` (``2>``, ``3>``) or ``>&word`` outside quotes, wherever it
    stands (bash allows one before the command name, ``>/tmp/msg printf ...``).
    Duplicating a descriptor (``2>&1``, ``>&-``) writes no file."""
    quote = None
    i = 0
    while i < len(source):
        c = source[i]
        if quote:
            if c == "\\" and quote == '"':
                i += 1
            elif c == quote:
                quote = None
        elif c == "\\":
            i += 1
        elif c in "'\"":
            quote = c
        elif c == ">" and source[i + 1 : i + 2] != "(":
            rest = source[i + 1 :].lstrip(">|")
            if not re.match(r"&(?:\d+|-)(?![^\s;&|<>)])", rest):
                return True
        i += 1
    return False


def _writes_files(seg):
    """Whether an earlier ``seg`` may have written a file a later command reads."""
    if writes_by_redirection(seg.source):
        return True
    if not seg.argv or seg.wrapped:
        return True
    if parse(seg).public:
        return False
    return seg.argv[0] not in SAFE_READONLY_COMMANDS


# --------------------------------------------------------------------------- #
# The decision
# --------------------------------------------------------------------------- #


def _terms(labels):
    return ", ".join(f"`{label}`" for label in labels)


def blocking_reason(kind, labels):
    return (
        f"{PREFIX}: blocked a public-surface command ({kind}). Found disclosure term(s): {_terms(labels)}. "
        "This guard stops accidental public disclosure of embargoed security information; it is not a "
        "perimeter against deliberate circumvention. Public commits, tags, pull request and issue text and "
        "comments describe the change in neutral, functional terms, without CVE ids or vulnerability classes, "
        "until the coordinated disclosure has shipped (AGENTS.md, docs/security/fixing-security-issues.md). "
        "If this is maintenance after the disclosure, ask a security-team maintainer."
    )


def vetted_route_hint(parsed):
    """For a blocked ``gh api`` write with a vetted route, the route."""
    if parsed.kind != "gh api" or not parsed.api_endpoint:
        return None
    endpoint = parsed.api_endpoint
    method = parsed.api_method or ("POST" if parsed.texts or parsed.files else "GET")
    grant = (
        "The calling skill needs that operation in its `[callers]` list in "
        "`.apache-magpie-overrides/tools/vetted-ops/config.toml`, and adding it is a maintainer's change. "
        "The body file goes under the policy's `workspace` (`vetted-op-read policy` prints it; "
        "see tools/vetted-ops/README.md)."
    )
    m = re.fullmatch(
        r"repos/[^/]+/[^/]+/security-advisories/(GHSA-[0-9a-z-]+)/comments(/\d+)?/?", endpoint, re.IGNORECASE
    )
    if m:
        if m.group(2) or method in ("PATCH", "DELETE"):
            return "No vetted operation edits or deletes an advisory comment; do that in the advisory web UI."
        return (
            "A security advisory discussion is private to its collaborators. Post the comment with the vetted "
            f"operation instead:\n  vetted-op --caller <skill> advisory-comment {m.group(1)} <body-file>\n{grant}"
        )
    if re.fullmatch(r"repos/[^/]+/[^/]+/security-advisories/GHSA-[0-9a-z-]+/?", endpoint, re.IGNORECASE):
        return (
            "No vetted operation edits advisory record fields (`cve_id`, `credits`, `severity`, ...); "
            "edit them in the advisory web UI."
        )
    m = re.fullmatch(r"repos/[^/]+/[^/]+/issues/comments/(\d+)/?", endpoint)
    if m and method == "PATCH":
        return (
            "If this comment is on the private tracker, edit it with the vetted operation instead:\n"
            f"  vetted-op --caller <skill> comment-update {m.group(1)} <body-file>\n{grant}"
        )
    m = re.fullmatch(r"repos/[^/]+/[^/]+/issues/(\d+)/comments/?", endpoint)
    if m and method == "POST":
        return (
            "If this issue is on the private tracker, post the comment with the vetted operation instead:\n"
            f"  vetted-op --caller <skill> issue-comment {m.group(1)} <body-file>\n{grant}"
        )
    return None


UNCONFIRMED = (
    "The private-tracker exemption and the pass for a repository unrelated to the upstream are read from "
    "the tracker's committed `.apache-magpie-overrides/project.md` on GitHub and from GitHub reporting the "
    "destination private; they could not be confirmed for this command, so it was scanned."
)


#: The framework repository, whose own names a command aimed at it may carry.
FRAMEWORK_REPO = "apache/magpie"
#: The most distinct repositories, and the most upstreams, whose names the
#: unrelated pass looks up (``ctx.repository_names``); with more, the command is scanned.
MAX_NAMED_REPOSITORIES = 4
#: The commands a framework-name hint is given for (:func:`framework_name_hint`).
HINTED_KINDS = frozenset(
    {
        "git commit", "git tag", "git merge", "gh pr create", "gh pr edit", "gh pr review",
        "gh pr comment", "gh pr merge", "gh pr close", "gh issue create", "gh issue edit",
        "gh issue comment", "gh issue close",
    }
)  # fmt: skip


def framework_name_hint(ctx, parsed, upstream, target, remotes_framework, remotes_tracker, redirected, text):
    """For a block caused only by the framework's own names (or the bare word
    ``CVE``), why it did not pass; None when the hint does not apply.

    Given only where the configured upstream is the framework itself (so an
    adopter's agent never learns how the exemption works), for a command of
    ``HINTED_KINDS`` without dynamic input, run in a directory identified as a
    framework checkout (not the tracker) that nothing redirected, and whose
    repository could not be established; in practice, where the harness named
    no directory. It names no route to a repository: rewording always works.
    """
    if upstream != FRAMEWORK_REPO or parsed.kind not in HINTED_KINDS or parsed.dynamic:
        return None
    if not remotes_framework or remotes_tracker or redirected or target is not None:
        return None
    if not ctx.forbidden_terms(text) or ctx.forbidden_terms(text, target=FRAMEWORK_REPO, trusted_target=True):
        return None
    return (
        "Every matched term is part of a framework name (such as `generate-cve-json`) or a word the framework "
        f"repository allows (`CVE`). These pass only where the command's repository is established as "
        f"{FRAMEWORK_REPO}, and this command's could not be. Describe the change neutrally instead (for example "
        '"the record generator").'
    )


_QUOTE_PREFIX_RE = re.compile(r"^[ \t]*(?:>[ \t]*)+", re.MULTILINE)
_FENCE_RE = re.compile(r"[ \t]*(?:```|~~~)")
_LINE_ALONE_RE = re.compile(r"#{1,6} |\w[\w -]{0,30}: .{1,31}$|.*(?:\|$| \| )")
_LIST_ITEM_RE = re.compile(r"[ \t]*(?:[-*+]|\d+[.)])[ \t]")


def _publication_text(text):
    """Join wrapped Markdown prose, never separate paragraphs, fields or code lines."""
    if "\n" not in text and "\r" not in text:
        return text
    blocks = []
    fenced = joins = False
    for line in _QUOTE_PREFIX_RE.sub("", text).splitlines():
        fence = _FENCE_RE.match(line) is not None
        fenced ^= fence
        words = " ".join(line.split())
        alone = fence or fenced or not words or _LINE_ALONE_RE.match(words) is not None
        if joins and not alone and not _LIST_ITEM_RE.match(line):
            blocks[-1] += " " + line
        else:
            blocks.append(line)
        joins = not alone
    return "\0".join(blocks)


def evaluate(ctx):
    """A deny reason for this command, or None."""
    seg = ctx.seg
    parsed = parse(seg)
    if not parsed.public:
        return None
    cwd = ctx.cwd
    config = local_config(cwd)
    tracker = config.get("tracker_repo")
    upstream = config.get("upstream_repo")
    clone = config.get("upstream_clone")
    in_clone = bool(clone and cwd and _within(cwd, clone))
    slugs = remote_slugs(cwd)
    if in_clone and not upstream:
        upstream = next((s for s in slugs if s != tracker), None)
    # The name is the last segment: a repository on another host keeps its host.
    upstream_name = upstream.rsplit("/", 1)[-1] if upstream else None
    tracker_name = tracker.rsplit("/", 1)[-1] if tracker else None
    determined = bool(slugs) or in_clone
    is_upstream = in_clone or bool(
        upstream_name and any(s == upstream or s.endswith("/" + upstream_name) for s in slugs)
    )
    # Whether any remote is the tracker: a tracker clone with an upstream remote
    # added is still a tracker clone for anything that must not leak its text.
    has_tracker_remote = bool(
        tracker_name and any(s == tracker or s.endswith("/" + tracker_name) for s in slugs)
    )
    # Inherited variables that change where or as whom gh posts (HOME aside):
    # the lookups that confirm an exemption would run under them too.
    lookups_trusted = not any(os.environ.get(name) for name in GH_CONTEXT_ENV if name != "HOME")
    target_trusted = (
        parsed.gh_simple
        and not parsed.prefixed
        and not parsed.sets_gh_context
        and lookups_trusted
        and not ctx.repository_redirected
    )
    redirected = (
        parsed.git_dir
        or parsed.wrapped
        or parsed.prefixed
        or ctx.repository_redirected
        or cwd is None
        or bool(re.search(r"[`$]|[<>]\(", seg.source))
    )

    exemption = None
    # Set where the harness named no directory and the command runs in what
    # looks like the tracker checkout.
    fallback_hint = None
    # Set when a gh command without a repository flag runs in what looks like the tracker checkout.
    tracker_hint = None
    if parsed.target:
        if re.search(r"[$`]", parsed.target):
            parsed.dynamic = True
        elif target_trusted and not parsed.graphql_mutation and plain_slug(parsed.target):
            # `github.com/org/proj`, a URL or `org/proj.git` names a repository
            # under another spelling: scanned, never compared by name.
            exemption = "target"
    elif (
        not parsed.graphql_mutation
        and not redirected
        and not (parsed.kind.startswith("gh ") and parsed.kind != "gh api" and not target_trusted)
        and determined
        and not is_upstream
    ):
        if ctx.cwd_assumed:
            # The line starts where the session started, and the shell may
            # have moved since: scanned.
            if has_tracker_remote:
                fallback_hint = tracker
        elif parsed.kind.startswith("gh "):
            # gh picks its repository from more than the remotes git lists
            # (`remote.<name>.gh-resolved`, ssh host aliases), all in
            # agent-writable config: a gh command passes only by naming it.
            if has_tracker_remote and tracker and plain_slug(tracker):
                tracker_hint = tracker
        elif parsed.kind.startswith("git "):
            exemption = "remote"

    answer = []

    def exempt():
        if not answer:
            answer.append(_exemption_holds(ctx, exemption, parsed.target, upstream, lookups_trusted))
        return answer[0]

    if (parsed.files or parsed.upload_files) and any(_writes_files(earlier) for earlier in ctx.earlier):
        parsed.dynamic = True

    if parsed.dynamic:
        if exempt():
            return None
        labels = ctx.forbidden_terms(seg.command)
        if labels:
            return blocking_reason(parsed.kind, labels)
        if parsed.wrapped:
            return (
                f"{PREFIX}: blocked a public-surface command ({parsed.kind}; `wrapped command`, `dynamic input`). "
                "A command run behind sudo, nohup, timeout, xargs and the like cannot be checked before it "
                "publishes. Write the text to a file in a command of its own, then run git or gh directly."
            )
        return (
            f"{PREFIX}: blocked a public-surface command ({parsed.kind}) with `dynamic input`. Text built from "
            "a variable ($VAR), a substitution ($(...)), stdin (-), a heredoc, a file an earlier command on the "
            "line may have written, or reuse (--amend, --fill, -C) cannot be checked before it publishes. Write "
            "`--title` out literally and write the body to a file in a command of its own, "
            "then name it with -F <file>."
        )

    # A file a flag names must be read. A file gh uploads must be read whenever
    # it may exist: a relative name where the directory is unknown, a pattern
    # (`*`, `?`, `[`) the shell or gh expands, a `~` name the shell expands, or a
    # FIFO, a device, a directory or a larger file, cannot be checked. Any other word
    # is read when it names a file; a file there that cannot be read blocks too,
    # a directory there does not.
    texts = list(parsed.texts)
    unreadable = None
    for name in parsed.files:
        content = _read(cwd, name)
        if content is None:
            unreadable = unreadable or name
        else:
            texts.append(content)
    for name in parsed.upload_files:
        if name.startswith("~") or _PATTERN_RE.search(name):
            unreadable = unreadable or name
            continue
        resolved = _resolve(cwd, name)
        if resolved is not None and _on_disk(resolved) == "missing":
            continue  # gh fails before it uploads anything
        content = None if resolved is None else _read(cwd, name)
        if content is None:
            unreadable = unreadable or name
        else:
            texts.append(content)
    for name in parsed.optional_files:
        if name in parsed.upload_files:
            continue
        resolved = _resolve(cwd, name)
        if resolved is None or _on_disk(resolved) != "file":
            continue
        content = _read(cwd, name)
        if content is None:
            unreadable = unreadable or name
        else:
            texts.append(content)
    if unreadable is not None:
        if exempt():
            return None
        return (
            f"{PREFIX}: blocked a public-surface command ({parsed.kind}): the file it publishes, "
            f"`{unreadable}`, cannot be read, so it cannot be checked."
        )

    # The directory names the repository only where nothing redirects the
    # command and the harness named the directory.
    names_repo = not redirected and not ctx.cwd_assumed and determined and is_upstream
    target = parsed.target or (upstream if names_repo else None)
    framework = None if parsed.dynamic or parsed.graphql_mutation else target
    text = "\0".join(_publication_text(part) for part in texts)
    labels = ctx.forbidden_terms(text, target=framework, trusted_target=target_trusted)
    if not labels or exempt():
        return None
    reason = blocking_reason(parsed.kind, labels)
    for hint in (
        vetted_route_hint(parsed),
        framework_name_hint(
            ctx,
            parsed,
            upstream,
            target,
            determined and is_upstream,
            has_tracker_remote or bool(fallback_hint),
            redirected,
            text,
        ),
    ):
        if hint:
            reason += "\n\n" + hint
    if exemption:
        reason += "\n\n" + UNCONFIRMED
    if fallback_hint:
        if parsed.kind.startswith("git "):
            # git commit/tag/merge has no repository flag: only its directory names the repository.
            reason += (
                "\nThe directory of this command could not be determined, so the private-tracker exemption "
                "was not applied. A git command has no repository flag; the exemption needs a known working "
                "directory inside the tracker checkout."
            )
        elif plain_slug(fallback_hint):
            # Only a plain `owner/name` target can be exempt; any other is scanned.
            reason += f"\nIf this command targets the private tracker, name it explicitly: `--repo {fallback_hint}`."
    elif tracker_hint:
        reason += (
            f"\nIf this command targets the private tracker, name it explicitly: `--repo {tracker_hint}`."
        )
    return reason


def _exemption_holds(ctx, exemption, target, local_upstream, lookups_trusted):
    """Whether the exemption the command qualifies for holds, on what the agent cannot write.

    An explicit target passes when it is a private destination
    (``ctx.private_destination``: the verified tracker, or a private repository
    its GitHub manifest lists) that no upstream names. Otherwise the target, or
    the checkout's remotes as ``git remote -v`` resolves them, must be unrelated:
    the tracker's GitHub manifest names an upstream (``ctx.verified_upstreams``,
    with the local HEAD manifest's), and no repository is an upstream or a fork
    of one, under the name written or any name GitHub gives it or an upstream
    (``ctx.repository_names``). A local ``upstream_repo`` only adds an upstream:
    looked up when it is a plain ``owner/name``, compared by its name only when
    it is not. Past ``MAX_NAMED_REPOSITORIES`` repositories or upstreams, nothing
    is looked up and the command is scanned.
    """
    if not exemption or not lookups_trusted:
        return False
    # Every upstream a repository is compared with, the local one in any form.
    compared = {local_upstream} if local_upstream else set()
    if exemption == "target":
        if target != local_upstream and ctx.private_destination(target):
            return True
        repos = [target]
    else:
        repos = sorted(ctx.remote_repositories() or ())
    if not repos:
        return False
    verified = ctx.verified_upstreams()
    if verified is None:
        # Unrelated only against a known upstream: with none on GitHub, any repository may be it.
        return False
    upstreams = set(verified)
    if local_upstream and plain_slug(local_upstream):
        upstreams.add(local_upstream)
    compared |= upstreams
    if any(upstream_or_fork(repo, compared) for repo in repos):
        return False
    # Each name lookup is a `gh api` call on the host, and the agent can add
    # remotes or upstreams at will: past a few, scan instead of looking them up.
    if len(repos) > MAX_NAMED_REPOSITORIES or len(upstreams) > MAX_NAMED_REPOSITORIES:
        return False
    # A renamed or transferred repository answers to its old name, and a fork
    # may carry another name: compare the names GitHub gives each repository
    # with the names GitHub gives each upstream.
    for upstream in sorted(upstreams):
        names = ctx.repository_names(upstream)
        if names is None:
            return False
        compared |= set(names)
    for repo in repos:
        names = ctx.repository_names(repo)
        if names is None or any(upstream_or_fork(name, compared) for name in names):
            return False
    return True


def guard(ctx):
    if ctx.hook_override(OVERRIDE):
        return None
    try:
        return evaluate(ctx)
    except Exception as exc:  # a scrub that cannot decide must not let the text through
        return (
            f"{PREFIX}: could not check this command ({type(exc).__name__}: {exc}), so it is blocked. "
            "Report the error to a security-team maintainer."
        )
