# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
"""A project's own body-field parser, for a report layout that is not ``###`` sections.

`setup config` generates one from tools/body-field-contract/formats/_template.py
when `detect` reports ``field_layout: custom``, runs the conformance suite on
it, and hands the maintainer ``trust-parser`` to run in their own terminal,
which records ``body_parser: {path, sha256}`` in the committed descriptor and
the same hash in the maintainer's own record.

The parser is code from the tracker's repository, which vetted operations run
outside the sandbox, so it is loaded only when every check holds:

1. the descriptor names it;
2. its path is a ``.py`` file directly in
   ``.apache-magpie-overrides/tools/local-tracker/parsers/`` at the top of the
   working copy: no absolute path, no ``..``, no symlink anywhere on the way;
3. its SHA-256 matches the descriptor's **and** the one the user confirmed on
   this machine, recorded in ``~/.config/apache-magpie/local-tracker-parsers.json``
   under the account's home directory (from the OS account database, never
   ``$HOME`` or ``USERPROFILE``), under the working copy's real path.

The record is kept where only the user writes, and opened without following
symlinks. Nothing in a working copy can stand in for it (a committed ``.svn/``
or any other file is the repository's own content), and the secure setup never
lets a sandboxed command write under ``~/.config/apache-magpie``.
``trust-parser`` asks for the confirmation itself, on the controlling terminal,
so an agent's shell, which has none, cannot record one.

Any mismatch refuses (exit 2) and says to review the change and re-confirm
through `setup config`. A tracker whose descriptor says ``field_layout:
custom`` never falls back to the default parser.
"""

import contextlib
import errno
import hashlib
import importlib.util
import json
import os
import secrets
import stat
import sys
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import BinaryIO

from . import vcs
from .vcs import WorkingCopy

PARSER_DIR = PurePosixPath(".apache-magpie-overrides/tools/local-tracker/parsers")
TRUST_RELATIVE_PATH = Path(".config") / "apache-magpie" / "local-tracker-parsers.json"
#: The user's confirmed hashes: {working-copy real path: {parser path: sha256}}.
TRUST_FILE = Path("~") / TRUST_RELATIVE_PATH
#: What a format adapter provides (tools/body-field-contract/contract.md, "Format adapters").
INTERFACE = (
    "FORMAT",
    "list_fields",
    "extract_field",
    "replace_field",
    "append_field",
    "normalise",
    "boundary_name",
    "FieldNotFoundError",
    "DuplicateFieldError",
    "AmbiguousFieldError",
)


class ParserRefused(Exception):
    """The custom parser cannot be trusted; the message says why and what to do."""


class ParserUnverifiable(ParserRefused):
    """The user's record cannot be read here: the secure setup denies the sandbox reads under it."""


def _refuse(why: str) -> ParserRefused:
    return ParserRefused(
        f"{why}. The tracker's custom body parser is not loaded, and the tracker is not read with the "
        "default parser either: review the parser file's diff, then re-confirm it with `setup config` "
        "(which hands you the `magpie-local-tracker trust-parser` command to run in your own terminal)."
    )


def _unverifiable(path: Path, exc: PermissionError) -> ParserUnverifiable:
    # The record shares ~/.config/apache-magpie with credentials, so the
    # secure setup's sandbox may not read it: nothing to re-confirm, the
    # command has to run where the record is readable.
    return ParserUnverifiable(
        f"{path} cannot be read here ({exc.strerror}), so the tracker's custom body parser "
        "cannot be verified: inside the secure setup's sandbox that is by design. Run the command "
        "through vetted operations (vetted-op-read, vetted-op-tracker), which run outside the "
        "sandbox; the tracker is not read with the default parser meanwhile."
    )


def trust_file() -> Path:
    """The user's record of confirmed parsers, outside every working copy.

    Located under :func:`vcs.account_home`, never ``$HOME`` or ``USERPROFILE``:
    whoever invokes the command can set environment variables, and this record
    gates executing repository Python code outside the sandbox.
    """
    home = vcs.account_home()
    if home is None:
        raise _refuse("cannot find the account's home directory to locate the custom parser trust record")
    return home / TRUST_RELATIVE_PATH


