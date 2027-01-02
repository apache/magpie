# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
"""Rules bundle manifest schema, validator, and tightening/loosening diff classifier.

This module is the pure-Python foundation for pulling sandbox, egress, and
agent-guard rule updates without a Magpie release (#3121). Signature
verification against a pinned key, ``org -> project -> personal`` source
layering, and opt-in daily polling build on top of these types in follow-up
changes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

SCHEMA_VERSION = 1

_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?$")

_REQUIRED_KEYS = frozenset(
    {
        "schema_version",
        "bundle_version",
        "min_magpie_version",
        "source",
        "deny_paths",
        "egress_allow_hosts",
        "guard_rules",
    }
)
_OPTIONAL_KEYS = frozenset({"allow_paths", "excluded_commands", "signature"})
_ALLOWED_KEYS = _REQUIRED_KEYS | _OPTIONAL_KEYS


class BundleError(ValueError):
    """Raised when a rules bundle manifest is malformed or invalid."""


@dataclass(frozen=True)
class RulesBundle:
    """Validated, versioned sandbox/egress/agent-guard rules bundle manifest."""

    schema_version: int
    bundle_version: str
    min_magpie_version: str
    source: str
    deny_paths: tuple[str, ...]
    egress_allow_hosts: tuple[str, ...]
    guard_rules: tuple[str, ...]
    allow_paths: tuple[str, ...] = ()
    excluded_commands: tuple[str, ...] = ()
    signature: str | None = None


@dataclass(frozen=True)
class BundleDiff:
    """Asymmetric diff between an installed bundle and a candidate bundle.

    Tightening changes may be pre-approved per source by higher layers.
    Loosening changes must always be shown as a diff and explicitly confirmed.
    """

    deny_paths_added: tuple[str, ...] = ()
    deny_paths_removed: tuple[str, ...] = ()
    guard_rules_added: tuple[str, ...] = ()
    guard_rules_removed: tuple[str, ...] = ()
    egress_allow_hosts_added: tuple[str, ...] = ()
    egress_allow_hosts_removed: tuple[str, ...] = ()
    allow_paths_added: tuple[str, ...] = ()
    allow_paths_removed: tuple[str, ...] = ()
    excluded_commands_added: tuple[str, ...] = ()
    excluded_commands_removed: tuple[str, ...] = ()

    @property
    def has_tightening(self) -> bool:
        """True when the candidate tightens at least one rule."""
        return bool(
            self.deny_paths_added
            or self.guard_rules_added
            or self.egress_allow_hosts_removed
            or self.allow_paths_removed
            or self.excluded_commands_removed
        )

    @property
    def has_loosening(self) -> bool:
        """True when the candidate loosens at least one rule."""
        return bool(
            self.deny_paths_removed
            or self.guard_rules_removed
            or self.egress_allow_hosts_added
            or self.allow_paths_added
            or self.excluded_commands_added
        )

    @property
    def is_empty(self) -> bool:
        """True when installed and candidate rules are identical."""
        return not (self.has_tightening or self.has_loosening)

    @property
    def requires_explicit_confirmation(self) -> bool:
        """True whenever any loosening change is present."""
        return self.has_loosening


def _reject_control_chars(value: str, key: str) -> None:
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise BundleError(f"{key} must not contain control characters")


def _require_non_empty_str(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise BundleError(f"{key} must be a non-empty string")
    _reject_control_chars(value, key)
    return value.strip()


def _require_version(data: dict[str, Any], key: str) -> str:
    value = _require_non_empty_str(data, key)
    if not _VERSION_RE.fullmatch(value):
        raise BundleError(
            f"{key} {value!r} is not a valid semver version (expected X.Y.Z)"
        )
    return value


def _require_str_list(
    data: dict[str, Any],
    key: str,
    *,
    required: bool,
    lowercase: bool = False,
) -> tuple[str, ...]:
    if key not in data:
        if required:
            raise BundleError(f"missing required field {key!r}")
        return ()
    value = data[key]
    if not isinstance(value, list):
        raise BundleError(f"{key} must be a list of non-empty strings")
    items: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise BundleError(f"{key} must contain only non-empty strings")
        _reject_control_chars(item, key)
        normalized = item.strip()
        if lowercase:
            normalized = normalized.lower()
        if normalized not in seen:
            seen.add(normalized)
            items.append(normalized)
    return tuple(sorted(items))


def parse_bundle(data: Any) -> RulesBundle:
    """Validate and parse a raw rules bundle manifest mapping."""
    if not isinstance(data, dict):
        raise BundleError("rules bundle manifest must be a mapping")
    unknown = sorted(set(data) - _ALLOWED_KEYS)
    if unknown:
        raise BundleError(f"unknown manifest field(s): {', '.join(unknown)}")
    missing = sorted(_REQUIRED_KEYS - set(data))
    if missing:
        raise BundleError(f"missing required field(s): {', '.join(missing)}")

    schema_version = data["schema_version"]
    if type(schema_version) is not int or schema_version != SCHEMA_VERSION:
        raise BundleError(
            f"schema_version must be {SCHEMA_VERSION}, got {schema_version!r}"
        )

    signature = data.get("signature")
    if signature is not None:
        if not isinstance(signature, str) or not signature.strip():
            raise BundleError("signature must be a non-empty string when provided")
        _reject_control_chars(signature, "signature")
        signature = signature.strip()

    return RulesBundle(
        schema_version=schema_version,
        bundle_version=_require_version(data, "bundle_version"),
        min_magpie_version=_require_version(data, "min_magpie_version"),
        source=_require_non_empty_str(data, "source"),
        deny_paths=_require_str_list(data, "deny_paths", required=True),
        egress_allow_hosts=_require_str_list(
            data, "egress_allow_hosts", required=True, lowercase=True
        ),
        guard_rules=_require_str_list(data, "guard_rules", required=True),
        allow_paths=_require_str_list(data, "allow_paths", required=False),
        excluded_commands=_require_str_list(data, "excluded_commands", required=False),
        signature=signature,
    )


def _set_diff(
    old: tuple[str, ...], new: tuple[str, ...]
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    old_set = set(old)
    new_set = set(new)
    return tuple(sorted(new_set - old_set)), tuple(sorted(old_set - new_set))


def diff_bundles(installed: RulesBundle, candidate: RulesBundle) -> BundleDiff:
    """Classify every rule change between ``installed`` and ``candidate``."""
    deny_added, deny_removed = _set_diff(installed.deny_paths, candidate.deny_paths)
    guards_added, guards_removed = _set_diff(
        installed.guard_rules, candidate.guard_rules
    )
    egress_added, egress_removed = _set_diff(
        installed.egress_allow_hosts, candidate.egress_allow_hosts
    )
    allow_added, allow_removed = _set_diff(installed.allow_paths, candidate.allow_paths)
    excluded_added, excluded_removed = _set_diff(
        installed.excluded_commands, candidate.excluded_commands
    )
    return BundleDiff(
        deny_paths_added=deny_added,
        deny_paths_removed=deny_removed,
        guard_rules_added=guards_added,
        guard_rules_removed=guards_removed,
        egress_allow_hosts_added=egress_added,
        egress_allow_hosts_removed=egress_removed,
        allow_paths_added=allow_added,
        allow_paths_removed=allow_removed,
        excluded_commands_added=excluded_added,
        excluded_commands_removed=excluded_removed,
    )
