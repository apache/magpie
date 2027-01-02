#!/usr/bin/env magpie-python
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
"""Pick the workspace members the `tests` workflow runs, and group them into jobs.

A member gets pytest when it has a `[tool.pytest.ini_options]` section and does
not opt out with `[tool.magpie.checks] skip = [..., "pytest"]` — the same rule
as `tools/dev/run-workspace-check.sh`. On a pull request only the members with a
changed file other than Markdown or a `.claude-plugin/` manifest (directly or
through a symlinked source), or an input declared in `[tool.magpie.checks] reads`,
are picked, together with every member that depends on one of them, unless
a shared build input changed; on any other event every member is.

With `--base-ref` (the pull request's base commit), the two shared inputs that
change most often are read by content instead of by name:

* a root `pyproject.toml` whose only change is `[project] version`, as in a
  dev-version bump, picks nothing;
* a changed `uv.lock` picks the members whose locked dependency closure (their
  own dependencies and dependency groups, which is what `uv sync --package`
  installs for their tests) holds a package whose lock entry changed. A
  changed root entry beyond its version, or a change outside the package
  entries and the resolution markers (`requires-python`, options, the
  workspace manifest), still picks every member.

Both are compared at the merge base of `--base-ref` and the change, as
`git diff base...head` compares, so a base that moved on does not count its own
changes. `--head-ref` reads the change's side at a commit (a pre-push range)
rather than from the working tree. Anything that cannot be read or parsed falls
back to every member.

Most of a pytest job is setup (checkout, uv, a workspace sync), so the picked
members are grouped:

* up to `SOLO_MAX` members: one job each, named after the member, so a typical
  pull request keeps one check per project;
* more: at most `MAX_BATCHES` jobs, balanced by the size of each member's tests
  (heaviest first onto the lightest job), each running its members one by one.

That split suits a one-vCPU `ubuntu-slim` runner. `--single-job` puts every
picked member into one job instead, for a runner with several cores, where
each member's tests already run in parallel (`pytest -n auto`) and one job
waits for one runner and pays its setup once.

Prints a JSON array of `{"key", "name", "paths", "packages"}` for the workflow's
matrix (`paths` and `packages` space-separated, in the same order; `packages` are
the members' project names, so a job syncs only what its members declare).
`--changed-file` names a file listing the changed paths, or `-` to read them from stdin;
omit it for a full run.
`--paths` prints the picked member paths one per line instead, for the local
`workspace-pytest` hook, so a commit runs the same members a pull request would.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path, PurePosixPath

SOLO_MAX = 6
MAX_BATCHES = 8

#: The shared toolchain every member's `dev` group lists; not a dependency to follow.
TOOLCHAIN = "magpie-dev"

# A change to any of these can affect every member's tests.
GLOBAL = frozenset(
    {
        "pyproject.toml",
        "uv.lock",
        "tools/dev/run-workspace-check.sh",
        "tools/dev/ci-pytest-batches.py",
        ".github/workflows/tests.yml",
        ".github/workflows/ci.yml",
    }
)


def has_pytest(root: Path, path: str) -> bool:
    with (root / path / "pyproject.toml").open("rb") as f:
        tool = tomllib.load(f).get("tool", {})
    if "ini_options" not in tool.get("pytest", {}):
        return False
    return "pytest" not in tool.get("magpie", {}).get("checks", {}).get("skip", [])


def find_linked_sources(root: Path, path: str) -> list[str]:
    """Repo-relative targets of the directory symlinks under a member.

    A member such as `tools/setup-preflight` tests code that lives elsewhere in
    the tree through a `src/` symlink; a change at the target is a change to
    the member.
    """
    resolved_root = root.resolve()
    linked = []
    for current, dirs, _ in os.walk(root / path):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d != "node_modules"]
        for name in dirs:
            entry = Path(current) / name
            if not entry.is_symlink():
                continue
            try:
                linked.append(entry.resolve().relative_to(resolved_root).as_posix())
            except ValueError:
                continue
    return sorted(linked)


def declared_reads(root: Path, path: str) -> list[str]:
    """Explicit test inputs: repo-relative POSIX paths or glob patterns."""
    with (root / path / "pyproject.toml").open("rb") as f:
        tool = tomllib.load(f).get("tool", {})
    reads = tool.get("magpie", {}).get("checks", {}).get("reads", [])
    if not isinstance(reads, list) or any(
        not isinstance(p, str)
        or not p
        or p.startswith("/")
        or "\\" in p
        or ":" in p
        or any(part in {"", ".", ".."} for part in p.split("/"))
        for p in reads
    ):
        raise ValueError(
            f"{path}/pyproject.toml: tool.magpie.checks.reads must be a list of "
            "repo-relative POSIX paths or glob patterns"
        )
    return reads


def member_changed(
    path: str,
    changed: list[str],
    linked: list[str] | None = None,
    reads: list[str] | None = None,
) -> bool:
    """A declared input, or a file under the member other than Markdown/plugin manifests.

    Not only Python: tests also run shell scripts and read data files beside
    the code (`tools/agent-isolation` tests `agent-iso.sh`). A dev-version bump
    rewrites every `.claude-plugin/plugin.json`, which no member's tests read;
    the `check-family-plugins` hook checks them. Explicit reads override these
    exclusions and can live outside the member. Match names, not files on disk,
    so added and deleted inputs work too; use Git's case-sensitive POSIX paths.
    """
    prefixes = tuple(p + "/" for p in [path, *(linked or [])])
    return any(
        any(PurePosixPath(c).full_match(pattern, case_sensitive=True) for pattern in (reads or []))
        or (c.startswith(prefixes) and not c.endswith(".md") and "/.claude-plugin/" not in c)
        for c in changed
    )


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def find_dependents(root: Path, paths: list[str]) -> dict[str, set[str]]:
    """Map each member to the members that depend on it, at runtime or in a dependency group.

    Groups count because a test-only dependency is still exercised by the
    dependent's tests (`release-management` tests run `release-config`).
    `TOOLCHAIN` does not: every member lists it in its `dev` group for the shared
    toolchain, and following it would turn any change under `tools/dev` into a
    full run.
    """
    pyprojects = {}
    for path in paths:
        with (root / path / "pyproject.toml").open("rb") as f:
            pyprojects[path] = tomllib.load(f)
    by_name = {
        _normalize(data["project"]["name"]): path
        for path, data in pyprojects.items()
        if "name" in data.get("project", {})
    }
    by_name.pop(TOOLCHAIN, None)
    dependents: dict[str, set[str]] = {path: set() for path in paths}
    for path, data in pyprojects.items():
        project = data.get("project", {})
        requirements = list(project.get("dependencies", []))
        for extra in project.get("optional-dependencies", {}).values():
            requirements += extra
        for group in data.get("dependency-groups", {}).values():
            requirements += [r for r in group if isinstance(r, str)]
        for requirement in requirements:
            target = by_name.get(_normalize(re.split(r"[\s\[<>=!~;@(]", requirement, maxsplit=1)[0]))
            if target is not None and target != path:
                dependents[target].add(path)
    return dependents


class Everything(Exception):
    """A shared input changed in a way that can reach every member."""


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True, text=True).stdout


def merge_base(root: Path, base_ref: str, head_ref: str | None) -> str:
    """Where the change forked from `base_ref`, as `git diff base...head` compares.

    A base that moved on since (a `main` that took other merges) would otherwise
    count its own changes as the pull request's. Falls back to `base_ref`.
    """
    try:
        return _git(root, "merge-base", base_ref, head_ref or "HEAD").strip() or base_ref
    except OSError, subprocess.CalledProcessError:
        return base_ref


def _toml(root: Path, ref: str | None, name: str) -> dict:
    """`name` at `ref`, or on disk without one; `Everything` when it cannot be read."""
    try:
        if ref is None:
            return tomllib.loads((root / name).read_text(encoding="utf-8"))
        return tomllib.loads(_git(root, "show", f"{ref}:{name}"))
    except (OSError, subprocess.CalledProcessError, tomllib.TOMLDecodeError) as exc:
        raise Everything(f"cannot read {name} at {ref or 'the working tree'}") from exc


def _at_base(root: Path, base_ref: str, name: str) -> dict:
    """`name` (a TOML file) as it was at `base_ref`; `Everything` when it cannot be read."""
    return _toml(root, base_ref, name)


def _without_version(pyproject: dict) -> dict:
    project = {k: v for k, v in pyproject.get("project", {}).items() if k != "version"}
    return {**pyproject, "project": project}


def _lock_entries(lock: dict) -> dict[str, list[str]]:
    """Lock entries by normalised package name; a name can be locked at several versions."""
    entries: dict[str, list[str]] = {}
    for entry in lock.get("package", []):
        entries.setdefault(_normalize(entry["name"]), []).append(json.dumps(entry, sort_keys=True))
    return {name: sorted(texts) for name, texts in entries.items()}


def _lock_edges(lock: dict) -> dict[str, set[str]]:
    """Every package's direct dependencies, its extras and dependency groups included."""
    edges: dict[str, set[str]] = {}
    for entry in lock.get("package", []):
        deps = list(entry.get("dependencies", []))
        for key in ("optional-dependencies", "dev-dependencies"):
            for group in entry.get(key, {}).values():
                deps.extend(group)
        edges.setdefault(_normalize(entry["name"]), set()).update(_normalize(d["name"]) for d in deps)
    return edges