def _key(wc: WorkingCopy) -> str:
    return os.path.realpath(wc.top)


def _validate_relative(relative: str) -> PurePosixPath:
    rel = PurePosixPath(relative)
    if (
        not relative
        or "\0" in relative
        or "\\" in relative
        or rel.is_absolute()
        or ".." in rel.parts
        or rel.parent != PARSER_DIR
        or rel.suffix != ".py"
    ):
        raise _refuse(
            f"the descriptor's body_parser path {relative!r} is not a .py file directly in {PARSER_DIR}/"
        )
    return rel


def resolve(wc: WorkingCopy, relative: str) -> Path:
    """The parser's absolute path, refusing anything outside the parser directory or behind a symlink."""
    rel = _validate_relative(relative)
    current = wc.top
    for part in rel.parts:
        current = current / part
        if vcs._redirects(current):
            raise _refuse(f"{current} is a symlink")
    if not current.is_file():
        raise _refuse(f"{current} does not exist")
    return current


def _is_regular_file(fd: int) -> bool:
    """Whether the descriptor refers to a regular file.

    The check has to run on the descriptor, before it is wrapped: ``os.fdopen``
    refuses a directory outright, so a check after the wrap would turn the
    refusal into an uncaught error and leave the descriptor open.
    """
    try:
        return stat.S_ISREG(os.fstat(fd).st_mode)
    except OSError:
        return False


