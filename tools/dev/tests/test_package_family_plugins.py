# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
"""The AP1 convenience archive uses the actual family materialiser and archive writer."""

import importlib.util
import json
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "package-family-plugins.py"
SPEC = importlib.util.spec_from_file_location("package_family_plugins", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)

EPOCH = 1798800000


@pytest.mark.repo_docs
def test_real_materialized_archive_is_reproducible(tmp_path: Path) -> None:
    first = tmp_path / "first.zip"
    second = tmp_path / "second.zip"
    for output in (first, second):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--epoch", str(EPOCH), "-o", str(output)],
            cwd=tmp_path,
            check=True,
            capture_output=True,
            text=True,
        )
        assert "sha512:" in result.stdout
    assert first.read_bytes() == second.read_bytes()
    version = mod.version_from_source(mod.ROOT)
    prefix = f"apache-magpie-{version}-ap1-families/"
    expected = tmp_path / "materialized"
    subprocess.run(
        [
            sys.executable,
            str(mod.ROOT / "tools/dev/check-family-plugins.py"),
            "--materialize-dir",
            str(expected),
        ],
        cwd=mod.ROOT,
        check=True,
    )
    with zipfile.ZipFile(first) as archive:
        assert archive.testzip() is None
        assert all(name.startswith(prefix) for name in archive.namelist())
        assert archive.read(prefix + "LICENSE") == (mod.ROOT / "LICENSE").read_bytes()
        assert archive.read(prefix + "NOTICE") == (mod.ROOT / "NOTICE").read_bytes()
        expected_files = {
            p.relative_to(expected).as_posix(): p.read_bytes() for p in expected.rglob("*") if p.is_file()
        }
        actual_files = {
            info.filename.removeprefix(prefix): archive.read(info)
            for info in archive.infolist()
            if not info.is_dir() and info.filename not in {prefix + "LICENSE", prefix + "NOTICE"}
        }
        assert actual_files == expected_files
        manifests = [json.loads(data) for name, data in actual_files.items() if name.endswith("/plugin.json")]
        assert manifests and all(manifest["version"] == version for manifest in manifests)
        assert all(stat.S_IFMT(info.external_attr >> 16) != stat.S_IFLNK for info in archive.infolist())
        extracted = tmp_path / "extracted"
        archive.extractall(extracted)
        root = extracted / prefix
        catalog = json.loads((root / ".agents/plugins/marketplace.json").read_text(encoding="utf-8"))
        entries = {entry["name"]: entry for entry in catalog["plugins"]}
        families = {p.name for p in root.glob("magpie-*") if (p / "plugin.json").is_file()}
        assert set(entries) == families
        assert "magpie-setup" in entries
        assert "magpie-vetted-ops" not in entries
        for name, entry in entries.items():
            assert entry["source"] == {"source": "local", "path": f"./{name}"}
            assert (root / entry["source"]["path"] / "plugin.json").is_file()
            assert entry["policy"]["installation"] == (
                "INSTALLED_BY_DEFAULT" if name == "magpie-setup" else "AVAILABLE"
            )
    assert not [result for result in mod.check_zip(first.read_bytes(), EPOCH) if result.status == "FAIL"]


def test_archive_entries_preserve_executable_mode(tmp_path: Path) -> None:
    path = tmp_path / "nested"
    path.mkdir()
    script = path / "run.sh"
    script.write_text("echo test\n", encoding="utf-8")
    script.chmod(0o755)
    entries = mod.archive_entries(tmp_path, "bundle")
    data = mod.write_zip(entries, EPOCH)
    output = tmp_path / "result.zip"
    output.write_bytes(data)
    with zipfile.ZipFile(output) as archive:
        if sys.platform != "win32":
            assert archive.getinfo("bundle/nested/run.sh").external_attr >> 16 & 0o777 == 0o755
        assert archive.read("bundle/nested/run.sh") == script.read_bytes()


def test_archive_entries_refuse_symlinks(tmp_path: Path) -> None:
    file = tmp_path / "file"
    file.write_text("content", encoding="utf-8")
    try:
        (tmp_path / "link").symlink_to(file)
    except OSError:
        pytest.skip("platform does not permit creating symlinks")
    with pytest.raises(ValueError, match="unsupported archive member"):
        mod.archive_entries(tmp_path, "bundle")


@pytest.mark.parametrize("epoch", [0, 10**15])
def test_invalid_epoch_refused_before_build(tmp_path: Path, epoch: int) -> None:
    with pytest.raises(ValueError, match="timestamp range"):
        mod.build_archive(tmp_path, epoch)


def test_stale_manifest_version_refused(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "1.2.3"\n', encoding="utf-8")
    (tmp_path / "plugin.json").write_text('{"version":"1.2.4"}', encoding="utf-8")
    with pytest.raises(ValueError, match="manifest version differs"):
        mod.version_from_source(tmp_path)


def test_output_not_overwritten(tmp_path: Path) -> None:
    output = tmp_path / "existing.zip"
    output.write_bytes(b"keep me")
    assert mod.main(["--epoch", str(EPOCH), "-o", str(output)]) == 1
    assert output.read_bytes() == b"keep me"


def test_output_inside_source_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    output = tmp_path / "bundle.zip"
    assert mod.main(["--epoch", str(EPOCH), "-o", str(output)]) == 1
    assert not output.exists()
