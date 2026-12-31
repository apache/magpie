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

"""File recipes of the hardening apply step: local edits for the measures that live in repository files.

Each recipe takes one measure the audit marked GAP and edits the files of a
local checkout so that the matching file check passes.  The edits are line
based: a recipe parses the file with :mod:`repo_hardening.yaml_subset`, finds
the lines to change by their line numbers, and inserts, replaces or removes
only those lines, so the rest of the file keeps its formatting and comments.
Every recipe reads the state it changes before it changes it, so applying the
recipes twice changes nothing the second time.

What a recipe cannot change safely by itself (a download with no checksum, an
``if:`` written as a block scalar) is listed as ``manual`` with the file and
line, and left as it is.

:func:`main` is the ``repo-hardening-apply-files`` command.  It reads the
``--out`` summary of the audit, computes the edits for the GAP measures that
have a recipe (or for the measures named with ``--measure``), writes the
unified diff, and writes the files only with ``--write``.  It makes no
network call and runs no other program.  Standard library only.
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import stat
import sys
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Any, override

from repo_hardening import asf_allowlist
from repo_hardening import measures as catalogue_measures
from repo_hardening.checks_files import (
    _CANCEL,
    _CHECKSUM,
    _CODEOWNERS,
    _DEPENDABOT,
    _DOWNLOAD,
    _EMAIL,
    _EVENT_REF,
    _EXPR,
    _FORK,
    _GUARD,
    _PRECOMMIT,
    _PRIVATE_FORM,
    _RELEASE_SCRIPT,
    _RESPONSE_TIME,
    _SAFE_SUFFIX,
    _SETTINGS_FILES,
    ASF_FILE,
    DIGEST,
    SHA_REF,
    Context,
    _has_comment,
    _images,
    _renovate_config,
    _uses_entries,
    branch_coverage,
    codeowners_rules,
    ecosystems,
    install_gaps,
    job_pushes,
    owned,
)
from repo_hardening.repo_files import (
    WORKFLOW_DIR,
    Repo,
    Workflow,
    action_name,
    all_steps,
    as_list,
    is_false,
    joined,
    load_actions,
    load_workflows,
    permissions_read_only,
    run_of,
    uses_of,
    with_of,
)
from repo_hardening.yaml_subset import Map, Seq, YamlError, loads, strip_comment

SCHEMA = 1
EXIT_NEEDS = 3
#: A parameter the user gave is refused (an owner, a repository, a digest).
EXIT_USAGE = 2
COOLDOWN_DAYS = 5
CANCEL_WORKFLOW = f"{WORKFLOW_DIR}/cancel-fork-runs.yml"
NO_TEAMS_HOOK = "check-asf-yaml-no-teams"

_REPOSITORY = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$")
_OWNER = re.compile(
    r"^@[A-Za-z0-9][A-Za-z0-9-]*(?:/[A-Za-z0-9._-]+)?$|^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
)
#: A path a CODEOWNERS pattern may name: nothing that splits the line or acts as a pattern character.
_SAFE_PATH = re.compile(r"^[A-Za-z0-9._/-]+$")
_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/+-]{0,200}$")
_FULL_SHA = re.compile(r"^[0-9a-f]{40}$")
_IMAGE_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_IMAGE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:-]{0,250}$")
_USES_LINE = re.compile(
    r"^(?P<head>\s*(?:-\s+)?uses:\s*)(?P<q>[\"']?)(?P<value>[^\s\"'#]+)(?P=q)(?P<tail>\s*#.*)?$"
)
_IMAGE_LINE = re.compile(
    r"^(?P<head>\s*(?:-\s+)?(?:container|image):\s*)(?P<q>[\"']?)(?P<value>[^\s\"'#]+)(?P=q)(?P<tail>\s*#.*)?$"
)
_PLAIN_SHELLS = frozenset({"", "bash", "sh"})


# -- the checkout with pending edits -------------------------------------------------


def _is_crlf(text: str) -> bool:
    """Whether every line of *text* ends in CRLF; a file with mixed endings is edited as it is."""
    return "\n" in text and text.count("\r\n") == text.count("\n")


class Tree(Repo):
    """A checkout read through :class:`Repo`, with the recipes' pending edits laid over it.

    Recipes see a CRLF file with LF endings; :meth:`changed` gives the CRLF back.
    """

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.changes: dict[str, str] = {}
        self.original: dict[str, str | None] = {}

    @override
    def read(self, rel: str) -> str | None:
        if rel in self.changes:
            return self.changes[rel]
        text = super().read(rel)
        return text.replace("\r\n", "\n") if text and _is_crlf(text) else text

    def put(self, rel: str, text: str) -> None:
        if rel not in self.original:
            self.original[rel] = super().read(rel)
        self.changes[rel] = text

    @override
    def is_file(self, rel: str) -> bool:
        return rel in self.changes or super().is_file(rel)

    @override
    def is_dir(self, rel: str) -> bool:
        return super().is_dir(rel) or any(path.startswith(rel + "/") for path in self.changes)

    @override
    def listdir(self, rel: str) -> list[str]:
        names = set(super().listdir(rel))
        prefix = f"{rel}/" if rel else ""
        for path in self.changes:
            if path.startswith(prefix):
                names.add(path[len(prefix) :].split("/", 1)[0])
        return sorted(names)

    @override
    def walk(self, max_depth: int = 4) -> Iterator[str]:
        seen = set()
        for rel in super().walk(max_depth):
            seen.add(rel)
            yield rel
        for rel in sorted(self.changes):
            if rel not in seen and rel.count("/") <= max_depth:
                yield rel

    def changed(self) -> dict[str, tuple[str | None, str]]:
        """Path to ``(text before, text after)`` for every file whose text differs."""
        result: dict[str, tuple[str | None, str]] = {}
        for rel, text in sorted(self.changes.items()):
            before = self.original.get(rel)
            after = text.replace("\n", "\r\n") if before and _is_crlf(before) else text
            if before != after:
                result[rel] = (before, after)
        return result


# -- line edits ----------------------------------------------------------------------


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _blank(line: str) -> bool:
    stripped = line.strip()
    return not stripped or stripped.startswith("#")


def key_col(line: str) -> int:
    """Column of the first key on *line* (after a ``- `` item marker)."""
    col = _indent(line)
    rest = line[col:]
    while rest.startswith("- "):
        col += 2
        rest = rest[2:]
        col += len(rest) - len(rest.lstrip(" "))
        rest = rest.lstrip(" ")
    return col


def block_end(lines: Sequence[str], start: int, col: int, item: bool = False) -> int:
    """Index after the last line of the node at ``lines[start]`` whose content sits right of *col*.

    For a key (``item`` false) a sequence written at the key's own column
    belongs to it; for a sequence item (``item`` true, *col* the dash column)
    the next item at that column does not.
    """
    last = start
    for index in range(start + 1, len(lines)):
        line = lines[index]
        if _blank(line):
            continue
        indent = _indent(line)
        if indent > col or (not item and indent == col and line.lstrip().startswith("- ")):
            last = index
        else:
            break
    return last + 1


def child_col(lines: Sequence[str], start: int, col: int, unit: int = 2) -> int:
    """Indentation of the first child of the node at ``lines[start]``, or *col* + *unit*."""
    for index in range(start + 1, len(lines)):
        if _blank(lines[index]):
            continue
        indent = _indent(lines[index])
        return indent if indent > col else col + unit
    return col + unit


def inline_value(line: str) -> str:
    """The value written after ``key:`` on *line*, without a comment; ``""`` for a block."""
    content = strip_comment(line)
    _, _, value = content.partition(":")
    return value.strip()


@dataclass
class Edit:
    """Replace ``count`` lines from ``index`` (0-based) with ``new``."""

    index: int
    count: int
    new: list[str]


def apply_edits(text: str, edits: list[Edit]) -> str:
    """*text* with *edits* applied, bottom up; insertions at one index keep the order they were given in."""
    lines = text.split("\n")
    ordered = sorted(enumerate(edits), key=lambda pair: (pair[1].index, pair[1].count, pair[0]), reverse=True)
    for _, edit in ordered:
        lines[edit.index : edit.index + edit.count] = edit.new
    return "\n".join(lines)


def _pad(col: int) -> str:
    return " " * col


def _with_newline(text: str) -> str:
    return text if text.endswith("\n") else text + "\n"


# -- recipe results ------------------------------------------------------------------


@dataclass
class Outcome:
    """What one recipe did: files it edited, what is left by hand, and reads it needs."""

    id: str
    files: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    manual: list[str] = field(default_factory=list)
    needs: list[dict[str, Any]] = field(default_factory=list)
    #: ``(action, sha, version)`` pins to a commit the ASF allowlist does not list yet.
    infra: list[tuple[str, str, str]] = field(default_factory=list)
    #: Infra pins of the workflow being edited; moved to ``infra`` once its edits are written.
    pending_infra: list[tuple[str, str, str]] = field(default_factory=list)

    def touched(self, rel: str) -> None:
        if rel not in self.files:
            self.files.append(rel)


@dataclass
class Params:
    profile: str
    repository: str = ""
    owners: list[str] = field(default_factory=list)
    contact: str = ""
    response_days: int = 14
    refs_dir: Path | None = None
    resolve: bool = True
    image_digests: dict[str, str] = field(default_factory=dict)
    #: The release branch this run edits (its own worktree); empty for the default branch.
    branch: str = ""
    #: The confirmed release branches of the summary; the default-branch run covers them in Dependabot.
    release_branches: tuple[str, ...] = ()
    #: The parsed ASF allowlist steering pins under the ``asf`` profile; ``None`` when not given.
    allowlist: dict[str, asf_allowlist.Entry] | None = None
    today: date = field(default_factory=date.today)


Recipe = Callable[[Tree, Params, Outcome], None]
RECIPES: dict[str, Recipe] = {}
#: Measures whose recipe edits ``.asf.yaml``; applied only under the ``asf`` profile.
ASF_RECIPES = ("H-ASF-01",)


def recipe(measure_id: str) -> Callable[[Recipe], Recipe]:
    def register(func: Recipe) -> Recipe:
        RECIPES[measure_id] = func
        return func

    return register


def _workflows(tree: Tree, outcome: Outcome, actions: bool = False) -> list[Workflow]:
    found = load_workflows(tree) + (load_actions(tree) if actions else [])
    for workflow in found:
        if workflow.error is not None:
            outcome.manual.append(f"{workflow.path}: not read ({workflow.error}); left as it is")
    return [w for w in found if w.error is None]


def _commit(tree: Tree, workflow: Workflow, edits: list[Edit], outcome: Outcome) -> None:
    if not edits:
        return
    text = apply_edits(workflow.text, edits)
    try:
        loads(text)
    except YamlError as exc:  # pragma: no cover - a recipe bug, never written
        outcome.manual.append(f"{workflow.path}: edit not applied, the result does not parse ({exc})")
        return
    tree.put(workflow.path, text)
    outcome.touched(workflow.path)


# -- H-WF-01: read-only top-level permissions, write per job --------------------------------


@recipe("H-WF-01")
def recipe_permissions(tree: Tree, params: Params, outcome: Outcome) -> None:
    for workflow in _workflows(tree, outcome):
        data = workflow.data
        lines = workflow.text.split("\n")
        jobs = data.get("jobs")
        jobs_line = data.line_of("jobs")
        if not isinstance(jobs, Map) or not jobs_line or _indent(lines[jobs_line - 1]) != 0:
            outcome.manual.append(f"{workflow.path}: no top-level jobs mapping to place permissions by")
            continue
        unit = child_col(lines, jobs_line - 1, 0)
        read_only = ["permissions:", f"{_pad(unit)}contents: read"]
        if "permissions" not in data:
            _commit(tree, workflow, [Edit(jobs_line - 1, 0, read_only)], outcome)
            continue
        if permissions_read_only(data.get("permissions")):
            continue
        start = data.line_of("permissions") - 1
        if _indent(lines[start]) != 0:
            outcome.manual.append(f"{workflow.where(start + 1)}: permissions not at the top level")
            continue
        end = block_end(lines, start, 0)
        inline = inline_value(lines[start])
        children = lines[start + 1 : end]
        base = min((_indent(line) for line in children if not _blank(line)), default=unit)
        edits = [Edit(start, end - start, read_only)]
        for job_id, job in jobs.items():
            if not isinstance(job, Map) or "permissions" in job:
                continue
            head = jobs.line_of(job_id) - 1
            col = child_col(lines, head, _indent(lines[head]))
            step = col - _indent(lines[head])
            if inline:
                new = [f"{_pad(col)}permissions: {inline}"]
            else:
                new = [f"{_pad(col)}permissions:"] + [
                    (_pad(col + step + _indent(line) - base) + line.lstrip(" ")) if line.strip() else line
                    for line in children
                ]
            edits.append(Edit(head + 1, 0, new))
        outcome.notes.append(
            f"{workflow.path}: top-level permissions set to contents: read; "
            "jobs without their own block keep the earlier permissions as a job-level block"
        )
        _commit(tree, workflow, edits, outcome)


# -- H-WF-02: actions pinned to a commit SHA with a version comment --------------------------


def parse_ls_remote(text: str) -> dict[str, str]:
    """Ref name to commit SHA from ``git ls-remote`` output; a peeled tag (``^{}``) wins."""
    refs: dict[str, str] = {}
    peeled: dict[str, str] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) != 2 or not _FULL_SHA.fullmatch(parts[0]):
            continue
        sha, ref = parts
        if ref.endswith("^{}"):
            peeled[ref[:-3]] = sha
        else:
            refs[ref] = sha
    refs.update(peeled)
    return refs


def _version_key(tag: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", tag))


def resolve_ref(refs: dict[str, str], ref: str) -> tuple[str, str] | None:
    """``(sha, version comment)`` for *ref*, or ``None`` when it cannot be resolved."""
    if _FULL_SHA.fullmatch(ref):
        sha = ref
    else:
        sha = refs.get(f"refs/tags/{ref}") or refs.get(f"refs/heads/{ref}") or ""
        if not sha:
            return None
    tags = [
        name[len("refs/tags/") :]
        for name, value in refs.items()
        if value == sha and name.startswith("refs/tags/")
    ]
    related = [t for t in tags if t == ref or t.startswith(ref + ".")] or tags
    if related:
        return sha, max(related, key=lambda t: (_version_key(t), len(t)))
    if _FULL_SHA.fullmatch(ref):
        return None
    return sha, ref


def refs_file(repository: str) -> str:
    return repository.lower().replace("/", "__") + ".txt"


def _read_refs(params: Params, repository: str) -> dict[str, str] | None:
    if params.refs_dir is None:
        return None
    path = params.refs_dir / refs_file(repository)
    try:
        return parse_ls_remote(path.read_text(encoding="utf-8"))
    except OSError:
        return None


@recipe("H-WF-02")
def recipe_pinning(tree: Tree, params: Params, outcome: Outcome) -> None:
    needed: set[str] = set()
    for workflow in _workflows(tree, outcome, actions=True):
        lines = workflow.text.split("\n")
        edits: list[Edit] = []
        for job_id, _uses, line in _uses_entries(workflow):
            match = _USES_LINE.match(lines[line - 1]) if line else None
            if match is None:
                where = workflow.where(line) + (f" job {job_id}" if job_id else "")
                outcome.manual.append(f"{where}: uses: written in a form this recipe does not edit")
                continue
            edit = _pin_uses(workflow, line - 1, match, params, outcome, needed)
            if edit:
                edits.append(edit)
        for _job_id, job in workflow.jobs():
            for image, line in _images(job):
                match = _IMAGE_LINE.match(lines[line - 1]) if line else None
                if match is not None and match.group("value") == image:
                    edit = _pin_image(workflow, line - 1, match, params, outcome)
                    if edit:
                        edits.append(edit)
        _commit(tree, workflow, edits, outcome)
        if workflow.path in outcome.files:
            outcome.infra.extend(p for p in outcome.pending_infra if p not in outcome.infra)
        outcome.pending_infra.clear()
    for workflow, job_id, _job, step in all_steps(_workflows(tree, Outcome("scratch"), actions=True)):
        run = run_of(step)
        if _DOWNLOAD.search(run) and not _CHECKSUM.search(run):
            where = workflow.where(step.line_of("run")) + (f" job {job_id}" if job_id else "")
            outcome.manual.append(f"{where}: download without a checksum check; add one by hand")
    for repository in sorted(needed):
        outcome.needs.append(
            {
                "repository": repository,
                "save": refs_file(repository),
                "command": ["git", "ls-remote", "--heads", "--tags", f"https://github.com/{repository}.git"],
            }
        )


def _pin_uses(
    workflow: Workflow, index: int, match: re.Match[str], params: Params, outcome: Outcome, needed: set[str]
) -> Edit | None:
    value = match.group("value")
    where = workflow.where(index + 1)
    if value.startswith("./"):
        return None
    if value.startswith("docker://"):
        image = value[len("docker://") :]
        if DIGEST.search(value):
            return None
        digest = params.image_digests.get(image)
        if not digest:
            outcome.manual.append(f"{where}: image {image} needs a digest (--image-digest)")
            return None
        return Edit(index, 1, [f"{match.group('head')}docker://{image}@{digest}{match.group('tail') or ''}"])
    target, _, ref = value.partition("@")
    repository = "/".join(target.split("/")[:2])
    if not ref or not _REPOSITORY.fullmatch(repository) or not _REF.fullmatch(ref):
        outcome.manual.append(f"{where}: {value} is not an action reference this recipe can pin")
        return None
    if SHA_REF.search(value) and _has_comment(workflow, index + 1):
        return None
    if params.profile == "asf" and params.allowlist is not None:
        edit = _pin_by_allowlist(workflow, index, match, params, outcome, needed)
        if edit is not _FALL_THROUGH:
            return edit
    refs = _read_refs(params, repository)
    if refs is None:
        if params.resolve:
            needed.add(repository.lower())
        else:
            outcome.manual.append(f"{where}: {target}@{ref} not resolved to a commit SHA")
        return None
    resolved = resolve_ref(refs, ref)
    if resolved is None:
        outcome.manual.append(f"{where}: {target}@{ref} not found among the refs of {repository}")
        return None
    sha, version = resolved
    return Edit(index, 1, [f"{match.group('head')}{target}@{sha}  # {version}"])


_FALL_THROUGH: Any = object()
_RELEASE_TAG = re.compile(r"^v?\d+(?:\.\d+)*$")


def _newest_release_tag(refs: dict[str, str]) -> tuple[str, str] | None:
    tags = [name[len("refs/tags/") :] for name in refs if name.startswith("refs/tags/")]
    tags = [t for t in tags if _RELEASE_TAG.fullmatch(t)]
    if not tags:
        return None
    best = max(tags, key=lambda t: (_version_key(t), len(t)))
    return refs[f"refs/tags/{best}"], best


def _pin_by_allowlist(
    workflow: Workflow, index: int, match: re.Match[str], params: Params, outcome: Outcome, needed: set[str]
) -> Edit | Any | None:
    """Pin to what the ASF allowlist lists; ``_FALL_THROUGH`` when the newest-tag pin applies as today."""
    allow = params.allowlist or {}
    value = match.group("value")
    target = value.partition("@")[0]
    where = workflow.where(index + 1)
    kind = asf_allowlist.classify(value, allow, params.today)
    if kind in ("listed", "expiring"):
        commit = allow[asf_allowlist.action_key(value)].commits[asf_allowlist.ref_of(value)]
        if commit.tag and not _has_comment(workflow, index + 1):
            return Edit(index, 1, [f"{match.group('head')}{value}  # {commit.tag}"])
        return None
    if _FULL_SHA.fullmatch(asf_allowlist.ref_of(value)):
        # Already a commit: never re-pointed, it only gains a version comment below.
        if kind == "awaiting-infra":
            note = (
                f"{where}: {value} is pinned to a commit the ASF allowlist does not list yet (awaiting Infra)"
            )
            if note not in outcome.notes:
                outcome.notes.append(note)
        return _FALL_THROUGH
    entry = allow.get(asf_allowlist.action_key(value))
    if kind == "ungated":
        return _FALL_THROUGH
    if entry is None:
        note = f"{target} has no entry in the ASF allowlist; pinned to its newest tag"
        if note not in outcome.notes:
            outcome.notes.append(note)
        return _FALL_THROUGH
    newest: tuple[str, str] | None = None
    if not entry.commits:
        repository = "/".join(target.split("/")[:2])
        refs = _read_refs(params, repository)
        if refs is None:
            if params.resolve:
                needed.add(repository.lower())
            else:
                outcome.manual.append(f"{where}: {value} not resolved to a commit SHA")
            return None
        newest = _newest_release_tag(refs)
        if newest is None:
            outcome.manual.append(f"{where}: {target} has no release tag to pin to")
            return None
    sha, version, needs_infra = asf_allowlist.pin_target(entry, newest)
    if needs_infra and (target, sha, version) not in outcome.pending_infra:
        outcome.pending_infra.append((target, sha, version))
    comment = f"  # {version}" if version else ""
    return Edit(index, 1, [f"{match.group('head')}{target}@{sha}{comment}"])


def _pin_image(
    workflow: Workflow, index: int, match: re.Match[str], params: Params, outcome: Outcome
) -> Edit | None:
    image = match.group("value")
    if "${{" in image or DIGEST.search(image) or not _IMAGE.fullmatch(image):
        return None
    digest = params.image_digests.get(image)
    if not digest:
        outcome.manual.append(f"{workflow.where(index + 1)}: image {image} needs a digest (--image-digest)")
        return None
    return Edit(index, 1, [f"{match.group('head')}{image}@{digest}{match.group('tail') or ''}"])


# -- H-WF-03: checkout without persisted credentials ---------------------------------------


@recipe("H-WF-03")
def recipe_persist_credentials(tree: Tree, params: Params, outcome: Outcome) -> None:
    for workflow in _workflows(tree, outcome, actions=True):
        lines = workflow.text.split("\n")
        edits: list[Edit] = []
        for _wf, job_id, job, step in all_steps([workflow]):
            if action_name(uses_of(step)) != "actions/checkout":
                continue
            options = with_of(step)
            if is_false(options.get("persist-credentials")):
                continue
            if job is not None and job_pushes(job):
                outcome.notes.append(f"{workflow.path} job {job_id}: checkout kept as it is, the job pushes")
                continue
            edit = _set_step_option(lines, step, "persist-credentials", "false")
            if edit is None:
                outcome.manual.append(f"{workflow.where(step.line_of('uses'))}: with: is not a block mapping")
            else:
                edits.append(edit)
        _commit(tree, workflow, edits, outcome)


def _step_head(lines: list[str], step: Map) -> int:
    """0-based index of the ``- `` line that opens *step*."""
    first = min(step.lines.values()) - 1
    index = first
    while index >= 0 and not lines[index].lstrip().startswith("- "):
        index -= 1
    return index if index >= 0 else first


def _set_step_option(lines: list[str], step: Map, key: str, value: str) -> Edit | None:
    options = step.get("with")
    if "with" not in step:
        head = _step_head(lines, step)
        col = key_col(lines[head])
        end = block_end(lines, head, _indent(lines[head]), item=True)
        return Edit(end, 0, [f"{_pad(col)}with:", f"{_pad(col + 2)}{key}: {value}"])
    line = step.line_of("with") - 1
    if inline_value(lines[line]) or not isinstance(options, Map):
        return None
    if key in options:
        at = options.line_of(key) - 1
        col = _indent(lines[at])
        return Edit(at, 1, [f"{_pad(col)}{key}: {value}"])
    col = child_col(lines, line, key_col(lines[line]))
    return Edit(line + 1, 0, [f"{_pad(col)}{key}: {value}"])


# -- H-WF-04: no pull_request_target; event values through env -----------------------------


@recipe("H-WF-04")
def recipe_triggers(tree: Tree, params: Params, outcome: Outcome) -> None:
    for workflow in _workflows(tree, outcome):
        if "pull_request_target" in workflow.triggers:
            edit = _drop_target_trigger(workflow)
            if edit is None:
                outcome.manual.append(
                    f"{workflow.where(workflow.data.line_of('on'))}: replace pull_request_target"
                )
            else:
                _commit(tree, workflow, [edit], outcome)
                outcome.notes.append(
                    f"{workflow.path}: pull_request_target replaced by pull_request; runs from forks get no "
                    "secrets and a read-only token"
                )
        if "workflow_run" in workflow.triggers:
            outcome.manual.append(
                f"{workflow.path}: check by hand that no workflow_run job checks out the PR head"
            )
    for workflow in _workflows(tree, Outcome("scratch"), actions=True):
        _event_values_to_env(tree, workflow, outcome)


def _drop_target_trigger(workflow: Workflow) -> Edit | None:
    lines = workflow.text.split("\n")
    data = workflow.data
    on_index = data.line_of("on") - 1
    on = data.get("on")
    has_pr = "pull_request" in workflow.triggers
    if isinstance(on, Map):
        at = on.line_of("pull_request_target") - 1
        if at < 0 or lines[at].lstrip().startswith("- "):
            return None
        if has_pr:
            return Edit(at, block_end(lines, at, _indent(lines[at])) - at, [])
        return Edit(at, 1, [lines[at].replace("pull_request_target", "pull_request", 1)])
    if isinstance(on, str):
        return Edit(on_index, 1, [lines[on_index].replace("pull_request_target", "pull_request", 1)])
    if isinstance(on, Seq):
        flow = inline_value(lines[on_index])
        if flow.startswith("["):
            items = [item.strip() for item in flow.strip("[]").split(",") if item.strip()]
            items = [i for i in items if i != "pull_request_target"] + ([] if has_pr else ["pull_request"])
            head = lines[on_index][: lines[on_index].index(":") + 1]
            return Edit(on_index, 1, [f"{head} [{', '.join(items)}]"])
        for index, item in enumerate(on):
            if item == "pull_request_target":
                at = on.line_at(index) - 1
                if has_pr:
                    return Edit(at, 1, [])
                return Edit(at, 1, [lines[at].replace("pull_request_target", "pull_request", 1)])
    return None


def env_name(ref: str) -> str:
    """An environment variable name for an event value: ``github.event.pull_request.title`` gives ``PR_TITLE``."""
    body = ref.removeprefix("github.event.").removeprefix("github.")
    parts = body.replace("pull_request", "pr").split(".")
    name = "_".join(parts[-2:])
    return re.sub(r"\W+", "_", name).strip("_").upper() or "EVENT_VALUE"


def _event_values_to_env(tree: Tree, workflow: Workflow, outcome: Outcome) -> None:
    lines = workflow.text.split("\n")
    edits: list[Edit] = []
    for _wf, job_id, _job, step in all_steps([workflow]):
        script_key = "run"
        container: Map = step
        if action_name(uses_of(step)) == "actions/github-script":
            container, script_key = with_of(step), "script"
        if not isinstance(container.get(script_key), str) or not container.line_of(script_key):
            continue
        start = container.line_of(script_key) - 1
        end = block_end(lines, start, key_col(lines[start]))
        where = workflow.where(start + 1) + (f" job {job_id}" if job_id else "")
        shell = str(step.get("shell") or "").strip().split(" ")[0]
        if script_key == "script":
            template = "process.env.{}"
        elif shell in ("pwsh", "powershell"):
            template = "$env:{}"
        elif shell in _PLAIN_SHELLS:
            template = "${{{}}}"
        else:
            template = ""
        env = step.get("env")
        env_block = "env" not in step or (
            isinstance(env, Map) and not inline_value(lines[step.line_of("env") - 1])
        )
        existing = {str(k): str(v) for k, v in env.items()} if isinstance(env, Map) else {}
        added: dict[str, str] = {}
        new_lines = lines[start:end]
        blocked = False
        for offset, line in enumerate(new_lines):
            for match in list(_EXPR.finditer(line)):
                expression = match.group(1).strip()
                refs = [r for r in _EVENT_REF.findall(expression) if not _SAFE_SUFFIX.search(r)]
                if not refs:
                    continue
                if not template or not env_block or not _EVENT_REF.fullmatch(expression):
                    outcome.manual.append(
                        f"{where}: {refs[0]} expanded in a script; pass it through env by hand"
                    )
                    blocked = True
                    continue
                value = "${{ " + expression + " }}"
                name = env_name(expression)
                taken = {**existing, **added}
                suffix = 2
                base = name
                while name in taken and taken[name] != value:
                    name = f"{base}_{suffix}"
                    suffix += 1
                added[name] = value
                new_lines[offset] = new_lines[offset].replace(match.group(0), template.format(name), 1)
        if blocked or not added:
            continue
        edits.append(Edit(start, end - start, new_lines))
        fresh = {k: v for k, v in added.items() if existing.get(k) != v}
        if "env" in step:
            env_line = step.line_of("env") - 1
            col = child_col(lines, env_line, key_col(lines[env_line]))
            edits.append(Edit(env_line + 1, 0, [f"{_pad(col)}{k}: {v}" for k, v in fresh.items()]))
        else:
            head = _step_head(lines, step)
            col = key_col(lines[head])
            at = block_end(lines, head, _indent(lines[head]), item=True)
            edits.append(
                Edit(at, 0, [f"{_pad(col)}env:"] + [f"{_pad(col + 2)}{k}: {v}" for k, v in fresh.items()])
            )
    _commit(tree, workflow, edits, outcome)


# -- H-WF-05: fork guards and the scheduled cancel workflow --------------------------------


def guard_expression(repository: str) -> str:
    return (
        f"github.repository == '{repository}' && (github.event_name != 'pull_request' || "
        "github.event.pull_request.head.repo.full_name == github.repository)"
    )


CANCEL_TEMPLATE = """\
# Cancels workflow runs whose code does not come from this repository (runs from forks,
# including deleted ones). It only reads run metadata through the API and never checks out
# or runs code from a fork.
name: Cancel fork runs
on:
  schedule:
    - cron: "*/5 * * * *"
  workflow_dispatch:
