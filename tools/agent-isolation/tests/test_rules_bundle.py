# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
"""Tests for the rules bundle manifest schema and diff classifier (#3121)."""

from __future__ import annotations

from typing import Any

import pytest
from agent_isolation.rules_bundle import (
    BundleError,
    RulesBundle,
    diff_bundles,
    parse_bundle,
)


def _valid(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "schema_version": 1,
        "bundle_version": "1.0.0",
        "min_magpie_version": "0.9.0",
        "source": "apache/magpie",
        "deny_paths": ["~/.ssh/**", "~/.aws/**"],
        "egress_allow_hosts": ["api.github.com"],
        "guard_rules": ["commit-trailer", "no-verify"],
    }
    data.update(overrides)
    return data


def test_parse_bundle_minimal_and_normalized() -> None:
    bundle = parse_bundle(
        _valid(
            deny_paths=["~/.ssh/**", "~/.aws/**", "~/.ssh/**"],
            guard_rules=["no-verify", "commit-trailer"],
        )
    )
    assert isinstance(bundle, RulesBundle)
    assert bundle.schema_version == 1
    assert bundle.deny_paths == ("~/.aws/**", "~/.ssh/**")
    assert bundle.guard_rules == ("commit-trailer", "no-verify")
    assert bundle.allow_paths == ()
    assert bundle.excluded_commands == ()
    assert bundle.signature is None


def test_parse_bundle_full() -> None:
    bundle = parse_bundle(
        _valid(
            bundle_version="1.2.3-rc1",
            allow_paths=["~/work/**"],
            excluded_commands=["git status"],
            signature="sig-abc123",
        )
    )
    assert bundle.bundle_version == "1.2.3-rc1"
    assert bundle.allow_paths == ("~/work/**",)
    assert bundle.excluded_commands == ("git status",)
    assert bundle.signature == "sig-abc123"


@pytest.mark.parametrize(
    ("raw", "match"),
    [
        ("not-a-dict", "must be a mapping"),
        (_valid(extra_field=1), "unknown manifest field"),
        (
            {k: v for k, v in _valid().items() if k != "guard_rules"},
            "missing required field",
        ),
        (_valid(schema_version=2), "schema_version must be 1"),
        (_valid(schema_version=True), "schema_version must be 1"),
        (_valid(bundle_version="1.0"), "not a valid semver version"),
        (_valid(min_magpie_version="latest"), "not a valid semver version"),
        (_valid(source="  "), "non-empty string"),
        (_valid(deny_paths="~/.ssh/**"), "must be a list"),
        (_valid(egress_allow_hosts=[""]), "only non-empty strings"),
        (_valid(guard_rules=[123]), "only non-empty strings"),
        (_valid(signature=""), "non-empty string when provided"),
        (_valid(source="apache/magpie\noverride"), "control characters"),
        (_valid(egress_allow_hosts=["api.github.com\n"]), "control characters"),
        (_valid(deny_paths=["~/.ssh/\x00bad"]), "control characters"),
        (_valid(signature="sig\r\nforged"), "control characters"),
    ],
)
def test_parse_bundle_rejects_invalid_manifests(raw: Any, match: str) -> None:
    with pytest.raises(BundleError, match=match):
        parse_bundle(raw)


def test_egress_allow_hosts_are_lowercased_and_deduplicated() -> None:
    installed = parse_bundle(
        _valid(egress_allow_hosts=["api.github.com", "API.GITHUB.COM"])
    )
    candidate = parse_bundle(
        _valid(bundle_version="1.0.1", egress_allow_hosts=["Api.GitHub.Com"])
    )
    assert installed.egress_allow_hosts == ("api.github.com",)
    assert diff_bundles(installed, candidate).is_empty


def test_diff_bundles_identical_is_empty() -> None:
    installed = parse_bundle(_valid())
    candidate = parse_bundle(_valid(bundle_version="1.0.1"))
    diff = diff_bundles(installed, candidate)
    assert diff.is_empty
    assert not diff.has_tightening
    assert not diff.has_loosening
    assert not diff.requires_explicit_confirmation


def test_diff_bundles_tightening_only() -> None:
    installed = parse_bundle(
        _valid(
            egress_allow_hosts=["api.github.com", "old.example.com"],
            allow_paths=["~/a/**", "~/b/**"],
            excluded_commands=["cmd1", "cmd2"],
        )
    )
    candidate = parse_bundle(
        _valid(
            bundle_version="1.1.0",
            deny_paths=["~/.ssh/**", "~/.aws/**", "~/.gnupg/**"],
            guard_rules=["commit-trailer", "no-verify", "empty-rebase"],
            egress_allow_hosts=["api.github.com"],
            allow_paths=["~/a/**"],
            excluded_commands=["cmd1"],
        )
    )
    diff = diff_bundles(installed, candidate)
    assert diff.has_tightening
    assert not diff.has_loosening
    assert not diff.requires_explicit_confirmation
    assert diff.deny_paths_added == ("~/.gnupg/**",)
    assert diff.guard_rules_added == ("empty-rebase",)
    assert diff.egress_allow_hosts_removed == ("old.example.com",)
    assert diff.allow_paths_removed == ("~/b/**",)
    assert diff.excluded_commands_removed == ("cmd2",)


def test_diff_bundles_loosening_only() -> None:
    installed = parse_bundle(_valid())
    candidate = parse_bundle(
        _valid(
            bundle_version="1.1.0",
            deny_paths=["~/.ssh/**"],
            guard_rules=["commit-trailer"],
            egress_allow_hosts=["api.github.com", "new.example.com"],
            allow_paths=["~/new/**"],
            excluded_commands=["new-cmd"],
        )
    )
    diff = diff_bundles(installed, candidate)
    assert not diff.has_tightening
    assert diff.has_loosening
    assert diff.requires_explicit_confirmation
    assert diff.deny_paths_removed == ("~/.aws/**",)
    assert diff.guard_rules_removed == ("no-verify",)
    assert diff.egress_allow_hosts_added == ("new.example.com",)
    assert diff.allow_paths_added == ("~/new/**",)
    assert diff.excluded_commands_added == ("new-cmd",)


def test_diff_bundles_mixed_requires_explicit_confirmation() -> None:
    installed = parse_bundle(_valid())
    candidate = parse_bundle(
        _valid(
            bundle_version="1.1.0",
            deny_paths=["~/.ssh/**", "~/.aws/**", "~/.gnupg/**"],
            egress_allow_hosts=["api.github.com", "new.example.com"],
        )
    )
    diff = diff_bundles(installed, candidate)
    assert diff.has_tightening
    assert diff.has_loosening
    assert diff.requires_explicit_confirmation
