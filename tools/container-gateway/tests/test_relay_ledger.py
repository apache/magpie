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

"""End-to-end relay tests for the per-project loaded-image ledger."""

import asyncio
import hashlib
import io
import json
import tarfile
import threading
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

import pytest

from container_gateway.http import read_head
from container_gateway.labels import LABEL_KEY
from container_gateway.ledger import ImageLedger, LoadArchiveInspector
from container_gateway.policy import PolicyContext
from container_gateway.relay import Relay

from .fakebackend import FakeBackend, _json, socket_pair


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


async def call(relay: Relay, raw: bytes) -> tuple[int, bytes, bytes]:
    (reader, writer), server = await socket_pair()
    served = asyncio.create_task(relay.handle(*server))
    writer.write(raw)
    await writer.drain()
    writer.write_eof()
    data = await asyncio.wait_for(reader.read(), 5)
    await asyncio.wait_for(served, 5)
    writer.close()
    head, _, body = data.partition(b"\r\n\r\n")
    return int(head.split(b" ")[1]), head, body


def make_stack(tmp_path: Path, slug: str = "-p") -> tuple[FakeBackend, ImageLedger, Relay]:
    backend = FakeBackend(strict_images=True)
    proj = tmp_path / "proj"
    proj.mkdir(exist_ok=True)
    ledger = ImageLedger(tmp_path / "state" / "loaded-images" / "proj.json")
    ctx = PolicyContext(slug, proj, (proj,), None, "off")
    relay = Relay(backend.connect, ctx, ledger=ledger)
    return backend, ledger, relay


def _make_image_tar(entries: list[tuple[list[str], str]]) -> tuple[bytes, list[str]]:
    """Create a valid minimal Docker ``save`` tar and return ``(tar_bytes, [image_id...])``."""
    buf = io.BytesIO()
    ids: list[str] = []
    manifest: list[dict[str, object]] = []
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for tags, salt in entries:
            cfg = json.dumps({"architecture": "amd64", "salt": salt}).encode("utf-8")
            hex_id = hashlib.sha256(cfg).hexdigest()
            ids.append(f"sha256:{hex_id}")
            cfg_name = f"blobs/sha256/{hex_id}"
            info = tarfile.TarInfo(cfg_name)
            info.size = len(cfg)
            tf.addfile(info, io.BytesIO(cfg))
            manifest.append({"Config": cfg_name, "RepoTags": list(tags), "Layers": []})
        m_bytes = json.dumps(manifest).encode("utf-8")
        m_info = tarfile.TarInfo("manifest.json")
        m_info.size = len(m_bytes)
        tf.addfile(m_info, io.BytesIO(m_bytes))
    return buf.getvalue(), ids


def _load_request(path: str, payload: bytes) -> bytes:
    return f"POST {path} HTTP/1.1\r\nHost: x\r\nContent-Length: {len(payload)}\r\n\r\n".encode() + payload


def _chunk(payload: bytes) -> bytes:
    return f"{len(payload):x}\r\n".encode() + payload + b"\r\n"


def _containerd_tar(tag: str) -> tuple[bytes, str]:
    """A tar as ``buildx build --load`` sends it, and the manifest digest the containerd store names it by."""

    def blob(content: dict[str, object]) -> tuple[str, bytes]:
        raw = json.dumps(content).encode()
        return hashlib.sha256(raw).hexdigest(), raw

    cfg_hex, cfg = blob({"architecture": "arm64", "os": "linux"})
    man_hex, man = blob({"schemaVersion": 2, "config": {"digest": f"sha256:{cfg_hex}"}})
    files = {
        f"blobs/sha256/{cfg_hex}": cfg,
        f"blobs/sha256/{man_hex}": man,
        "index.json": json.dumps({"manifests": [{"digest": f"sha256:{man_hex}"}]}).encode(),
        "manifest.json": json.dumps([{"Config": f"blobs/sha256/{cfg_hex}", "RepoTags": [tag]}]).encode(),
    }
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for name, content in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            tf.addfile(info, io.BytesIO(content))
    return buf.getvalue(), f"sha256:{man_hex}"


