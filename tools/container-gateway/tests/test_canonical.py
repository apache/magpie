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
"""Every rule reads keys through one canonicalisation step (``canonical.py``).

The daemons decode JSON keys case-insensitively, last duplicate winning,
and podman reads query names the same way. Each test below gives a rule
a key spelled another way than the rule reads it, the same key twice, or
a key the level does not have, and expects a refusal.
"""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from container_gateway.canonical import OPEN, KeySet, dumps, key_violation, loads, query_violation
from container_gateway.decisions import Allow, Request, decide
from container_gateway.labels import LABEL_KEY
from container_gateway.policy import Deny, PolicyContext, check_create
from container_gateway.relay import Relay

from .fakebackend import FakeBackend
from .test_relay import call


@pytest.fixture
def ctx(tmp_path: Path) -> PolicyContext:
    return PolicyContext("-p", tmp_path, (tmp_path,), None, "off")


def _denied(verdict: Allow | Deny, prefix: str = "") -> bool:
    return isinstance(verdict, Deny) and verdict.reason.startswith(prefix)


# --- the shared step ----------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    [
        '{"a": 1, "a": 2}',
        '{"HostConfig": {"Privileged": false, "Privileged": true}}',
        '[{"x": {"y": [{"k": 1, "k": 1}]}}]',
        '{"a": NaN}',
        '{"a": Infinity}',
        '{"HostConfig": {"Memory": 1e999}}',
        '{"a": -1e10000}',
    ],
)
def test_loads_refuses_repeated_keys_at_any_depth_and_non_json_constants(raw: str) -> None:
    with pytest.raises(json.JSONDecodeError):
        loads(raw)


def test_loads_refuses_bytes_that_are_not_utf8() -> None:
    with pytest.raises(json.JSONDecodeError):
        loads(b'{"Image": "\xff"}')


def test_loads_keeps_distinct_keys_in_order() -> None:
    assert list(loads('{"b": 1, "a": {"c": 2}}')) == ["b", "a"]


@pytest.mark.parametrize(
    ("obj", "keys", "prefix"),
    [
        ({"type": "x"}, KeySet(frozenset({"Type"})), "ambiguous-field"),
        ({"Type": "x", "TYPE": "y"}, KeySet(frozenset({"Type"})), "ambiguous-field"),
        ({"TYPE": "y", "Type": "x"}, KeySet(frozenset({"Type"})), "ambiguous-field"),
        ({"Other": 1}, KeySet(frozenset({"Type"}), closed=True), "unknown-field"),
        ({"a": 1, "A": 2}, OPEN, "ambiguous-field"),
        ({1: 2}, OPEN, "malformed"),
    ],
)
def test_key_violation(obj: dict[Any, Any], keys: KeySet, prefix: str) -> None:
    d = key_violation(obj, keys)
    assert d is not None and d.reason.startswith(prefix), d


def test_key_violation_passes_canonical_and_open_keys() -> None:
    assert key_violation({"Type": "x", "Extra": 1}, KeySet(frozenset({"Type"}))) is None
    assert key_violation({"a": 1, "b": 2}, OPEN) is None


@pytest.mark.parametrize(
    "query",
    [
        {"Container": ["x"]},
        {"container": ["a"], "Container": ["b"]},
        {"Container": ["b"], "container": ["a"]},
        {"container": ["a", "b"]},
        {"t": ["a"], "T": ["b"]},
    ],
)
def test_query_violation(query: dict[str, list[str]]) -> None:
    d = query_violation(query, ("container",))
    assert d is not None and d.reason.startswith("ambiguous-query"), query


def test_query_violation_allows_a_repeated_list_parameter() -> None:
    assert query_violation({"t": ["a:1", "a:2"], "container": ["x"]}, ("container",)) is None


def test_spellings_with_the_same_values_are_not_ambiguous() -> None:
    """Remote podman's attach sends ``detachKeys`` and ``detachkeys`` with one value: both daemons read it alike."""
    q = {"detachKeys": ["ctrl-p,ctrl-q"], "detachkeys": ["ctrl-p,ctrl-q"], "stream": ["true"]}
    assert query_violation(q, ("container",)) is None


@pytest.mark.parametrize(
    "query",
    [
        {"detachKeys": ["ctrl-p,ctrl-q"], "detachkeys": [""]},  # differing values stay ambiguous
        {"detachKeys": ["a"], "detachkeys": ["a", "b"]},
        # dockerd reads the first value, podman the last: equal lists still differ
        {"detachKeys": ["a", "b"], "detachkeys": ["a", "b"]},
        {"container": ["x"], "Container": ["x"]},  # a name the gateway reads keeps its one spelling
    ],
)
def test_spellings_with_different_or_several_values_or_of_a_read_name_stay_refused(
    query: dict[str, list[str]],
) -> None:
    d = query_violation(query, ("container",))
    assert d is not None and d.reason.startswith("ambiguous-query"), query


