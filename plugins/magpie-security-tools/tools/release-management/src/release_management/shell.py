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
"""Quoting for values spliced into the paste-ready commands the renderers print.

The release manager pastes these blocks into a shell, so a configured value
(an archive prefix, an artefact name, a subject line) must never be able to
expand there: `dq` keeps the recipes' familiar double quotes but escapes
everything a shell would interpret inside them (or single-quotes a value
holding `!`, which double quotes cannot protect from history expansion).
"""

import re
import shlex

_SAFE = re.compile(r"[A-Za-z0-9_./:=@%+,-]+")
_PLACEHOLDER = re.compile(r"<[A-Za-z0-9_ -]+>")
#: What a shell acts on in a line that starts with `#` but is not a comment to it: quotes,
#: expansions, globs, redirects, separators, and at the start of a word zsh's `=command` and
#: `~name`. `~/` always expands and a `~` within a word is plain text, so a path stays readable.
COMMENT_ACTIVE = re.compile(r"""['"`$\\()\[\]{};&|<>*?!]|(?<!\S)(?:=|~(?!/))""")


def comment(text: object) -> str:
    """`text` as one `# ` line that is harmless where `#` starts no comment.

    An interactive zsh has `interactive_comments` off by default: it runs a
    pasted `# ...` line as a command named `#`. That only prints "command not
    found", unless the line holds a character the shell acts on; an apostrophe
    would swallow every command after it. Write the text without such
    characters; one that comes in with a value is replaced by `_`, so print a
    value the reader may copy with an `echo` line of its own instead.
    """
    return "# " + COMMENT_ACTIVE.sub("_", re.sub(r"[\r\n]+", " ", str(text)))


def dq(value: object) -> str:
    """`value` as one double-quoted shell word: `\\`, `"`, `$` and backquote escaped.

    A `!` cannot be escaped inside double quotes (interactive bash and zsh run
    history expansion on it), so a value containing one is single-quoted instead.
    """
    text = str(value)
    if "!" in text:
        return shlex.quote(text)
    for char in ("\\", '"', "$", "`"):
        text = text.replace(char, "\\" + char)
    return f'"{text}"'


def w(value: object) -> str:
    """`value` as one bare shell word: unchanged when plainly safe or a `<placeholder>`, else shell-quoted."""
    text = str(value)
    if _SAFE.fullmatch(text) or _PLACEHOLDER.fullmatch(text):
        return text
    return shlex.quote(text)
