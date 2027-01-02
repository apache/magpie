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

"""Security invariants for an OpenSandbox whole-agent configuration.

The request JSON mounts the repository, declares the egress policy and enables
the Credential Vault; the server configuration chooses the runtime and egress
mode.  These invariants encode the boundary described in
docs/adapters/harnesses/opensandbox.md: only the repository is mounted, egress
defaults to deny, credentials stay placeholders in the request, and a runtime
that cannot enforce egress or the vault is refused rather than downgraded.
"""

import ipaddress
import re
from pathlib import PurePosixPath
from typing import Any

SENSITIVE_ENV = re.compile(r"(TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY|CREDENTIAL|AUTH|_PAT$)", re.IGNORECASE)
PLACEHOLDER = re.compile(r"^(<[^<>]+>|\$\{[^}]+\}|\{\{[^}]+\}\})$")
TOKEN_PREFIX = re.compile(r"^(ghp_|gho_|ghu_|ghs_|github_pat_|glpat-|sk-|AKIA|ASIA|xox[baprs]-)")

FORBIDDEN_HOST_PARTS = frozenset(
    {
        ".ssh",
        ".aws",
        ".gnupg",
        ".kube",
        ".docker",
        ".netrc",
        ".git-credentials",
        ".pypirc",
        ".npmrc",
        "docker.sock",
        "podman.sock",
        "auth.json",
        "credentials.json",
    }
)
FORBIDDEN_HOST_PATHS = frozenset({"/", "/root", "/home", "/Users"})
FORBIDDEN_HOST_SUFFIXES = ("/.config", "/.config/gh", "/.config/gcloud", "/.config/apache-magpie")
FORBIDDEN_MOUNT_PATHS = frozenset({"/", "/root", "/home", "/home/agent", "/.config", "~"})
FORBIDDEN_EGRESS_TARGETS = frozenset({"*", "*.*", "0.0.0.0/0", "::/0"})
MIN_EGRESS_PREFIX = {4: 8, 6: 16}
SECURE_RUNTIMES = ("kata", "firecracker")


def _normalize_mount(path: str) -> str:
    normalized = str(PurePosixPath(path))
    # POSIX preserves a leading double slash; collapse it so // resolves to /.
    if normalized.startswith("//"):
        normalized = "/" + normalized.lstrip("/")
    return normalized


def _host_path_forbidden(normalized: str) -> bool:
    return any(
        normalized == suffix or normalized.endswith(suffix) or f"{suffix}/" in normalized
        for suffix in FORBIDDEN_HOST_SUFFIXES
    )


def _is_catch_all_target(target: str) -> bool:
    target = target.strip().lower()
    if target in FORBIDDEN_EGRESS_TARGETS:
        return True
    try:
        network = ipaddress.ip_network(target, strict=False)
    except ValueError:
        return False
    return network.prefixlen < MIN_EGRESS_PREFIX[network.version]


def _host_path_errors(path: Any, index: int) -> list[str]:
    if not isinstance(path, str) or not path.strip():
        return [f"volumes[{index}].host.path: must be a non-empty absolute path"]
    if not path.startswith("/"):
        return [f"volumes[{index}].host.path: must be an absolute path, got {path!r}"]
    if ".." in PurePosixPath(path).parts:
        return [f"volumes[{index}].host.path: must not contain '..', got {path!r}"]
    normalized = _normalize_mount(path)
    parts = PurePosixPath(normalized).parts
    errors: list[str] = []
    if normalized in FORBIDDEN_HOST_PATHS or _host_path_forbidden(normalized):
        errors.append(f"volumes[{index}].host.path: must not mount a home or credential path ({path!r})")
    if len(parts) == 3 and parts[1] in {"home", "Users"}:
        errors.append(f"volumes[{index}].host.path: must mount the project, not a home directory ({path!r})")
    if any(part in FORBIDDEN_HOST_PARTS for part in parts):
        errors.append(f"volumes[{index}].host.path: must not mount a credential or socket path ({path!r})")
    return errors


def _check_env(env: Any) -> list[str]:
    if env is None:
        return []
    if not isinstance(env, dict):
        return ["env: must be an object"]
    errors: list[str] = []
    for key, value in env.items():
        if not isinstance(key, str) or not isinstance(value, str):
            errors.append(f"env.{key}: key and value must be strings")
            continue
        if TOKEN_PREFIX.match(value):
            errors.append(f"env.{key}: must not contain a literal credential; use a vault placeholder")
        elif SENSITIVE_ENV.search(key) and not PLACEHOLDER.match(value):
            errors.append(
                f"env.{key}: sensitive values must be vault placeholders such as <vault-placeholder>"
            )
    return errors


