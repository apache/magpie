# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
"""Build a reproducible AP1 family-plugin convenience ZIP from verified source.

The canonical ASF source archive remains the release. This local build step
does not publish, sign, or register a marketplace.
"""

import argparse
import hashlib
import json
import re
import stat
import subprocess
import sys
import tempfile
import tomllib
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# The archive implementation is stdlib-only and ships in the source release.
# Use the copy from the same source snapshot, not an installed tool version.
sys.path.insert(0, str(ROOT / "tools" / "reproducible-archive" / "src"))
from reproducible_archive import ZIP_EPOCH_MIN, Entry, check_zip, write_zip  # noqa: E402


def archive_entries(staging: Path, prefix: str) -> list[Entry]:
    """Pack only the fresh staging tree; refuse symlinks and special files."""
    entries = [Entry(f"{prefix}/", "dir", 0o755)]
    for path in staging.rglob("*"):
        name = f"{prefix}/{path.relative_to(staging).as_posix()}"
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            entries.append(Entry(f"{name}/", "dir", mode))
        elif stat.S_ISREG(mode):
            entries.append(Entry(name, "file", mode, path.read_bytes()))
        else:
            raise ValueError(f"unsupported archive member: {path.relative_to(staging)}")
    return entries


def version_from_source(root: Path) -> str:
    version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    manifest = json.loads((root / "plugin.json").read_text(encoding="utf-8"))
    if not isinstance(version, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", version):
        raise ValueError(f"invalid project version: {version!r}")
    if manifest.get("version") != version:
        raise ValueError("root AP1 manifest version differs from pyproject.toml")
    return version


def build_archive(root: Path, epoch: int) -> bytes:
    if not ZIP_EPOCH_MIN <= epoch < int(datetime(2108, 1, 1, tzinfo=UTC).timestamp()):
        raise ValueError("epoch must be within ZIP's 1980-2107 timestamp range")
    version = version_from_source(root)
    with tempfile.TemporaryDirectory(prefix="magpie-ap1-") as temp:
        staging = Path(temp) / "families"
        subprocess.run(
            [
                sys.executable,
                str(root / "tools/dev/check-family-plugins.py"),
                "--materialize-dir",
                str(staging),
            ],
            cwd=root,
            check=True,
        )
        if not staging.is_dir() or not any(staging.iterdir()):
            raise ValueError("family materialisation produced no packages")
        for name in ("LICENSE", "NOTICE"):
            source = root / name
            if not stat.S_ISREG(source.lstat().st_mode):
                raise ValueError(f"{name} must be a regular source file")
            # These belong to the archive as a whole, not to a marketplace.
            with (staging / name).open("xb") as destination:
                destination.write(source.read_bytes())
        data = write_zip(archive_entries(staging, f"apache-magpie-{version}-ap1-families"), epoch)
        failures = [result.detail for result in check_zip(data, epoch) if result.status == "FAIL"]
        if failures:
            raise ValueError("archive reproducibility check failed: " + "; ".join(failures))
        return data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--epoch", required=True, type=int, help="recorded SOURCE_DATE_EPOCH of the source release"
    )
    parser.add_argument(
        "-o", "--output", required=True, type=Path, help="new ZIP path outside the source tree"
    )
    args = parser.parse_args(argv)
    output = args.output.absolute()
    try:
        if output.suffix != ".zip":
            raise ValueError("output must have a .zip suffix")
        if output.resolve().is_relative_to(ROOT):
            raise ValueError("write the convenience archive outside the source tree")
        if output.exists() or output.is_symlink():
            raise ValueError(f"refusing to overwrite {output}")
        data = build_archive(ROOT, args.epoch)
        with output.open("xb") as stream:
            stream.write(data)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        print(f"package-family-plugins: {exc}", file=sys.stderr)
        return 1
    print(f"Built AP1 convenience archive: {output}")
    print(f"sha512: {hashlib.sha512(data).hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