@pytest.mark.parametrize(
    "query",
    [{"Container": ["a"]}, {"container": ["a", "b"]}],
)
def test_read_names_given_as_a_one_pass_iterable_are_still_checked(
    query: dict[str, list[str]],
) -> None:
    d = query_violation(query, (name for name in ("container",)))
    assert d is not None and d.reason.startswith("ambiguous-query"), query


# --- build nsoptions ----------------------------------------------------


def _build(nsoptions: str) -> Request:
    return Request("POST", "/v5.0.0/libpod/build", {"nsoptions": [nsoptions]}, {}, None)


@pytest.mark.parametrize(
    "nsoptions",
    [
        '[{"name":"pid","host":true}]',
        '[{"Name":"pid","host":true}]',
        '[{"NAME":"user","Host":false,"PATH":"/proc/1/ns/user"}]',
        # The same key twice, in both orders and both spellings.
        '[{"Name":"pid","Host":true,"Name":"user"}]',
        '[{"Name":"user","Host":true,"name":"pid"}]',
        '[{"name":"pid","Name":"user","Host":true}]',
        '[{"Name":"user","Host":false,"Host":true,"Path":""}]',
        # A member buildah's NamespaceOption does not have.
        '[{"Name":"user","Host":true,"Path":"","Extra":"x"}]',
    ],
)
def test_build_nsoptions_keys_are_canonical(ctx: PolicyContext, nsoptions: str) -> None:
    assert _denied(decide(_build(nsoptions), ctx)), nsoptions


def test_build_nsoptions_podman_default_still_passes(ctx: PolicyContext) -> None:
    assert isinstance(decide(_build('[{"Name":"user","Host":true,"Path":""}]'), ctx), Allow)


@pytest.mark.parametrize(
    "output",
    [
        '[{"TYPE":"local","Attrs":{}}]',
        '[{"Type":"image","ATTRS":{"dest":"/x"}}]',
        '[{"Type":"image","type":"local"}]',
        '[{"type":"local","Type":"image"}]',
    ],
)
def test_build_output_entry_keys_are_canonical(ctx: PolicyContext, output: str) -> None:
    req = Request("POST", "/v1.45/build", {"outputs": [output]}, {}, None)
    assert _denied(decide(req, ctx)), output


# --- compat LogConfig ---------------------------------------------------


def _with_log_config(name: str, log_config: Any) -> dict[str, Any]:
    return {"Image": "alpine", "HostConfig": {name: log_config}}


@pytest.mark.parametrize(
    "body",
    [
        _with_log_config("LogConfig", {"type": "k8s-file"}),
        _with_log_config("LogConfig", {"TYPE": "k8s-file"}),
        _with_log_config("LogConfig", {"Type": "json-file", "config": {"path": "/x"}}),
        _with_log_config("logconfig", {"Type": "k8s-file"}),
        _with_log_config("LOGCONFIG", {"Type": "json-file", "Config": {"path": "/x"}}),
        # The same member twice, in both orders.
        _with_log_config("LogConfig", {"Type": "json-file", "type": "k8s-file"}),
        _with_log_config("LogConfig", {"type": "k8s-file", "Type": "json-file"}),
        {"Image": "alpine", "HostConfig": {"LogConfig": {"Type": "json-file"}, "logconfig": {"Type": "x"}}},
        {"Image": "alpine", "HostConfig": {"logconfig": {"Type": "x"}, "LogConfig": {"Type": "json-file"}}},
        # A member moby's LogConfig does not have.
        _with_log_config("LogConfig", {"Type": "json-file", "Config": {}, "Path": "/x"}),
    ],
)
def test_log_config_keys_are_canonical(ctx: PolicyContext, body: dict[str, Any]) -> None:
    assert check_create(body, ctx, libpod=False) is not None, body


def test_log_config_as_the_docker_cli_sends_it_passes(ctx: PolicyContext) -> None:
    body = _with_log_config("LogConfig", {"Type": "", "Config": {"max-size": "10m"}})
    assert check_create(body, ctx, libpod=False) is None


