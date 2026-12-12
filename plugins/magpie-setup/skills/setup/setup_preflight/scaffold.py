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

"""Scaffold `.apache-magpie-overrides/` from the shipped project template.

`setup install` Step 9 copied the template files with ad-hoc file operations
and then edited `project.md`.  This command performs the copy as one named
operation: it never overwrites a file already in the destination, refuses a
symlink in the template, copies only its top-level files, and excludes the
files the step says stay out of the committed override surface by default
(the personal `user.md` and contributor-growth files among them).

It is a copy, not a merge: the agent still fills the `project.md` values after
the scaffold.  A file that already exists is reported and left alone, so a
re-run after a partial install is safe.

Run it as a console script (`setup-scaffold`, from the `setup-preflight`
workspace member) or as a module:

    python3 -m setup_preflight.scaffold --template <dir> --dest <dir> --write

Without `--write` it reports what it would copy and leaves the destination
alone.  The report is JSON:

    {"action": "create" | "merge" | "refuse",
     "template": "...", "dest": "...",
     "copied": ["..."], "skipped_existing": ["..."],
     "excluded": ["..."], "symlinks_refused": ["..."]}
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

DEFAULT_TEMPLATE = Path("plugins/magpie-setup/templates")
DEFAULT_DEST = Path(".apache-magpie-overrides")
DEFAULT_EXCLUDES = frozenset(
    {
        ".gitignore",
        "pr-management-triage-ci-check-map.md",
        "committer-onboarding-config.md",
        "committer-readiness.md",
        "contributor-identities.md",
        "contributor-nomination-config.md",
        "contributor-sentiment-config.md",
        "user.md",
    }
)


class Refused(ValueError):
    """The scaffold cannot be written safely."""


def run(
    template: Path,
    dest: Path,
    *,
    excludes: set[str] | frozenset[str] = frozenset(),
    write: bool = False,
) -> dict:
    if not template.is_dir():
        raise Refused(f"template directory does not exist: {template}")
    if dest.is_symlink():
        raise Refused(f"destination is a symlink, refusing to follow it: {dest}")
    if dest.exists() and not dest.is_dir():
        raise Refused(f"destination is not a directory: {dest}")

    existed = dest.exists()
    excluded_names = DEFAULT_EXCLUDES | set(excludes)
    copied: list[str] = []
    skipped: list[str] = []
    excluded: list[str] = []
    symlinks: list[str] = []

    # Top level only: a subdirectory (`workflows/`) holds templates other
    # skills render, not override configuration.
    for path in sorted(template.iterdir()):
        rel = path.relative_to(template)
        name = rel.as_posix()
        if path.is_symlink():
            symlinks.append(name)
            continue
        if path.is_dir():
            excluded.append(name + "/")
            continue
        if name in excluded_names or rel.name in excluded_names:
            excluded.append(name)
            continue
        target = dest / rel
        if target.exists() or target.is_symlink():
            skipped.append(name)
            continue
        copied.append(name)
        if write:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)

    return {
        "action": "merge" if existed else "create",
        "template": str(template),
        "dest": str(dest),
        "copied": copied,
        "skipped_existing": skipped,
        "excluded": excluded,
        "symlinks_refused": symlinks,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="setup-scaffold",
        description="Copy the shipped project template into .apache-magpie-overrides/.",
    )
    parser.add_argument("--template", type=Path, default=DEFAULT_TEMPLATE)
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST)
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        help="an extra template file to leave out (repeatable)",
    )
    parser.add_argument("--write", action="store_true", help="write the scaffold")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = run(args.template, args.dest, excludes=set(args.exclude), write=args.write)
    except Refused as exc:
        print(f"setup-scaffold: {exc}", file=sys.stderr)
        print(
            json.dumps(
                {
                    "action": "refuse",
                    "error": str(exc),
                    "template": str(args.template),
                    "dest": str(args.dest),
                }
            )
        )
        return 2
    except OSError as exc:
        print(f"setup-scaffold: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
