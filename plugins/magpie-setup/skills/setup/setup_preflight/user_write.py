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

"""Place the per-user `user.md` template without composing the file.

`setup install` Step 9b recommends `~/.config/apache-magpie/user.md`, with the
legacy project-local `.apache-magpie-overrides/user.md` as the fallback.  The
mechanical part is a copy from the shipped template; this command does that
copy, refuses a symlink on either side, and never overwrites a file already
present.  The skill still fills the `TODO` fields afterwards, because those are
the operator's answers, not the mechanics.

Run it as a console script (`setup-user-write`, from the `setup-preflight`
workspace member) or as a module:

    python3 -m setup_preflight.user_write --template <dir>/user.md \
      --dest ~/.config/apache-magpie/user.md --write

Without `--write` it reports and leaves the destination alone.  The report is
JSON:

    {"action": "create" | "would-create" | "unchanged" | "refuse",
     "template": "...", "dest": "...", "copied": true | false}
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path


class Refused(ValueError):
    """The user template cannot be written safely."""


def run(template: Path, dest: Path, *, write: bool = False) -> dict:
    if template.is_symlink():
        raise Refused(f"template is a symlink, refusing to follow it: {template}")
    if not template.is_file():
        raise Refused(f"template does not exist: {template}")
    if dest.is_symlink():
        raise Refused(f"destination is a symlink, refusing to follow it: {dest}")
    if dest.exists():
        if not dest.is_file():
            raise Refused(f"destination is not a regular file: {dest}")
        return {
            "action": "unchanged",
            "template": str(template),
            "dest": str(dest),
            "copied": False,
        }
    if write:
        created_parent = not dest.parent.exists()
        dest.parent.mkdir(parents=True, exist_ok=True)
        if created_parent:
            dest.parent.chmod(0o700)
        shutil.copy2(template, dest)
        dest.chmod(0o600)
        return {
            "action": "create",
            "template": str(template),
            "dest": str(dest),
            "copied": True,
        }
    return {
        "action": "would-create",
        "template": str(template),
        "dest": str(dest),
        "copied": False,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="setup-user-write",
        description="Copy the shipped per-user user.md template into place.",
    )
    parser.add_argument("--template", type=Path, required=True)
    parser.add_argument("--dest", type=Path, required=True)
    parser.add_argument("--write", action="store_true", help="write the file")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = run(args.template, args.dest, write=args.write)
    except Refused as exc:
        print(f"setup-user-write: {exc}", file=sys.stderr)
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
        print(f"setup-user-write: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
