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

"""Cloud logins found in the GitHub Actions workflows.

The audit reads them to show evidence when it asks whether CI uses a cloud,
to report a configuration that contradicts them, and to fill the
:class:`~repo_hardening.cloud.contract.EvaluationParameters` the cloud
evaluator cannot discover.  Read-only.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from repo_hardening.cloud.contract import CiIdentity, EvaluationParameters, Unknown
from repo_hardening.project_type import CLOUD_ACTIONS
from repo_hardening.repo_files import (
    Repo,
    action_name,
    all_steps,
    load_actions,
    load_workflows,
    step_line,
    uses_of,
    with_of,
)

#: The provider each login action stands for.
PROVIDERS = {
    "aws-actions/configure-aws-credentials": "aws",
    "google-github-actions/auth": "gcp",
    "azure/login": "azure",
}

#: GitHub's default job timeout, in minutes, when a job sets none.
DEFAULT_TIMEOUT_MINUTES = 360


@dataclass(frozen=True)
class CloudLogin:
    """One workflow step that logs in to a cloud account."""

    provider: str
    where: str
    identity: str | None
    environment: str | None
    timeout_minutes: int | None
    #: Why the job timeout cannot be read (an expression, or no job), else ``None``.
    timeout_unknown: str | None = None
    #: The login action's other inputs the guided setup copies (:data:`SUGGEST_INPUTS`): the
    #: literal text, or ``None`` for an expression, an empty value or an absent input.
    inputs: Mapping[str, str | None] = field(default_factory=dict, compare=False, hash=False)


#: The inputs of each login action the guided setup copies, by provider.
SUGGEST_INPUTS = {
    "aws": ("role-to-assume", "aws-region"),
    "gcp": ("workload_identity_provider", "service_account"),
    "azure": ("client-id", "tenant-id", "subscription-id"),
}


def _text(value: Any) -> str | None:
    """A non-empty string that is not an expression, else ``None``."""
    if isinstance(value, str) and value.strip() and "${{" not in value:
        return value.strip()
    return None


def _identity(provider: str, inputs: Any) -> str | None:
    if provider == "aws":
        return _text(inputs.get("role-to-assume"))
    if provider == "gcp":
        return _text(inputs.get("service_account")) or _text(inputs.get("workload_identity_provider"))
    return _text(inputs.get("client-id"))


def _environment(job: Any) -> str | None:
    if job is None:
        return None
    value = job.get("environment")
    if isinstance(value, dict):
        value = value.get("name")
    return _text(value)


def _timeout(job: Any) -> tuple[int | None, str | None]:
    """The job timeout in minutes, and why it is unknown when it cannot be read."""
    if job is None:
        return None, "a login in a composite action has no job timeout of its own"
    value = job.get("timeout-minutes")
    if value is None:
        return None, None
    if isinstance(value, int) and not isinstance(value, bool):
        return value, None
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip()), None
    return None, "a login's job sets timeout-minutes with an expression"


def cloud_logins(repo: Repo) -> list[CloudLogin]:
    """Every cloud login step, whether or not it is conditional."""
    logins: list[CloudLogin] = []
    for workflow, _job_id, job, step in all_steps(load_workflows(repo) + load_actions(repo)):
        name = action_name(uses_of(step))
        if name not in CLOUD_ACTIONS:
            continue
        provider = PROVIDERS.get(name)
        if provider is None:
            continue
        timeout, timeout_unknown = _timeout(job)
        logins.append(
            CloudLogin(
                provider=provider,
                where=workflow.where(step_line(step)),
                identity=_identity(provider, with_of(step)),
                environment=_environment(job),
                timeout_minutes=timeout,
                timeout_unknown=timeout_unknown,
                inputs={key: _text(with_of(step).get(key)) for key in SUGGEST_INPUTS[provider]},
            )
        )
    return logins


def contradiction(state: str, providers: Sequence[str], logins: Sequence[CloudLogin]) -> list[str]:
    """Where the workflows contradict the recorded cloud configuration."""
    if state == "none":
        return [
            f"the configuration says no cloud, but {login.where} logs in to {login.provider}"
            for login in logins
        ]
    if state == "providers":
        return [
            f"{login.where} logs in to {login.provider}, which the configuration does not list"
            for login in logins
            if login.provider not in providers
        ]
    return []


def _names(login: CloudLogin, identity: CiIdentity) -> bool:
    if (
        login.identity is None
        or isinstance(identity.provider, Unknown)
        or login.provider != identity.provider
    ):
        return False
    return login.identity in (identity.id, identity.display_name)


def evaluation_parameters(
    logins: Sequence[CloudLogin], identities: Sequence[CiIdentity], repo: str
) -> EvaluationParameters:
    """The workflow facts for each identity, keyed by the identity ID the adapter reports."""
    referenced: dict[str, bool | Unknown] = {}
    subjects: dict[str, tuple[str, ...] | Unknown] = {}
    longest: dict[str, int | Unknown] = {}
    for identity in identities:
        identity_id = identity.id
        if isinstance(identity_id, Unknown) or not identity_id:
            continue
        named = [login for login in logins if _names(login, identity)]
        provider = identity.provider
        # A login naming its identity with an expression might be this identity.
        ambiguous = [
            login
            for login in logins
            if login.identity is None and (isinstance(provider, Unknown) or login.provider == provider)
        ]
        if ambiguous:
            label = "a login" if isinstance(provider, Unknown) else f"a {provider} login"
            why = Unknown(f"{label} names its identity with an expression")
            referenced[identity_id] = True if named else why
            subjects[identity_id] = why
            longest[identity_id] = why
            continue
        referenced[identity_id] = bool(named)
        if not named:
            continue
        if all(login.environment for login in named):
            environments = sorted({login.environment for login in named if login.environment})
            subjects[identity_id] = tuple(f"repo:{repo}:environment:{env}" for env in environments)
        else:
            subjects[identity_id] = Unknown("a login without an environment uses a branch or tag subject")
        unreadable = next((login.timeout_unknown for login in named if login.timeout_unknown), None)
        if unreadable:
            longest[identity_id] = Unknown(unreadable)
        else:
            longest[identity_id] = max(
                (login.timeout_minutes if login.timeout_minutes is not None else DEFAULT_TIMEOUT_MINUTES) * 60
                for login in named
            )
    return EvaluationParameters(
        longest_job_seconds=longest,
        referenced_by_workflows=referenced,
        expected_subjects=subjects,
    )