def _closure(edges: dict[str, set[str]], start: str) -> set[str]:
    seen = {start}
    pending = [start]
    while pending:
        for dep in edges.get(pending.pop(), set()) - seen:
            seen.add(dep)
            pending.append(dep)
    return seen


def lock_affected(root: Path, base_ref: str, paths: list[str], head_ref: str | None = None) -> set[str]:
    """The members whose locked closure holds a package `uv.lock` changed since `base_ref`."""
    head = _toml(root, head_ref, "uv.lock")
    base = _at_base(root, base_ref, "uv.lock")
    # `resolution-markers` lists the forks of the resolution; what a fork
    # changes in what gets installed shows in the package entries it touches.
    entries_only = {"package", "resolution-markers"}
    if {k: v for k, v in head.items() if k not in entries_only} != {
        k: v for k, v in base.items() if k not in entries_only
    }:
        raise Everything("uv.lock changed outside its package entries")
    old, new = _lock_entries(base), _lock_entries(head)
    changed = {name for name in old.keys() | new.keys() if old.get(name) != new.get(name)}
    root_name = _normalize(_toml(root, head_ref, "pyproject.toml").get("project", {}).get("name", ""))
    if root_name in changed:
        strip = [
            [
                json.dumps({k: v for k, v in json.loads(t).items() if k != "version"}, sort_keys=True)
                for t in side
            ]
            for side in (old.get(root_name, []), new.get(root_name, []))
        ]
        if strip[0] != strip[1]:
            raise Everything("the root's lock entry changed beyond its version")
        changed.discard(root_name)
    edges = _lock_edges(head)
    return {p for p in paths if _closure(edges, _normalize(package(root, p))) & changed}


