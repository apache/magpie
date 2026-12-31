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

"""Read-only access to the files of a checked-out repository.

The checkout is untrusted input.  :class:`Repo` only opens regular files
inside the checkout: it never follows a symbolic link (a link to a file
outside the checkout reads as absent), never opens a FIFO or device, and
skips files above :data:`MAX_BYTES`.  Nothing in the checkout is executed,
imported or handed to a shell.

:class:`Workflow` wraps one parsed workflow or composite action and offers
the views the file checks share (triggers, jobs, steps, ``uses:``
references, ``run:`` scripts, permissions).
"""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from repo_hardening.yaml_subset import Map, Seq, YamlError, loads

#: Files larger than this are not read.
MAX_BYTES = 2 * 1024 * 1024
#: Directories never walked.
SKIP_DIRS = frozenset(
    {".git", "node_modules", ".terraform", ".venv", "venv", "vendor", "__pycache__", ".tox"}
)


class Repo:
    """A checkout read through regular, non-linked files only."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self._cache: dict[str, str | None] = {}

    def _safe(self, rel: str) -> Path | None:
        parts = PurePosixPath(rel).parts
        if not parts or any(part in ("", ".", "..") for part in parts) or PurePosixPath(rel).is_absolute():
            return None
        current = self.root
        for part in parts:
            current = current / part
            try:
                mode = current.lstat().st_mode
            except OSError:
                return None
            if stat.S_ISLNK(mode):
                return None
        return current

    def is_file(self, rel: str) -> bool:
        path = self._safe(rel)
        if path is None:
            return False
        try:
            return stat.S_ISREG(path.lstat().st_mode)
        except OSError:
            return False

    def is_dir(self, rel: str) -> bool:
        path = self._safe(rel)
        if path is None:
            return False
        try:
            return stat.S_ISDIR(path.lstat().st_mode)
        except OSError:
            return False

    def read(self, rel: str) -> str | None:
        """The text of *rel*, or ``None`` when it is absent, linked, not a regular file or too large."""
        if rel in self._cache:
            return self._cache[rel]
        text = self._read(rel)
        self._cache[rel] = text
        return text

    def _read(self, rel: str) -> str | None:
        path = self._safe(rel)
        if path is None:
            return None
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        try:
            fd = os.open(path, flags)
        except OSError:
            return None
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
                return None
            with os.fdopen(fd, "rb", closefd=False) as handle:
                data = handle.read(MAX_BYTES + 1)
        except OSError:
            return None
        finally:
            os.close(fd)
        return data.decode("utf-8", errors="replace")

    def listdir(self, rel: str) -> list[str]:
        """Names in directory *rel* (``""`` for the root), sorted; empty when absent or linked."""
        path = self.root if rel == "" else self._safe(rel)
        if path is None:
            return []
        try:
            if not stat.S_ISDIR(path.lstat().st_mode):
                return []
            return sorted(os.listdir(path))
        except OSError:
            return []

    def walk(self, max_depth: int = 4) -> Iterator[str]:
        """Relative paths of regular files up to *max_depth* directories deep; links are skipped."""
        stack: list[tuple[str, int]] = [("", 0)]
        while stack:
            rel, depth = stack.pop()
            for name in self.listdir(rel):
                child = f"{rel}/{name}" if rel else name
                path = self.root / child
                try:
                    mode = path.lstat().st_mode
                except OSError:
                    continue
                if stat.S_ISDIR(mode):
                    if depth < max_depth and name not in SKIP_DIRS:
                        stack.append((child, depth + 1))
                elif stat.S_ISREG(mode):
                    yield child

    def find_first(self, candidates: tuple[str, ...]) -> str | None:
        for rel in candidates:
            if self.is_file(rel):
                return rel
        return None


@dataclass
class Workflow:
    """One parsed workflow (``kind == "workflow"``) or composite action (``"action"``)."""

    path: str
    kind: str
    text: str
    data: Map = field(default_factory=Map)
    error: str | None = None

    # -- structure -----------------------------------------------------------

    @property
    def triggers(self) -> dict[str, Any]:
        """Event name to its configuration (``None`` when given without one)."""
        on = self.data.get("on")
        if isinstance(on, str):
            return {on: None}
        if isinstance(on, list):
            return {str(item): None for item in on}
        if isinstance(on, dict):
            return dict(on)
        return {}

    @property
    def name(self) -> str:
        value = self.data.get("name")
        return value if isinstance(value, str) else ""

    def jobs(self) -> list[tuple[str, Map]]:
        jobs = self.data.get("jobs")
        if not isinstance(jobs, dict):
            return []
        return [(str(job_id), job) for job_id, job in jobs.items() if isinstance(job, Map)]

    def job_line(self, job_id: str) -> int:
        jobs = self.data.get("jobs")
        return jobs.line_of(job_id) if isinstance(jobs, Map) else 0

    def action_steps(self) -> list[Map]:
        runs = self.data.get("runs")
        steps = runs.get("steps") if isinstance(runs, dict) else None
        return [step for step in steps if isinstance(step, Map)] if isinstance(steps, list) else []

    def is_pr_triggered(self) -> bool:
        return bool({"pull_request", "pull_request_target"} & set(self.triggers))

    def is_scheduled(self) -> bool:
        return "schedule" in self.triggers

    def where(self, line: int) -> str:
        return f"{self.path}:{line}" if line else self.path


def steps_of(job: Map) -> list[Map]:
    steps = job.get("steps")
    return [step for step in steps if isinstance(step, Map)] if isinstance(steps, list) else []


def uses_of(step_or_job: Map) -> str:
    """The ``uses:`` value, or ``""``."""
    value = step_or_job.get("uses")
    return value.strip() if isinstance(value, str) else ""


def action_name(uses: str) -> str:
    """``owner/repo`` (lower case) of a ``uses:`` reference; ``""`` for local and docker references."""
    if not uses or uses.startswith(("./", "docker://")):
        return ""
    target = uses.split("@", 1)[0]
    parts = target.split("/")
    return "/".join(parts[:2]).lower() if len(parts) >= 2 else target.lower()


def uses_path(uses: str) -> str:
    """The full target of a ``uses:`` reference without the ref, lower case."""
    return uses.split("@", 1)[0].lower()


def run_of(step: Map) -> str:
    value = step.get("run")
    return value if isinstance(value, str) else ""


def with_of(step: Map) -> Map:
    value = step.get("with")
    return value if isinstance(value, Map) else Map()


def texts(node: Any) -> Iterator[str]:
    """Every string (keys included) inside *node*."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for key, value in node.items():
            yield str(key)
            yield from texts(value)
    elif isinstance(node, list):
        for item in node:
            yield from texts(item)


