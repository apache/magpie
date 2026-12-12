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

"""The repo-health family's state: `repo-health-state.json` in the personal layer.

The file sits next to `reconciled.json`, in this checkout's own layer
(`layers.stamp_dir`): `<git-common-dir>/apache-magpie/` in a repository that
has not adopted Magpie, `<root>/.apache-magpie-local/` in one that has.  It is
bookkeeping (`layers.BOOKKEEPING`), so writing it never makes a layer look
configured.  The layout, with one block per family:

    {
      "schema_version": 1,
      "hardening": {
        "last_checked_at": "2026-12-12T15:40:00Z",
        "last_suggested_at": "2026-12-12T15:40:00Z",
        "catalogue_version": "1",
        "inputs_fingerprint": "sha256:…",
        "results": {"H-BR-01": "PASS", "H-CL-02": "GAP"},
        "external_answers": {"H-RL-01": {"answer": "yes", "at": "2026-12-12"}}
      }
    }

A missing file reads as the empty state.  A file that cannot be parsed, or
that carries another `schema_version`, raises `StateError` on load, and
`save` refuses to replace it: the user decides what happens to it.  Writes are
atomic (a temporary file in the same directory, flushed and synced, then
`os.replace`) and leave the file readable by its owner only.

`inputs_fingerprint` hashes the repository files the hardening checks read,
from the working tree alone, so deciding whether a check is due needs no
network and no API call.  `is_due` combines it with the check interval.

Stdlib only, like the rest of the pre-flight.
"""

import contextlib
import copy
import hashlib
import json
import os
import tempfile
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from setup_preflight.layers import legacy_local_dir, personal_layers, stamp_dir

#: The state as JSON: an object whose blocks hold JSON values.
type State = dict[str, Any]

STATE_NAME = "repo-health-state.json"
SCHEMA_VERSION = 1
FILE_MODE = 0o600
DIR_MODE = 0o700

#: What one measure's last result may be.
RESULTS = frozenset({"PASS", "GAP", "UNKNOWN", "OPTED-OUT"})

#: The hardening block's keys, all optional.
_TIMESTAMP_KEYS = ("last_checked_at", "last_suggested_at")
_STRING_KEYS = ("catalogue_version", "inputs_fingerprint")
_MAP_KEYS = ("results", "external_answers")
_HARDENING_KEYS = frozenset({*_TIMESTAMP_KEYS, *_STRING_KEYS, *_MAP_KEYS})

#: The single files the fingerprint covers, relative to the repository root.
FINGERPRINT_FILES = (
    ".asf.yaml",
    ".github/dependabot.yml",
    ".github/dependabot.yaml",
    "CODEOWNERS",
    ".github/CODEOWNERS",
    "docs/CODEOWNERS",
    "SECURITY.md",
    ".github/SECURITY.md",
)
#: The directories the fingerprint covers whole, every file below them.
FINGERPRINT_TREES = (".github/workflows", ".github/actions")

#: Why `is_due` answered as it did.
DUE_INPUTS_CHANGED = "inputs-changed"
DUE_INTERVAL_ELAPSED = "interval-elapsed"
DUE_NEVER_CHECKED = "never-checked"
NOT_DUE = "not-due"
NOT_DUE_INTERVAL_OFF = "interval-off"


class StateError(Exception):
    """The state file exists but cannot be used as it is."""


# --- timestamps ----------------------------------------------------------------


def format_timestamp(moment: datetime) -> str:
    """`moment` as UTC ISO 8601 with a `Z` suffix, to the second.

    A naive datetime is refused: the state is compared across machines and
    time zones, so every timestamp in it must say which instant it means.
    """
    if moment.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    return moment.astimezone(UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_timestamp(text: str) -> datetime:
    """A timestamp written by `format_timestamp` (or any aware ISO 8601) as an aware datetime."""
    try:
        parsed = datetime.fromisoformat(text)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"not an ISO 8601 timestamp: {text!r}") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"timestamp has no time zone: {text!r}")
    return parsed


# --- shape ----------------------------------------------------------------------


def empty_state() -> State:
    """The state before anything was recorded."""
    return {"schema_version": SCHEMA_VERSION, "hardening": {}}


