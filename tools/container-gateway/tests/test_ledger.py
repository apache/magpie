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

import json
import stat
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from container_gateway import ledger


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

    libpod = json.dumps({"Names": ["localhost/foo:1", "sha256:deadbeef", "bad ref"]}).encode()
    assert ledger.parse_load_refs(libpod) == ["localhost/foo:1", "sha256:deadbeef"]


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

    assert store.discard("sha256:aaa") is True
    assert store.discard("sha256:aaa") is False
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
