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

"""Write the committed marketplace floor in `.apache-magpie.lock`.

`setup adopt` Step 2 records the floor from Step 1: the method, the
marketplace URL, the minimum version, and the plugin list.  The lock is a
committed file, and the rest of `setup` reads it as the project's adoption
record.  This command is the named operation for that write, so the agent
does not compose the lock's text itself.

It touches only the floor.  An existing `reconciled:` block and the comment
lines above plugin entries are carried over verbatim, because `adopt`,
`reconcile` and `update` own the reconciliation state and the comments record
accepted risks.  A re-adoption may drop a plugin, but it never lowers
`min_version`: a floor going backwards would silently withdraw a requirement
the project already made.

Run it as a console script (`setup-lock-write`, from the `setup-preflight`
workspace member) or as a module:

    python3 -m setup_preflight.lock_write --min-version 0.3.0 \
      --plugin magpie-setup --plugin magpie-utilities \
      --plugin magpie-agent-guard --plugin magpie-vetted-ops \
      --plugin magpie-security-tools --write

Without `--write` it reports what it would write and leaves the file alone.
The report is JSON:

    {"action": "create" | "update" | "unchanged" | "refuse",
     "path": ".apache-magpie.lock", "min_version": "0.3.0",
     "plugins": ["magpie-setup", ...], "preserved_reconciled": true,
     "comments_preserved": ["magpie-setup", ...],
     "comments_dropped": [...], "comment_lines_dropped": [...]}

`comment_lines_dropped` lists every line of the old lock that carried a
comment and is not in the new one: a comment the floor does not keep (above
`method:`, say, or inline on `min_version:`) is reported, never lost silently.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

from . import version
from .lockfile import MalformedLock, load, strip_comment
from .settings_merge import known_plugins

DEFAULT_LOCK = Path(".apache-magpie.lock")
DEFAULT_URL = "apache/magpie"
HEADER = "# .apache-magpie.lock — committed; the project's floor.\n\n"


class Refused(ValueError):
    """The lock cannot be written without losing or weakening its record."""


def _plugin_layout(text: str) -> tuple[str | None, dict[str, str], dict[str, str]]:
    """The `plugins:` header line and, per entry, its comments and original line.

    Matching uses the reader's normalization (`strip_comment`), so an inline
    comment on the header or on an entry does not hide either one.  The lines
    kept for output are the originals, because the comment above an entry is
    the accepted-risk record `adopt` Step 1 writes.
    """
    header: str | None = None
    comments: dict[str, str] = {}
    entries: dict[str, str] = {}
    pending: list[str] = []
    in_plugins = False
    for line in text.splitlines():
        normalized = strip_comment(line)
        body = normalized.strip()
        if not in_plugins:
            if body == "plugins:":
                in_plugins = True
                header = line.rstrip()
            continue
        if not body:
            if line.strip().startswith("#"):
                pending.append(line.rstrip())
            else:
                pending = []
            continue
        if normalized == normalized.lstrip(" "):
            break
        if body.startswith("- "):
            name = body[2:].strip()
            if pending:
                comments[name] = "\n".join(pending)
            entries[name] = line.rstrip()
            pending = []
            continue
        break
    return header, comments, entries


def _reconciled_block(text: str) -> str:
    """The `reconciled:` block, verbatim, stopping at the next top-level field."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if strip_comment(line).strip() == "reconciled:"), None)
    if start is None:
        return ""
    end = len(lines)
    for i in range(start + 1, len(lines)):
        normalized = strip_comment(lines[i])
        if not normalized.strip():
            continue
        if normalized == normalized.lstrip(" "):
            end = i
            break
    return "\n".join(lines[start:end]).rstrip() + "\n"


def _comment_lines_dropped(old_text: str, new_text: str) -> list[str]:
    """Lines of the old lock that carry a comment and are not in the new one."""
    kept = {line.rstrip() for line in new_text.splitlines()}
    return [line.rstrip() for line in old_text.splitlines() if "#" in line and line.rstrip() not in kept]


