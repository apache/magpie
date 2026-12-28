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

"""Unit tests for ``container_gateway.ledger``."""

import gzip
import hashlib
import io
import json
import stat
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from container_gateway import ledger


def _make_docker_save_tar(
    entries: list[tuple[list[str], bytes]],
    *,
    extra_blobs: dict[str, bytes] | None = None,
    use_oci_blobs: bool = False,
    gzipped: bool = False,
) -> bytes:
    """Build a valid Docker ``save`` tar archive returning config digests in order."""
    buf = io.BytesIO()
    mode = "w:gz" if gzipped else "w"
    with tarfile.open(fileobj=buf, mode=mode) as tf:
        manifest: list[dict[str, object]] = []
        for tags, config_bytes in entries:
            cfg_hex = hashlib.sha256(config_bytes).hexdigest()
            cfg_name = f"blobs/sha256/{cfg_hex}" if use_oci_blobs else f"{cfg_hex}.json"
            info = tarfile.TarInfo(cfg_name)
            info.size = len(config_bytes)
            tf.addfile(info, io.BytesIO(config_bytes))
            manifest.append({"Config": cfg_name, "RepoTags": list(tags), "Layers": []})
        if extra_blobs:
            for name, content in extra_blobs.items():
                info = tarfile.TarInfo(name)
                info.size = len(content)
                tf.addfile(info, io.BytesIO(content))
        manifest_bytes = json.dumps(manifest).encode("utf-8")
        minfo = tarfile.TarInfo("manifest.json")
        minfo.size = len(manifest_bytes)
        tf.addfile(minfo, io.BytesIO(manifest_bytes))
    return buf.getvalue()


