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

"""Tests for the OpenSandbox whole-agent invariants of sandbox-lint."""

import json
from pathlib import Path

import pytest

from sandbox_lint import main
from sandbox_lint.opensandbox import check_opensandbox_invariants


def _request() -> dict:
    return {
        "image": "magpie-agent:latest",
        "entrypoint": ["/usr/local/bin/agent-iso", "claude"],
        "env": {"HOME": "/home/agent", "MODEL_API_KEY": "<vault-placeholder>"},
        "networkPolicy": {
            "defaultAction": "deny",
            "egress": [{"action": "allow", "target": "api.example.com"}],
        },
        "credentialProxy": {"enabled": True},
        "volumes": [
            {
                "name": "workspace",
                "host": {"path": "/srv/projects/repo"},
                "mountPath": "/workspace",
                "readOnly": False,
            }
        ],
    }


def _server() -> dict:
    return {
        "runtime": {"type": "docker"},
        "secure_runtime": {"type": "kata"},
        "egress": {"mode": "dns+nft"},
    }


def test_valid_request_and_server_ok() -> None:
    assert check_opensandbox_invariants(_request(), _server()) == []


def test_missing_server_config_flagged() -> None:
    errs = check_opensandbox_invariants(_request(), None)
    assert any("server config" in e for e in errs)


def test_missing_network_policy_flagged() -> None:
    request = _request()
    del request["networkPolicy"]
    errs = check_opensandbox_invariants(request, _server())
    assert any("networkPolicy" in e for e in errs)


def test_default_allow_flagged() -> None:
    request = _request()
    request["networkPolicy"]["defaultAction"] = "allow"
    errs = check_opensandbox_invariants(request, _server())
    assert any("defaultAction" in e for e in errs)


def test_catch_all_egress_flagged() -> None:
    request = _request()
    request["networkPolicy"]["egress"].append({"action": "allow", "target": "0.0.0.0/0"})
    errs = check_opensandbox_invariants(request, _server())
    assert any("all destinations" in e for e in errs)


def test_credential_proxy_disabled_flagged() -> None:
    request = _request()
    request["credentialProxy"] = {"enabled": False}
    errs = check_opensandbox_invariants(request, _server())
    assert any("credentialProxy" in e for e in errs)


def test_sensitive_env_must_be_placeholder() -> None:
    request = _request()
    request["env"]["FORGE_TOKEN"] = "ghp_abcdefghijklmnop"
    errs = check_opensandbox_invariants(request, _server())
    assert any("FORGE_TOKEN" in e for e in errs)


def test_sensitive_env_non_placeholder_flagged() -> None:
    request = _request()
    request["env"]["MODEL_API_KEY"] = "plain-value"
    errs = check_opensandbox_invariants(request, _server())
    assert any("vault placeholders" in e for e in errs)


def test_credential_host_mount_flagged() -> None:
    request = _request()
    request["volumes"][0]["host"]["path"] = "/home/agent/.ssh"
    errs = check_opensandbox_invariants(request, _server())
    assert any("credential" in e or "home" in e for e in errs)


def test_docker_socket_mount_flagged() -> None:
    request = _request()
    request["volumes"][0]["host"]["path"] = "/var/run/docker.sock"
    errs = check_opensandbox_invariants(request, _server())
    assert any("socket" in e for e in errs)


def test_extra_volume_flagged() -> None:
    request = _request()
    request["volumes"].append({"name": "secrets", "mountPath": "/secrets"})
    errs = check_opensandbox_invariants(request, _server())
    assert any("exactly one volume" in e for e in errs)


def test_root_mount_target_flagged() -> None:
    request = _request()
    request["volumes"][0]["mountPath"] = "/"
    errs = check_opensandbox_invariants(request, _server())
    assert any("mountPath" in e for e in errs)


def test_gvisor_runtime_flagged() -> None:
    server = _server()
    server["secure_runtime"] = {"type": "gvisor"}
    errs = check_opensandbox_invariants(_request(), server)
    assert any("gVisor" in e or "Kata" in e for e in errs)


def test_missing_secure_runtime_flagged() -> None:
    server = _server()
    server["secure_runtime"] = {}
    errs = check_opensandbox_invariants(_request(), server)
    assert any("server runtime" in e for e in errs)


def test_egress_mode_must_be_dns_nft() -> None:
    server = _server()
    server["egress"]["mode"] = "iptables"
    errs = check_opensandbox_invariants(_request(), server)
    assert any("dns+nft" in e for e in errs)


def test_credential_host_subpath_and_config_dir_flagged() -> None:
    for host_path in (
        "/home/alice/.config/gh/hosts.yml",
        "/home/alice/.config",
        "/.config",
        "/home/alice/.config/gcloud/credentials.json",
    ):
        request = _request()
        request["volumes"][0]["host"]["path"] = host_path
        errs = check_opensandbox_invariants(request, _server())
        assert any("credential" in e or "home" in e for e in errs), host_path


def test_catch_all_allow_patterns_flagged_but_deny_is_valid() -> None:
    for target in ("*", "*.*", "0.0.0.0/0", "::/0", "0.0.0.0/1", "::/1"):
        request = _request()
        request["networkPolicy"]["egress"].append({"action": "allow", "target": target})
        errs = check_opensandbox_invariants(request, _server())
        assert any("all destinations" in e for e in errs), target

    request = _request()
    request["networkPolicy"]["egress"].append({"action": "deny", "target": "*"})
    assert check_opensandbox_invariants(request, _server()) == []

    request = _request()
    request["networkPolicy"]["egress"][0]["target"] = "10.0.0.0/8"
    assert check_opensandbox_invariants(request, _server()) == []


def test_mount_path_normalized_and_must_be_absolute() -> None:
    for mount_path in ("/root/", "//", "/home/agent/", "/", "~", "relative", "/.config"):
        request = _request()
        request["volumes"][0]["mountPath"] = mount_path
        errs = check_opensandbox_invariants(request, _server())
        assert any("mountPath" in e for e in errs), mount_path


def test_cli_opensandbox_clean(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    request_path = tmp_path / "sandbox-request.json"
    server_path = tmp_path / "server.toml"
    request_path.write_text(json.dumps(_request()))
    server_path.write_text(
        '[runtime]\ntype = "docker"\n[secure_runtime]\ntype = "kata"\n[egress]\nmode = "dns+nft"\n'
    )
    rc = main(["--opensandbox", str(request_path), "--opensandbox-server", str(server_path)])
    assert rc == 0
    assert "OK" in capsys.readouterr().out


def test_cli_opensandbox_violation(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    request_path = tmp_path / "sandbox-request.json"
    server_path = tmp_path / "server.toml"
    request = _request()
    request["networkPolicy"]["defaultAction"] = "allow"
    request_path.write_text(json.dumps(request))
    server_path.write_text(
        '[runtime]\ntype = "docker"\n[secure_runtime]\ntype = "kata"\n[egress]\nmode = "dns+nft"\n'
    )
    rc = main(["--opensandbox", str(request_path), "--opensandbox-server", str(server_path)])
    assert rc == 1
    assert "violations" in capsys.readouterr().err


def test_cli_opensandbox_without_server_flagged(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    request_path = tmp_path / "sandbox-request.json"
    request_path.write_text(json.dumps(_request()))
    rc = main(["--opensandbox", str(request_path)])
    assert rc == 1
    assert "server config" in capsys.readouterr().err