def shared_affected(
    root: Path, changed: list[str], base_ref: str | None, paths: list[str], head_ref: str | None = None
) -> set[str]:
    """The members the changed shared inputs reach; `Everything` when that is all of them."""
    shared = [c for c in changed if c in GLOBAL]
    if not shared:
        return set()
    if base_ref is None or any(c not in {"pyproject.toml", "uv.lock"} for c in shared):
        raise Everything("a shared build input changed")
    base_ref = merge_base(root, base_ref, head_ref)
    affected: set[str] = set()
    if "pyproject.toml" in shared:
        head = _toml(root, head_ref, "pyproject.toml")
        if _without_version(head) != _without_version(_at_base(root, base_ref, "pyproject.toml")):
            raise Everything("the root pyproject.toml changed beyond its version")
    if "uv.lock" in shared:
        affected |= lock_affected(root, base_ref, paths, head_ref)
    return affected


def select(
    root: Path, changed: list[str] | None, base_ref: str | None = None, head_ref: str | None = None
) -> list[str]:
    """The members to test: those a change touches, plus every member depending on them."""
    with (root / "pyproject.toml").open("rb") as f:
        paths = tomllib.load(f)["tool"]["uv"]["workspace"]["members"]
    try:
        if changed is None:
            raise Everything("a full run")
        from_shared = shared_affected(root, changed, base_ref, paths, head_ref)
    except Everything:
        affected = set(paths)
    else:
        affected = from_shared | {
            p
            for p in paths
            if member_changed(p, changed, find_linked_sources(root, p), declared_reads(root, p))
        }
        dependents = find_dependents(root, paths)
        pending = list(affected)
        while pending:
            for dependent in dependents[pending.pop()] - affected:
                affected.add(dependent)
                pending.append(dependent)
    picked = [p for p in paths if p in affected and has_pytest(root, p)]
    return sorted(picked, key=lambda p: p.rsplit("/", 1)[-1])