def validate(state: object) -> State:
    """`state` itself when it has the documented shape; `StateError` naming the first problem otherwise.

    Top-level keys other than `schema_version` and `hardening` are kept as
    they are, so a block another skill adds later survives a write from here.
    """
    if not isinstance(state, dict):
        raise StateError("the state is not a JSON object")
    version = state.get("schema_version")
    if version != SCHEMA_VERSION or isinstance(version, bool):
        raise StateError(f"unsupported schema_version {version!r}; this version reads {SCHEMA_VERSION}")
    hardening = state.get("hardening", {})
    if not isinstance(hardening, dict):
        raise StateError("`hardening` is not an object")
    unknown = sorted(set(hardening) - _HARDENING_KEYS)
    if unknown:
        raise StateError(f"`hardening` has unknown keys: {', '.join(unknown)}")
    for key in _TIMESTAMP_KEYS:
        if key in hardening:
            try:
                parse_timestamp(hardening[key])
            except ValueError as exc:
                raise StateError(f"`hardening.{key}`: {exc}") from exc
    for key in _STRING_KEYS:
        if key in hardening and not isinstance(hardening[key], str):
            raise StateError(f"`hardening.{key}` is not a string")
    _validate_results(hardening.get("results", {}))
    _validate_answers(hardening.get("external_answers", {}))
    return state


def _validate_results(results: object) -> None:
    if not isinstance(results, dict):
        raise StateError("`hardening.results` is not an object")
    for measure, result in results.items():
        if not isinstance(result, str) or result not in RESULTS:
            raise StateError(
                f"`hardening.results.{measure}` is {result!r}, not one of {', '.join(sorted(RESULTS))}"
            )


def _validate_answers(answers: object) -> None:
    if not isinstance(answers, dict):
        raise StateError("`hardening.external_answers` is not an object")
    for measure, entry in answers.items():
        if not isinstance(entry, dict) or set(entry) != {"answer", "at"}:
            raise StateError(f"`hardening.external_answers.{measure}` must hold exactly `answer` and `at`")
        if not all(isinstance(entry[key], str) for key in ("answer", "at")):
            raise StateError(f"`hardening.external_answers.{measure}` values must be strings")


# --- read and write -------------------------------------------------------------


def state_path(root: Path) -> Path:
    """Where this checkout writes the state: next to its `reconciled.json` (`layers.stamp_dir`)."""
    return stamp_dir(root) / STATE_NAME


def read_paths(root: Path) -> list[Path]:
    """Every state file `load` looks at, first existing one wins.

    This checkout's own layer first, then, in a linked worktree of an adopted
    repository, the main checkout's.  An unadopted repository's legacy in-tree
    layer is never read: it is part of the working tree and could have come
    with a clone.
    """
    legacy = legacy_local_dir(root)
    paths = [state_path(root)]
    for layer in personal_layers(root):
        candidate = layer / STATE_NAME
        if layer != legacy and candidate not in paths:
            paths.append(candidate)
    return paths