permissions: {{}}
concurrency:
  group: cancel-fork-runs
jobs:
  cancel:
    if: github.repository == '{repository}'
    runs-on: ubuntu-24.04
    permissions:
      actions: write
    steps:
      - name: Cancel runs whose head repository is not this repository
        env:
          GH_TOKEN: ${{{{ github.token }}}}
          GH_REPO: ${{{{ github.repository }}}}
        run: |
          for status in action_required requested pending waiting queued in_progress; do
            gh api --paginate "repos/${{GH_REPO}}/actions/runs?status=${{status}}&per_page=100" \\
              --jq '.workflow_runs[] | select((.head_repository.full_name // "(deleted)") != "{repository}") | .id'
          done | sort -u | while read -r id; do
            gh run cancel "$id" || echo "::warning::Could not cancel run $id"
          done
"""


@recipe("H-WF-05")
def recipe_fork_guards(tree: Tree, params: Params, outcome: Outcome) -> None:
    if not _REPOSITORY.fullmatch(params.repository):
        outcome.manual.append("fork guards need the repository as owner/name (--repository)")
        return
    guard = guard_expression(params.repository)
    for workflow in _workflows(tree, outcome):
        if not workflow.is_pr_triggered():
            continue
        lines = workflow.text.split("\n")
        jobs = workflow.data.get("jobs")
        if not isinstance(jobs, Map):
            continue
        edits: list[Edit] = []
        for job_id, job in workflow.jobs():
            condition = job.get("if")
            if _GUARD.search(str(condition or "")):
                continue
            head = jobs.line_of(job_id) - 1
            if condition is None and "if" not in job:
                col = child_col(lines, head, _indent(lines[head]))
                edits.append(Edit(head + 1, 0, [f"{_pad(col)}if: {guard}"]))
                continue
            at = job.line_of("if") - 1
            existing = inline_value(lines[at])
            if not isinstance(condition, str) or existing.startswith(("|", ">")):
                outcome.manual.append(
                    f"{workflow.where(at + 1)} job {job_id}: add the fork guard to if: by hand"
                )
                continue
            body = condition.strip()
            if body.startswith("${{") and body.endswith("}}"):
                body = body[3:-2].strip()
            edits.append(Edit(at, 1, [f"{_pad(_indent(lines[at]))}if: ({body}) && {guard}"]))
        _commit(tree, workflow, edits, outcome)
    cancels = [
        w
        for w in load_workflows(tree)
        if w.error is None
        and w.is_scheduled()
        and _CANCEL.search(joined(w.data.get("jobs")))
        and _FORK.search(joined(w.data))
    ]
    if cancels:
        return
    if tree.is_file(CANCEL_WORKFLOW) or tree.is_dir(CANCEL_WORKFLOW):
        outcome.manual.append(f"{CANCEL_WORKFLOW} exists and does not cancel fork runs; add the job by hand")
        return
    tree.put(CANCEL_WORKFLOW, CANCEL_TEMPLATE.format(repository=params.repository))
    outcome.touched(CANCEL_WORKFLOW)
    outcome.notes.append(
        f"{CANCEL_WORKFLOW}: every five minutes cancels runs whose code is not from this repository; approval for all outside "
        "contributors is a repository setting"
    )


# -- H-DP-01 and H-WF-15: Dependabot ------------------------------------------------------


def _ecosystem_entries(tree: Tree, params: Params) -> list[tuple[str, str]]:
    """``(ecosystem, directory)`` for each ecosystem the checkout needs, in check order."""
    ctx = Context(tree, params.profile, load_workflows(tree), load_actions(tree))
    found: list[tuple[str, str]] = []
    for names, path in ecosystems(ctx).items():
        if names == ("github-actions",):
            found.append(("github-actions", "/"))
            continue
        directory = str(PurePosixPath(path).parent)
        directory = "/" if directory == "." else f"/{directory}"
        name = names[0]
        if names == ("pip", "uv") and tree.is_file(f"{directory.strip('/')}/uv.lock".lstrip("/")):
            name = "uv"
        found.append((name, directory))
    return found


def _accepted(name: str) -> set[str]:
    return {"pip": {"pip", "uv"}, "uv": {"pip", "uv"}, "npm": {"npm", "bun"}}.get(name, {name})


def _groups_lines(eco: str, col: int, version: bool = True, security: bool = True) -> list[str]:
    slug = re.sub(r"[^a-z0-9-]+", "-", eco.lower())
    out: list[str] = []
    for wanted, suffix, kind in (
        (version, "versions", "version-updates"),
        (security, "security", "security-updates"),
    ):
        if wanted:
            out += [
                f"{_pad(col)}{slug}-{suffix}:",
                f"{_pad(col + 2)}applies-to: {kind}",
                f'{_pad(col + 2)}patterns: ["*"]',
            ]
    return out


def _entry_lines(eco: str, directory: str, dash: int, target_branch: str = "") -> list[str]:
    col = dash + 2
    return [
        f"{_pad(dash)}- package-ecosystem: {eco}",
        f'{_pad(col)}directory: "{directory}"',
        *([f'{_pad(col)}target-branch: "{target_branch}"'] if target_branch else []),
        f"{_pad(col)}schedule:",
        f"{_pad(col + 2)}interval: weekly",
        f"{_pad(col)}cooldown:",
        f"{_pad(col + 2)}default-days: {COOLDOWN_DAYS}",
        f"{_pad(col)}groups:",
        *_groups_lines(eco, col + 2),
    ]


def _dependabot(tree: Tree, outcome: Outcome) -> tuple[str | None, Any]:
    rel = next((r for r in _DEPENDABOT if tree.is_file(r)), None)
    if rel is None:
        return None, None
    try:
        return rel, loads(tree.read(rel) or "")
    except YamlError as exc:
        outcome.manual.append(f"{rel}: not read ({exc}); left as it is")
        return rel, None


_BRANCH_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,200}$")


def _release_blocks(params: Params, outcome: Outcome, covered: set[str], dash: int) -> list[str]:
    """Update blocks for the release branches no ``github-actions`` block targets yet."""
    new: list[str] = []
    for name in params.release_branches:
        if name in covered:
            continue
        if not _BRANCH_NAME.fullmatch(name) or ".." in name:
            outcome.manual.append(f"release branch {name!r}: add its github-actions update block by hand")
            continue
        new += _entry_lines("github-actions", "/", dash, name)
        outcome.notes.append(f"github-actions updates added for {name} (target-branch)")
    return new


def _renovate_uncovered(tree: Tree, params: Params, outcome: Outcome) -> bool:
    """Report the release branches a Renovate configuration leaves out; ``True`` when Renovate is in use."""
    ctx = Context(tree, params.profile, load_workflows(tree), load_actions(tree))
    ctx.branches = dict.fromkeys(params.release_branches, ctx)
    if _renovate_config(ctx)[0] is None:
        return False
    for name, state in branch_coverage(ctx).items():
        if state is False:
            outcome.manual.append(
                f"Renovate does not update {name}: add it to baseBranchPatterns with the github-actions manager"
            )
        elif state is None:
            outcome.manual.append(f"check by hand that Renovate updates github-actions on {name}")
    return True


@recipe("H-DP-01")
def recipe_dependabot(tree: Tree, params: Params, outcome: Outcome) -> None:
    if params.branch:
        outcome.notes.append("the update bot is configured on the default branch; nothing edited here")
        return
    wanted = _ecosystem_entries(tree, params)
    rel, data = _dependabot(tree, outcome)
    if rel is None:
        renovate = bool(params.release_branches) and _renovate_uncovered(tree, params, outcome)
        body = ["version: 2", "updates:"]
        for eco, directory in wanted:
            body += _entry_lines(eco, directory, 2)
        if not renovate:
            body += _release_blocks(params, outcome, set(), 2)
        if len(body) == 2:
            return
        tree.put(_DEPENDABOT[0], "\n".join(body) + "\n")
        outcome.touched(_DEPENDABOT[0])
        return
    if not isinstance(data, Map) or not isinstance(data.get("updates"), Seq):
        if data is not None:
            outcome.manual.append(f"{rel}: no updates list to extend")
        return
    text = tree.read(rel) or ""
    lines = text.split("\n")
    updates: Seq = data["updates"]
    edits: list[Edit] = []
    dash = 2
    for index, update in enumerate(updates):
        if not isinstance(update, Map):
            continue
        head = updates.line_at(index) - 1
        dash = _indent(lines[head])
        col = key_col(lines[head])
        eco = str(update.get("package-ecosystem"))
        end = block_end(lines, head, dash, item=True)
        tail: list[str] = []
        cooldown = update.get("cooldown")
        if "cooldown" not in update:
            tail += [f"{_pad(col)}cooldown:", f"{_pad(col + 2)}default-days: {COOLDOWN_DAYS}"]
        elif isinstance(cooldown, Map) and not inline_value(lines[update.line_of("cooldown") - 1]):
            days = cooldown.get("default-days")
            if "default-days" in cooldown and not (isinstance(days, int) and 4 <= days <= 7):
                at = cooldown.line_of("default-days") - 1
                edits.append(Edit(at, 1, [f"{_pad(_indent(lines[at]))}default-days: {COOLDOWN_DAYS}"]))
            elif "default-days" not in cooldown:
                at = update.line_of("cooldown") - 1
                child = child_col(lines, at, col)
                edits.append(Edit(at + 1, 0, [f"{_pad(child)}default-days: {COOLDOWN_DAYS}"]))
        elif not (isinstance(cooldown, dict) and isinstance(cooldown.get("default-days"), int)):
            outcome.manual.append(f"{rel}:{update.line_of('cooldown')}: set cooldown.default-days by hand")
        groups = update.get("groups")
        if "groups" not in update:
            tail += [f"{_pad(col)}groups:", *_groups_lines(eco, col + 2)]
        elif isinstance(groups, Map) and not inline_value(lines[update.line_of("groups") - 1]):
            kinds = {
                str(g.get("applies-to", "version-updates")) for g in groups.values() if isinstance(g, dict)
            }
            if not {"version-updates", "security-updates"} <= kinds:
                at = update.line_of("groups") - 1
                child = child_col(lines, at, col)
                new = _groups_lines(
                    eco, child, "version-updates" not in kinds, "security-updates" not in kinds
                )
                taken = set(groups)
                if any(line.strip().rstrip(":") in taken for line in new if line.rstrip().endswith(":")):
                    outcome.manual.append(f"{rel}:{at + 1}: {eco} group names taken; add the groups by hand")
                else:
                    edits.append(Edit(at + 1, 0, new))
        else:
            outcome.manual.append(f"{rel}:{update.line_of('groups')}: groups is not a block mapping")
        if tail:
            edits.append(Edit(end, 0, tail))
    configured: set[str] = set()
    targeted: set[str] = set()
    for update in updates:
        if isinstance(update, Map):
            target = str(update.get("target-branch"))
            if target in params.release_branches:
                if update.get("package-ecosystem") == "github-actions":
                    targeted.add(target)
            else:
                configured.add(str(update.get("package-ecosystem")))
    missing = [(eco, d) for eco, d in wanted if not configured & _accepted(eco)]
    new = []
    for eco, directory in missing:
        new += _entry_lines(eco, directory, dash)
    new += _release_blocks(params, outcome, targeted, dash)
    if new:
        at = block_end(lines, data.line_of("updates") - 1, 0)
        edits.append(Edit(at, 0, new))
    if edits:
        tree.put(rel, apply_edits(text, edits))
        outcome.touched(rel)


@recipe("H-WF-15")
def recipe_external_code(tree: Tree, params: Params, outcome: Outcome) -> None:
    rel, data = _dependabot(tree, outcome)
    if rel is not None and isinstance(data, Map):
        text = tree.read(rel) or ""
        lines = text.split("\n")
        edits = []
        for update in as_list(data.get("updates")):
            if not isinstance(update, Map) or "insecure-external-code-execution" not in update:
                continue
            at = update.line_of("insecure-external-code-execution") - 1
            if str(update.get("insecure-external-code-execution")).strip().lower() != "allow":
                continue
            if lines[at].lstrip().startswith("- "):
                outcome.manual.append(f"{rel}:{at + 1}: remove insecure-external-code-execution by hand")
                continue
            edits.append(Edit(at, block_end(lines, at, _indent(lines[at])) - at, []))
        if edits:
            tree.put(rel, apply_edits(text, edits))
            outcome.touched(rel)
    ctx = Context(tree, params.profile, load_workflows(tree), load_actions(tree))
    outcome.manual.extend(f"{gap}; pin it by hand" for gap in install_gaps(ctx))


# -- H-BR-06: CODEOWNERS ------------------------------------------------------------------------


def _owned_paths(tree: Tree, params: Params) -> list[str]:
    paths = [w.path for w in load_workflows(tree)] or [f"{WORKFLOW_DIR}/ci.yml"]
    paths += [w.path for w in load_actions(tree)]
    paths += [p for p in _SETTINGS_FILES if tree.is_file(p)]
    if params.profile == "asf" and tree.is_file(ASF_FILE):
        paths.append(ASF_FILE)
    paths += [p for p in sorted(tree.walk(4)) if _RELEASE_SCRIPT.search(p) and not p.startswith(".github/")]
    return paths


def _default_owners(text: str) -> list[str]:
    for raw in reversed(text.splitlines()):
        line = raw.split(" #", 1)[0].strip()
        if line and not line.startswith("#") and len(line.split()) > 1:
            return line.split()[1:]
    return []


@recipe("H-BR-06")
def recipe_codeowners(tree: Tree, params: Params, outcome: Outcome) -> None:
    rel = tree.find_first(_CODEOWNERS)
    text = tree.read(rel) if rel else ""
    owners = params.owners or _default_owners(text or "")
    if not owners or not all(_OWNER.fullmatch(o) for o in owners):
        outcome.manual.append("CODEOWNERS needs the owners to assign (--owners)")
        return
    rules = codeowners_rules(text or "")
    missing = [p for p in _owned_paths(tree, params) if not owned(rules, p)]
    if not missing:
        return
    patterns: list[str] = []
    for path in missing:
        if not _SAFE_PATH.fullmatch(path) or ".." in path.split("/"):
            outcome.manual.append(
                f"CODEOWNERS: add an owner for {path!r} by hand; the name is not a plain path"
            )
            continue
        pattern = "/.github/" if path.startswith(".github/") else f"/{path}"
        if pattern not in patterns:
            patterns.append(pattern)
    if not patterns:
        return
    block = ["# Workflows, settings and release scripts need a code-owner review."]
    block += [f"{pattern} {' '.join(owners)}" for pattern in patterns]
    target = rel or _CODEOWNERS[0]
    body = text or ""
    if body and not body.endswith("\n"):
        body += "\n"
    if body.strip():
        body += "\n"
    tree.put(target, body + "\n".join(block) + "\n")
    outcome.touched(target)
    outcome.notes.append(f"{target}: owners {' '.join(owners)} for {', '.join(patterns)}")


# -- H-CC-01: SECURITY.md ----------------------------------------------------------------------


def _security_md(tree: Tree) -> str | None:
    for directory in ("", ".github", "docs"):
        for name in tree.listdir(directory):
            candidate = f"{directory}/{name}" if directory else name
            if name.lower() == "security.md" and tree.is_file(candidate):
                return candidate
    return None


@recipe("H-CC-01")
def recipe_security_md(tree: Tree, params: Params, outcome: Outcome) -> None:
    rel = _security_md(tree)
    text = (tree.read(rel) if rel else None) or ""
    has_contact = bool(_EMAIL.search(text) or _PRIVATE_FORM.search(text))
    has_time = bool(_RESPONSE_TIME.search(text))
    if rel and has_contact and has_time:
        return
    contact = params.contact
    if not contact and _REPOSITORY.fullmatch(params.repository):
        contact = f"https://github.com/{params.repository}/security/advisories/new"
    if not has_contact and not (_EMAIL.fullmatch(contact) or _PRIVATE_FORM.search(contact)):
        outcome.manual.append("SECURITY.md needs a private contact address or form (--contact)")
        return
    lines: list[str] = []
    if not has_contact:
        if _EMAIL.fullmatch(contact):
            lines.append(f"Send questions about the security of this project privately to {contact}.")
        else:
            lines.append(f"Raise questions about the security of this project privately through {contact}.")
    if not has_time:
        lines.append(f"The maintainers answer within {params.response_days} days.")
    if rel is None:
        rel = "SECURITY.md"
        body = "# Security policy\n\n" + "\n".join(lines) + "\n"
    else:
        body = _with_newline(text) + "\n## Private contact\n\n" + "\n".join(lines) + "\n"
    tree.put(rel, body)
    outcome.touched(rel)


# -- H-ASF-01: .asf.yaml ------------------------------------------------------------------------

#: A pygrep hook: it fails when ``.asf.yaml`` names a team, so it needs no script.
NO_TEAMS_ENTRY = "'(bypass_teams|type:\\s*Team)'"


def _asf_text(tree: Tree, outcome: Outcome) -> tuple[str, Any] | None:
    text = tree.read(ASF_FILE)
    if text is None:
        return None
    try:
        return text, loads(text)
    except YamlError as exc:
        outcome.manual.append(f"{ASF_FILE}: not read ({exc}); left as it is")
        return None


def _team_edit(lines: list[str], node: Any, outcome: Outcome) -> Edit | None:
    """The first edit that removes a team from *node*, depth first."""
    if isinstance(node, Map):
        for key, value in node.items():
            if key == "bypass_teams" and value:
                at = node.line_of(key) - 1
                if lines[at].lstrip().startswith("- "):
                    outcome.manual.append(f"{ASF_FILE}:{at + 1}: remove bypass_teams by hand")
                    return None
                return Edit(at, block_end(lines, at, _indent(lines[at])) - at, [])
            found = _team_edit(lines, value, outcome)
            if found is not None:
                return found
    elif isinstance(node, Seq):
        for index, item in enumerate(node):
            if isinstance(item, dict) and any(
                str(item.get(k)) == "Team" for k in ("actor_type", "type", "reviewer_type")
            ):
                at = node.line_at(index) - 1
                if not lines[at].lstrip().startswith("- "):
                    outcome.manual.append(f"{ASF_FILE}:{at + 1}: remove the team entry by hand")
                    return None
                return Edit(at, block_end(lines, at, _indent(lines[at]), item=True) - at, [])
            found = _team_edit(lines, item, outcome)
            if found is not None:
                return found
    return None


@recipe("H-ASF-01")
def recipe_asf_no_teams(tree: Tree, params: Params, outcome: Outcome) -> None:
    for _ in range(50):
        loaded = _asf_text(tree, outcome)
        if loaded is None:
            break
        text, data = loaded
        edit = _team_edit(text.split("\n"), data, outcome)
        if edit is None:
            break
        tree.put(ASF_FILE, apply_edits(text, [edit]))
        outcome.touched(ASF_FILE)
    if ASF_FILE in outcome.files:
        outcome.notes.append(
            f"{ASF_FILE}: team entries removed; a ruleset that needs a bypass uses the Write role "
            "(actor_type: RepositoryRole, actor_id: 4), and environment reviewers are User entries"
        )
    _add_no_teams_hook(tree, outcome)


def _add_no_teams_hook(tree: Tree, outcome: Outcome) -> None:
    rel = tree.find_first(_PRECOMMIT)
    hook = [
        "- repo: local",
        "  hooks:",
        f"    - id: {NO_TEAMS_HOOK}",
        "      name: .asf.yaml names no teams",
        "      language: pygrep",
        f"      entry: {NO_TEAMS_ENTRY}",
        "      files: ^\\.asf\\.yaml$",
    ]
    if rel is None:
        tree.put(_PRECOMMIT[0], "repos:\n" + "\n".join(f"  {line}" for line in hook) + "\n")
        outcome.touched(_PRECOMMIT[0])
        outcome.notes.append(
            f"{_PRECOMMIT[0]}: created with the {NO_TEAMS_HOOK} hook; run it with prek or pre-commit"
        )
        return
    text = tree.read(rel) or ""
    try:
        data = loads(text)
    except YamlError as exc:
        outcome.manual.append(f"{rel}: not read ({exc}); add the {NO_TEAMS_HOOK} hook by hand")
        return
    repos = data.get("repos") if isinstance(data, Map) else None
    hooks = [
        str(h.get("id"))
        for r in as_list(repos)
        if isinstance(r, dict)
        for h in as_list(r.get("hooks"))
        if isinstance(h, dict)
    ]
    if NO_TEAMS_HOOK in hooks:
        return
    lines = text.split("\n")
    if (
        not isinstance(repos, Seq)
        or not data.line_of("repos")
        or inline_value(lines[data.line_of("repos") - 1])
    ):
        outcome.manual.append(f"{rel}: no block repos list; add the {NO_TEAMS_HOOK} hook by hand")
        return
    start = data.line_of("repos") - 1
    dash = _indent(lines[repos.line_at(0) - 1]) if repos else 2
    at = block_end(lines, start, _indent(lines[start]))
    tree.put(rel, apply_edits(text, [Edit(at, 0, [_pad(dash) + line for line in hook])]))
    outcome.touched(rel)


# -- the plan and the files ----------------------------------------------------------------------

#: The one measure a release-branch run applies.
RELEASE_MEASURE = "H-WF-02"

#: Order the recipes run in: triggers before the guards that depend on them.
ORDER = (
    "H-WF-04",
    "H-WF-01",
    "H-WF-03",
    "H-WF-05",
    "H-WF-02",
    "H-WF-15",
    "H-DP-01",
    "H-CC-01",
    "H-ASF-01",
    "H-BR-06",
)


def select(summary: dict[str, Any], requested: list[str], branch: str = "") -> tuple[list[str], list[str]]:
    """``(measures to apply, problems)``: the requested ones, else the summary's GAP measures with a recipe.

    On a release branch (*branch*) only the pinning recipe applies: the update bot lives in the default
    branch's configuration, and that branch's own PR carries it.
    """
    profile = str(summary.get("profile") or "")
    problems: list[str] = []
    if branch:
        problems = [f"{m}: applies only on the default branch" for m in requested if m != RELEASE_MEASURE]
        return ([RELEASE_MEASURE] if not problems else []), problems
    if requested:
        chosen = []
        for measure_id in requested:
            if measure_id not in RECIPES:
                problems.append(f"{measure_id}: no file recipe")
            elif measure_id in ASF_RECIPES and profile != "asf":
                problems.append(f"{measure_id}: applies only under the asf profile")
            else:
                chosen.append(measure_id)
    else:
        chosen = [
            str(r.get("id"))
            for r in summary.get("results") or []
            if isinstance(r, dict) and r.get("status") == "GAP" and str(r.get("id")) in RECIPES
        ]
        chosen = [m for m in chosen if m not in ASF_RECIPES or profile == "asf"]
    return [m for m in ORDER if m in chosen], problems


#: The note on an H-DP-01 the pins brought in, so the maintainer sees why it is in the change.
UPDATE_BOT_NOTE = (
    "planned with H-WF-02: the pins on the release branches need an update bot to keep them current"
)


def plan(root: Path, chosen: list[str], params: Params) -> tuple[Tree, list[Outcome]]:
    """Run the recipes for *chosen* on *root*; nothing is written.

    On the default branch, pinning with release branches to cover brings in the update bot:
    under Dependabot H-DP-01 is planned with H-WF-02, under Renovate (never edited) the
    branches it leaves out are ``manual`` items.
    """
    tree = Tree(root)
    outcomes: list[Outcome] = []
    bot_follows = (
        not params.branch
        and bool(params.release_branches)
        and RELEASE_MEASURE in chosen
        and "H-DP-01" not in chosen
    )
    renovate: Outcome | None = None
    if bot_follows:
        probe = Outcome("H-DP-01")
        if _renovate_uncovered(tree, params, probe):
            probe.notes.append(UPDATE_BOT_NOTE)
            renovate = probe
        else:
            chosen = sorted({*chosen, "H-DP-01"}, key=lambda m: ORDER.index(m) if m in ORDER else len(ORDER))
    for measure_id in chosen:
        outcome = Outcome(measure_id)
        RECIPES[measure_id](tree, params, outcome)
        if bot_follows and measure_id == "H-DP-01":
            outcome.notes.append(UPDATE_BOT_NOTE)
        outcomes.append(outcome)
    if renovate is not None:
        outcomes.append(renovate)
    return tree, outcomes


def unified_diff(tree: Tree) -> str:
    chunks: list[str] = []
    for rel, (before, after) in tree.changed().items():
        chunks.extend(
            difflib.unified_diff(
                (before or "").splitlines(keepends=True),
                after.splitlines(keepends=True),
                fromfile=f"a/{rel}" if before is not None else "/dev/null",
                tofile=f"b/{rel}",
            )
        )
    return "".join(chunks)


def safe_write(root: Path, rel: str, text: str) -> None:
    """Write *text* to *rel* under *root*: no symbolic link on the way, regular files only."""
    parts = PurePosixPath(rel).parts
    if not parts or PurePosixPath(rel).is_absolute() or any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"refusing to write {rel}")
    current = root.resolve()
    for part in parts[:-1]:
        current = current / part
        try:
            mode = current.lstat().st_mode
        except FileNotFoundError:
            current.mkdir()
            continue
        if not stat.S_ISDIR(mode):
            raise ValueError(f"refusing to write {rel}: {current} is not a directory")
    target = current / parts[-1]
    # A missing target is created below; anything that exists must be a regular file.
    if target.is_symlink() or (target.exists() and not stat.S_ISREG(target.lstat().st_mode)):
        raise ValueError(f"refusing to write {rel}: not a regular file")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    # Git records only the executable bit, so a new file is created owner-only; an existing
    # file keeps its mode, as O_TRUNC does not change it.
    fd = os.open(target, flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def drafts(outcomes: list[Outcome], files: list[str], profile: str, branch: str = "") -> dict[str, str]:
    """Commit message, PR title and PR body for the applied measures; the user confirms them."""
    titles = {str(m["id"]): str(m["title"]) for m in catalogue_measures()}
    changed = [o for o in outcomes if o.files]
    subject = "Tighten workflow, dependency and contact files"
    if branch:
        subject = f"Pin actions to commit SHAs on {branch}"
    lines = [f"- {o.id}: {titles.get(o.id, '')}" for o in changed]
    manual = [f"- {o.id}: {item}" for o in outcomes for item in o.manual]
    commit = subject + "\n\n" + "\n".join(lines) + "\n"
    body = ["## What this changes", "", *lines, "", "## Files", "", *[f"- `{f}`" for f in files]]
    infra = sorted({pin for o in outcomes for pin in o.infra})
    if infra:
        body += [
            "",
            "## For Infra to list",
            "",
            "These actions are pinned to a commit the ASF actions allowlist does not list yet:",
            "",
            *[f"- `{action}@{sha}`" + (f" ({version})" if version else "") for action, sha, version in infra],
        ]
    if manual:
        body += ["", "## Left for a follow-up", "", *manual]
    if profile == "asf" and ASF_FILE in files:
        body += [
            "",
            f'After merge, check the commits@ list for an "Error while running github feature" mail about {ASF_FILE}.',
        ]
    return {"commit_message": commit, "pr_title": subject, "pr_body": "\n".join(body) + "\n"}


# -- command ------------------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="repo-hardening-apply-files",
        description="Edit repository files so that the GAP measures of a hardening summary pass.",
    )
    parser.add_argument("--summary", type=Path, required=True, help="the --out summary of the audit")
    parser.add_argument("--repo", type=Path, required=True, help="the local checkout to edit")
    parser.add_argument("--measure", action="append", default=[], help="apply only this measure (repeatable)")
    parser.add_argument("--repository", default="", help="owner/name, for fork guards and the contact form")
    parser.add_argument("--owners", default="", help="CODEOWNERS owners, space separated")
    parser.add_argument("--contact", default="", help="SECURITY.md private contact: an address or form URL")
    parser.add_argument("--response-days", type=int, default=14, help="SECURITY.md answer time in days")
    parser.add_argument("--refs-dir", type=Path, help="directory of saved git ls-remote outputs")
    parser.add_argument("--no-resolve", action="store_true", help="leave unresolved action refs as manual")
    parser.add_argument(
        "--image-digest", action="append", default=[], help="IMAGE=sha256:DIGEST (repeatable)"
    )
    parser.add_argument(
        "--branch",
        default="",
        help="the release branch this checkout is (a worktree of it); only H-WF-02 applies, the PR targets it",
    )
    parser.add_argument(
        "--default-branch",
        default="",
        help="the default branch; --branch equal to it means no release branch",
    )
    parser.add_argument(
        "--allowlist",
        type=Path,
        help="the saved actions.yml of apache/infrastructure-actions; under asf it steers the pin targets",
    )
    parser.add_argument("--diff", type=Path, help="write the unified diff to this file")
    parser.add_argument(
        "--drafts-dir", type=Path, help="write commit-message.txt, pr-body.md and paths.txt here"
    )
    parser.add_argument("--write", action="store_true", help="write the edits into the checkout")
    return parser


def _params(args: argparse.Namespace, profile: str, summary: dict[str, Any]) -> tuple[Params | None, str]:
    digests: dict[str, str] = {}
    for item in args.image_digest:
        image, _, digest = item.partition("=")
        if not _IMAGE.fullmatch(image) or not _IMAGE_DIGEST.fullmatch(digest):
            return None, f"--image-digest {item!r} is not IMAGE=sha256:<64 hex>"
        digests[image] = digest
    if args.repository and not _REPOSITORY.fullmatch(args.repository):
        return None, f"--repository {args.repository!r} is not owner/name"
    owners = args.owners.split()
    if any(not _OWNER.fullmatch(o) for o in owners):
        return None, "--owners takes @user, @org/team or an e-mail address"
    if not 1 <= args.response_days <= 90:
        return None, "--response-days must be between 1 and 90"
    branch = args.branch.strip()
    if branch and not args.default_branch.strip():
        return None, "--branch requires --default-branch"
    if branch == args.default_branch.strip():
        branch = ""
    if branch and (not _BRANCH_NAME.fullmatch(branch) or ".." in branch):
        return None, f"--branch {branch!r} is not a branch name"
    allowlist = None
    if args.allowlist is not None:
        if profile != "asf":
            return None, "--allowlist applies only under the asf profile"
        try:
            allowlist = asf_allowlist.load_allowlist(args.allowlist.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError, YamlError) as exc:
            return None, f"cannot read --allowlist: {exc}"
    return (
        Params(
            profile=profile,
            branch=branch,
            release_branches=tuple(str(b) for b in as_list(summary.get("release_branches"))),
            allowlist=allowlist,
            repository=args.repository,
            owners=owners,
            contact=args.contact.strip(),
            response_days=args.response_days,
            refs_dir=args.refs_dir,
            resolve=not args.no_resolve,
            image_digests=digests,
        ),
        "",
    )


def run(argv: list[str] | None = None) -> tuple[dict[str, Any], int]:
    args = _parser().parse_args(argv)
    try:
        summary = json.loads(args.summary.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {"ok": False, "error": f"cannot read the summary: {exc}"}, 1
    if not isinstance(summary, dict) or not isinstance(summary.get("results"), list):
        return {"ok": False, "error": "the summary has no results list"}, 1
    if not args.repo.is_dir():
        return {"ok": False, "error": f"not a directory: {args.repo}"}, 1
    profile = str(summary.get("profile") or "")
    params, error = _params(args, profile, summary)
    if params is None:
        return {"ok": False, "error": error}, EXIT_USAGE
    chosen, problems = select(summary, args.measure, params.branch)
    if problems:
        return {"ok": False, "error": "; ".join(problems)}, 1
    tree, outcomes = plan(args.repo, chosen, params)
    needs = [need for o in outcomes for need in o.needs]
    if needs:
        return {"ok": False, "needs": needs, "refs_dir": str(args.refs_dir or "")}, EXIT_NEEDS
    changed = tree.changed()
    files = list(changed)
    diff = unified_diff(tree)
    if args.diff:
        args.diff.write_text(diff, encoding="utf-8", newline="\n")
    texts = drafts(outcomes, files, profile, params.branch)
    if args.drafts_dir:
        args.drafts_dir.mkdir(parents=True, exist_ok=True)
        (args.drafts_dir / "commit-message.txt").write_text(texts["commit_message"], encoding="utf-8")
        (args.drafts_dir / "pr-body.md").write_text(texts["pr_body"], encoding="utf-8")
        (args.drafts_dir / "paths.txt").write_text("".join(f"{f}\n" for f in files), encoding="utf-8")
    if args.write:
        for rel, (_before, after) in changed.items():
            safe_write(args.repo, rel, after)
    result = {
        "ok": True,
        "profile": profile,
        "written": bool(args.write and files),
        "files": files,
        "asf_yaml_changed": ASF_FILE in files,
        "pr_title": texts["pr_title"],
        "measures": [
            {"id": o.id, "changed": bool(o.files), "files": o.files, "notes": o.notes, "manual": o.manual}
            for o in outcomes
        ],
    }
    if params.branch:
        result["base"] = params.branch
    return result, 0


def main(argv: list[str] | None = None) -> int:
    """Entry point for ``repo-hardening-apply-files``."""
    summary, code = run(argv)
    json.dump(summary, sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