def weight(root: Path, path: str) -> int:
    """Lines of test code: a cheap, deterministic stand-in for how long a member's tests take."""
    tests = root / path / "tests"
    if not tests.is_dir():
        return 1
    return max(1, sum(len(f.read_bytes().splitlines()) for f in sorted(tests.rglob("*.py"))))


def package(root: Path, path: str) -> str:
    with (root / path / "pyproject.toml").open("rb") as f:
        return str(tomllib.load(f)["project"]["name"])


def _name(path: str) -> str:
    return path.rsplit("/", 1)[-1]


def batches(paths: list[str], weights: dict[str, int]) -> list[dict[str, str]]:
    if len(paths) <= SOLO_MAX:
        return [{"key": _name(p), "name": _name(p), "paths": p} for p in paths]
    count = min(MAX_BATCHES, len(paths))
    groups: list[list[str]] = [[] for _ in range(count)]
    loads = [0] * count
    # Longest-processing-time first; ties broken by name so the split is stable.
    for path in sorted(paths, key=lambda p: (-weights[p], _name(p))):
        slot = min(range(count), key=lambda i: (loads[i], i))
        groups[slot].append(path)
        loads[slot] += weights[path]
    out = []
    for index, group in enumerate(groups, start=1):
        names = sorted(_name(p) for p in group)
        shown = ", ".join(names[:3]) + (f", +{len(names) - 3}" if len(names) > 3 else "")
        out.append(
            {"key": f"batch-{index}", "name": f"{index}/{count}: {shown}", "paths": " ".join(sorted(group))}
        )
    return out


def single_job(paths: list[str]) -> list[dict[str, str]]:
    """Every member in one job; no job at all for an empty selection."""
    if not paths:
        return []
    if len(paths) == 1:
        return [{"key": "all", "name": _name(paths[0]), "paths": paths[0]}]
    names = [_name(p) for p in paths]
    shown = ", ".join(names[:3]) + (f", +{len(names) - 3}" if len(names) > 3 else "")
    return [{"key": "all", "name": f"{len(paths)} members: {shown}", "paths": " ".join(paths)}]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument(
        "--changed-file", type=Path, help="file listing a pull request's changed paths, or - for stdin"
    )
    parser.add_argument("--paths", action="store_true", help="print the picked member paths, one per line")
    parser.add_argument(
        "--base-ref",
        help="the pull request's base commit: read a changed root pyproject.toml or uv.lock by content",
    )
    parser.add_argument(
        "--head-ref",
        help="read the root pyproject.toml and uv.lock at this commit instead of from the working tree",
    )
    parser.add_argument(
        "--single-job",
        action="store_true",
        help="put every picked member into one job, for a multi-core runner",
    )
    args = parser.parse_args(argv)
    changed = None
    if args.changed_file:
        if str(args.changed_file) == "-":
            raw_lines = sys.stdin.read().splitlines()
        else:
            raw_lines = args.changed_file.read_text(encoding="utf-8").splitlines()
        changed = [line.strip().replace("\\", "/") for line in raw_lines if line.strip()]
    paths = select(args.root, changed, args.base_ref, args.head_ref)
    if args.paths:
        for path in paths:
            print(path)
        return 0
    out = single_job(paths) if args.single_job else batches(paths, {p: weight(args.root, p) for p in paths})
    for batch in out:
        batch["packages"] = " ".join(package(args.root, p) for p in batch["paths"].split())
    json.dump(out, sys.stdout)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