@pytest.mark.parametrize("already_there", [False, True])
def test_load_into_the_containerd_store_authorises_only_a_new_image(
    already_there: bool, tmp_path: Path
) -> None:
    async def scenario() -> None:
        backend, ledger, relay = make_stack(tmp_path)
        tar_bytes, img_id = _containerd_tar("app:dev")
        if already_there:
            backend.add_image("app:dev", img_id, {}, size=4096)

        def on_load(fb: FakeBackend, _body: Any, _q: Any, _lp: bool) -> bytes:
            fb.add_image("app:dev", img_id, {}, size=4096)
            stream = json.dumps({"stream": "Loaded image: app:dev\n"}).encode() + b"\n"
            return (
                b"HTTP/1.1 200 OK\r\nContent-Type: application/x-ndjson\r\n"
                b"Transfer-Encoding: chunked\r\n\r\n" + _chunk(stream) + b"0\r\n\r\n"
            )

        backend.load_handler = on_load
        status, _, _ = await call(relay, _load_request("/v1.45/images/load", tar_bytes))
        assert status == 200
        assert ledger.contains(img_id) is not already_there
        removed, _, _ = await call(relay, b"DELETE /v1.45/images/app:dev HTTP/1.1\r\nHost: x\r\n\r\n")
        assert (removed == 200) is not already_there

    asyncio.run(scenario())


def test_load_records_compat_image_and_authorises_tag_and_remove(tmp_path: Path) -> None:
    async def scenario() -> None:
        backend, ledger, relay = make_stack(tmp_path)
        tar_bytes, [img_id] = _make_image_tar([(["myapp:dev"], "compat-1")])

        def on_load(fb: FakeBackend, _body: Any, _q: Any, _lp: bool) -> bytes:
            fb.add_image("myapp:dev", img_id, {}, size=4096)
            stream = json.dumps({"stream": "Loaded image: myapp:dev\n"}).encode() + b"\n"
            return (
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: application/x-ndjson\r\n"
                b"Transfer-Encoding: chunked\r\n\r\n" + _chunk(stream) + b"0\r\n\r\n"
            )

        backend.load_handler = on_load
        status, _, body = await call(relay, _load_request("/v1.45/images/load", tar_bytes))
        assert status == 200 and b"Loaded image: myapp:dev" in body
        assert ledger.contains(img_id)

        tag_status, _, _ = await call(
            relay,
            b"POST /v1.45/images/myapp:dev/tag?repo=myapp&tag=v2 HTTP/1.1\r\nHost: x\r\n\r\n",
        )
        assert tag_status == 201

        backend.keep_image_ids_on_delete.add(img_id)
        rm1_status, _, _ = await call(
            relay,
            b"DELETE /v1.45/images/myapp:v2 HTTP/1.1\r\nHost: x\r\n\r\n",
        )
        assert rm1_status == 200
        assert ledger.contains(img_id)

        backend.keep_image_ids_on_delete.clear()
        rm2_status, _, _ = await call(
            relay,
            b"DELETE /v1.45/images/myapp:dev HTTP/1.1\r\nHost: x\r\n\r\n",
        )
        assert rm2_status == 200
        assert not ledger.contains(img_id)

    run(scenario())


def test_load_records_libpod_image(tmp_path: Path) -> None:
    async def scenario() -> None:
        backend, ledger, relay = make_stack(tmp_path)
        tar_bytes, [img_id] = _make_image_tar([(["localhost/podapp:1"], "libpod-1")])

        def on_load(fb: FakeBackend, _body: Any, _q: Any, _lp: bool) -> bytes:
            fb.add_image("localhost/podapp:1", img_id, {})
            return _json(200, {"Names": ["localhost/podapp:1"]})

        backend.load_handler = on_load
        status, _, _ = await call(relay, _load_request("/v4.0.0/libpod/images/load", tar_bytes))
        assert status == 200
        assert ledger.contains(img_id)

    run(scenario())


