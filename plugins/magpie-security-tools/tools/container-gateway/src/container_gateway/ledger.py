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

"""Per-project ledger of image IDs loaded through the gateway (``POST /images/load``).

BuildKit-loaded images arrive via ``docker load`` / ``POST /images/load``
without an ``org.apache.magpie.project`` label, because tar streams carry no
container-gateway image-label metadata. This module keeps a per-project JSON
ledger under the operator's account directory (never under the project tree,
run directory, or extra bind mounts) so the gateway can authorize deleting or
retagging images this project loaded while refusing pre-existing host images or
images carrying another project's label.
"""

import asyncio
import contextlib
import fcntl
import hashlib
import json
import logging
import os
import pwd
import re
import secrets
import stat
from collections.abc import Generator, Iterable
from pathlib import Path

log = logging.getLogger("container-gateway")

_SAFE_IMAGE_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]*$")
_MAX_IMAGE_REF_LEN = 512
_LEDGER_VERSION = 1


def is_safe_image_ref(ref: str) -> bool:
    """Whether ``ref`` is a safe single image reference or ID for inspect queries."""
    if not ref or len(ref) > _MAX_IMAGE_REF_LEN:
        return False
    if ref[0] in ("/", "-", "."):
        return False
    if ".." in ref or "//" in ref or "\\" in ref or "?" in ref or "#" in ref:
        return False
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in ref):
        return False
    return bool(_SAFE_IMAGE_REF_RE.fullmatch(ref))


def parse_load_refs(raw: bytes) -> list[str]:
    """Extract unique safe image refs/IDs from a Docker or libpod ``/images/load`` body."""
    text = raw.decode("utf-8", errors="replace").strip()
    if not text:
        return []

    objects: list[dict[object, object]] = []
    try:
        parsed = json.loads(text)
    except ValueError:
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                objects.append(item)
    else:
        if isinstance(parsed, dict):
            objects.append(parsed)

    seen: set[str] = set()
    refs: list[str] = []

    def _add(candidate: str) -> None:
        candidate = candidate.strip()
        if is_safe_image_ref(candidate) and candidate not in seen:
            seen.add(candidate)
            refs.append(candidate)

    for obj in objects:
        stream = obj.get("stream")
        if isinstance(stream, str):
            for subline in stream.splitlines():
                if "Loaded image:" in subline:
                    _add(subline.split("Loaded image:", 1)[1])
                elif "Loaded image ID:" in subline:
                    _add(subline.split("Loaded image ID:", 1)[1])
        names = obj.get("Names")
        if isinstance(names, list):
            for entry in names:
                if isinstance(entry, str):
                    _add(entry)
    return refs


def account_home() -> Path | None:
    """Resolve the real operator home directory from the account database."""
    try:
        pw_dir = pwd.getpwuid(os.getuid()).pw_dir
    except KeyError, OSError:
        return None
    if not pw_dir:
        return None
    home = Path(pw_dir)
    return home if home.is_absolute() else None


def _realpath_best_effort(path: Path) -> Path:
    try:
        return Path(os.path.realpath(path))
    except OSError, ValueError:
        return path


def _overlaps_any(candidate: Path, roots: Iterable[Path]) -> bool:
    cand_real = _realpath_best_effort(candidate)
    for root in roots:
        root_real = _realpath_best_effort(root)
        if cand_real == root_real or root_real in cand_real.parents or cand_real in root_real.parents:
            return True
    return False


def default_ledger_path(
    project_root: Path,
    *,
    excluded_roots: Iterable[Path] = (),
    state_root: Path | None = None,
) -> Path | None:
    """Path to this project's loaded-image ledger, or None when unsafe to use.

    Refuses symlinks at the state directory, ``loaded-images`` subdirectory, or
    target ledger file, non-directory/non-regular existing paths, and any path
    that overlaps ``excluded_roots`` (project root, run directory, extra binds).
    """
    if state_root is None:
        home = account_home()
        if home is None:
            log.warning("cannot determine account home; disabling loaded-image ledger")
            return None
        state_root = home / ".claude" / "magpie-gateway"
    if not state_root.is_absolute():
        log.warning("loaded-image ledger state root %s is not absolute; disabling", state_root)
        return None

    roots = tuple(excluded_roots)
    ledger_dir = state_root / "loaded-images"
    project_real = _realpath_best_effort(project_root)
    digest = hashlib.sha256(str(project_real).encode("utf-8")).hexdigest()
    ledger_path = ledger_dir / f"{digest}.json"

    for probe in (state_root, ledger_dir, ledger_path):
        if probe.is_symlink():
            log.warning("loaded-image ledger path %s is a symlink; disabling ledger", probe)
            return None
        if _overlaps_any(probe, roots):
            log.warning("loaded-image ledger path %s overlaps excluded root; disabling ledger", probe)
            return None

    if state_root.exists() and not state_root.is_dir():
        log.warning("loaded-image state root %s is not a directory; disabling ledger", state_root)
        return None
    if ledger_dir.exists() and not ledger_dir.is_dir():
        log.warning("loaded-image ledger dir %s is not a directory; disabling ledger", ledger_dir)
        return None
    if ledger_path.exists():
        try:
            st = ledger_path.lstat()
        except OSError:
            return None
        if not stat.S_ISREG(st.st_mode):
            log.warning("loaded-image ledger %s is not a regular file; disabling ledger", ledger_path)
            return None
    return ledger_path