def _render(
    url: str,
    min_version: str,
    plugins: list[str],
    header: str | None,
    comments: dict[str, str],
    entries: dict[str, str],
    reconciled: str,
) -> str:
    lines = [
        HEADER.rstrip("\n"),
        "",
        "method:       marketplace",
        f"url:          {url}",
        f"min_version:  {min_version}",
        "",
        header or "plugins:",
    ]
    for plugin in plugins:
        if plugin in comments:
            lines.append(comments[plugin])
        lines.append(entries.get(plugin, f"  - {plugin}"))
    body = "\n".join(lines) + "\n"
    if reconciled:
        body += "\n" + reconciled
    return body


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        if path.exists():
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def run(
    lock_path: Path,
    min_version: str,
    plugins: list[str],
    *,
    url: str = DEFAULT_URL,
    write: bool = False,
    accept_marketplace: bool = False,
) -> dict:
    if not re.fullmatch(r"[^\s/]+/[^\s/]+", url):
        raise Refused(f"--url must be owner/name with no whitespace, got {url!r}")
    if not plugins:
        raise Refused("no plugins: the floor cannot be empty")
    if len(set(plugins)) != len(plugins):
        raise Refused("duplicate plugin entries in the floor")
    unknown = sorted(set(plugins) - known_plugins())
    if unknown:
        raise Refused(f"{', '.join(unknown)} is not shipped by the {DEFAULT_URL} marketplace")
    if url != DEFAULT_URL and not accept_marketplace:
        raise Refused(f"{url} is not {DEFAULT_URL}; pass --accept-marketplace after confirming the cost")
    try:
        version.parse(min_version)
    except version.InvalidVersion as exc:
        raise Refused(str(exc)) from exc

    old_text = ""
    if lock_path.exists():
        old_text = lock_path.read_text(encoding="utf-8")
        try:
            existing = load(lock_path)
        except MalformedLock as exc:
            raise Refused(f"{lock_path} does not parse: {exc}") from exc
        if existing is not None:
            if existing.method not in (None, "marketplace"):
                raise Refused(
                    f"{lock_path} records method {existing.method!r}; this tool writes only the marketplace floor"
                )
            if existing.min_version and version.below(min_version, existing.min_version):
                raise Refused(f"refusing to lower min_version from {existing.min_version} to {min_version}")

    header, comments, entries = _plugin_layout(old_text)
    reconciled = _reconciled_block(old_text)
    new_text = _render(url, min_version, plugins, header, comments, entries, reconciled)
    if old_text == new_text:
        return {
            "action": "unchanged",
            "path": str(lock_path),
            "min_version": min_version,
            "plugins": plugins,
            "preserved_reconciled": bool(reconciled),
            "comments_preserved": sorted(set(plugins) & set(comments)),
            "comments_dropped": sorted(set(comments) - set(plugins)),
            "comment_lines_dropped": [],
        }
    action = "update" if old_text else "create"
    if write:
        _write(lock_path, new_text)
    return {
        "action": action,
        "path": str(lock_path),
        "min_version": min_version,
        "plugins": plugins,
        "preserved_reconciled": bool(reconciled),
        "comments_preserved": sorted(set(plugins) & set(comments)),
        "comments_dropped": sorted(set(comments) - set(plugins)),
        "comment_lines_dropped": _comment_lines_dropped(old_text, new_text),
    }


def validate_floor(plugins: list[str]) -> None:
    """Refuse a floor that breaks the Step 1 rules."""
    missing = {"magpie-setup", "magpie-vetted-ops"} - set(plugins)
    if missing:
        raise Refused(f"the floor must list {', '.join(sorted(missing))}")
    families = {
        "magpie-security",
        "magpie-setup",
        "magpie-pr-management",
        "magpie-release-management",
        "magpie-contributor-growth",
        "magpie-repo-health",
        "magpie-utilities",
    }
    if set(plugins) & families and "magpie-security-tools" not in plugins:
        raise Refused("a floor with any of those families must also list magpie-security-tools")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="setup-lock-write",
        description="Write the committed marketplace floor in .apache-magpie.lock.",
    )
    parser.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    parser.add_argument("--min-version", required=True)
    parser.add_argument(
        "--plugin",
        action="append",
        dest="plugins",
        required=True,
        help="a plugin in the floor (repeat for each)",
    )
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument(
        "--accept-marketplace",
        action="store_true",
        help=f"write a marketplace other than {DEFAULT_URL}",
    )
    parser.add_argument("--write", action="store_true", help="write the lock")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        validate_floor(args.plugins)
        report = run(
            args.lock,
            args.min_version,
            args.plugins,
            url=args.url,
            write=args.write,
            accept_marketplace=args.accept_marketplace,
        )
    except Refused as exc:
        print(f"setup-lock-write: {exc}", file=sys.stderr)
        print(json.dumps({"action": "refuse", "error": str(exc), "path": str(args.lock)}))
        return 2
    except OSError as exc:
        print(f"setup-lock-write: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
