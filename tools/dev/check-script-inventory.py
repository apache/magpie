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
"""Verify every user-scope copy named by isolated-setup-install is in script-inventory.md."""

from __future__ import annotations

import re
import shlex
import sys
from pathlib import Path

INSTALL_DIR_REL = Path("plugins/magpie-setup/skills/isolated-setup-install")
SECURE_SETUP_DOC_REL = Path("docs/setup/secure-agent-setup.md")
INVENTORY_REL = Path("plugins/magpie-setup/skills/isolated-setup-update/script-inventory.md")

# Concrete user-scope copy targets under ~/.claude/ or ~/.config/apache-magpie/ (or $HOME/...).
_COPY_TARGET_RE = re.compile(
    r"(?:~|\$HOME)/(?:\.claude/(?:scripts|agents|bin|git-hooks)|\.config/apache-magpie)/"
    r"(?:<tool>|[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*)"
)

_IGNORED_TARGETS = frozenset(
    {
        # Pre-rename legacy name explicitly documented under Rename migration, not an active install target.
        "~/.config/apache-magpie/claude-iso.sh",
        # Directory path for the vetted-ops link/config, not a copied script.
        "~/.config/apache-magpie/vetted-ops",
        # Python venv interpreter symlink inside the container-gateway directory, not a copied script.
        "~/.claude/scripts/container-gateway/python",
        # Covered by the `gpg-touch-wrap-*` wildcard entry in script-inventory.md.
        "~/.claude/scripts/gpg-touch-wrap-ssh-keygen",
        # Extensionless reference in secure-agent-setup.md; covered by `gpg-touch-overlay.sh`.
        "~/.claude/scripts/gpg-touch-overlay",
    }
)

_INVENTORY_SECTIONS = (
    "## Plain content diffs",
    "## The four that are not a plain content diff",
)

# A user-scope directory a copy command can name as its destination.
_USER_DIR_RE = re.compile(
    r"(?:~|\$HOME)/(?:\.claude/(?:scripts|agents|bin|git-hooks)|\.config/apache-magpie)(?:/[A-Za-z0-9_.-]+)*/?"
)
_COPY_COMMANDS = frozenset({"cp", "install", "ln", "rsync"})
# Options of those commands that take the next word as their value.
_VALUE_OPTIONS = frozenset({"-m", "-o", "-g", "-S", "-e", "--mode", "--owner", "--group", "--suffix"})
_COMMAND_SEPARATORS = frozenset({"&&", "||", ";", "|", "&", "(", ")"})


def _is_user_dir(word: str) -> bool:
    """A destination naming a user-scope directory: a trailing slash, or a bare base directory."""
    if not _USER_DIR_RE.fullmatch(word):
        return False
    # `~/.claude/scripts` and `~/.config/apache-magpie` are directories without a slash.
    return word.endswith("/") or word.removeprefix("$HOME").removeprefix("~").count("/") <= 2


def _copy_sources_and_destination(name: str, arguments: list[str]) -> tuple[list[str], str | None]:
    """The sources and destination of one copy command; `-t DIR` names the destination except for rsync."""
    sources: list[str] = []
    target: str | None = None
    words = iter(arguments)
    for word in words:
        if word == "--":
            sources.extend(words)
            break
        if name != "rsync" and word in ("-t", "--target-directory"):
            target = next(words, "")
        elif name != "rsync" and word.startswith("--target-directory="):
            target = word.partition("=")[2]
        elif word in _VALUE_OPTIONS:
            next(words, None)
        elif word in ("-d", "--directory"):
            return [], None  # `install -d` creates directories and copies nothing
        elif not word.startswith("-"):
            sources.append(word)
    if target is not None:
        return sources, target
    if len(sources) < 2:
        return [], None
    return sources[:-1], sources[-1]