def load_file(path: Path) -> State:
    """The state in `path`: `empty_state()` when the file does not exist, `StateError` when it is unusable."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return empty_state()
    except (OSError, UnicodeDecodeError) as exc:
        raise StateError(f"{path}: cannot read: {exc}") from exc
    try:
        loaded = json.loads(text)
    except ValueError as exc:
        raise StateError(f"{path}: not valid JSON: {exc}") from exc
    try:
        return validate(loaded)
    except StateError as exc:
        raise StateError(f"{path}: {exc}") from exc


def load(root: Path) -> State:
    """The state for the project at `root` (`read_paths`); `empty_state()` when there is none."""
    for path in read_paths(root):
        if path.exists() or path.is_symlink():
            return load_file(path)
    return empty_state()


def save_file(path: Path, state: Mapping[str, object]) -> None:
    """Atomically write `state` to `path`, mode 0600, creating the directory (mode 0700).

    The state is validated first, and an existing file that does not load
    (`load_file`) is never replaced: it stays for the user to inspect.  The
    temporary file is created exclusively in the same directory under a
    dot-name, synced before `os.replace`, and removed on any failure, so the
    target holds either the old content or the whole new content.
    """
    validate(state)
    if path.exists() or path.is_symlink():
        load_file(path)
    text = json.dumps(state, indent=2, sort_keys=True) + "\n"
    directory = path.parent
    directory.mkdir(parents=True, exist_ok=True, mode=DIR_MODE)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            os.fchmod(handle.fileno(), FILE_MODE)
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    _sync_directory(directory)


def _sync_directory(directory: Path) -> None:
    """Make the rename durable where the platform allows syncing a directory."""
    with contextlib.suppress(OSError):
        fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def save(root: Path, state: Mapping[str, object]) -> Path:
    """Write `state` for the project at `root` (`state_path`); returns the path written."""
    path = state_path(root)
    save_file(path, state)
    return path


# --- updates --------------------------------------------------------------------


def _hardening(state: Mapping[str, object]) -> dict[str, Any]:
    block = state.get("hardening", {})
    return block if isinstance(block, dict) else {}


def record_check(
    state: Mapping[str, object],
    results: Mapping[str, str],
    catalogue_version: str,
    fingerprint: str,
    now: datetime,
) -> State:
    """A copy of `state` recording a finished check at `now`.

    The results replace the previous ones whole; `last_suggested_at` and the
    recorded external answers are kept.
    """
    updated = copy.deepcopy(dict(state))
    block = dict(_hardening(updated))
    block["last_checked_at"] = format_timestamp(now)
    block["catalogue_version"] = catalogue_version
    block["inputs_fingerprint"] = fingerprint
    block["results"] = dict(results)
    updated["hardening"] = block
    return validate(updated)


def record_suggestion(state: Mapping[str, object], now: datetime, fingerprint: str | None = None) -> State:
    """A copy of `state` recording that the check was suggested at `now`, which restarts the timer.

    With `fingerprint`, the inputs as they were when the suggestion was shown
    are stored too, so a change already suggested once is not suggested again
    until the inputs change once more.
    """
    updated = copy.deepcopy(dict(state))
    block = dict(_hardening(updated))
    block["last_suggested_at"] = format_timestamp(now)
    if fingerprint is not None:
        block["inputs_fingerprint"] = fingerprint
    updated["hardening"] = block
    return validate(updated)


# --- inputs fingerprint ---------------------------------------------------------


def _tree_files(root: Path, tree: str) -> Iterator[str]:
    """Every non-directory entry below `<root>/<tree>`, relative to `root`, without following links."""
    base = root / tree
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        # A link to a directory is listed in `dirnames` but not descended into;
        # hash it as a link, like any other.
        names = list(filenames) + [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]
        for name in names:
            yield Path(dirpath, name).relative_to(root).as_posix()


def _entry(root: Path, relative: str) -> tuple[str, bytes]:
    """`(kind, payload)` for one input: its bytes, a link target, or a stable marker."""
    path = root / relative
    if path.is_symlink():
        return "link", os.readlink(path).encode("utf-8", "surrogateescape")
    if not path.exists():
        return "missing", b""
    if not path.is_file():
        return "other", b""
    try:
        return "file", path.read_bytes()
    except OSError:
        return "unreadable", b""


def inputs_fingerprint(root: Path) -> str:
    """`sha256:<hex>` over the hardening inputs in the working tree at `root`.

    Each input contributes its relative path, a kind (`file`, `link`,
    `missing`, `other`, `unreadable`) and, for a file, its bytes; each field is
    length-prefixed so no two sets of inputs hash alike by concatenation.  A
    missing single file and a missing or empty directory each contribute a
    marker, so the value is stable while nothing changes and moves when an
    input appears, disappears or is edited.  Links are recorded, never
    followed.  Reads files only.
    """
    root = Path(root)
    entries: dict[str, tuple[str, bytes]] = {}
    for relative in FINGERPRINT_FILES:
        entries[relative] = _entry(root, relative)
    for tree in FINGERPRINT_TREES:
        base = root / tree
        if base.is_symlink() or not base.is_dir():
            entries[tree + "/"] = _entry(root, tree)
            continue
        files = list(_tree_files(root, tree))
        if not files:
            entries[tree + "/"] = ("empty", b"")
        for relative in files:
            entries[relative] = _entry(root, relative)
    digest = hashlib.sha256()
    for relative in sorted(entries):
        kind, payload = entries[relative]
        for field in (relative.encode("utf-8", "surrogateescape"), kind.encode("ascii"), payload):
            digest.update(len(field).to_bytes(8, "big"))
            digest.update(field)
    return "sha256:" + digest.hexdigest()


# --- schedule -------------------------------------------------------------------


def is_due(
    state: Mapping[str, object], interval_days: int, current_fingerprint: str, now: datetime
) -> tuple[bool, str]:
    """Whether the hardening check is due, and why.

    Due when the recorded inputs fingerprint differs from `current_fingerprint`
    (`inputs-changed`), or when `interval_days` have passed since the later of
    `last_checked_at` and `last_suggested_at` (`interval-elapsed`), or when
    neither was ever recorded (`never-checked`).  An interval of 0 turns the
    timer off: then only a changed fingerprint makes the check due
    (`interval-off` otherwise).  Not due otherwise (`not-due`).
    """
    if interval_days < 0:
        raise ValueError("interval_days must not be negative")
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    block = _hardening(state)
    stored = block.get("inputs_fingerprint")
    if isinstance(stored, str) and stored != current_fingerprint:
        return True, DUE_INPUTS_CHANGED
    if interval_days == 0:
        return False, NOT_DUE_INTERVAL_OFF
    moments = [parse_timestamp(block[key]) for key in _TIMESTAMP_KEYS if isinstance(block.get(key), str)]
    if not moments:
        return True, DUE_NEVER_CHECKED
    if now - max(moments) >= timedelta(days=interval_days):
        return True, DUE_INTERVAL_ELAPSED
    return False, NOT_DUE
