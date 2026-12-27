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

"""What the vetted-ops policy lets the audit read, so a read it would refuse is never planned.

``vetted-op-cloud batch`` refuses a whole plan when one entry names an
operation the ``repo-hardening-audit`` caller is not granted, a scope the
policy does not list, or a storage target or Key Vault outside
``[cloud.<p>] buckets`` / ``storage_accounts`` / ``key_vaults``. The adapters
discover some targets at run time (a trail's log bucket, a diagnostic
setting's storage account), so without this filter one such target would
refuse every round.

:func:`load` reads the policy file read-only; :meth:`ReadPolicy.refusal`
mirrors the batch's checks for one read and names the policy line that
refuses it. The filter only narrows: a read it lets through still passes every
check of ``vetted-op-cloud`` itself.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from repo_health_config import layers

#: The caller the audit's batches run as.
CALLER = "repo-hardening-audit"
#: Provider -> the policy key listing its storage targets, and the read parameter that names one.
STORAGE_KEYS = {
    "aws": ("buckets", "bucket"),
    "gcp": ("buckets", "gcs_bucket"),
    "azure": ("storage_accounts", "storage_account"),
}
#: Provider -> where the policy lists its scopes.
SCOPE_LINES = {
    "aws": "[cloud.aws.accounts]",
    "gcp": "[cloud.gcp] projects",
    "azure": "[cloud.azure] subscriptions",
}
_KEY_VAULT_TYPE = "/providers/microsoft.keyvault/vaults/"
_STORAGE_TYPE = "/providers/microsoft.storage/storageaccounts/"


#: The committed policy, under the checkout root (vetted-ops `policy_source.DEFAULT_RELATIVE_PATH`).
DEFAULT_RELATIVE_PATH = Path(".apache-magpie-overrides/tools/vetted-ops/config.toml")
#: The policy in a personal layer (vetted-ops `policy_source.PERSONAL_RELATIVE_PATH`).
PERSONAL_RELATIVE_PATH = Path("tools/vetted-ops/config.toml")


class PolicyError(Exception):
    """The policy file cannot be read, or is not TOML."""


def _protected(layer: Path) -> bool:
    # Mirrors vetted-ops `policy_source.protected`: only a personal layer the
    # sandbox's deny globs cover holds a policy vetted-ops reads.
    if layer.name == layers.LOCAL_DIR:
        return True
    return layer.name == layers.GIT_HOME_NAME and (
        ".git" in layer.parent.parts or layer.parent.name == ".svn"
    )


def candidates(base: Path) -> list[Path]:
    """Where vetted-ops looks for the policy from *base*, first match wins: committed, then personal.

    Mirrors vetted-ops `policy_source.candidates` with the personal layers of
    `repo_health_config.layers` (the same walk as `vetted_ops.layers`); this
    package cannot import vetted-ops, so keep the two in step.
    """
    return [
        base / DEFAULT_RELATIVE_PATH,
        *(layer / PERSONAL_RELATIVE_PATH for layer in layers.personal_layers(base) if _protected(layer)),
    ]


def resolve(named: Path, base: Path | None = None) -> Path | None:
    """The policy file to read: *named* when it exists, else the first of :func:`candidates` that does.

    *base* is the directory vetted-ops discovers from, the working directory by
    default. None when there is no policy anywhere. A symlink at the committed
    path is refused, as vetted-ops refuses it; a symlinked personal one is skipped.
    """
    if named.exists() or named.is_symlink():
        return named
    found = candidates((base or Path.cwd()).resolve())
    committed, personal = found[0], found[1:]
    if committed.is_symlink():
        raise PolicyError(f"refusing the vetted-ops policy at {committed}: it is a symlink")
    if committed.is_file():
        return committed
    for candidate in personal:
        if candidate.is_file() and not candidate.is_symlink():
            return candidate
    return None


def _names(table: Mapping[str, Any], key: str) -> frozenset[str]:
    # Anything but a list of strings lists nothing, so it can only refuse more.
    value = table.get(key)
    if not isinstance(value, list):
        return frozenset()
    return frozenset(item for item in value if isinstance(item, str))


@dataclass(frozen=True)
class ReadPolicy:
    """One provider's part of the policy: the granted operations, scopes, storage targets and Key Vaults."""

    provider: str
    #: Whether the policy has a ``[cloud.<provider>]`` table at all.
    configured: bool
    granted: frozenset[str]
    scopes: frozenset[str]
    storage: frozenset[str]
    #: Lower-cased, as vetted-ops compares them.
    key_vaults: frozenset[str]

    def refusal(self, op: str, params: Mapping[str, str], scope: str) -> str | None:
        """Why the policy refuses *op* with *params* in *scope*, naming the policy line, or None."""
        if op not in self.granted:
            return f"{op}: not granted to {CALLER} in [callers]"
        if not self.configured:
            return f"{op}: the policy has no [cloud.{self.provider}] table"
        if scope not in self.scopes:
            return f"{op} {scope}: not listed in {SCOPE_LINES[self.provider]}"
        key, param = STORAGE_KEYS[self.provider]
        targets = [params[param]] if param in params else []
        resource = params.get("resource")
        if resource is not None:
            lowered = resource.lower()
            if _KEY_VAULT_TYPE in lowered:
                if lowered not in self.key_vaults:
                    return f"{op} {resource}: not listed in [cloud.azure] key_vaults"
            elif _STORAGE_TYPE in lowered:
                account = lowered.split(_STORAGE_TYPE, 1)[1].split("/", 1)[0]
                targets.append(account)
        for target in targets:
            if target not in self.storage:
                return f"{op} {target}: not listed in [cloud.{self.provider}] {key}"
        return None

    def ungranted(self, operations: frozenset[str]) -> list[str]:
        """The operations of *operations* the audit's caller is not granted, sorted."""
        return sorted(operations - self.granted)


def load(path: Path, provider: str) -> ReadPolicy:
    """*provider*'s part of the vetted-ops policy at *path*; raises :class:`PolicyError` when it cannot be read."""
    try:
        raw = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise PolicyError(f"--vetted-ops-policy {path}: cannot be read: {exc}") from None
    callers = raw.get("callers")
    granted = _names(callers, CALLER) if isinstance(callers, Mapping) else frozenset()
    cloud = raw.get("cloud")
    table = cloud.get(provider) if isinstance(cloud, Mapping) else None
    if not isinstance(table, Mapping):
        return ReadPolicy(provider, False, granted, frozenset(), frozenset(), frozenset())
    if provider == "aws":
        accounts = table.get("accounts")
        scopes = frozenset(accounts) if isinstance(accounts, Mapping) else frozenset()
    else:
        scopes = _names(table, "projects" if provider == "gcp" else "subscriptions")
    vaults = (
        frozenset(vault.lower() for vault in _names(table, "key_vaults"))
        if provider == "azure"
        else frozenset()
    )
    return ReadPolicy(provider, True, granted, scopes, _names(table, STORAGE_KEYS[provider][0]), vaults)
