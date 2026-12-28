#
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
"""
`adversarial-review.md`: the personal layer wins over the project layer
(`.apache-magpie-overrides/`), whole file, not key by key. The personal layer
is `.apache-magpie-local/` in a repository that adopted Magpie and
`<git-common-dir>/apache-magpie/` in one that did not (see `layers.py`).
A personal file the repository itself tracks is refused: it is the project's
choice of reviewers, and would silently stand in for the user's own. So is one
where git or Subversion cannot tell.

The file is Markdown carrying one fenced ```yaml block. The runtime is
stdlib-only, so this parses exactly the subset the documented shape uses — a
two-level mapping, inline lists, `#` comments — and rejects anything else with a
message naming the line, rather than guessing.
"""

import contextlib
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree

from ._util import first_line
from .backends import BACKENDS
from .layers import OVERRIDES_DIR, config_layers, git_common_dir
from .prompt import InputError, work_tree_root

MODES = ("on-pr-create", "on-demand", "off")
FILE_NAME = "adversarial-review.md"
ROOT_KEYS = ("mode", "reviewers", "timeout_minutes", "models")

_FENCE = re.compile(r"^```ya?ml[ \t]*\n(.*?)^```[ \t]*$", re.M | re.S)
_COMMENT = re.compile(r"(^|\s)#.*$")


class ConfigError(ValueError):
    """The configuration file is present but not valid."""


@dataclass(frozen=True)
class ReviewConfig:
    mode: str = "on-pr-create"
    reviewers: tuple[str, ...] = ()
    # Below the 10-minute cap a harness puts on one shell call, so the harness
    # never kills the tool (and orphans its reviewers) before the tool's own timeout.
    timeout_minutes: float = 8.0
    models: Mapping[str, str] = field(default_factory=dict)
    source: Path | None = None


def _unquote(value: str) -> str:
    return value[1:-1] if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'" else value


def _reviewers(value: str, where: str) -> tuple[str, ...]:
    if not (value.startswith("[") and value.endswith("]")):
        raise ConfigError(f"{where}: reviewers must be an inline list like [codex, copilot]")
    names = tuple(dict.fromkeys(_unquote(v.strip()) for v in value[1:-1].split(",") if v.strip()))
    unknown = [n for n in names if n not in BACKENDS]
    if unknown:
        # Gemini CLI was retired in favour of Antigravity CLI; say so rather than just "unknown".
        hint = "; gemini was replaced by antigravity (the agy CLI)" if "gemini" in unknown else ""
        raise ConfigError(
            f"{where}: unknown reviewer {', '.join(unknown)}; expected {', '.join(BACKENDS)}{hint}"
        )
    return names


def parse(text: str, source: Path) -> ReviewConfig:
    block = next(
        (m.group(1) for m in _FENCE.finditer(text) if re.search(r"^adversarial_review:", m.group(1), re.M)),
        None,
    )
    if block is None:
        if _FENCE.search(text):
            raise ConfigError(f"{source}: the ```yaml block has no top-level `adversarial_review:` key")
        raise ConfigError(f"{source}: no ```yaml block with an `adversarial_review:` key")
    values: dict[str, str] = {}
    models: dict[str, str] = {}
    in_models = False
    for lineno, raw in enumerate(block.splitlines(), 1):
        line = _COMMENT.sub("", raw).rstrip()
        if not line.strip():
            continue
        where = f"{source}: line {lineno}"
        indent = len(line) - len(line.lstrip(" "))
        key, sep, value = line.strip().partition(":")
        key, value = key.strip(), value.strip()
        if not sep:
            raise ConfigError(f"{where}: expected `key: value`")
        if indent == 0:
            if key != "adversarial_review" or value:
                raise ConfigError(f"{where}: the only top-level key is `adversarial_review:`")
            continue
        if indent == 2:
            if key not in ROOT_KEYS:
                raise ConfigError(f"{where}: unknown key {key!r}; expected {', '.join(ROOT_KEYS)}")
            in_models = key == "models"
            if in_models and value:
                raise ConfigError(f"{where}: models must be a nested mapping")
            if not in_models:
                values[key] = value
            continue
        if indent == 4 and in_models:
            if key not in BACKENDS:
                raise ConfigError(f"{where}: unknown reviewer {key!r} under models")
            models[key] = _unquote(value)
            continue
        raise ConfigError(f"{where}: unexpected indentation ({indent} spaces)")
    mode = _unquote(values.get("mode", "on-pr-create"))
    if mode not in MODES:
        raise ConfigError(f"{source}: mode {mode!r} is not one of {', '.join(MODES)}")
    reviewers = _reviewers(values["reviewers"], str(source)) if "reviewers" in values else ()
    try:
        timeout = float(values.get("timeout_minutes", "8"))
    except ValueError:
        raise ConfigError(f"{source}: timeout_minutes must be a number") from None
    if timeout <= 0:
        raise ConfigError(f"{source}: timeout_minutes must be greater than 0")
    return ReviewConfig(mode, reviewers, timeout, models, source)


