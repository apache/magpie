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

"""Guarded loader for the recorded cloud conformance scenarios."""

from __future__ import annotations

import copy
import importlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

SCENARIO_DIR = Path(__file__).with_name("scenarios")
BASELINE = SCENARIO_DIR / "_baseline.json"


@dataclass(frozen=True)
class Scenario:
    name: str
    repo: str
    storage_targets: tuple[str, ...]
    snapshot: Any
    parameters: Any
    expected_results: dict[str, str]


def scenario_names() -> tuple[str, ...]:
    """Discover names without parsing fixtures, so missing fixtures fail in a test, not collection."""
    if not SCENARIO_DIR.is_dir():
        return ()
    return tuple(path.stem for path in sorted(SCENARIO_DIR.glob("*.json")) if not path.name.startswith("_"))


def _read(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError(f"{path} must contain a JSON object")
    return data


def _set_path(document: dict[str, Any], dotted: str, value: Any) -> None:
    current: Any = document
    parts = dotted.split(".")
    for part in parts[:-1]:
        current = current[int(part)] if isinstance(current, list) else current[part]
    final = parts[-1]
    if isinstance(current, list):
        current[int(final)] = value
    else:
        current[final] = value


def _unknown(value: Any, contract: Any) -> Any:
    if isinstance(value, dict) and set(value) == {"unknown"}:
        return contract.Unknown(str(value["unknown"]))
    return value


def _timestamp(value: Any, contract: Any) -> Any:
    value = _unknown(value, contract)
    if isinstance(value, str):
        return datetime.fromisoformat(value)
    return value


def _credential_last_used(value: Any, contract: Any) -> Any:
    if isinstance(value, dict) and value == {"never_used": True}:
        return contract.NEVER_USED
    return _timestamp(value, contract)


def _identity(data: dict[str, Any], contract: Any) -> Any:
    return contract.CiIdentity(**{key: _unknown(value, contract) for key, value in data.items()})


def _grant(data: dict[str, Any], contract: Any) -> Any:
    return contract.Grant(
        action_or_role=_unknown(data["action_or_role"], contract),
        resources=_sequence(data["resources"], contract),
        effect=_unknown(data["effect"], contract),
    )


def _sequence(value: Any, contract: Any) -> Any:
    value = _unknown(value, contract)
    return value if isinstance(value, contract.Unknown) else tuple(value)


def _optional_mapping(data: dict[str, Any], key: str, contract: Any) -> Any:
    if key not in data:
        return None
    return {name: _unknown(value, contract) for name, value in data[key].items()}


def _trust(data: Any, contract: Any) -> Any:
    data = _unknown(data, contract)
    if isinstance(data, contract.Unknown):
        return data
    return contract.Trust(
        issuer=_unknown(data["issuer"], contract),
        audiences=_sequence(data["audiences"], contract),
        subjects=_sequence(data["subjects"], contract),
        environment_pinned=_unknown(data["environment_pinned"], contract),
        repository_id_pinned=_unknown(data["repository_id_pinned"], contract),
        owner_id_pinned=_unknown(data["owner_id_pinned"], contract),
        other_conditions=_sequence(data["other_conditions"], contract),
    )


def _credentials(data: Any, contract: Any) -> Any:
    data = _unknown(data, contract)
    if isinstance(data, contract.Unknown):
        return data
    return tuple(
        contract.StaticCredential(
            kind=_unknown(item["kind"], contract),
            id=_unknown(item["id"], contract),
            created=_timestamp(item["created"], contract),
            last_used=_credential_last_used(item["last_used"], contract),
        )
        for item in data
    )


def _permissions(data: Any, contract: Any) -> Any:
    data = _unknown(data, contract)
    if isinstance(data, contract.Unknown):
        return data
    grants = _unknown(data["grants"], contract)
    denies = _unknown(data["denies"], contract)
    return contract.Permissions(
        grants=grants
        if isinstance(grants, contract.Unknown)
        else tuple(_grant(item, contract) for item in grants),
        denies=denies
        if isinstance(denies, contract.Unknown)
        else tuple(_grant(item, contract) for item in denies),
        wildcard_write=_unknown(data["wildcard_write"], contract),
    )


def _session(data: Any, contract: Any) -> Any:
    data = _unknown(data, contract)
    if isinstance(data, contract.Unknown):
        return data
    return contract.SessionLimit(
        max_seconds=_unknown(data["max_seconds"], contract), source=_unknown(data["source"], contract)
    )


def _protection(data: Any, contract: Any) -> Any:
    data = _unknown(data, contract)
    if isinstance(data, contract.Unknown):
        return data
    return contract.StorageProtection(**{key: _unknown(value, contract) for key, value in data.items()})


def _audit_logging(data: Any, contract: Any) -> Any:
    data = _unknown(data, contract)
    if data == "no cloud":
        return contract.NO_CLOUD
    if isinstance(data, contract.Unknown):
        return data
    values = {key: _unknown(value, contract) for key, value in data.items()}
    if isinstance(values.get("ci_disabling_permissions"), list):
        values["ci_disabling_permissions"] = tuple(values["ci_disabling_permissions"])
    if values.get("retention_days") == "unbounded":
        values["retention_days"] = contract.UNBOUNDED
    return contract.AuditLogging(**values)


def _apply_provider_overlay(document: dict[str, Any], overlay: Mapping[str, Any] | None) -> None:
    """Restate records and parameters for one provider; an expected result may only become UNKNOWN.

    A provider overlay restates the scenario in that provider's terms (identity
    fields, role names, storage targets, the workflow facts keyed by them).
    It can never make a measure pass: ``set`` may not touch ``expected_results``,
    and ``unknown`` turns a named measure into UNKNOWN with the reason the
    provider's reads cannot decide it.
    """
    if not overlay:
        return
    unexpected = set(overlay) - {"set", "unknown"}
    if unexpected:
        raise ValueError(f"provider overlay keys must be 'set' and 'unknown', got {sorted(unexpected)}")
    for path, value in overlay.get("set", {}).items():
        if path.split(".")[0] in {"expected_results", "name"}:
            raise ValueError(f"a provider overlay may not set {path}")
        _set_path(document, path, value)
    for measure, reason in overlay.get("unknown", {}).items():
        if measure not in document["expected_results"]:
            raise ValueError(f"provider overlay names unknown measure {measure}")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError(f"provider overlay must give the reason {measure} is UNKNOWN")
        document["expected_results"][measure] = "UNKNOWN"


def load_scenario(
    name: str,
    provider_baseline: Mapping[str, Any] | None = None,
    provider_scenario: Mapping[str, Any] | None = None,
) -> Scenario:
    """Load one baseline-plus-overrides fixture into normalized contract records.

    An adapter whose provider cannot state the shared records verbatim passes
    ``provider_baseline``, applied to the baseline before the scenario's own
    overrides, and ``provider_scenario``, applied after them;
    :func:`_apply_provider_overlay` limits what they may change.
    """
    contract = importlib.import_module("repo_hardening.cloud.contract")
    document = copy.deepcopy(_read(BASELINE))
    _apply_provider_overlay(document, provider_baseline)
    override = _read(SCENARIO_DIR / f"{name}.json")
    for path, value in override.get("set", {}).items():
        _set_path(document, path, value)
    _apply_provider_overlay(document, provider_scenario)
    document["name"] = override.get("name", name)

    identities = tuple(
        contract.IdentityRecords(
            identity=_identity(item["identity"], contract),
            trust=_trust(item["trust"], contract),
            static_credentials=_credentials(item["static_credentials"], contract),
            permissions=_permissions(item["permissions"], contract),
            session_limit=_session(item["session_limit"], contract),
            last_used=_timestamp(item["last_used"], contract),
        )
        for item in document["records"]["identities"]
    )
    storage = tuple(
        contract.StorageRecords(item["target"], _protection(item["protection"], contract))
        for item in document["records"]["storage"]
    )
    raw_parameters = document["parameters"]
    parameters = contract.EvaluationParameters(
        purpose_by_identity={
            key: _unknown(value, contract) for key, value in raw_parameters["purpose_by_identity"].items()
        },
        supports_denies={
            key: _unknown(value, contract) for key, value in raw_parameters["supports_denies"].items()
        },
        unneeded_actions={
            key: _sequence(value, contract) for key, value in raw_parameters["unneeded_actions"].items()
        },
        longest_job_seconds={
            key: _unknown(value, contract) for key, value in raw_parameters["longest_job_seconds"].items()
        },
        applied_before_workflow={
            key: _unknown(value, contract) for key, value in raw_parameters["applied_before_workflow"].items()
        },
        provider_minimum_session_seconds={
            key: int(value) for key, value in raw_parameters["provider_minimum_session_seconds"].items()
        },
        referenced_by_workflows={
            key: _unknown(value, contract) for key, value in raw_parameters["referenced_by_workflows"].items()
        },
        unused_before=_timestamp(raw_parameters["unused_before"], contract),
        expected_subjects={
            key: _sequence(value, contract) for key, value in raw_parameters["expected_subjects"].items()
        },
        expected_repository_ids=_optional_mapping(raw_parameters, "expected_repository_ids", contract),
        expected_owner_ids=_optional_mapping(raw_parameters, "expected_owner_ids", contract),
    )
    return Scenario(
        name=document["name"],
        repo=document["repo"],
        storage_targets=tuple(document["storage_targets"]),
        snapshot=contract.CloudSnapshot(
            document["repo"],
            identities,
            storage,
            _audit_logging(document["records"]["audit_logging"], contract),
            tuple(document["storage_targets"]),
        ),
        parameters=parameters,
        expected_results=dict(document["expected_results"]),
    )
