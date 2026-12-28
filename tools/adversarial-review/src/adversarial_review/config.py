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
choice of reviewers, and would silently stand in for the user's own.

The file is Markdown carrying one fenced ```yaml block. The runtime is
stdlib-only, so this parses exactly the subset the documented shape uses — a
two-level mapping, inline lists, `#` comments — and rejects anything else with a
message naming the line, rather than guessing.
"""

import contextlib
import os
import re
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from .backends import BACKENDS
from .layers import OVERRIDES_DIR, config_layers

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


def _tracked(path: Path, env: Mapping[str, str]) -> bool:
    """Whether git tracks `path`; False where no repository's work tree holds it.

    A file system that ignores letter case opens a tracked `Adversarial-Review.md`
    as `path`, so every tracked name is compared as a file, not as text.
    """

    def git(*args: str) -> str | None:
        try:
            proc = subprocess.run(
                ["git", "-C", str(path.parent), *args], capture_output=True, env=dict(env), check=False
            )
        except OSError:
            return None
        return os.fsdecode(proc.stdout) if proc.returncode == 0 else None

    if git("ls-files", "--error-unmatch", "--", path.name) is not None:
        return True
    top = git("rev-parse", "--show-toplevel")
    prefix = git("rev-parse", "--show-prefix")
    if top is None or prefix is None:
        return False
    # From the top: git compares the part of a pathspec it adds itself with letter case.
    names = git(
        "ls-files",
        "--full-name",
        "-z",
        "--",
        f":(top,icase,literal){prefix.removesuffix(chr(10))}{path.name}",
    )
    for name in filter(None, (names or "").split("\0")):
        with contextlib.suppress(OSError):
            if os.path.samefile(Path(top.removesuffix("\n")) / name, path):
                return True
    return False


def resolve(project_root: Path, env: Mapping[str, str]) -> ReviewConfig:
    """The configuration for `project_root`; `env` is the tool's pinned git environment."""
    for layer in config_layers(project_root):
        path = layer / FILE_NAME
        if path.is_file():
            if layer.name != OVERRIDES_DIR and _tracked(path, env):
                raise ConfigError(
                    f"{path}: this repository tracks the file, so it is not your personal configuration; "
                    f"a project's reviewers belong in {OVERRIDES_DIR}/{FILE_NAME}. "
                    "Remove it, or name the reviewers yourself with --reviewers and another --project-root"
                )
            return parse(path.read_text(encoding="utf-8"), path)
    return ReviewConfig()