@pytest.mark.parametrize(
    "body",
    [
        {"Image": "alpine", "NetworkingConfig": {"endpointsconfig": {"othernet": {}}}},
        {"Image": "alpine", "NetworkingConfig": {"EndpointsConfig": {}, "Other": 1}},
        {"Image": "alpine", "HostConfig": {"annotations": {"io.podman.annotations.privileged": "TRUE"}}},
        {"image": "alpine", "ANNOTATIONS": {"io.podman.annotations.privileged": "TRUE"}},
        {"image": "alpine", "image_volumes": [{"Source": "img", "destination": "/w"}]},
    ],
)
def test_other_read_levels_are_canonical(ctx: PolicyContext, body: dict[str, Any]) -> None:
    libpod = "image" in body
    assert check_create(body, ctx, libpod=libpod) is not None, body


# --- query names --------------------------------------------------------


def _commit(query: dict[str, list[str]]) -> Request:
    return Request("POST", "/v1.45/commit", query, {}, None)


@pytest.mark.parametrize(
    "query",
    [
        {"Container": ["theirs"]},
        {"CONTAINER": ["theirs"], "repo": ["img"]},
        {"container": ["mine"], "Container": ["theirs"]},
        {"Container": ["theirs"], "container": ["mine"]},
        {"container": ["mine", "theirs"]},
        {"container": ["theirs", "mine"]},
    ],
)
def test_commit_container_query_is_canonical(ctx: PolicyContext, query: dict[str, list[str]]) -> None:
    assert _denied(decide(_commit(query), ctx), "ambiguous-query"), query


def test_commit_container_query_in_its_canonical_spelling_passes(ctx: PolicyContext) -> None:
    a = decide(_commit({"container": ["mine"], "repo": ["img"]}), ctx)
    assert isinstance(a, Allow) and a.label_check == "mine"


@pytest.mark.parametrize(
    "query",
    [
        {"FILTERS": ['{"label":["x=y"]}']},
        {"filters": ["{}"], "Filters": ['{"label":["x=y"]}']},
        {"filters": ["{}", '{"label":["x=y"]}']},
        {"filters": ['{"label":["a=b"],"label":["x=y"]}']},
    ],
)
def test_list_filters_query_is_canonical(ctx: PolicyContext, query: dict[str, list[str]]) -> None:
    req = Request("GET", "/v1.45/containers/json", query, {}, None)
    assert _denied(decide(req, ctx)), query


@pytest.mark.parametrize(
    "query",
    [
        {"Labels": ['{"a":"b"}']},
        {"labels": ['{"a":"b"}'], "LABELS": ['{"c":"d"}']},
        {"BuildArgs": ['{"HTTP_PROXY":"x"}']},
        {"labels": ['{"a":"1","a":"2"}']},
    ],
)
def test_build_label_and_buildargs_query_are_canonical(
    ctx: PolicyContext, query: dict[str, list[str]]
) -> None:
    req = Request("POST", "/v1.45/build", query, {}, None)
    assert _denied(decide(req, ctx)), query


# --- what the relay forwards -------------------------------------------


def _stack(root: Path) -> tuple[FakeBackend, Relay]:
    backend = FakeBackend()
    ctx = PolicyContext("-p", root, (root,), None, "off")
    return backend, Relay(backend.connect, ctx, backend_label=str(root / "d.sock"))


def _create(raw_body: bytes) -> bytes:
    return (
        b"POST /v1.45/containers/create HTTP/1.1\r\nHost: x\r\n"
        b"Content-Type: application/json\r\nContent-Length: %d\r\n\r\n" % len(raw_body)
    ) + raw_body


def test_relay_forwards_the_canonical_reserialisation(tmp_path: Path) -> None:
    async def scenario() -> None:
        backend, relay = _stack(tmp_path)
        client = b'{ "Image" :  "alpine",\n  "Cmd": ["sh"],  "Env": ["A=\\u0031"] }'
        status, _, _ = await call(relay, _create(client))
        assert status == 201
        sent = backend.bodies[-1]
        expected = json.loads(client)
        expected["Labels"] = {LABEL_KEY: "-p"}
        expected["HostConfig"] = {}
        assert sent == dumps(json.loads(sent)).encode()
        assert json.loads(sent) == expected
        assert sent != client

    asyncio.run(scenario())


def test_relay_refuses_a_body_with_a_repeated_key(tmp_path: Path) -> None:
    async def scenario() -> None:
        backend, relay = _stack(tmp_path)
        client = b'{"Image": "alpine", "HostConfig": {"Privileged": false, "Privileged": true}}'
        status, _, _ = await call(relay, _create(client))
        assert status == 400
        assert backend.seen == []

    asyncio.run(scenario())