def _read_handle(handle: BinaryIO, path: Path, *, require_owner: bool = False) -> bytes:
    """Verify an already-open file is a regular file (and owned by the user if requested), then read it.

    The caller opens the file and hands over the file object, so the descriptor is closed by the
    caller's ``with`` block whichever way this returns.
    """
    try:
        st = os.fstat(handle.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise _refuse(f"{path} is not a regular file")
        if require_owner and os.name == "posix" and st.st_uid != os.getuid():
            raise _refuse(f"{path} is not owned by the current account")
        return handle.read()
    except ParserRefused:
        raise
    except OSError as exc:
        raise _refuse(f"{path} cannot be read ({exc})") from exc


def _read_parser(wc: WorkingCopy, relative: str) -> tuple[Path, bytes]:
    """Resolve and read ``relative`` without following symlinks or blocking on non-regular files."""
    rel = _validate_relative(relative)
    target = wc.top.joinpath(*rel.parts)
    o_nofollow = getattr(os, "O_NOFOLLOW", None)
    o_directory = getattr(os, "O_DIRECTORY", None)
    o_nonblock = getattr(os, "O_NONBLOCK", 0)
    if o_nofollow is not None and o_directory is not None:
        dir_flags = os.O_RDONLY | o_directory | o_nofollow
        try:
            dir_fd = os.open(wc.top, os.O_RDONLY | o_directory)
        except OSError as exc:
            raise _refuse(f"{target} cannot be read ({exc})") from exc
        try:
            current = wc.top
            for part in rel.parts[:-1]:
                current = current / part
                try:
                    next_fd = os.open(part, dir_flags, dir_fd=dir_fd)
                except FileNotFoundError as exc:
                    raise _refuse(f"{target} does not exist") from exc
                except OSError as exc:
                    if exc.errno == errno.ELOOP or (exc.errno == errno.ENOTDIR and vcs._redirects(current)):
                        raise _refuse(f"{current} is a symlink") from exc
                    if exc.errno == errno.ENOTDIR:
                        raise _refuse(f"{target} does not exist") from exc
                    raise _refuse(f"{target} cannot be read ({exc})") from exc
                os.close(dir_fd)
                dir_fd = next_fd
            try:
                file_fd = os.open(rel.parts[-1], os.O_RDONLY | o_nofollow | o_nonblock, dir_fd=dir_fd)
            except FileNotFoundError as exc:
                raise _refuse(f"{target} does not exist") from exc
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise _refuse(f"{target} is a symlink") from exc
                raise _refuse(f"{target} cannot be read ({exc})") from exc
        finally:
            os.close(dir_fd)
        if not _is_regular_file(file_fd):
            os.close(file_fd)
            raise _refuse(f"{target} is not a regular file")
        with os.fdopen(file_fd, "rb") as handle:
            return target, _read_handle(handle, target)
    current = wc.top
    for part in rel.parts:
        current = current / part
        if vcs._redirects(current):
            raise _refuse(f"{current} is a symlink")
    try:
        file_fd = os.open(target, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except FileNotFoundError as exc:
        raise _refuse(f"{target} does not exist") from exc
    except OSError as exc:
        raise _refuse(f"{target} cannot be read ({exc})") from exc
    if not _is_regular_file(file_fd):
        os.close(file_fd)
        raise _refuse(f"{target} is not a regular file")
    with os.fdopen(file_fd, "rb") as handle:
        return target, _read_handle(handle, target)


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_trust_bytes(path: Path) -> bytes | None:
    """Read the trust record without following symlinks at ``apache-magpie`` or the file itself."""
    o_nofollow = getattr(os, "O_NOFOLLOW", None)
    o_directory = getattr(os, "O_DIRECTORY", None)
    o_nonblock = getattr(os, "O_NONBLOCK", 0)
    config_dir = path.parent.parent
    if o_nofollow is not None and o_directory is not None:
        try:
            config_fd = os.open(config_dir, os.O_RDONLY | o_directory | o_nofollow)
        except FileNotFoundError:
            return None
        except PermissionError as exc:
            raise _unverifiable(path, exc) from exc
        except OSError as exc:
            if exc.errno == errno.ELOOP or (exc.errno == errno.ENOTDIR and vcs._redirects(config_dir)):
                raise _refuse(f"{config_dir} is a symlink") from exc
            raise _refuse(f"{path} cannot be read ({exc})") from exc
        dir_fd = -1
        try:
            try:
                dir_fd = os.open(path.parent.name, os.O_RDONLY | o_directory | o_nofollow, dir_fd=config_fd)
            except FileNotFoundError:
                return None
            except PermissionError as exc:
                raise _unverifiable(path, exc) from exc
            except OSError as exc:
                if exc.errno == errno.ELOOP or (exc.errno == errno.ENOTDIR and vcs._redirects(path.parent)):
                    raise _refuse(f"{path.parent} is a symlink") from exc
                if exc.errno == errno.ENOTDIR:
                    raise _refuse(f"{path.parent} is not a directory") from exc
                raise _refuse(f"{path} cannot be read ({exc})") from exc
            if os.name == "posix" and os.fstat(dir_fd).st_uid != os.getuid():
                raise _refuse(f"{path.parent} is not owned by the current account")
            try:
                file_fd = os.open(path.name, os.O_RDONLY | o_nofollow | o_nonblock, dir_fd=dir_fd)
            except FileNotFoundError:
                return None
            except PermissionError as exc:
                raise _unverifiable(path, exc) from exc
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise _refuse(f"{path} is a symlink") from exc
                raise _refuse(f"{path} cannot be read ({exc})") from exc
        finally:
            if dir_fd != -1:
                os.close(dir_fd)
            os.close(config_fd)
        if not _is_regular_file(file_fd):
            os.close(file_fd)
            raise _refuse(f"{path} is not a regular file")
        with os.fdopen(file_fd, "rb") as handle:
            return _read_handle(handle, path, require_owner=True)
    try:
        if vcs._redirects(config_dir):
            raise _refuse(f"{config_dir} is a symlink")
        if vcs._redirects(path.parent):
            raise _refuse(f"{path.parent} is a symlink")
        if not path.parent.exists():
            return None
        if not path.parent.is_dir():
            raise _refuse(f"{path.parent} is not a directory")
        if vcs._redirects(path):
            raise _refuse(f"{path} is a symlink")
        file_fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except FileNotFoundError:
        return None
    except PermissionError as exc:
        raise _unverifiable(path, exc) from exc
    except ParserRefused:
        raise
    except OSError as exc:
        raise _refuse(f"{path} cannot be read ({exc})") from exc
    if not _is_regular_file(file_fd):
        os.close(file_fd)
        raise _refuse(f"{path} is not a regular file")
    with os.fdopen(file_fd, "rb") as handle:
        return _read_handle(handle, path, require_owner=True)


def _records() -> dict[str, object]:
    path = trust_file()
    raw = _read_trust_bytes(path)
    if raw is None:
        return {}
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise _refuse(f"{path} cannot be read ({exc})") from exc
    return data if isinstance(data, dict) else {}


def _write_trust_bytes(path: Path, payload: bytes) -> None:
    """Atomically write the trust record with mode 0600, refusing symlinks or non-regular targets."""
    o_nofollow = getattr(os, "O_NOFOLLOW", None)
    o_directory = getattr(os, "O_DIRECTORY", None)
    config_dir = path.parent.parent
    try:
        config_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise _refuse(f"{path} cannot be written ({exc})") from exc
    if o_nofollow is not None and o_directory is not None:
        try:
            config_fd = os.open(config_dir, os.O_RDONLY | o_directory | o_nofollow)
        except OSError as exc:
            if exc.errno == errno.ELOOP or (exc.errno == errno.ENOTDIR and vcs._redirects(config_dir)):
                raise _refuse(f"{config_dir} is a symlink") from exc
            raise _refuse(f"{path} cannot be written ({exc})") from exc
        dir_fd = -1
        tmp_name: str | None = None
        try:
            with contextlib.suppress(FileExistsError):
                os.mkdir(path.parent.name, 0o700, dir_fd=config_fd)
            try:
                dir_fd = os.open(path.parent.name, os.O_RDONLY | o_directory | o_nofollow, dir_fd=config_fd)
            except OSError as exc:
                if exc.errno == errno.ELOOP or (exc.errno == errno.ENOTDIR and vcs._redirects(path.parent)):
                    raise _refuse(f"{path.parent} is a symlink") from exc
                if exc.errno == errno.ENOTDIR:
                    raise _refuse(f"{path.parent} is not a directory") from exc
                raise _refuse(f"{path} cannot be written ({exc})") from exc
            if os.name == "posix" and os.fstat(dir_fd).st_uid != os.getuid():
                raise _refuse(f"{path.parent} is not owned by the current account")
            try:
                existing = os.stat(path.name, dir_fd=dir_fd, follow_symlinks=False)
            except FileNotFoundError:
                existing = None
            if existing is not None:
                if stat.S_ISLNK(existing.st_mode):
                    raise _refuse(f"{path} is a symlink")
                if not stat.S_ISREG(existing.st_mode):
                    raise _refuse(f"{path} is not a regular file")
                if os.name == "posix" and existing.st_uid != os.getuid():
                    raise _refuse(f"{path} is not owned by the current account")
            tmp_name = f".{path.name}.{secrets.token_hex(8)}.tmp"
            tmp_fd = os.open(
                tmp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | o_nofollow, 0o600, dir_fd=dir_fd
            )
            try:
                if hasattr(os, "fchmod"):
                    os.fchmod(tmp_fd, 0o600)
                with os.fdopen(tmp_fd, "wb") as handle:
                    tmp_fd = -1
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
            finally:
                if tmp_fd != -1:
                    os.close(tmp_fd)
            os.replace(tmp_name, path.name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
            tmp_name = None
        except ParserRefused:
            raise
        except OSError as exc:
            raise _refuse(f"{path} cannot be written ({exc})") from exc
        finally:
            if tmp_name is not None and dir_fd != -1:
                with contextlib.suppress(OSError):
                    os.unlink(tmp_name, dir_fd=dir_fd)
            if dir_fd != -1:
                os.close(dir_fd)
            os.close(config_fd)
        return
    try:
        if vcs._redirects(config_dir):
            raise _refuse(f"{config_dir} is a symlink")
        with contextlib.suppress(FileExistsError):
            os.mkdir(path.parent, 0o700)
        if vcs._redirects(path.parent):
            raise _refuse(f"{path.parent} is a symlink")
        if not path.parent.is_dir():
            raise _refuse(f"{path.parent} is not a directory")
        if vcs._redirects(path):
            raise _refuse(f"{path} is a symlink")
        if path.exists() and not path.is_file():
            raise _refuse(f"{path} is not a regular file")
        tmp_fd, tmp_path = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    except ParserRefused:
        raise
    except OSError as exc:
        raise _refuse(f"{path} cannot be written ({exc})") from exc
    try:
        with os.fdopen(tmp_fd, "wb") as handle:
            tmp_fd = -1
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except OSError as exc:
        with contextlib.suppress(OSError):
            os.unlink(tmp_path)
        raise _refuse(f"{path} cannot be written ({exc})") from exc
    finally:
        if tmp_fd != -1:
            os.close(tmp_fd)


def trusted(wc: WorkingCopy) -> dict[str, str]:
    """The hashes the user confirmed for this working copy, by parser path."""
    entry = _records().get(_key(wc))
    return {str(k): str(v) for k, v in entry.items()} if isinstance(entry, dict) else {}


def trust(wc: WorkingCopy, relative: str, expected: str, confirm: Callable[[str], bool]) -> tuple[Path, str]:
    """Record ``relative``'s hash once it is ``expected``, the reviewed hash, and ``confirm`` says yes.

    ``confirm`` gets the question to put to the user. Returns the trust file and the hash.
    """
    path, data = _read_parser(wc, relative)
    actual = sha256_of(data)
    if actual != expected:
        raise _refuse(f"{relative} has SHA-256 {actual}, not the reviewed {expected}")
    if not confirm(f"Trust {path} (SHA-256 {actual}) as this tracker's body parser?"):
        raise _refuse(f"{relative} was not confirmed")
    records = _records()
    entry = records.get(_key(wc))
    entry = dict(entry) if isinstance(entry, dict) else {}
    entry[str(PurePosixPath(relative))] = actual
    records[_key(wc)] = entry
    target = trust_file()
    payload = (json.dumps(records, indent=2, sort_keys=True) + "\n").encode("utf-8")
    _write_trust_bytes(target, payload)
    return target, actual


def load(wc: WorkingCopy, spec: Mapping[str, object]) -> ModuleType:
    """The verified parser module the descriptor's ``body_parser`` names."""
    if not isinstance(spec, Mapping) or not spec.get("path"):
        raise _refuse("the descriptor says field_layout is custom but names no body_parser")
    relative = str(spec.get("path") or "")
    recorded = str(spec.get("sha256") or "")
    path, data = _read_parser(wc, relative)
    actual = sha256_of(data)
    if actual != recorded:
        raise _refuse(f"{relative} has SHA-256 {actual}, but the descriptor records {recorded or 'none'}")
    confirmed = trusted(wc).get(str(PurePosixPath(relative)))
    if confirmed != actual:
        raise _refuse(
            f"{relative} (SHA-256 {actual}) has not been confirmed on this machine"
            + (f"; the confirmed version was {confirmed}" if confirmed else "")
        )
    name = f"_magpie_local_tracker_parser_{actual[:16]}"
    module_spec = importlib.util.spec_from_loader(name, loader=None)
    assert module_spec is not None
    module = importlib.util.module_from_spec(module_spec)
    module.__file__ = str(path)
    sys.modules[name] = module  # dataclasses resolve annotations through sys.modules
    # Executed from the bytes just hashed, never re-read from disk.
    exec(compile(data, str(path), "exec"), module.__dict__)
    missing = [attr for attr in INTERFACE if not hasattr(module, attr)]
    if missing:
        raise _refuse(f"{relative} does not provide {', '.join(missing)}")
    return module