def _git_tracks(path: Path, env: Mapping[str, str]) -> bool:
    """Whether git tracks `path`; False where no repository holds it.

    A file system may open a tracked file under another name: macOS folds letter
    case and more (`\u017f` is `s`), beyond what git's `:(icase)` folds. So the
    tracked names at the depth of `path` are compared on disk, folder first, and
    not as text. An entry is compared itself, not the file a link leads to.
    Raises `OSError` or `ValueError` when git cannot answer, which is no "not tracked".
    """
    folder = os.path.realpath(path.parent)

    def git(*args: str) -> str:
        proc = subprocess.run(["git", "-C", folder, *args], capture_output=True, env=dict(env), check=False)
        if proc.returncode != 0:
            message = first_line(os.fsdecode(proc.stderr)) or proc.returncode
            raise InputError(f"git {args[0]} failed: {message}")
        return os.fsdecode(proc.stdout)

    if work_tree_root(Path(folder), env) is None:
        return False
    inside_git_dir, up = git("rev-parse", "--is-inside-git-dir", "--show-cdup").splitlines()
    if inside_git_dir != "false":
        # The folder itself has a git directory's layout, so git read that instead.
        raise InputError(f"git takes {folder} for a git directory")
    # One `*` per folder level and one for the name, none of which matches a `/`.
    level = "/".join("*" * (up.count("../") + 1))
    names = git("ls-files", "--full-name", "-z", "--", f":(top,glob){level}")
    entry = os.lstat(path)
    in_folder: dict[str, bool] = {}
    for name in filter(None, names.split("\0")):
        parent = os.path.join(folder, up, os.path.dirname(name))
        with contextlib.suppress(OSError):  # tracked, and not on disk
            if parent not in in_folder:
                in_folder[parent] = False
                in_folder[parent] = os.path.samefile(parent, folder)
            if in_folder[parent] and os.path.samestat(os.lstat(os.path.join(folder, up, name)), entry):
                return True
    return False


def _svn_children(folder: Path, env: Mapping[str, str]) -> list[str]:
    """The names Subversion versions directly in `folder`, a versioned folder.

    `svn info` on a local path reads the working copy's database and nothing
    else: no network, and nothing a working copy holds makes it run a program.
    The empty configuration folder keeps the user's own out of it.
    """
    svn = shutil.which("svn", path=env.get("PATH", ""))
    # A relative PATH entry would find the one in the folder this asks about.
    if svn is None or not os.path.isabs(svn):
        raise InputError("svn is not on PATH")
    with tempfile.TemporaryDirectory(prefix="adversarial-review-svn-") as config_dir:
        try:
            proc = subprocess.run(
                [
                    svn,
                    "--config-dir",
                    config_dir,
                    "--non-interactive",
                    "info",
                    "--xml",
                    "--depth=immediates",
                    ".",
                ],
                cwd=folder,
                capture_output=True,
                env=dict(env),
                check=False,
            )
        except FileNotFoundError:
            raise InputError("svn is not on PATH") from None
    if proc.returncode != 0:
        raise InputError(f"svn info failed: {first_line(os.fsdecode(proc.stderr)) or proc.returncode}")
    try:
        entries = ElementTree.fromstring(proc.stdout).findall("entry")
    except ElementTree.ParseError as exc:
        raise InputError(f"svn info did not print XML: {exc}") from None
    return [name for entry in entries if (name := entry.get("path", ".")) != "."]


def _svn_tracks(path: Path, env: Mapping[str, str]) -> bool:
    """`_git_tracks` for a Subversion working copy: False where none holds `path`.

    Followed one folder at a time from the working copy's root, by the names
    Subversion has, since the file system may open them under others.
    """
    folder = Path(os.path.realpath(path.parent))
    top = next((d for d in (folder, *folder.parents) if os.path.lexists(d / ".svn")), None)
    if top is None:
        return False
    here = top
    target = top
    for part in (*folder.relative_to(top).parts, path.name):
        target = target / part
        entry = os.lstat(target)
        for name in _svn_children(here, env):
            with contextlib.suppress(OSError):  # versioned, and not on disk
                if os.path.samestat(os.lstat(here / name), entry):
                    here = here / name
                    break
        else:
            return False
    return True


def _tracked(path: Path, git_dir: Path | None, env: Mapping[str, str]) -> bool:
    """Whether git or Subversion tracks `path`; `ConfigError` when one that holds it cannot tell.

    `git_dir` is the project's git directory: git never tracks what is in there,
    and runs no work-tree command there. A checkout by Subversion can hold one.
    """
    folder = Path(os.path.realpath(path.parent))
    in_git_dir = git_dir is not None and folder.is_relative_to(os.path.realpath(git_dir))
    try:
        return (not in_git_dir and _git_tracks(path, env)) or _svn_tracks(path, env)
    except (OSError, ValueError) as exc:
        raise ConfigError(
            f"{path}: cannot tell whether the repository tracks the file, so it is not used as your "
            f"personal configuration: {exc}"
        ) from None


def resolve(project_root: Path, env: Mapping[str, str]) -> ReviewConfig:
    """The configuration for `project_root`; `env` is the tool's pinned git environment."""
    git_dir = git_common_dir(project_root)
    for layer in config_layers(project_root):
        path = layer / FILE_NAME
        if path.is_file():
            if layer.name != OVERRIDES_DIR and _tracked(path, git_dir, env):
                raise ConfigError(
                    f"{path}: this repository tracks the file, so it is not your personal configuration; "
                    f"a project's reviewers belong in {OVERRIDES_DIR}/{FILE_NAME}. "
                    "Remove it, or name the reviewers yourself with --reviewers and another --project-root"
                )
            return parse(path.read_text(encoding="utf-8"), path)
    return ReviewConfig()
