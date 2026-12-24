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

The gateway cannot inject project labels into uploaded image archives.
For Docker, Podman and BuildKit loads, verify both tags and immutable IDs
against digests computed from the upload (an image's config, or the manifest or
index that leads to it) and parse progress responses incrementally.
Keep the ledger under the operator's account directory, outside the project
tree, run directory and extra bind mounts.
"""

import asyncio
import bz2
import contextlib
import fcntl
import hashlib
import importlib
import json
import logging
import lzma
import os
import posixpath
import pwd
import re
import secrets
import stat
import zlib
from collections.abc import Generator, Iterable
from pathlib import Path
from typing import Any

log = logging.getLogger("container-gateway")

_SAFE_IMAGE_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]*$")
_IMMUTABLE_IMAGE_ID_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_SHA256_BLOB_RE = re.compile(r"^blobs/sha256/([0-9a-f]{64})$")
_LEGACY_CONFIG_RE = re.compile(r"^(?:.*/)?([0-9a-f]{64})\.json$")
_MAX_IMAGE_REF_LEN = 512
_LEDGER_VERSION = 1

_MAX_NDJSON_LINE_BYTES = 256 * 1024
_MAX_PRETTY_JSON_BYTES = 1024 * 1024
_MAX_RESPONSE_REFS = 1024

_MAX_DECOMPRESSED_BYTES = 8 * 1024 * 1024 * 1024  # 8 GiB bomb guard
_DECOMPRESS_STEP = 65536
_MAX_TAR_ENTRIES = 50000
_MAX_METADATA_ENTRY_BYTES = 1024 * 1024
_MAX_TOTAL_METADATA_BYTES = 4 * 1024 * 1024
_MAX_PAX_OR_LONGNAME_BYTES = 256 * 1024

_ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
_XZ_MAGIC = b"\xfd7zXZ\x00"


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


def is_immutable_image_id(ref: str) -> bool:
    """Whether ``ref`` is a canonical SHA-256 image ID (``sha256:<64hex>``)."""
    return bool(_IMMUTABLE_IMAGE_ID_RE.fullmatch(ref))


class LoadResponseParser:
    """Incremental NDJSON/JSON parser for ``POST /images/load`` responses.

    Parses lines as they stream so multi-megabyte Docker progress output never
    truncates trailing ``Loaded image:`` entries, splits comma-joined image lists
    emitted by Podman's Docker compat API, and records stream errors.
    """

    def __init__(self) -> None:
        self._line_buf = bytearray()
        self._dropping_line = False
        self._pretty_buf = bytearray()
        self._saw_json_object = False
        self._seen_refs: set[str] = set()
        self.refs: list[str] = []
        self.has_error: bool = False

    def _add_ref(self, candidate: str) -> None:
        ref = candidate.strip()
        if not ref or len(self.refs) >= _MAX_RESPONSE_REFS:
            return
        if is_safe_image_ref(ref) and ref not in self._seen_refs:
            self._seen_refs.add(ref)
            self.refs.append(ref)

    def _extract_obj(self, obj: dict[object, object]) -> None:
        if obj.get("error") or obj.get("errorDetail"):
            self.has_error = True
        stream = obj.get("stream")
        if isinstance(stream, str):
            for subline in stream.splitlines():
                if "Loaded image:" in subline:
                    raw_refs = subline.split("Loaded image:", 1)[1]
                elif "Loaded image ID:" in subline:
                    raw_refs = subline.split("Loaded image ID:", 1)[1]
                else:
                    continue
                for part in raw_refs.split(","):
                    self._add_ref(part)
        names = obj.get("Names")
        if isinstance(names, list):
            for entry in names:
                if isinstance(entry, str):
                    self._add_ref(entry)

    def _consume_line(self, line: bytes) -> None:
        text = line.decode("utf-8", errors="replace").strip()
        if not text:
            return
        try:
            item = json.loads(text)
        except ValueError:
            return
        if isinstance(item, dict):
            self._saw_json_object = True
            self._pretty_buf.clear()
            self._extract_obj(item)

    def feed(self, chunk: bytes) -> None:
        if not chunk:
            return
        if not self._saw_json_object and len(self._pretty_buf) < _MAX_PRETTY_JSON_BYTES:
            remaining = _MAX_PRETTY_JSON_BYTES - len(self._pretty_buf)
            self._pretty_buf.extend(chunk[:remaining])

        rest = chunk
        while b"\n" in rest:
            part, _, rest = rest.partition(b"\n")
            if self._dropping_line:
                self._dropping_line = False
                self._line_buf.clear()
                continue
            if len(self._line_buf) + len(part) > _MAX_NDJSON_LINE_BYTES:
                self._line_buf.clear()
                continue
            line_bytes = bytes(self._line_buf) + part if self._line_buf else part
            self._line_buf.clear()
            self._consume_line(line_bytes)

        if rest:
            if self._dropping_line:
                return
            if len(self._line_buf) + len(rest) > _MAX_NDJSON_LINE_BYTES:
                self._line_buf.clear()
                self._dropping_line = True
            else:
                self._line_buf.extend(rest)

    def finish(self) -> None:
        if not self._dropping_line and self._line_buf:
            self._consume_line(bytes(self._line_buf))
            self._line_buf.clear()
        if not self._saw_json_object and self._pretty_buf:
            try:
                parsed = json.loads(self._pretty_buf.decode("utf-8", errors="replace").strip())
            except ValueError:
                parsed = None
            if isinstance(parsed, dict):
                self._saw_json_object = True
                self._extract_obj(parsed)
        self._pretty_buf.clear()


def parse_load_refs(raw: bytes) -> list[str]:
    """Extract unique safe image refs/IDs from a Docker or libpod ``/images/load`` body."""
    parser = LoadResponseParser()
    parser.feed(raw)
    parser.finish()
    return parser.refs


def _normalize_tar_path(raw: str) -> str:
    clean = raw.strip().lstrip("/")
    if not clean:
        return ""
    norm = posixpath.normpath(clean)
    if norm in (".", "..") or norm.startswith("../"):
        return ""
    return norm


def _parse_tar_octal_or_base256(field: bytes) -> int | None:
    if not field:
        return 0
    if field[0] & 0x80:
        val = field[0] & 0x7F
        for byte in field[1:]:
            val = (val << 8) | byte
        return val
    stripped = field.rstrip(b"\x00 ")
    if not stripped:
        return 0
    try:
        return int(stripped, 8)
    except ValueError:
        return None


def _valid_tar_checksum(hdr: bytes) -> bool:
    expected = _parse_tar_octal_or_base256(hdr[148:156])
    if expected is None:
        return False
    patched = hdr[:148] + b"        " + hdr[156:]
    unsigned_sum = sum(patched)
    signed_sum = sum(b if b < 128 else b - 256 for b in patched)
    return expected in (unsigned_sum, signed_sum)


def _decode_cstr(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace")


def _parse_pax_records(raw: bytes) -> dict[str, str]:
    out: dict[str, str] = {}
    i = 0
    n = len(raw)
    while i < n:
        sp = raw.find(b" ", i)
        if sp <= i:
            break
        try:
            rec_len = int(raw[i:sp])
        except ValueError:
            break
        if rec_len <= 0 or i + rec_len > n:
            break
        rec = raw[sp + 1 : i + rec_len]
        if rec.endswith(b"\n"):
            rec = rec[:-1]
        key_b, sep, val_b = rec.partition(b"=")
        if sep:
            out[key_b.decode("utf-8", errors="replace")] = val_b.decode("utf-8", errors="replace")
        i += rec_len
    return out


class _ZstdDecompressAdapter:
    """Adapter around Python 3.14 ``compression.zstd.ZstdDecompressor``."""

    def __init__(self, impl: Any) -> None:
        self._impl = impl

    def decompress(self, data: bytes, max_length: int) -> bytes:
        return self._impl.decompress(data, max_length=max_length)

    @property
    def unconsumed_tail(self) -> bytes:
        return b""

    @property
    def needs_input(self) -> bool:
        return bool(getattr(self._impl, "needs_input", True))


def _make_zstd_decompressor() -> _ZstdDecompressAdapter | None:
    try:
        mod = importlib.import_module("compression.zstd")
    except ImportError:
        return None
    cls = getattr(mod, "ZstdDecompressor", None)
    if cls is None:
        return None
    return _ZstdDecompressAdapter(cls())


class LoadArchiveInspector:
    """Streaming tar/compressed-tar inspector for ``POST /images/load`` uploads.

    Computes streaming SHA-256 digests for every regular file without buffering
    image layers, retains only small JSON metadata files (``manifest.json``,
    ``index.json``, and JSON blobs <= 1 MiB), and checks that image IDs and tags
    claimed by the backend actually match verified image configs inside the tar.
    """

    def __init__(self) -> None:
        self._sniff = bytearray()
        self._mode: str | None = None
        self._decompressor: Any = None
        self._decompressed_bytes = 0
        self._failed = False

        self._tar_buf = bytearray()
        self._zero_blocks = 0
        self._tar_eof = False
        self._entry_count = 0

        self._state = "header"
        self._cur_type = b"0"
        self._cur_path = ""
        self._cur_remaining = 0
        self._cur_pad = 0
        self._cur_hasher: Any = None
        self._cur_meta_buf: bytearray | None = None
        self._cur_ctrl_buf: bytearray | None = None
        self._meta_bytes = 0

        self._pax_next: dict[str, str] = {}
        self._longname_next: str | None = None

        self._file_digests: dict[str, str] = {}
        self._json_blobs: dict[str, Any] = {}
        self.saw_archive = False
        self.verified_image_ids: frozenset[str] = frozenset()
        self.tag_to_ids: dict[str, frozenset[str]] = {}

    def feed(self, chunk: bytes) -> None:
        if self._failed or not chunk:
            return
        if self._mode is None:
            self._sniff.extend(chunk)
            if len(self._sniff) < 6:
                return
            buf = bytes(self._sniff)
            self._sniff.clear()
            self._init_stream(buf)
            return
        self._push_compressed(chunk)

    def _init_stream(self, buf: bytes) -> None:
        if buf.startswith(b"\x1f\x8b"):
            self._mode = "zlib"
            self._decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
        elif buf.startswith(b"BZh"):
            self._mode = "bz2"
            self._decompressor = bz2.BZ2Decompressor()
        elif buf.startswith(_XZ_MAGIC):
            self._mode = "lzma"
            self._decompressor = lzma.LZMADecompressor()
        elif buf.startswith(_ZSTD_MAGIC):
            zstd_dec = _make_zstd_decompressor()
            if zstd_dec is None:
                self._failed = True
                return
            self._mode = "zstd"
            self._decompressor = zstd_dec
        else:
            self._mode = "raw"
        self._push_compressed(buf)

    def _push_compressed(self, data: bytes) -> None:
        if self._mode == "raw":
            self._decompressed_bytes += len(data)
            if self._decompressed_bytes > _MAX_DECOMPRESSED_BYTES:
                self._failed = True
                return
            self._feed_tar(data)
            return

        pending = data
        try:
            while pending and not self._failed:
                budget = min(_DECOMPRESS_STEP, _MAX_DECOMPRESSED_BYTES - self._decompressed_bytes)
                if budget <= 0:
                    self._failed = True
                    return
                if self._mode == "zlib":
                    out = self._decompressor.decompress(pending, max_length=budget)
                    pending = self._decompressor.unconsumed_tail
                else:
                    out = self._decompressor.decompress(pending, max_length=budget)
                    if self._decompressor.needs_input:
                        pending = b""
                if out:
                    self._decompressed_bytes += len(out)
                    self._feed_tar(out)
                elif pending and self._decompressed_bytes >= _MAX_DECOMPRESSED_BYTES:
                    self._failed = True
                    return
                elif not out and not pending:
                    break
        except zlib.error, OSError, EOFError, lzma.LZMAError, ValueError:
            self._failed = True

    def _feed_tar(self, data: bytes) -> None:
        if self._failed or not data:
            return
        self._tar_buf.extend(data)
        pos = 0
        buf = self._tar_buf
        while not self._failed:
            if self._state == "header":
                if len(buf) - pos < 512:
                    break
                hdr = bytes(buf[pos : pos + 512])
                pos += 512
                self._handle_header(hdr)
            elif self._state == "data":
                avail = len(buf) - pos
                if avail <= 0:
                    break
                take = min(avail, self._cur_remaining)
                piece = bytes(buf[pos : pos + take])
                pos += take
                self._cur_remaining -= take
                self._handle_data(piece)
                if self._cur_remaining == 0:
                    self._finish_entry()
                    self._state = "pad" if self._cur_pad else "header"
            elif self._state == "pad":
                avail = len(buf) - pos
                if avail < self._cur_pad:
                    break
                pos += self._cur_pad
                self._cur_pad = 0
                self._state = "header"
        if pos:
            del buf[:pos]

    def _handle_header(self, hdr: bytes) -> None:
        if hdr == b"\x00" * 512:
            self._zero_blocks += 1
            if self._zero_blocks >= 2:
                self._tar_eof = True
            return
        self._zero_blocks = 0
        if not _valid_tar_checksum(hdr):
            self._failed = True
            return
        self._entry_count += 1
        if self._entry_count > _MAX_TAR_ENTRIES:
            self._failed = True
            return
        self.saw_archive = True

        typeflag = hdr[156:157] or b"0"
        if typeflag == b"\x00":
            typeflag = b"0"
        size = _parse_tar_octal_or_base256(hdr[124:136])
        if size is None or size < 0:
            self._failed = True
            return

        name = _decode_cstr(hdr[0:100])
        prefix = _decode_cstr(hdr[345:500])
        if prefix and typeflag not in (b"x", b"g", b"L"):
            name = f"{prefix}/{name}" if name else prefix

        if typeflag not in (b"x", b"g", b"L"):
            if self._longname_next is not None:
                name = self._longname_next
                self._longname_next = None
            if "path" in self._pax_next:
                name = self._pax_next["path"]
            if "size" in self._pax_next:
                try:
                    size = int(self._pax_next["size"])
                except ValueError:
                    self._failed = True
                    return
                if size < 0:
                    self._failed = True
                    return
            self._pax_next.clear()

        norm = _normalize_tar_path(name)
        self._cur_type = typeflag
        self._cur_path = norm
        self._cur_remaining = size
        self._cur_pad = (512 - (size % 512)) % 512
        self._cur_hasher = None
        self._cur_meta_buf = None
        self._cur_ctrl_buf = None

        if typeflag in (b"x", b"L"):
            if size > _MAX_PAX_OR_LONGNAME_BYTES:
                self._failed = True
                return
            self._cur_ctrl_buf = bytearray()
        elif typeflag == b"0":
            self._cur_hasher = hashlib.sha256()
            if (
                norm
                and (
                    norm in ("manifest.json", "index.json")
                    or _SHA256_BLOB_RE.fullmatch(norm) is not None
                    or _LEGACY_CONFIG_RE.fullmatch(norm) is not None
                )
                and size <= _MAX_METADATA_ENTRY_BYTES
                and self._meta_bytes + size <= _MAX_TOTAL_METADATA_BYTES
            ):
                self._cur_meta_buf = bytearray()
                self._meta_bytes += size

        if size == 0:
            self._finish_entry()
            self._state = "header"
        else:
            self._state = "data"

    def _handle_data(self, piece: bytes) -> None:
        if self._cur_ctrl_buf is not None:
            self._cur_ctrl_buf.extend(piece)
            return
        if self._cur_hasher is not None:
            self._cur_hasher.update(piece)
        if self._cur_meta_buf is not None:
            if not self._cur_meta_buf:
                stripped = piece.lstrip()
                if stripped and stripped[0] not in (ord("{"), ord("[")):
                    self._meta_bytes -= len(self._cur_meta_buf)
                    self._cur_meta_buf = None
                    return
            if self._cur_meta_buf is not None:
                self._cur_meta_buf.extend(piece)

    def _finish_entry(self) -> None:
        if self._cur_ctrl_buf is not None:
            raw_ctrl = bytes(self._cur_ctrl_buf)
            self._cur_ctrl_buf = None
            if self._cur_type == b"x":
                self._pax_next.update(_parse_pax_records(raw_ctrl))
            elif self._cur_type == b"L":
                self._longname_next = _decode_cstr(raw_ctrl)
            return

        if self._cur_hasher is not None and self._cur_path:
            self._file_digests[self._cur_path] = f"sha256:{self._cur_hasher.hexdigest()}"
        self._cur_hasher = None

        if self._cur_meta_buf is not None and self._cur_path:
            raw_meta = bytes(self._cur_meta_buf)
            self._cur_meta_buf = None
            try:
                parsed = json.loads(raw_meta.decode("utf-8", errors="replace"))
            except ValueError:
                return
            self._json_blobs[self._cur_path] = parsed

    def finish(self) -> None:
        if not self._failed and self._mode is None and self._sniff:
            buf = bytes(self._sniff)
            self._sniff.clear()
            self._init_stream(buf)
        if not self._failed and self._mode == "zlib" and self._decompressor is not None:
            try:
                tail = self._decompressor.flush()
            except zlib.error:
                self._failed = True
                tail = b""
            if tail:
                self._decompressed_bytes += len(tail)
                if self._decompressed_bytes > _MAX_DECOMPRESSED_BYTES:
                    self._failed = True
                else:
                    self._feed_tar(tail)
        if self._failed or not self.saw_archive or self._state != "header" or len(self._tar_buf) != 0:
            self.verified_image_ids = frozenset()
            self.tag_to_ids = {}
            return

        verified: set[str] = set()
        tag_map: dict[str, set[str]] = {}

        def _bind_tag(ref: str, image_id: str) -> None:
            if is_safe_image_ref(ref):
                tag_map.setdefault(ref, set()).add(image_id)

        manifest_list = self._json_blobs.get("manifest.json")
        if isinstance(manifest_list, list):
            for entry in manifest_list:
                if not isinstance(entry, dict):
                    continue
                cfg = entry.get("Config")
                if not isinstance(cfg, str):
                    continue
                cfg_norm = _normalize_tar_path(cfg)
                if not cfg_norm:
                    continue
                actual = self._file_digests.get(cfg_norm)
                if actual is None or not is_immutable_image_id(actual):
                    continue
                m_blob = _SHA256_BLOB_RE.fullmatch(cfg_norm) or _LEGACY_CONFIG_RE.fullmatch(cfg_norm)
                if m_blob and actual != f"sha256:{m_blob.group(1)}":
                    continue
                verified.add(actual)
                repo_tags = entry.get("RepoTags")
                if isinstance(repo_tags, list):
                    for tag in repo_tags:
                        if isinstance(tag, str):
                            _bind_tag(tag, actual)

        # The manifest and index digests that lead to each config. Docker's
        # containerd image store uses one of those as the image ID, the other
        # stores the config digest.
        descriptors: dict[str, set[str]] = {}
        index_obj = self._json_blobs.get("index.json")
        if isinstance(index_obj, dict):
            self._collect_oci_index(index_obj, verified, descriptors, _bind_tag, depth=0)

        self.verified_image_ids = frozenset(verified)
        self.tag_to_ids = {
            tag: frozenset(ids.union(*(descriptors.get(ident, ()) for ident in ids)))
            for tag, ids in tag_map.items()
        }

    def _collect_oci_index(
        self,
        index_obj: dict[object, object],
        verified: set[str],
        descriptors: dict[str, set[str]],
        bind_tag: Any,
        *,
        depth: int,
    ) -> set[str]:
        """Verify what an index lists, and return the config digests it leads to."""
        configs: set[str] = set()
        if depth > 2:
            return configs
        manifests = index_obj.get("manifests")
        if not isinstance(manifests, list):
            return configs
        for desc in manifests:
            if not isinstance(desc, dict):
                continue
            digest = desc.get("digest")
            if not isinstance(digest, str) or not is_immutable_image_id(digest):
                continue
            blob_path = f"blobs/sha256/{digest.split(':', 1)[1]}"
            if self._file_digests.get(blob_path) != digest:
                continue
            blob = self._json_blobs.get(blob_path)
            if not isinstance(blob, dict):
                continue
            annotations = desc.get("annotations")
            desc_ref = None
            if isinstance(annotations, dict):
                raw_ref = annotations.get("org.opencontainers.image.ref.name") or annotations.get(
                    "io.containerd.image.name"
                )
                if isinstance(raw_ref, str):
                    desc_ref = raw_ref
            if isinstance(blob.get("manifests"), list):
                found = self._collect_oci_index(blob, verified, descriptors, bind_tag, depth=depth + 1)
            else:
                cfg = blob.get("config")
                if not isinstance(cfg, dict):
                    continue
                cfg_digest = cfg.get("digest")
                if not isinstance(cfg_digest, str) or not is_immutable_image_id(cfg_digest):
                    continue
                cfg_path = f"blobs/sha256/{cfg_digest.split(':', 1)[1]}"
                found = {cfg_digest} if self._file_digests.get(cfg_path) == cfg_digest else set()
            if not found:
                continue
            verified.update(found, (digest,))
            for config_id in sorted(found):
                descriptors.setdefault(config_id, set()).add(digest)
                if desc_ref is not None:
                    bind_tag(desc_ref, config_id)
            configs |= found
        return configs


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