def _check_network_policy(policy: Any) -> list[str]:
    if not isinstance(policy, dict):
        return ["networkPolicy: missing or not an object; declare a default-deny policy"]
    errors: list[str] = []
    if policy.get("defaultAction") != "deny":
        errors.append('networkPolicy.defaultAction: must be "deny"')
    egress = policy.get("egress")
    if egress is None:
        return errors
    if not isinstance(egress, list):
        return [*errors, "networkPolicy.egress: must be a list"]
    for index, rule in enumerate(egress):
        if not isinstance(rule, dict):
            errors.append(f"networkPolicy.egress[{index}]: must be an object")
            continue
        action = rule.get("action")
        if action not in {"allow", "deny"}:
            errors.append(f'networkPolicy.egress[{index}].action: must be "allow" or "deny"')
        target = rule.get("target")
        if not isinstance(target, str) or not target.strip():
            errors.append(f"networkPolicy.egress[{index}].target: must be a non-empty host, IP or CIDR")
        elif action == "allow" and _is_catch_all_target(target):
            errors.append(f"networkPolicy.egress[{index}].target: must not allow all destinations")
    return errors


def _check_credential_proxy(proxy: Any) -> list[str]:
    if not isinstance(proxy, dict) or proxy.get("enabled") is not True:
        return ["credentialProxy.enabled: must be true; load credentials through the Credential Vault"]
    return []


def _check_volumes(volumes: Any) -> list[str]:
    if not isinstance(volumes, list) or not volumes:
        return ["volumes: must mount the repository as the single volume"]
    if len(volumes) != 1:
        return ["volumes: must contain exactly one volume for the repository"]
    volume = volumes[0]
    if not isinstance(volume, dict):
        return ["volumes[0]: must be an object"]
    errors: list[str] = []
    mount_path = volume.get("mountPath")
    if not isinstance(mount_path, str) or not mount_path.strip():
        errors.append("volumes[0].mountPath: must be a non-empty project path")
    elif not mount_path.startswith("/"):
        errors.append(f"volumes[0].mountPath: must be an absolute path ({mount_path!r})")
    elif _normalize_mount(mount_path) in FORBIDDEN_MOUNT_PATHS or ".." in PurePosixPath(mount_path).parts:
        errors.append(f"volumes[0].mountPath: must not target {mount_path!r}")
    host = volume.get("host")
    if host is not None:
        if not isinstance(host, dict):
            errors.append("volumes[0].host: must be an object")
        else:
            errors.extend(_host_path_errors(host.get("path"), 0))
    return errors


def _check_server(server: Any) -> list[str]:
    if not isinstance(server, dict):
        return ["server config: must be a TOML mapping"]
    errors: list[str] = []
    runtime = server.get("runtime")
    runtime_type = runtime.get("type") if isinstance(runtime, dict) else None
    secure_runtime = server.get("secure_runtime")
    secure_type = secure_runtime.get("type") if isinstance(secure_runtime, dict) else None
    effective = secure_type or runtime_type
    if not isinstance(effective, str) or not effective:
        errors.append("server runtime: set [secure_runtime] type (Kata) or [runtime] type")
    elif effective.lower() not in {"kata", "kata-fc", "kata-qemu", "firecracker"} and not any(
        part in effective.lower() for part in SECURE_RUNTIMES
    ):
        errors.append(
            f"server runtime: {effective!r} cannot enforce egress and the Credential Vault; use Kata"
        )
    if effective and "gvisor" in effective.lower():
        errors.append("server runtime: gVisor cannot be combined with egress policy or the Credential Vault")
    egress = server.get("egress")
    mode = egress.get("mode") if isinstance(egress, dict) else None
    if mode != "dns+nft":
        errors.append('server egress: mode must be "dns+nft" for the Credential Vault')
    return errors


def check_opensandbox_invariants(request: dict[str, Any], server: dict[str, Any] | None = None) -> list[str]:
    """Return OpenSandbox request and server configuration violations."""
    errors: list[str] = []
    if not isinstance(request, dict):
        return ["request: must be a JSON object"]
    if not isinstance(request.get("image"), str) or not request["image"].strip():
        errors.append("image: must name the agent image with Magpie")
    entrypoint = request.get("entrypoint")
    if not isinstance(entrypoint, list) or not entrypoint or not all(isinstance(x, str) for x in entrypoint):
        errors.append("entrypoint: must be a non-empty list of command arguments")
    errors.extend(_check_env(request.get("env")))
    errors.extend(_check_network_policy(request.get("networkPolicy")))
    errors.extend(_check_credential_proxy(request.get("credentialProxy")))
    errors.extend(_check_volumes(request.get("volumes")))
    if server is None:
        errors.append(
            "server config: pass --opensandbox-server with the server TOML to verify the runtime and egress mode"
        )
    else:
        errors.extend(_check_server(server))
    return errors