def joined(node: Any) -> str:
    return "\n".join(texts(node))


def is_false(value: Any) -> bool:
    return value is False or (isinstance(value, str) and value.strip().lower() == "false")


def is_true(value: Any) -> bool:
    return value is True or (isinstance(value, str) and value.strip().lower() == "true")


# -- permissions --------------------------------------------------------------


def permissions_read_only(value: Any) -> bool:
    """``read-all``, ``{}`` or a mapping in which every scope is ``read`` or ``none``."""
    if isinstance(value, str):
        return value.strip() == "read-all"
    if isinstance(value, dict):
        return all(str(level).strip() in ("read", "none") for level in value.values())
    return False


def permissions_write(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip() == "write-all"
    if isinstance(value, dict):
        return any(str(level).strip() == "write" for level in value.values())
    return False


def scope_write(value: Any, scope: str) -> bool:
    if isinstance(value, str):
        return value.strip() == "write-all"
    if isinstance(value, dict):
        return str(value.get(scope, "")).strip() == "write"
    return False


def effective_permissions(workflow: Workflow, job: Map) -> Any:
    """The job's ``permissions``, else the workflow's; ``None`` when neither sets them."""
    if "permissions" in job:
        return job.get("permissions")
    return workflow.data.get("permissions")


# -- loading ------------------------------------------------------------------

WORKFLOW_DIR = ".github/workflows"
ACTION_DIR = ".github/actions"
_YAML = re.compile(r"\.ya?ml$")


def parse(repo: Repo, rel: str, kind: str) -> Workflow | None:
    text = repo.read(rel)
    if text is None:
        return None
    try:
        data = loads(text)
    except YamlError as exc:
        return Workflow(rel, kind, text, Map(), f"line {exc.line}: {exc.message}")
    if not isinstance(data, Map):
        return Workflow(rel, kind, text, Map(), "not a mapping")
    return Workflow(rel, kind, text, data)


def load_workflows(repo: Repo) -> list[Workflow]:
    """The workflows GitHub reads: YAML files directly in ``.github/workflows``."""
    found: list[Workflow] = []
    for name in repo.listdir(WORKFLOW_DIR):
        rel = f"{WORKFLOW_DIR}/{name}"
        if _YAML.search(name) and repo.is_file(rel):
            workflow = parse(repo, rel, "workflow")
            if workflow is not None:
                found.append(workflow)
    return found


def load_actions(repo: Repo) -> list[Workflow]:
    """Composite and other local actions: ``action.yml`` at the root and under ``.github/actions``."""
    found: list[Workflow] = []
    candidates = [name for name in ("action.yml", "action.yaml") if repo.is_file(name)]
    if repo.is_dir(ACTION_DIR):
        for rel in _walk_under(repo, ACTION_DIR, 4):
            if rel.rsplit("/", 1)[-1] in ("action.yml", "action.yaml"):
                candidates.append(rel)
    for rel in candidates:
        action = parse(repo, rel, "action")
        if action is not None:
            found.append(action)
    return found


def _walk_under(repo: Repo, base: str, max_depth: int) -> Iterator[str]:
    stack: list[tuple[str, int]] = [(base, 0)]
    while stack:
        rel, depth = stack.pop()
        for name in repo.listdir(rel):
            child = f"{rel}/{name}"
            if repo.is_dir(child):
                if depth < max_depth:
                    stack.append((child, depth + 1))
            elif repo.is_file(child):
                yield child


def load_yaml(repo: Repo, rel: str) -> tuple[Any, str | None]:
    """``(data, error)`` for one YAML file; ``(None, None)`` when the file is absent."""
    text = repo.read(rel)
    if text is None:
        return None, None
    try:
        return loads(text), None
    except YamlError as exc:
        return None, f"line {exc.line}: {exc.message}"


def all_steps(workflows: list[Workflow]) -> Iterator[tuple[Workflow, str, Map | None, Map]]:
    """``(file, job id, job, step)`` for every step of every workflow and action."""
    for workflow in workflows:
        if workflow.kind == "action":
            for step in workflow.action_steps():
                yield workflow, "", None, step
            continue
        for job_id, job in workflow.jobs():
            for step in steps_of(job):
                yield workflow, job_id, job, step


def step_line(step: Map, key: str = "uses") -> int:
    return step.line_of(key) or (min(step.lines.values()) if step.lines else 0)


def as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, (list, Seq)):
        return list(value)
    return [value]


# -- the incomplete marker of a branch directory ------------------------------------------------

#: Written into a branch's directory by ``repo-hardening-branches files`` while any of its files is
#: unread; ``repo-hardening-check-files`` then treats the branch as not read.  A run that reads
#: everything removes it.
INCOMPLETE_MARKER = ".magpie-incomplete"


def mark_incomplete(directory: Path, paths: list[str]) -> None:
    """Record in *directory* the paths not read, so the checks never take it for the whole branch."""
    (directory / INCOMPLETE_MARKER).write_text("".join(f"{p}\n" for p in paths), encoding="utf-8")


def incomplete_paths(directory: Path) -> list[str] | None:
    """The paths a branch directory's marker lists as not read; ``None`` when it has no marker."""
    marker = directory / INCOMPLETE_MARKER
    if not marker.exists() and not marker.is_symlink():
        return None
    text = ""
    if marker.is_file() and not marker.is_symlink():
        try:
            text = marker.read_text(encoding="utf-8")
        except OSError, UnicodeDecodeError:
            text = ""
    return [line.strip() for line in text.splitlines() if line.strip()] or ["(unknown files)"]
