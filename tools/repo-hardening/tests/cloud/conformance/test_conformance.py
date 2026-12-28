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

"""Run the shared scenarios against a normalized in-memory adapter."""

from __future__ import annotations

import importlib
from typing import Any

import pytest

from .harness import assert_adapter_conforms
from .scenario import SCENARIO_DIR, load_scenario, scenario_names


class FakeAdapter:
    """Small operation-level adapter over a scenario's recorded normalized records."""

    def __init__(self, scenario: Any) -> None:
        self.snapshot = scenario.snapshot
        self.identities = {state.identity.id: state for state in self.snapshot.identities}
        self.storage = {state.target: state.protection for state in self.snapshot.storage}

    def discover_ci_identities(self, repo: str) -> tuple[Any, ...]:
        assert repo == "acme/widget"
        return tuple(state.identity for state in self.snapshot.identities)

    def undiscovered_identities(self) -> tuple[str, ...]:
        return tuple(self.snapshot.undiscovered_identities)

    def get_trust(self, identity: Any) -> Any:
        return self.identities[identity.id].trust

    def get_static_credentials(self, identity: Any) -> Any:
        return self.identities[identity.id].static_credentials

    def get_permissions(self, identity: Any) -> Any:
        return self.identities[identity.id].permissions

    def get_session_limit(self, identity: Any) -> Any:
        return self.identities[identity.id].session_limit

    def get_storage_protection(self, target: str) -> Any:
        return self.storage[target]

    def last_used(self, identity: Any) -> Any:
        return self.identities[identity.id].last_used

    def get_audit_logging(self, publishing_targets: Any) -> Any:
        assert tuple(publishing_targets) == tuple(self.storage)
        return self.snapshot.audit_logging


def test_cloud_contract_module_imports() -> None:
    """On the base revision this is a clean failure: repo_hardening.cloud does not exist."""
    _ = importlib.import_module("repo_hardening.cloud.contract")


def test_scenario_directory_exists_and_has_recorded_scenarios() -> None:
    assert SCENARIO_DIR.is_dir()
    assert scenario_names()


@pytest.mark.parametrize("scenario_name", scenario_names())
def test_fake_adapter_passes_shared_scenario(scenario_name: str) -> None:
    scenario = load_scenario(scenario_name)
    assert_adapter_conforms(FakeAdapter, scenario)


def test_recorded_suite_has_the_eight_named_scenarios_and_permission_error() -> None:
    assert set(scenario_names()) == {
        "pinned_trust",
        "unpinned_trust",
        "static_key",
        "wildcard_write",
        "versioning_off",
        "ci_can_delete_versions",
        "session_too_short",
        "unused_identity",
        "permission_error",
    }