def test_load_refuses_preexisting_or_foreign_labelled_images(tmp_path: Path) -> None:
    async def scenario() -> None:
        backend, ledger, relay = make_stack(tmp_path)
        tar_bytes, [id_pre, id_foreign] = _make_image_tar(
            [(["host/preexisting:1"], "pre-1"), (["foreign/app:1"], "foreign-1")]
        )
        backend.add_image("host/preexisting:1", id_pre, {})

        def on_load(fb: FakeBackend, _body: Any, _q: Any, _lp: bool) -> bytes:
            fb.add_image("foreign/app:1", id_foreign, {LABEL_KEY: "-other"})
            body = (
                json.dumps({"stream": "Loaded image: host/preexisting:1\n"}).encode()
                + b"\n"
                + json.dumps({"stream": "Loaded image: foreign/app:1\n"}).encode()
                + b"\n"
            )
            return b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body)

        backend.load_handler = on_load
        status, _, _ = await call(relay, _load_request("/v1.45/images/load", tar_bytes))
        assert status == 200
        assert not ledger.contains(id_pre)
        assert not ledger.contains(id_foreign)

        s1, _, _ = await call(relay, b"DELETE /v1.45/images/host/preexisting:1 HTTP/1.1\r\nHost: x\r\n\r\n")
        s2, _, _ = await call(relay, b"DELETE /v1.45/images/foreign/app:1 HTTP/1.1\r\nHost: x\r\n\r\n")
        assert s1 == 403 and s2 == 403

        ledger.record([id_foreign])
        s3, _, _ = await call(
            relay, f"DELETE /v1.45/images/{id_foreign} HTTP/1.1\r\nHost: x\r\n\r\n".encode()
        )
        assert s3 == 403

    run(scenario())


def test_cross_project_tag_hijack_and_unverified_upload_cannot_claim_other_image(tmp_path: Path) -> None:
    """[P1] Shared-backend tag overwrites or unverified non-tar uploads never claim a foreign image."""

    async def scenario() -> None:
        backend, ledger, relay = make_stack(tmp_path)
        tar_bytes, [own_id] = _make_image_tar([(["shared:latest"], "project-a")])
        other_id = "sha256:" + ("b" * 64)

        def on_load(fb: FakeBackend, _body: Any, _q: Any, _lp: bool) -> bytes:
            # Project B concurrently overwrites the mutable tag with an unlabelled image
            # after Project A's pre-load snapshot already completed.
            fb.add_image("shared:latest", other_id, {})
            body = json.dumps({"stream": "Loaded image: shared:latest\n"}).encode() + b"\n"
            return b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body)

        backend.load_handler = on_load
        status, _, _ = await call(relay, _load_request("/v1.45/images/load", tar_bytes))
        assert status == 200
        assert not ledger.contains(other_id)
        assert not ledger.contains(own_id)

        rm_other, _, _ = await call(
            relay, f"DELETE /v1.45/images/{other_id} HTTP/1.1\r\nHost: x\r\n\r\n".encode()
        )
        assert rm_other == 403

        # Non-tar upload with mutable tag only must also fail closed.
        status2, _, _ = await call(relay, _load_request("/v1.45/images/load", b"not-a-tar"))
        assert status2 == 200
        assert not ledger.contains(other_id)

    run(scenario())


