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

"""Live release branches: which branches of a repository to audit besides the default one.

The command makes no network call.  It reads vetted reads the skill saved with
``vetted-op-read --caller repo-hardening-audit --save <name> <op> [arg]``:

* ``branch-heads <pattern>``, one JSON object per line ``{"name", "sha", "committed"}``;
* ``run-list``, whose ``headBranch`` and ``createdAt`` tell where CI ran lately;
* ``repo-tree <branch>`` and ``repo-file-text <path> <branch>`` for the files of a confirmed branch.

``plan`` proposes the candidates: a branch is *live* when its head commit is at
most :data:`LIVE_DAYS` days old.  A recent workflow run is evidence shown to the
maintainer, never a reason for liveness.  A branch the project declares (the
``release-trains.md`` branches in flight, the ``target-branch`` entries of
``dependabot.yml``) is listed even when it matches no pattern; a declared
branch with no head is reported as missing.  The skill puts the planned names into
commands, so a name :func:`ref_ok` refuses is only ever reported as ``unreadable``.

``files`` writes the workflow and action files of each confirmed branch under
``<out-dir>/<branch_dir(branch)>/``.  A branch whose name the ``repo-tree`` and
``repo-file-text`` operations would refuse is reported as ``unreadable``; no read
is asked for it.

Both commands exit ``3`` with ``{"needs": [{"op", "args", "save"}, ...]}`` while
reads are missing, like ``repo-hardening-check-api``.

:func:`main` is the ``repo-hardening-branches`` command.  Standard library only.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from repo_hardening import yaml_subset
from repo_hardening.checks_api import EXIT_NEEDS_READS, Reads, Unreadable
from repo_hardening.layers import config_layers
from repo_hardening.repo_files import INCOMPLETE_MARKER, mark_incomplete

#: A head commit at most this many days old makes a branch live.
LIVE_DAYS = 365

#: Globs of the branches proposed by default; the project's declared branches come on top.
DEFAULT_PATTERNS: tuple[str, ...] = ("v*", "*-stable", "*-test", "release*", "branch-*", "*.x")

SOURCE_TRAINS = "release-trains"
SOURCE_DEPENDABOT = "dependabot"
SOURCE_PATTERN = "pattern"
SOURCE_PREVIOUS = "previous"

NOT_PLAIN = "the branch name is not a ref the read operations accept"

RELEASE_TRAINS_FILE = "release-trains.md"
TRAINS_HEADING = "release branches currently in flight"

# Mirror of ``_REF`` in tools/vetted-ops/src/vetted_ops/ops.py: the ref rule of
# ``repo-tree`` and ``repo-file-text`` (which also refuse ``..``).  Nothing is
# imported from vetted-ops; keep the two in step.
_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,200}$")
# Mirror of ``_REPO_PATH`` in the same file: the path rule of ``repo-file-text``.
_REPO_PATH = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._/-]{0,300}$")

# Mirror of ``_BRANCH_GLOB`` and ``branch_pattern`` in the same file: the rule of the
# ``branch-heads`` read (no ``..``, ``//``, trailing ``/``, ``.`` or ``.lock``).
_BRANCH_GLOB = re.compile(r"^[A-Za-z0-9*][A-Za-z0-9._/+*-]{0,199}$")

_WORKFLOW_PATH = re.compile(r"^\.github/workflows/[^/]+\.ya?ml$")
_ACTION_PATH = re.compile(r"(^|/)action\.ya?ml$")
_BULLET_BRANCH = re.compile(r"^\s*[-*]\s+(?:\*\*)?`([^`\s]+)`")


@dataclass(frozen=True)
class Candidate:
    name: str
    sha: str
    committed: date
    live: bool
    sources: tuple[str, ...]
    last_run: date | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "sha": self.sha,
            "committed": self.committed.isoformat(),
            "live": self.live,
            "sources": list(self.sources),
            "last_run": self.last_run.isoformat() if self.last_run else None,
        }


def branch_dir(name: str) -> str:
    """The directory name of a branch under the workspace: ``/`` becomes ``__``."""
    return name.replace("/", "__")


def pattern_ok(name: str) -> bool:
    """Whether the ``branch-heads`` read accepts *name* as its pattern."""
    return (
        ".." not in name
        and _BRANCH_GLOB.match(name) is not None
        and not name.endswith(("/", ".", ".lock"))
        and "//" not in name
    )


def ref_ok(name: str) -> bool:
    """Whether ``repo-tree`` and ``repo-file-text`` accept *name* as a ref."""
    return ".." not in name and _REF.match(name) is not None


def _parse_day(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        return None


# --------------------------------------------------------------------------
# Declared branches
# --------------------------------------------------------------------------


def trains_branches(text: str) -> list[str]:
    """Branch names that lead a bullet under the "Release branches currently in flight" heading."""
    names: list[str] = []
    inside = False
    for line in text.splitlines():
        if line.startswith("#"):
            inside = line.lstrip("#").strip().lower() == TRAINS_HEADING
            continue
        if inside and (match := _BULLET_BRANCH.match(line)):
            names.append(match.group(1))
    return names


def dependabot_branches(text: str) -> list[str]:
    """The ``target-branch`` values of the ``updates`` entries of a ``dependabot.yml``."""
    try:
        doc = yaml_subset.loads(text)
    except yaml_subset.YamlError:
        return []
    updates = doc.get("updates") if isinstance(doc, dict) else None
    found: list[str] = []
    for entry in updates if isinstance(updates, list) else []:
        target = entry.get("target-branch") if isinstance(entry, dict) else None
        if isinstance(target, str) and target and target not in found:
            found.append(target)
    return found


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except OSError, UnicodeDecodeError:
        return None


def declared_branches(root: Path, project_config: Path | None) -> dict[str, str]:
    """Branch name to the source that declares it: ``release-trains`` or ``dependabot``.

    ``release-trains.md`` is read from *project_config* when given, else from the
    config layers of *root* (personal first).  Dependabot is read from
    ``<root>/.github/dependabot.yml`` or ``.yaml``.  The release-trains source wins.
    """
    declared: dict[str, str] = {}
    layers = [project_config] if project_config is not None else config_layers(root)
    for layer in layers:
        text = _read(layer / RELEASE_TRAINS_FILE)
        if text is not None:
            for name in trains_branches(text):
                declared.setdefault(name, SOURCE_TRAINS)
            break
    for filename in ("dependabot.yml", "dependabot.yaml"):
        text = _read(root / ".github" / filename)
        if text is not None:
            for name in dependabot_branches(text):
                declared.setdefault(name, SOURCE_DEPENDABOT)
            break
    return declared


# --------------------------------------------------------------------------
# Candidates
# --------------------------------------------------------------------------


def candidates(
    heads: list[dict[str, Any]],
    runs: list[dict[str, Any]],
    declared: dict[str, str],
    patterns: tuple[str, ...],
    today: date,
    default_branch: str,
) -> tuple[list[Candidate], list[str]]:
    """The branches to propose, newest head first, and the declared branches that have no head.

    The default branch is never a candidate.  A head is kept when it matches a
    pattern or is declared.
    """
    last_run: dict[str, date] = {}
    for run in runs:
        branch, day = run.get("headBranch"), _parse_day(run.get("createdAt"))
        if isinstance(branch, str) and day is not None and (branch not in last_run or day > last_run[branch]):
            last_run[branch] = day
    found: dict[str, Candidate] = {}
    for head in heads:
        name, sha, day = head.get("name"), head.get("sha"), _parse_day(head.get("committed"))
        if not isinstance(name, str) or not isinstance(sha, str) or day is None or name == default_branch:
            continue
        if name in found:
            continue
        by_pattern = any(fnmatch.fnmatchcase(name, p) for p in patterns)
        if name not in declared and not by_pattern:
            continue
        sources = ([declared[name]] if name in declared else []) + ([SOURCE_PATTERN] if by_pattern else [])
        found[name] = Candidate(
            name, sha, day, (today - day).days <= LIVE_DAYS, tuple(sources), last_run.get(name)
        )
    ordered = sorted(found.values(), key=lambda c: (c.committed, c.name), reverse=True)
    missing = sorted(n for n in declared if n not in found and n != default_branch)
    return ordered, missing


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------


def _needs_result(reads: Reads) -> tuple[dict[str, Any], int]:
    return {
        "ok": False,
        "needs": [n.as_dict() for n in reads.needs.values()],
        "hint": "save each read with vetted-op-read --caller repo-hardening-audit --save <save> <op> <args>, "
        "pass failed ones with --failed <save>, and run again",
    }, EXIT_NEEDS_READS


def _json_lines(reads: Reads, op: str, *args: str) -> list[dict[str, Any]]:
    return [v for v in reads.values(op, *args) if isinstance(v, dict)]


def run_plan(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    if not args.saved_dir.is_dir():
        return {"ok": False, "error": f"--saved-dir {args.saved_dir} is not a directory"}, 1
    declared = declared_branches(args.repo, args.project_config)
    patterns = tuple(args.pattern) or DEFAULT_PATTERNS
    unreadable: list[dict[str, str]] = []
    if args.from_state:
        recorded, problem = _state_branches(args.repo, args.preflight_dir)
        args.previous = [*args.previous, *recorded]
        if problem:
            unreadable.append({"branch": "repo-health-state.json", "reason": problem})
    # A declared or previously confirmed name is a glob too, so a branch no pattern matches is
    # still read.  A name the branch-heads read refuses is reported, never asked for.
    wanted: dict[str, str] = {}
    for name in [*declared, *args.previous]:
        if name in patterns or name in wanted:
            continue
        if not pattern_ok(name):
            unreadable.append(
                {"branch": name, "reason": "the name is not a pattern the branch-heads read accepts"}
            )
        elif not ref_ok(name):
            unreadable.append({"branch": name, "reason": NOT_PLAIN})
        else:
            wanted[name] = declared.get(name, SOURCE_PREVIOUS)
    globs = [*patterns, *wanted]
    not_granted = set(args.not_granted)
    reads = Reads(args.saved_dir, args.failed)
    reads.want(
        *(("branch-heads", g) for g in globs if "branch-heads" not in not_granted),
        *([("run-list",)] if "run-list" not in not_granted else []),
    )
    if reads.needs:
        return _needs_result(reads)
    heads: list[dict[str, Any]] = []
    own: dict[str, set[object]] = {}
    # Any branch-heads read that failed leaves the list unsettled: the recorded list must stay.
    settled = True
    for op in sorted(not_granted):
        unreadable.append({"branch": op, "reason": _not_granted(op)})
    for glob in globs if "branch-heads" not in not_granted else []:
        try:
            read_heads = _json_lines(reads, "branch-heads", glob)
        except Unreadable as exc:
            settled = False
            unreadable.append({"branch": glob, "reason": f"the read {exc.name} failed"})
            continue
        own[glob] = {h.get("name") for h in read_heads}
        heads.extend(read_heads)
    if "branch-heads" in not_granted:
        settled = False
    runs: list[dict[str, Any]] = []
    if "run-list" not in not_granted:
        try:
            runs = _json_lines(reads, "run-list")
        except Unreadable as exc:
            unreadable.append({"branch": "run-list", "reason": f"the read {exc.name} failed"})
    known = {**{n: s for n, s in declared.items() if pattern_ok(n) and ref_ok(n)}, **wanted}
    found, missing = candidates(heads, runs, known, patterns, args.today or date.today(), args.default_branch)
    # Git allows more characters in a branch name than the read operations do.
    reported = {u["branch"] for u in unreadable}
    unreadable.extend(
        {"branch": c.name, "reason": NOT_PLAIN}
        for c in found
        if not ref_ok(c.name) and c.name not in reported
    )
    found = [c for c in found if ref_ok(c.name)]
    # Missing only when the branch's own read came back without it, never because that read failed.
    missing = [n for n in missing if n in declared and n in own]
    # Dropped only when the branch's own read came back without it.
    dropped = [
        {"branch": b, "note": "the branch no longer exists; dropped"}
        for b in dict.fromkeys(args.previous)
        if b in own and b not in own[b] and b != args.default_branch
    ]
    # An earlier branch whose own read did not come back is neither confirmed live nor dropped.
    found_names = {c.name for c in found}
    unverified = [
        b
        for b in dict.fromkeys(args.previous)
        if b not in own and b not in found_names and b != args.default_branch and ref_ok(b)
    ]
    document = {
        "settled": settled,
        "candidates": [c.as_dict() for c in found],
        "missing": missing,
        "dropped": dropped,
        "unverified": unverified,
        "unreadable": unreadable,
    }
    args.out.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "settled": settled,
        "candidates": len(found),
        "live": sum(c.live for c in found),
        "missing": missing,
        "dropped": dropped,
        "unverified": unverified,
        "unreadable": unreadable,
        "out": str(args.out),
    }, 0


def _not_granted(op: str) -> str:
    """The one line for a read the policy does not grant the audit, whatever the number of patterns."""
    return (
        f"the {op} read is not granted to repo-hardening-audit: add {op!r} to its entry "
        "in the policy's [callers] table"
    )


def _state_branches(root: Path, explicit: Path | None) -> tuple[list[str], str | None]:
    """The branches recorded by the last audit for *root*, and why none could be read."""
    from repo_hardening import results  # deferred: only --from-state needs the pre-flight state module

    try:
        rhs = results.state_module(results.preflight_dir(explicit, root))
    except results.InputError as exc:
        return [], f"the recorded branches were not read: {exc}"
    try:
        state = rhs.load(root.resolve())
    except (rhs.StateError, OSError, ValueError) as exc:
        return [], f"the recorded branches were not read: {exc}"
    return results.recorded_release_branches(state), None


def _tree_paths(reads: Reads, branch: str) -> list[str]:
    paths = reads.names("repo-tree", branch)
    return [p for p in paths if _REPO_PATH.match(p) and (_WORKFLOW_PATH.match(p) or _ACTION_PATH.search(p))]


def run_files(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    if not args.saved_dir.is_dir():
        return {"ok": False, "error": f"--saved-dir {args.saved_dir} is not a directory"}, 1
    reads = Reads(args.saved_dir, args.failed)
    unreadable: list[dict[str, str]] = []
    wanted: dict[str, list[str]] = {}
    for branch in args.branch:
        if not ref_ok(branch):
            unreadable.append({"branch": branch, "reason": NOT_PLAIN})
            continue
        if reads.state("repo-tree", branch) == "missing":
            reads.want(("repo-tree", branch))
            continue
        try:
            wanted[branch] = _tree_paths(reads, branch)
        except Unreadable:
            unreadable.append({"branch": branch, "reason": "the file listing could not be read"})
            # A directory left by an earlier run must not pass for this branch's files.
            stale = args.out_dir / branch_dir(branch)
            if stale.is_dir() and not stale.is_symlink():
                mark_incomplete(stale, ["(the file listing)"])
            continue
        reads.want(*(("repo-file-text", p, branch) for p in wanted[branch]))
    if reads.needs:
        return _needs_result(reads)
    written: dict[str, list[str]] = {}
    for branch, paths in wanted.items():
        target = args.out_dir / branch_dir(branch)
        target.mkdir(parents=True, exist_ok=True)
        written[branch] = []
        missed: list[str] = []
        for path in paths:
            try:
                text = reads.text("repo-file-text", path, branch)
            except Unreadable:
                unreadable.append({"branch": f"{branch}:{path}", "reason": "the file could not be read"})
                missed.append(path)
                continue
            destination = target / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(text, encoding="utf-8")
            written[branch].append(path)
        if missed:
            mark_incomplete(target, missed)
        else:
            (target / INCOMPLETE_MARKER).unlink(missing_ok=True)
    return {
        "ok": True,
        "dirs": {b: branch_dir(b) for b in written},
        "files": written,
        "unreadable": unreadable,
        "out_dir": str(args.out_dir),
    }, 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="repo-hardening-branches",
        description="Propose live release branches and read their workflow files, from saved vetted reads.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--saved-dir", type=Path, required=True, help="directory of reads saved with --save")
        p.add_argument(
            "--failed", action="append", default=[], metavar="NAME", help="save name of a failed read"
        )

    plan = sub.add_parser("plan", help="propose the candidate release branches")
    common(plan)
    plan.add_argument("--repo", type=Path, default=Path(), help="checkout holding .github/dependabot.yml")
    plan.add_argument("--project-config", type=Path, help="directory holding release-trains.md")
    plan.add_argument("--pattern", action="append", default=[], help="branch glob; repeatable")
    plan.add_argument("--default-branch", required=True)
    plan.add_argument(
        "--previous", action="append", default=[], metavar="B", help="branch of an earlier summary"
    )
    plan.add_argument(
        "--from-state",
        action="store_true",
        help="also take as --previous the branches the last audit recorded in repo-health-state.json",
    )
    plan.add_argument(
        "--not-granted",
        action="append",
        default=[],
        choices=("branch-heads", "run-list"),
        help="a read the policy refused as not permitted for the caller; none of its reads is asked for",
    )
    plan.add_argument("--preflight-dir", type=Path, help=argparse.SUPPRESS)
    plan.add_argument("--today", type=date.fromisoformat, help=argparse.SUPPRESS)
    plan.add_argument("--out", type=Path, required=True)
    plan.set_defaults(handler=run_plan)

    files = sub.add_parser("files", help="write the workflow files of confirmed branches")
    common(files)
    files.add_argument("--branch", action="append", required=True, help="confirmed branch; repeatable")
    files.add_argument("--out-dir", type=Path, required=True)
    files.set_defaults(handler=run_files)
    return parser


def run(argv: list[str] | None = None) -> tuple[dict[str, Any], int]:
    args = _parser().parse_args(argv)
    return args.handler(args)


def main(argv: list[str] | None = None) -> int:
    """Entry point for ``repo-hardening-branches``."""
    summary, code = run(argv)
    json.dump(summary, sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