def _directory_copy_targets(text: str) -> set[str]:
    """`<dir>/<name>` for each file a copy command in a code span copies into a user-scope directory.

    `cp src ~/.claude/scripts/` names no file after the slash, so the path
    regex alone never sees what lands there.
    """
    targets: set[str] = set()
    joined = re.sub(r"\\\n[ \t]*", " ", text)  # shell line continuations
    for line in joined.splitlines():
        for chunk in line.split("`")[1::2] if "`" in line else [line]:
            lexer = shlex.shlex(chunk, posix=True, punctuation_chars=True)
            lexer.whitespace_split = True
            lexer.commenters = "#"
            try:
                words = list(lexer)
            except ValueError:
                continue
            commands: list[list[str]] = [[]]
            for word in words:
                if word in _COMMAND_SEPARATORS:
                    commands.append([])
                else:
                    commands[-1].append(word)
            for command in commands:
                if command[:1] == ["sudo"]:
                    command = command[1:]
                if not command or command[0] not in _COPY_COMMANDS:
                    continue
                sources, destination = _copy_sources_and_destination(command[0], command[1:])
                if destination is None or not _is_user_dir(destination):
                    continue
                directory = "~/" + destination.rstrip("/").removeprefix("~/").removeprefix("$HOME/")
                for source in sources:
                    name = source.rstrip("/").rsplit("/", 1)[-1]
                    if name and "$" not in name and "*" not in name:
                        targets.add(f"{directory}/{name}")
    return targets


def extract_install_copy_targets(repo_root: Path) -> set[str]:
    """Return every concrete user-scope copy target named in install docs.

    A target counts when the docs name its full path, or when a copy command
    copies a file into a user-scope directory (`cp a.sh ~/.claude/scripts/`).
    """
    sources: list[Path] = []
    install_dir = repo_root / INSTALL_DIR_REL
    if install_dir.is_dir():
        sources.extend(sorted(install_dir.glob("*.md")))
    secure_doc = repo_root / SECURE_SETUP_DOC_REL
    if secure_doc.is_file():
        sources.append(secure_doc)
    targets: set[str] = set()
    for md_file in sources:
        text = md_file.read_text(encoding="utf-8")
        named = {"~/" + m.removeprefix("~/").removeprefix("$HOME/") for m in _COPY_TARGET_RE.findall(text)}
        for normalized in named | _directory_copy_targets(text):
            if normalized in _IGNORED_TARGETS or normalized.endswith((".json", ".toml")):
                continue
            targets.add(normalized)
    return targets


def _inventory_body(inventory_text: str) -> str:
    """Return only the active inventory sections of ``script-inventory.md``."""
    lines: list[str] = []
    in_section = False
    for line in inventory_text.splitlines():
        if line.startswith("## "):
            in_section = any(line.startswith(h) for h in _INVENTORY_SECTIONS)
        if in_section:
            lines.append(line)
    return "\n".join(lines)


def _missing_sections(inventory_text: str) -> list[str]:
    """The expected section headings ``script-inventory.md`` no longer has."""
    headings = [line for line in inventory_text.splitlines() if line.startswith("## ")]
    return [h for h in _INVENTORY_SECTIONS if not any(line.startswith(h) for line in headings)]


def find_missing_inventory_entries(repo_root: Path) -> list[str]:
    """Return sorted error strings for install copy targets absent from ``script-inventory.md``."""
    inventory_path = repo_root / INVENTORY_REL
    if not inventory_path.is_file():
        return [f"{INVENTORY_REL.as_posix()}: missing"]
    inventory_text = inventory_path.read_text(encoding="utf-8")
    absent = _missing_sections(inventory_text)
    if absent:
        # Reading the whole file instead would count prose mentions as entries.
        return [f"{INVENTORY_REL.as_posix()}: missing section {heading!r}" for heading in absent]
    inventory_body = _inventory_body(inventory_text)
    has_bin_wildcard = "~/.claude/bin/<tool>" in inventory_body
    errors: list[str] = []
    for target in sorted(extract_install_copy_targets(repo_root)):
        if target.startswith("~/.claude/bin/") and has_bin_wildcard:
            continue
        if not re.search(re.escape(target) + r"(?![A-Za-z0-9_.-])", inventory_body):
            errors.append(
                f"{INVENTORY_REL.as_posix()}: missing user-scope copy {target!r} "
                f"(referenced in {INSTALL_DIR_REL.as_posix()} or {SECURE_SETUP_DOC_REL.as_posix()})"
            )
    return errors


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    errors = find_missing_inventory_entries(repo_root)
    if errors:
        for err in errors:
            print(err, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
