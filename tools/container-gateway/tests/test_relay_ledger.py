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
import json
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

from container_gateway.labels import LABEL_KEY
from container_gateway.ledger import ImageLedger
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


def test_load_records_compat_image_and_authorises_tag_and_remove(tmp_path: Path) -> None:
    async def scenario() -> None:
        backend, ledger, relay = make_stack(tmp_path)

        def on_load(fb: FakeBackend, _body: Any, _q: Any, _lp: bool) -> bytes:
            fb.add_image("myapp:dev", "sha256:loaded111", {}, size=4096)
            stream = json.dumps({"stream": "Loaded image: myapp:dev\n"}).encode() + b"\n"
            return (
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: application/x-ndjson\r\n"
                b"Transfer-Encoding: chunked\r\n\r\n"
                + f"{len(stream):x}\r\n".encode()
                + stream
                + b"\r\n0\r\n\r\n"
            )

        backend.load_handler = on_load
        status, _, body = await call(
            relay,
            b"POST /v1.45/images/load HTTP/1.1\r\nHost: x\r\nContent-Length: 4\r\n\r\ntar!",
        )
        assert status == 200 and b"Loaded image: myapp:dev" in body
        assert ledger.contains("sha256:loaded111")

        # Retagging via the gateway is allowed.
        tag_status, _, _ = await call(
            relay,
            b"POST /v1.45/images/myapp:dev/tag?repo=myapp&tag=v2 HTTP/1.1\r\nHost: x\r\n\r\n",
        )
        assert tag_status == 201

        # Untagging one tag leaves the image ID on the backend -> stays in ledger.
        backend.keep_image_ids_on_delete.add("sha256:loaded111")
        rm1_status, _, _ = await call(
            relay,
            b"DELETE /v1.45/images/myapp:v2 HTTP/1.1\r\nHost: x\r\n\r\n",
        )
        assert rm1_status == 200
        assert ledger.contains("sha256:loaded111")

        # Full delete removes image from backend -> discarded from ledger on recheck.
        backend.keep_image_ids_on_delete.clear()
        rm2_status, _, _ = await call(
            relay,
            b"DELETE /v1.45/images/myapp:dev HTTP/1.1\r\nHost: x\r\n\r\n",
        )
        assert rm2_status == 200
        assert not ledger.contains("sha256:loaded111")

    run(scenario())


def test_load_records_libpod_image(tmp_path: Path) -> None:
    async def scenario() -> None:
        backend, ledger, relay = make_stack(tmp_path)

        def on_load(fb: FakeBackend, _body: Any, _q: Any, _lp: bool) -> bytes:
            fb.add_image("localhost/podapp:1", "sha256:pod222", {})
            return _json(200, {"Names": ["localhost/podapp:1"]})

        backend.load_handler = on_load
        status, _, _ = await call(
            relay,
            b"POST /v4.0.0/libpod/images/load HTTP/1.1\r\nHost: x\r\nContent-Length: 3\r\n\r\ntar",
        )
        assert status == 200
        assert ledger.contains("sha256:pod222")

    run(scenario())


def test_load_refuses_preexisting_or_foreign_labelled_images(tmp_path: Path) -> None:
    async def scenario() -> None:
        backend, ledger, relay = make_stack(tmp_path)
        backend.add_image("host/preexisting:1", "sha256:pre999", {})

        def on_load(fb: FakeBackend, _body: Any, _q: Any, _lp: bool) -> bytes:
            fb.add_image("foreign/app:1", "sha256:for888", {LABEL_KEY: "-other"})
            body = (
                json.dumps({"stream": "Loaded image: host/preexisting:1\n"}).encode()
                + b"\n"
                + json.dumps({"stream": "Loaded image: foreign/app:1\n"}).encode()
                + b"\n"
            )
            return b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body)

        backend.load_handler = on_load
        status, _, _ = await call(
            relay,
            b"POST /v1.45/images/load HTTP/1.1\r\nHost: x\r\nContent-Length: 3\r\n\r\ntar",
        )
        assert status == 200
        assert not ledger.contains("sha256:pre999")
        assert not ledger.contains("sha256:for888")

        # Neither may be deleted through the gateway.
        s1, _, _ = await call(relay, b"DELETE /v1.45/images/host/preexisting:1 HTTP/1.1\r\nHost: x\r\n\r\n")
        s2, _, _ = await call(relay, b"DELETE /v1.45/images/foreign/app:1 HTTP/1.1\r\nHost: x\r\n\r\n")
        assert s1 == 403 and s2 == 403

        # Even if a foreign-labelled ID is in the ledger file, _owned_image rejects it.
        ledger.record(["sha256:for888"])
        s3, _, _ = await call(relay, b"DELETE /v1.45/images/sha256:for888 HTTP/1.1\r\nHost: x\r\n\r\n")
        assert s3 == 403

    run(scenario())


def test_remove_discards_stale_404_ledger_entry(tmp_path: Path) -> None:
    async def scenario() -> None:
        _backend, ledger, relay = make_stack(tmp_path)
        ledger.record(["sha256:gone404"])
        status, _, _ = await call(relay, b"DELETE /v1.45/images/sha256:gone404 HTTP/1.1\r\nHost: x\r\n\r\n")
        assert status == 403
        assert not ledger.contains("sha256:gone404")

    run(scenario())


def test_image_prune_reclaims_dangling_ledger_images_only_without_extra_filters(tmp_path: Path) -> None:
    async def scenario() -> None:
        backend, ledger, relay = make_stack(tmp_path)
        backend.add_image("dangling1", "sha256:dang1", {}, size=2000, repo_tags=["<none>:<none>"])
        backend.add_image("tagged1:v1", "sha256:tag1", {}, size=5000, repo_tags=["tagged1:v1"])
        ledger.record(["sha256:dang1", "sha256:tag1"])
        backend.prune_body = {"ImagesDeleted": [{"Deleted": "sha256:labelled"}], "SpaceReclaimed": 100}

        # With client filter `until`, gateway does NOT touch unlabelled ledger images.
        s_filt, _, body_filt = await call(
            relay,
            b"POST /v1.45/images/prune?filters=%7B%22until%22%3A%5B%2224h%22%5D%7D HTTP/1.1\r\nHost: x\r\n\r\n",
        )
        assert s_filt == 200
        assert json.loads(body_filt)["SpaceReclaimed"] == 100
        assert ledger.contains("sha256:dang1")

        # Without extra client filters, dangling ledger image is pruned and merged, tagged kept.
        s_prune, _, body_prune = await call(
            relay,
            b"POST /v1.45/images/prune HTTP/1.1\r\nHost: x\r\n\r\n",
        )
        assert s_prune == 200
        data = json.loads(body_prune)
        assert data["SpaceReclaimed"] == 2100
        deleted_vals = [entry.get("Deleted") for entry in data["ImagesDeleted"]]
        assert "sha256:labelled" in deleted_vals
        assert "sha256:dang1" in deleted_vals
        assert not ledger.contains("sha256:dang1")
        assert ledger.contains("sha256:tag1")

    run(scenario())