def _make_oci_archive_tar(tags_and_configs: list[tuple[str | None, bytes]]) -> bytes:
    """Build a pure OCI archive with ``index.json`` and ``blobs/sha256/*``."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        descriptors: list[dict[str, object]] = []
        for ref, cfg_bytes in tags_and_configs:
            cfg_digest = f"sha256:{hashlib.sha256(cfg_bytes).hexdigest()}"
            c_info = tarfile.TarInfo(f"blobs/sha256/{cfg_digest.split(':', 1)[1]}")
            c_info.size = len(cfg_bytes)
            tf.addfile(c_info, io.BytesIO(cfg_bytes))

            manifest_bytes = json.dumps(
                {"schemaVersion": 2, "config": {"digest": cfg_digest, "size": len(cfg_bytes)}}
            ).encode("utf-8")
            m_digest = f"sha256:{hashlib.sha256(manifest_bytes).hexdigest()}"
            m_info = tarfile.TarInfo(f"blobs/sha256/{m_digest.split(':', 1)[1]}")
            m_info.size = len(manifest_bytes)
            tf.addfile(m_info, io.BytesIO(manifest_bytes))

            desc: dict[str, object] = {"digest": m_digest, "size": len(manifest_bytes)}
            if ref is not None:
                desc["annotations"] = {"org.opencontainers.image.ref.name": ref}
            descriptors.append(desc)

        idx_bytes = json.dumps({"schemaVersion": 2, "manifests": descriptors}).encode("utf-8")
        i_info = tarfile.TarInfo("index.json")
        i_info.size = len(idx_bytes)
        tf.addfile(i_info, io.BytesIO(idx_bytes))
    return buf.getvalue()


@pytest.mark.parametrize(
    ("ref", "expected"),
    [
        ("myapp:latest", True),
        ("ghcr.io/apache/magpie:v1.2+dev_1", True),
        ("sha256:0123456789abcdef", True),
        ("myapp@sha256:0123456789abcdef", True),
        ("", False),
        ("-bad", False),
        ("/etc/passwd", False),
        (".hidden", False),
        ("a/../b", False),
        ("a//b", False),
        ("img?force=1", False),
        ("img#frag", False),
        ("img\\path", False),
        ("bad ref", False),
        ("img\nnewline", False),
        ("a" * 600, False),
    ],
)
def test_is_safe_image_ref(ref: str, expected: bool) -> None:
    assert ledger.is_safe_image_ref(ref) is expected


def test_parse_load_refs_supports_docker_ndjson_and_libpod_json() -> None:
    ndjson = (
        b'{"stream":"Loaded image: myapp:dev\\n"}\n'
        b'{"stream":"Loaded image ID: sha256:abc123\\n"}\n'
        b'{"stream":"Loaded image: ../escape\\n"}\n'
        b'{"stream":"Loaded image: myapp:dev\\n"}\n'
    )
    assert ledger.parse_load_refs(ndjson) == ["myapp:dev", "sha256:abc123"]

    podman_multi = b'{"stream":"Loaded image: localhost/a:1,localhost/b:2\\n"}\n'
    assert ledger.parse_load_refs(podman_multi) == ["localhost/a:1", "localhost/b:2"]

    libpod = json.dumps({"Names": ["localhost/foo:1", "sha256:deadbeef", "bad ref"]}).encode()
    assert ledger.parse_load_refs(libpod) == ["localhost/foo:1", "sha256:deadbeef"]


def test_load_response_parser_handles_over_1mib_progress_stream_and_errors() -> None:
    parser = ledger.LoadResponseParser()
    progress_line = (
        json.dumps({"status": "Loading layer", "id": "layer0", "progressDetail": {"current": 1}}) + "\n"
    ).encode("utf-8")
    # Exceed 1.5 MiB before the final Loaded image line arrives.
    repeats = (1536 * 1024 // len(progress_line)) + 10
    for _ in range(repeats):
        parser.feed(progress_line)
    # Split the final line across chunks without a trailing newline to test incremental buffering.
    final = b'{"stream":"Loaded image: myapp:late\\n"}'
    parser.feed(final[:15])
    parser.feed(final[15:])
    parser.finish()
    assert parser.has_error is False
    assert parser.refs == ["myapp:late"]

    err_parser = ledger.LoadResponseParser()
    err_parser.feed(b'{"stream":"Loaded image: app:1\\n"}\n{"error":"unexpected EOF"}\n')
    err_parser.finish()
    assert err_parser.has_error is True


def test_load_archive_inspector_verifies_docker_oci_and_rejects_tampered() -> None:
    cfg_a = json.dumps(
        {"architecture": "amd64", "os": "linux", "rootfs": {"diff_ids": ["sha256:1"]}}
    ).encode()
    cfg_b = json.dumps(
        {"architecture": "amd64", "os": "linux", "rootfs": {"diff_ids": ["sha256:2"]}}
    ).encode()
    id_a = f"sha256:{hashlib.sha256(cfg_a).hexdigest()}"
    id_b = f"sha256:{hashlib.sha256(cfg_b).hexdigest()}"

    # 1. Gzipped hybrid tar with >1 MiB layer blob that must not be buffered as metadata.
    layer_bytes = b"L" * (1200 * 1024)
    tar_gz = _make_docker_save_tar(
        [(["myapp:dev"], cfg_a), (["other:1"], cfg_b)],
        extra_blobs={"blobs/sha256/" + ("a" * 64): layer_bytes},
        use_oci_blobs=True,
        gzipped=True,
    )
    insp = ledger.LoadArchiveInspector()
    for i in range(0, len(tar_gz), 777):
        insp.feed(tar_gz[i : i + 777])
    insp.finish()
    assert insp.saw_archive is True
    assert insp.verified_image_ids == frozenset({id_a, id_b})
    assert insp.tag_to_ids == {"myapp:dev": frozenset({id_a}), "other:1": frozenset({id_b})}

    # 2. Pure OCI archive (index.json).
    oci_tar = _make_oci_archive_tar([("localhost/oci:v1", cfg_a)])
    insp_oci = ledger.LoadArchiveInspector()
    insp_oci.feed(oci_tar)
    insp_oci.finish()
    _, manifest = _blob({"schemaVersion": 2, "config": {"digest": id_a, "size": len(cfg_a)}})
    manifest_a = f"sha256:{hashlib.sha256(manifest).hexdigest()}"
    assert insp_oci.verified_image_ids == frozenset({id_a, manifest_a})
    assert insp_oci.tag_to_ids == {"localhost/oci:v1": frozenset({id_a, manifest_a})}

    # 3. Tampered digest claim in manifest.json fails verification.
    fake_id = "c" * 64
    tampered_buf = io.BytesIO()
    with tarfile.open(fileobj=tampered_buf, mode="w") as tf:
        bad_cfg = b"{}"
        binfo = tarfile.TarInfo(f"blobs/sha256/{fake_id}")
        binfo.size = len(bad_cfg)
        tf.addfile(binfo, io.BytesIO(bad_cfg))
        manifest = json.dumps([{"Config": f"blobs/sha256/{fake_id}", "RepoTags": ["evil:1"]}]).encode()
        minfo = tarfile.TarInfo("manifest.json")
        minfo.size = len(manifest)
        tf.addfile(minfo, io.BytesIO(manifest))
    insp_bad = ledger.LoadArchiveInspector()
    insp_bad.feed(tampered_buf.getvalue())
    insp_bad.finish()
    assert insp_bad.saw_archive is True
    assert insp_bad.verified_image_ids == frozenset()

    # 4. Non-tar / corrupt gzip fails closed.
    insp_corrupt = ledger.LoadArchiveInspector()
    insp_corrupt.feed(gzip.compress(b"not a tar archive at all"))
    insp_corrupt.finish()
    assert insp_corrupt.verified_image_ids == frozenset()


def _tar(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for name, content in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            tf.addfile(info, io.BytesIO(content))
    return buf.getvalue()


def _blob(content: dict[str, object]) -> tuple[str, bytes]:
    raw = json.dumps(content).encode()
    return f"sha256:{hashlib.sha256(raw).hexdigest()}", raw


def _path(digest: str) -> str:
    return f"blobs/sha256/{digest.split(':', 1)[1]}"


def _buildx_load_files(nested: bool) -> tuple[dict[str, bytes], str, str, str]:
    """What ``buildx build --load`` uploads, and its config, manifest and index digests."""
    config_id, config = _blob({"architecture": "arm64", "os": "linux", "rootfs": {"diff_ids": []}})
    manifest_id, manifest = _blob({"schemaVersion": 2, "config": {"digest": config_id}})
    index_id, index = _blob({"schemaVersion": 2, "manifests": [{"digest": manifest_id}]})
    top = {
        "digest": index_id if nested else manifest_id,
        "annotations": {"io.containerd.image.name": "docker.io/library/app:dev"},
    }
    files = {
        _path(config_id): config,
        _path(manifest_id): manifest,
        "index.json": json.dumps({"schemaVersion": 2, "manifests": [top]}).encode(),
        "manifest.json": json.dumps([{"Config": _path(config_id), "RepoTags": ["app:dev"]}]).encode(),
    }
    if nested:
        files[_path(index_id)] = index
    return files, config_id, manifest_id, index_id


@pytest.mark.parametrize("nested", [False, True])
def test_load_archive_inspector_accepts_the_ids_of_docker_s_containerd_store(nested: bool) -> None:
    """That store names an image by its manifest or index digest, not by its config digest."""
    files, config_id, manifest_id, index_id = _buildx_load_files(nested)
    ids = {config_id, manifest_id, index_id} if nested else {config_id, manifest_id}
    insp = ledger.LoadArchiveInspector()
    insp.feed(_tar(files))
    insp.finish()
    assert insp.verified_image_ids == ids
    assert insp.tag_to_ids["app:dev"] == ids


@pytest.mark.parametrize("missing", ["config", "manifest"])
def test_load_archive_inspector_ignores_an_index_it_cannot_follow_to_a_config(missing: str) -> None:
    files, config_id, manifest_id, _ = _buildx_load_files(nested=True)
    del files["manifest.json"]
    del files[_path(config_id if missing == "config" else manifest_id)]
    insp = ledger.LoadArchiveInspector()
    insp.feed(_tar(files))
    insp.finish()
    assert insp.verified_image_ids == frozenset()
    assert insp.tag_to_ids == {}


def test_default_ledger_path_checks_excluded_roots_and_symlinks(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    run_dir = proj / ".apache-magpie-local" / "run"
    run_dir.mkdir(parents=True)
    extra = tmp_path / "extra"
    extra.mkdir()

    safe_root = tmp_path / "state-home"
    path = ledger.default_ledger_path(proj, excluded_roots=(proj, run_dir, extra), state_root=safe_root)
    assert path is not None
    assert path.parent == safe_root / "loaded-images"

    # Overlapping excluded roots must be rejected.
    assert ledger.default_ledger_path(proj, excluded_roots=(proj,), state_root=proj / "state") is None
    assert ledger.default_ledger_path(proj, excluded_roots=(extra,), state_root=extra) is None
    assert (
        ledger.default_ledger_path(proj, excluded_roots=(safe_root / "loaded-images",), state_root=safe_root)
        is None
    )

    # Symlinked state_root or target file must be rejected.
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    link_state = tmp_path / "link-state"
    link_state.symlink_to(real_dir)
    assert ledger.default_ledger_path(proj, state_root=link_state) is None

    (safe_root / "loaded-images").mkdir(parents=True)
    assert path is not None
    path.symlink_to(tmp_path / "other.json")
    assert ledger.default_ledger_path(proj, state_root=safe_root) is None


def test_account_home_ignores_spoofed_home_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", "/tmp/spoofed-home")
    real = ledger.account_home()
    assert real is not None
    assert real.is_absolute()
    assert str(real) != "/tmp/spoofed-home"


def test_image_ledger_record_contains_discard_and_permissions(tmp_path: Path) -> None:
    path = tmp_path / "state" / "loaded-images" / "proj.json"
    store = ledger.ImageLedger(path)

    assert not store.contains("sha256:aaa")
    store.record(["sha256:aaa", "sha256:bbb"])
    assert store.contains("sha256:aaa")
    assert store.ids() == frozenset({"sha256:aaa", "sha256:bbb"})
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600

    first_discard = store.discard("sha256:aaa")
    assert first_discard is True
    second_discard = store.discard("sha256:aaa")
    assert second_discard is False
    assert store.ids() == frozenset({"sha256:bbb"})


def test_image_ledger_refuses_symlinked_file_and_handles_concurrency(tmp_path: Path) -> None:
    path = tmp_path / "state" / "loaded-images" / "concurrent.json"
    store = ledger.ImageLedger(path)
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(lambda i: store.record([f"sha256:{i:04x}"]), range(24)))
    assert len(store.ids()) == 24

    sym_path = tmp_path / "sym" / "loaded-images" / "bad.json"
    sym_path.parent.mkdir(parents=True)
    sym_path.symlink_to(tmp_path / "target.json")
    bad = ledger.ImageLedger(sym_path)
    assert bad.contains("sha256:0001") is False
    with pytest.raises(OSError):
        bad.record(["sha256:0001"])