def test_load_keeps_complete_response_when_ledger_cannot_be_written(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async def scenario() -> None:
        backend, ledger, relay = make_stack(tmp_path)
        # A file in place of the state directory prevents writes even as root.
        ledger.path.parent.parent.write_bytes(b"occupied")
        payload, [ident] = _make_image_tar([(["demo:dev"], "write-failure")])
        result = {"stream": "Loaded image: demo:dev\n"}

        def on_load(fb: FakeBackend, _body: Any, _q: Any, _lp: bool) -> bytes:
            fb.add_image("demo:dev", ident, {})
            return _json(200, result)

        backend.load_handler = on_load
        status, _, body = await call(relay, _load_request("/images/load", payload))
        assert status == 200
        assert json.loads(body) == result
        assert "failed recording loaded images" in caplog.text
        assert not ledger.path.exists()

    run(scenario())


@pytest.mark.parametrize("valid", [False, True])
def test_load_requires_archive_proof_for_immutable_id(tmp_path: Path, valid: bool) -> None:
    async def scenario() -> None:
        backend, ledger, relay = make_stack(tmp_path)
        payload, [ident] = _make_image_tar([([], "untagged")])

        def on_load(fb: FakeBackend, _body: Any, _q: Any, _lp: bool) -> bytes:
            fb.add_image(ident, ident, {})
            return _json(200, {"stream": f"Loaded image ID: {ident}\n"})

        backend.load_handler = on_load
        status, _, _ = await call(relay, _load_request("/images/load", payload if valid else b"invalid"))
        assert status == 200
        assert ledger.contains(ident) is valid

    run(scenario())


def test_load_and_remove_run_blocking_work_off_loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    loop_thread = threading.get_ident()
    calls: set[str] = set()

    def check_thread(cls: type, name: str) -> None:
        original = getattr(cls, name)

        def checked(*args: Any, **kwargs: Any) -> Any:
            assert threading.get_ident() != loop_thread
            calls.add(name)
            return original(*args, **kwargs)

        monkeypatch.setattr(cls, name, checked)

    for method in ("feed", "finish"):
        check_thread(LoadArchiveInspector, method)
    for method in ("record", "contains", "discard"):
        check_thread(ImageLedger, method)

    async def scenario() -> None:
        backend, _, relay = make_stack(tmp_path)
        payload, [ident] = _make_image_tar([(["demo:dev"], "thread")])

        def on_load(fb: FakeBackend, _body: Any, _q: Any, _lp: bool) -> bytes:
            fb.add_image("demo:dev", ident, {})
            return _json(200, {"stream": "Loaded image: demo:dev\n"})

        backend.load_handler = on_load
        status, _, _ = await call(relay, _load_request("/images/load", payload))
        assert status == 200
        status, _, _ = await call(relay, b"DELETE /images/demo:dev HTTP/1.1\r\nHost: x\r\n\r\n")
        assert status == 200
        assert calls == {"feed", "finish", "record", "contains", "discard"}

    run(scenario())


def test_ledger_authorized_docker_remove_and_prune_pass_noprune_preserving_parents(tmp_path: Path) -> None:
    """[P1] Docker deletes authorized by the ledger pass noprune=1 and keep unowned parents."""

    async def scenario() -> None:
        backend, ledger, relay = make_stack(tmp_path)
        parent_id = "sha256:" + ("1" * 64)
        child_id = "sha256:" + ("2" * 64)
        dangling_id = "sha256:" + ("3" * 64)
        backend.add_image("unowned-parent", parent_id, {}, repo_tags=["<none>:<none>"])
        backend.add_image("myapp:1", child_id, {}, parent=parent_id)
        backend.add_image("dangling-child", dangling_id, {}, repo_tags=["<none>:<none>"], parent=parent_id)
        ledger.record([child_id, dangling_id])

        # Even if client passes noprune=0, gateway must override with noprune=1.
        rm_status, _, _ = await call(
            relay, b"DELETE /v1.45/images/myapp:1?noprune=0 HTTP/1.1\r\nHost: x\r\n\r\n"
        )
        assert rm_status == 200
        assert backend._lookup_image(child_id) is None
        assert backend._lookup_image(parent_id) is not None

        prune_status, _, _ = await call(relay, b"POST /v1.45/images/prune HTTP/1.1\r\nHost: x\r\n\r\n")
        assert prune_status == 200
        assert backend._lookup_image(dangling_id) is None
        assert backend._lookup_image(parent_id) is not None
        assert any(path.startswith("/v1.45/images/") and "noprune=1" in path for _, path, _ in backend.seen)

    run(scenario())


def test_load_streams_progress_and_commits_ledger_before_client_sees_200_eof(tmp_path: Path) -> None:
    """[P2] A follow-up DELETE arriving on a new socket immediately after 200 completion succeeds."""

    async def scenario() -> None:
        backend, ledger, relay = make_stack(tmp_path)
        tar_bytes, [img_id] = _make_image_tar([(["fast:rm"], "race-fix")])

        def on_load(fb: FakeBackend, _body: Any, _q: Any, _lp: bool) -> bytes:
            fb.add_image("fast:rm", img_id, {})
            chunk1 = json.dumps({"status": "Loading layer"}).encode() + b"\n"
            chunk2 = json.dumps({"stream": "Loaded image: fast:rm\n"}).encode() + b"\n"
            return (
                b"HTTP/1.1 200 OK\r\n"
                b"Transfer-Encoding: chunked\r\n\r\n" + _chunk(chunk1) + _chunk(chunk2) + b"0\r\n\r\n"
            )

        async def slow_inspect(_fb: FakeBackend, _ref: str) -> None:
            await asyncio.sleep(0.05)

        backend.load_handler = on_load
        backend.inspect_hook = slow_inspect

        (reader, writer), server = await socket_pair()
        served = asyncio.create_task(relay.handle(*server))
        writer.write(_load_request("/v1.45/images/load", tar_bytes))
        await writer.drain()
        writer.write_eof()

        head = await read_head(reader)
        assert head is not None and "200" in head.start_line
        body_bytes = await asyncio.wait_for(reader.read(), 5)
        assert b"0\r\n\r\n" in body_bytes
        writer.close()

        # Immediately issue DELETE on a brand-new connection as soon as the 200 response finishes.
        rm_status, _, _ = await call(relay, b"DELETE /v1.45/images/fast:rm HTTP/1.1\r\nHost: x\r\n\r\n")
        await asyncio.wait_for(served, 5)
        assert rm_status == 200
        assert not ledger.contains(img_id)

    run(scenario())


def test_load_records_podman_comma_joined_multi_image_response(tmp_path: Path) -> None:
    """[P2] Podman compat Loaded image lists joined with commas are split and all recorded."""

    async def scenario() -> None:
        backend, ledger, relay = make_stack(tmp_path)
        tar_bytes, [id_a, id_b] = _make_image_tar(
            [(["localhost/a:1"], "pod-a"), (["localhost/b:2"], "pod-b")]
        )

        def on_load(fb: FakeBackend, _body: Any, _q: Any, _lp: bool) -> bytes:
            fb.add_image("localhost/a:1", id_a, {})
            fb.add_image("localhost/b:2", id_b, {})
            return _json(200, {"stream": "Loaded image: localhost/a:1,localhost/b:2\n"})

        backend.load_handler = on_load
        status, _, _ = await call(relay, _load_request("/v1.45/images/load", tar_bytes))
        assert status == 200
        assert ledger.contains(id_a) and ledger.contains(id_b)

        s1, _, _ = await call(relay, b"DELETE /v1.45/images/localhost/a:1 HTTP/1.1\r\nHost: x\r\n\r\n")
        s2, _, _ = await call(relay, b"DELETE /v1.45/images/localhost/b:2 HTTP/1.1\r\nHost: x\r\n\r\n")
        assert s1 == 200 and s2 == 200

    run(scenario())


def test_load_parses_loaded_image_after_more_than_1mib_progress_and_skips_errors(tmp_path: Path) -> None:
    """[P2] Progress streams >1 MiB retain trailing Loaded image refs; error streams record nothing."""

    async def scenario() -> None:
        backend, ledger, relay = make_stack(tmp_path)
        tar_bytes, [img_id] = _make_image_tar([(["myapp:huge"], "huge-1")])
        pad_line = (json.dumps({"status": "Loading layer", "id": "x" * 200}) + "\n").encode("utf-8")
        prefix = pad_line * ((1280 * 1024 // len(pad_line)) + 1)
        tail = json.dumps({"stream": "Loaded image: myapp:huge\n"}).encode("utf-8") + b"\n"

        def on_load(fb: FakeBackend, _body: Any, _q: Any, _lp: bool) -> bytes:
            fb.add_image("myapp:huge", img_id, {})
            body = prefix + tail
            return b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body)

        backend.load_handler = on_load
        status, _, _ = await call(relay, _load_request("/v1.45/images/load", tar_bytes))
        assert status == 200
        assert ledger.contains(img_id)

        rm_status, _, _ = await call(relay, b"DELETE /v1.45/images/myapp:huge HTTP/1.1\r\nHost: x\r\n\r\n")
        assert rm_status == 200

        tar_err, [err_id] = _make_image_tar([(["myapp:err"], "err-1")])

        def on_err(fb: FakeBackend, _body: Any, _q: Any, _lp: bool) -> bytes:
            fb.add_image("myapp:err", err_id, {})
            body = (
                json.dumps({"stream": "Loaded image: myapp:err\n"}).encode()
                + b"\n"
                + json.dumps({"error": "archive failed"}).encode()
                + b"\n"
            )
            return b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body)

        backend.load_handler = on_err
        err_status, _, _ = await call(relay, _load_request("/v1.45/images/load", tar_err))
        assert err_status == 200
        assert not ledger.contains(err_id)

    run(scenario())


def test_remove_discards_stale_404_ledger_entry(tmp_path: Path) -> None:
    async def scenario() -> None:
        _backend, ledger, relay = make_stack(tmp_path)
        gone_id = "sha256:" + ("e" * 64)
        ledger.record([gone_id])
        status, _, _ = await call(
            relay, f"DELETE /v1.45/images/{gone_id} HTTP/1.1\r\nHost: x\r\n\r\n".encode()
        )
        assert status == 403
        assert not ledger.contains(gone_id)

    run(scenario())


def test_image_prune_reclaims_dangling_ledger_images_only_without_extra_filters(tmp_path: Path) -> None:
    async def scenario() -> None:
        backend, ledger, relay = make_stack(tmp_path)
        dang_id = "sha256:" + ("d" * 64)
        tag_id = "sha256:" + ("f" * 64)
        backend.add_image("dangling1", dang_id, {}, size=2000, repo_tags=["<none>:<none>"])
        backend.add_image("tagged1:v1", tag_id, {}, size=5000, repo_tags=["tagged1:v1"])
        ledger.record([dang_id, tag_id])
        backend.prune_body = {"ImagesDeleted": [{"Deleted": "sha256:labelled"}], "SpaceReclaimed": 100}

        s_filt, _, body_filt = await call(
            relay,
            b"POST /v1.45/images/prune?filters=%7B%22until%22%3A%5B%2224h%22%5D%7D HTTP/1.1\r\nHost: x\r\n\r\n",
        )
        assert s_filt == 200
        assert json.loads(body_filt)["SpaceReclaimed"] == 100
        assert ledger.contains(dang_id)

        s_prune, _, body_prune = await call(
            relay,
            b"POST /v1.45/images/prune HTTP/1.1\r\nHost: x\r\n\r\n",
        )
        assert s_prune == 200
        data = json.loads(body_prune)
        assert data["SpaceReclaimed"] == 2100
        deleted_vals = [entry.get("Deleted") for entry in data["ImagesDeleted"]]
        assert "sha256:labelled" in deleted_vals
        assert dang_id in deleted_vals
        assert not ledger.contains(dang_id)
        assert ledger.contains(tag_id)

    run(scenario())
