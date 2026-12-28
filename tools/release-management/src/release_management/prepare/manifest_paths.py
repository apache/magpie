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
"""The paths a `version_manifest_files` entry stands for.

A `<word>` part of an entry, as in `plugins/foo-<name>/plugin.json`, is any
name within that one path segment, as `release-verify version` reads it. An
entry without one stands for itself.
"""

import glob
import os
import re
from collections.abc import Iterable
from pathlib import PurePosixPath

_WORD = re.compile(r"<[^<>/]+>")


class EntryError(ValueError):
    """A `<word>` entry that is not a plain relative path."""


def checked(entry: str) -> str:
    """`entry`, refused when it has a `<word>` part and `release-verify version` refuses its spelling."""
    if _WORD.search(entry) and ("`" in entry or {"", ".."} & set(entry.split("/"))):
        raise EntryError(
            f"a path with a <word> part is relative, without .., empty parts or backticks: {entry}"
        )
    return entry


def norm(path: str) -> str:
    return str(PurePosixPath(path.strip().strip("`").removeprefix("./")))


def _regex(entry: str) -> re.Pattern[str]:
    return re.compile("([^/]+)".join(re.escape(piece) for piece in _WORD.split(entry)))


def matches(entry: str, path: str) -> bool:
    """Whether `entry` stands for `path`."""
    entry, path = norm(entry), norm(path)
    if not _WORD.search(entry):
        return entry == path
    return ".." not in path.split("/") and _regex(entry).fullmatch(path) is not None


def resolve(entries: Iterable[str], paths: Iterable[str]) -> list[str]:
    """`entries` with each `<word>` entry replaced by the `paths` it stands for, or kept when there is none."""
    paths = list(paths)
    out: list[str] = []
    for entry in entries:
        found = [path for path in paths if matches(entry, path)] if _WORD.search(entry) else []
        out += found or [entry]
    return list(dict.fromkeys(out))


def local_copies(shown: str, local: str) -> list[tuple[str, str]]:
    """(repository path, local copy) for each file on disk that `local` stands for.

    The names found for the `<word>` parts of `local` fill those of `shown` in
    the same order.
    """
    if not _WORD.search(local):
        return [(shown, local)]
    regex = _regex(local)
    out = []
    # `*` is the nearest glob; the expression then keeps only what the entry stands for.
    wanted = "*".join(glob.escape(piece) for piece in _WORD.split(local))
    for path in sorted(p.replace(os.sep, "/") for p in glob.glob(wanted, include_hidden=True)):
        if match := regex.fullmatch(path):
            names = iter(match.groups())
            same_parts = len(_WORD.findall(shown)) == len(match.groups())
            out.append((_WORD.sub(lambda _, names=names: next(names), shown) if same_parts else path, path))
    if not out:
        raise FileNotFoundError(f"no file matches {local}")
    return out