class ImageLedger:
    """Locked, atomic, symlink-safe store of image IDs loaded for one project."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock_path = path.with_suffix(".lock")
        self.load_lock = asyncio.Lock()

    def _ensure_dir(self) -> Path:
        state_root = self.path.parent.parent
        ledger_dir = self.path.parent
        for directory in (state_root, ledger_dir):
            if directory.is_symlink():
                raise OSError(f"refusing symlinked ledger directory {directory}")
            directory.mkdir(mode=0o700, exist_ok=True)
            if directory.is_symlink():
                raise OSError(f"refusing symlinked ledger directory {directory}")
            os.chmod(directory, 0o700)
        return ledger_dir

    @contextlib.contextmanager
    def _locked(self) -> Generator[None]:
        self._ensure_dir()
        if self.lock_path.is_symlink():
            raise OSError(f"refusing symlinked ledger lock {self.lock_path}")
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(self.lock_path, flags, 0o600)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise OSError(f"ledger lock {self.lock_path} is not a regular file")
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def _read_locked(self) -> set[str]:
        if self.path.is_symlink():
            raise OSError(f"refusing symlinked ledger {self.path}")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(self.path, flags)
        except FileNotFoundError:
            return set()
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise OSError(f"ledger {self.path} is not a regular file")
            chunks: list[bytes] = []
            while chunk := os.read(fd, 65536):
                chunks.append(chunk)
        finally:
            os.close(fd)
        raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
        if not raw:
            return set()
        try:
            data = json.loads(raw)
        except ValueError as exc:
            log.warning("corrupt loaded-image ledger %s (%s); treating as empty", self.path, exc)
            return set()
        if isinstance(data, dict):
            entries = data.get("images")
        elif isinstance(data, list):
            entries = data
        else:
            return set()
        if not isinstance(entries, list):
            return set()
        return {item for item in entries if isinstance(item, str) and bool(item)}

    def _write_locked(self, ids: set[str]) -> None:
        ledger_dir = self._ensure_dir()
        if self.path.is_symlink():
            raise OSError(f"refusing symlinked ledger {self.path}")
        payload = json.dumps({"version": _LEDGER_VERSION, "images": sorted(ids)}, indent=2) + "\n"
        tmp = ledger_dir / f".{self.path.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(tmp, flags, 0o600)
        try:
            encoded = payload.encode("utf-8")
            view = memoryview(encoded)
            while view:
                written = os.write(fd, view)
                view = view[written:]
            os.fsync(fd)
        except BaseException:
            os.close(fd)
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        os.close(fd)
        os.replace(tmp, self.path)

    def contains(self, image_id: str) -> bool:
        if not image_id:
            return False
        try:
            with self._locked():
                return image_id in self._read_locked()
        except OSError as exc:
            log.warning("failed reading loaded-image ledger %s: %s", self.path, exc)
            return False

    def ids(self) -> frozenset[str]:
        try:
            with self._locked():
                return frozenset(self._read_locked())
        except OSError as exc:
            log.warning("failed reading loaded-image ledger %s: %s", self.path, exc)
            return frozenset()

    def record(self, image_ids: Iterable[str]) -> set[str]:
        additions = {ident for ident in image_ids if isinstance(ident, str) and ident}
        with self._locked():
            current = self._read_locked()
            updated = current | additions
            if updated != current or not self.path.exists():
                self._write_locked(updated)
            return updated

    def discard(self, image_id: str) -> bool:
        if not image_id:
            return False
        try:
            with self._locked():
                current = self._read_locked()
                if image_id not in current:
                    return False
                current.remove(image_id)
                self._write_locked(current)
                return True
        except OSError as exc:
            log.warning("failed updating loaded-image ledger %s: %s", self.path, exc)
            return False
