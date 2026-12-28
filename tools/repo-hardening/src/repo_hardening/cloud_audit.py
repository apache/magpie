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

"""Plan the cloud reads of a hardening audit in rounds, then evaluate them.

Python cannot run a cloud CLI in the audit's sandbox, so the cloud step is a
loop the skill drives, once per configured provider and scope (an AWS account,
a Google Cloud project, an Azure subscription):

1. ``repo-hardening-cloud plan --provider <p> --scope <id> ... --out <plan.json>``
   replays every saved round of that provider and scope into the adapter. Each
   read no round holds is written to the plan, in the schema
   ``vetted-op-cloud batch`` reads. It prints
   ``{"complete", "round", "save", "reads"}`` and exits ``0`` when nothing is
   missing, ``10`` when the plan needs running, and ``11`` (``"converged":
   false``) when the loop must stop with reads still missing: after
   :data:`MAX_ROUNDS` rounds, or when the newest round answered none of the
   reads the plan before it asked for.
2. The skill runs ``vetted-op-cloud --scope <id> batch <plan.json> --save <save>``,
   which writes ``<workspace>/saved/cloud-<p>-<id>-r<n>.json``, and plans again.
3. ``repo-hardening-cloud evaluate ...`` replays every provider and scope once
   more, evaluates H-CL-01..08 and H-CL-13..15, merges a measure's rows across
   scopes worst first (any GAP, else any UNKNOWN, else PASS), and writes a
   result file with ``source: cloud`` for ``repo-hardening-report``. A read
   still missing is UNKNOWN reading ``not read: <op>``. When nobody has said
   whether CI uses a cloud it writes nothing and exits ``12`` with
   ``{"needs": "cloud-answer"}``: the skill asks first. A workflow login that
   contradicts the configuration is printed under ``notes``; under ``cloud:
   none`` it also makes every cloud row UNKNOWN, while a login to a provider
   the configuration does not list leaves the configured providers' rows alone.

``repo-hardening-cloud suggest --provider <p> --config <file> --project-root <dir>`` is the
guided setup's helper: from the workflow logins it prints
``{"config_block", "policy_table", "grant", "missing"}``, the provider's block for
``repo-health-config.md``, the vetted-ops policy's ``[cloud.<p>]`` table (TOML, a value
the workflows cannot show marked by a comment), the catalogue reads to grant, and the
keys the maintainer must supply. Read-only.

:func:`main` is the ``repo-hardening-cloud`` command.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from repo_hardening import results
from repo_hardening.cloud import aws, azure, gcp
from repo_hardening.cloud.aws import AwsAdapter
from repo_hardening.cloud.azure import AzureAdapter, AzureIdentitySpec
from repo_hardening.cloud.contract import (
    DECIDABLE_MEASURES,
    CloudAdapter,
    CloudSnapshot,
    Unknown,
    collect_snapshot,
    evaluate_cloud,
)
from repo_hardening.cloud.gcp import GcpAdapter
from repo_hardening.cloud.read_policy import CALLER, PolicyError, ReadPolicy
from repo_hardening.cloud.read_policy import load as load_read_policy
from repo_hardening.cloud.read_policy import resolve as resolve_read_policy
from repo_hardening.cloud.replay import ReplayRunner, SavedReads
from repo_hardening.cloud_workflows import CloudLogin, cloud_logins, contradiction, evaluation_parameters
from repo_hardening.repo_files import Repo

SOURCE = "cloud"
#: Rounds of reads after which a plan that still misses reads stops. Five reach the policies of
#: the AWS CI roles, and each role reached from there takes three (the list, the policy, its
#: version): the limit covers a role CI may assume and a further one that role may use.
MAX_ROUNDS = 11
#: The most reads one plan holds (``vetted-op-cloud batch`` refuses a larger one).
MAX_PLAN_READS = 500
#: The plan format ``vetted-op-cloud batch`` reads.
PLAN_VERSION = 1

#: How far ahead of this machine's clock ``--not-before`` may be (a clock read a moment apart).
NOT_BEFORE_SLACK = timedelta(minutes=5)

#: Exit code when the plan holds reads the skill must run.
EXIT_READS_NEEDED = 10
#: Exit code when the loop stops with reads still missing.
EXIT_NOT_CONVERGED = 11
#: Exit code when nobody has said whether CI uses a cloud.
EXIT_NEEDS_ANSWER = 12

PROVIDERS = ("aws", "gcp", "azure")
#: The configuration key listing each provider's scopes.
SCOPE_KEYS = {"aws": "accounts", "gcp": "projects", "azure": "subscriptions"}

_SEVERITY = {"PASS": 0, "UNKNOWN": 1, "GAP": 2}
#: A scope ``vetted-op-cloud batch`` accepts in a plan (its ``_SCOPE_ID``).
SCOPE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,63}")

type _Read = tuple[str, dict[str, str]]


class CloudAuditError(Exception):
    """An input is missing or not of the documented shape."""


# Rounds
# --------------------------------------------------------------------------


def _round_pattern(provider: str, scope: str) -> re.Pattern[str]:
    return re.compile(rf"cloud-{re.escape(provider)}-{re.escape(scope)}-r([1-9][0-9]*)\.json")


def round_files(saved_dir: Path, provider: str, scope: str, not_before: datetime | None = None) -> list[Path]:
    """The saved rounds ``cloud-<provider>-<scope>-r<n>.json`` in *saved_dir*, sorted by ``n``.

    Links and anything but a regular file are left out, and so, with
    *not_before*, is a round last written before it: a round of an earlier
    audit run.
    """
    if not saved_dir.is_dir():
        return []
    pattern = _round_pattern(provider, scope)
    cutoff = not_before.timestamp() if not_before is not None else None
    found: list[tuple[int, Path]] = []
    for path in saved_dir.iterdir():
        match = pattern.fullmatch(path.name)
        if match is None or path.is_symlink() or not path.is_file():
            continue
        if cutoff is not None and path.stat().st_mtime < cutoff:
            continue
        found.append((int(match.group(1)), path))
    return [path for _, path in sorted(found)]


def not_before_time(value: str | None) -> datetime | None:
    """``--not-before``: an ISO 8601 time with a UTC offset or ``Z``, or None when not given."""
    if value is None:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        parsed = None
    if parsed is None or parsed.tzinfo is None:
        raise CloudAuditError(
            f"--not-before {value!r} is not an ISO 8601 time with a UTC offset (such as 2026-12-24T10:00:00Z)"
        )
    # A start in the future (a wrong offset, say) would ignore every round this run saves,
    # and `plan` would ask for round 1 again and again.
    if parsed > datetime.now(UTC) + NOT_BEFORE_SLACK:
        raise CloudAuditError(f"--not-before {value!r} is in the future; pass the audit run's start time")
    return parsed


def _round_number(path: Path, provider: str, scope: str) -> int:
    match = _round_pattern(provider, scope).fullmatch(path.name)
    if match is None:  # pragma: no cover - round_files only returns matching names
        raise ValueError(f"{path.name} is not a round file")
    return int(match.group(1))


def save_name(provider: str, scope: str, round_number: int) -> str:
    """The name the batch of round *round_number* saves under."""
    return f"cloud-{provider}-{scope}-r{round_number}.json"


# Configuration
# --------------------------------------------------------------------------


def _cloud(config: Mapping[str, Any]) -> Mapping[str, Any]:
    cloud = config.get("cloud")
    return cloud if isinstance(cloud, Mapping) else {}


def _block(config: Mapping[str, Any], provider: str) -> Mapping[str, Any] | None:
    block = _cloud(config).get(provider)
    return block if isinstance(block, Mapping) else None


def _strings(value: object) -> tuple[str, ...]:
    if not isinstance(value, list | tuple):
        return ()
    return tuple(item.strip() for item in value if isinstance(item, str) and item.strip())


def configured_providers(config: Mapping[str, Any]) -> list[str]:
    """The providers the configuration has a block for, in :data:`PROVIDERS` order."""
    return [provider for provider in PROVIDERS if _block(config, provider) is not None]


def scopes(config: Mapping[str, Any], provider: str) -> tuple[str, ...]:
    """The accounts, projects or subscriptions configured for *provider*."""
    block = _block(config, provider)
    return _strings(block.get(SCOPE_KEYS[provider])) if block is not None else ()


def _azure_identities(
    block: Mapping[str, Any], scope: str
) -> tuple[AzureIdentitySpec | Mapping[str, str], ...]:
    """The configured identities: a plain string names an Entra app registration by its client ID.

    A mapping entry (`client_id` / `name`) goes to the adapter as it is: the
    adapter resolves it with a catalogue read, so the plan asks for that read.
    """
    raw = block.get("identities")
    found: list[AzureIdentitySpec | Mapping[str, str]] = []
    for item in raw if isinstance(raw, list | tuple) else ():
        if isinstance(item, str) and item.strip():
            found.append(
                AzureIdentitySpec(id=item.strip(), display_name=item.strip(), scope=f"/subscriptions/{scope}")
            )
        elif isinstance(item, Mapping):
            found.append({str(key): str(value) for key, value in item.items()})
    return tuple(found)


def _storage_targets(provider: str, block: Mapping[str, Any]) -> tuple[str, ...]:
    """The configured storage targets; an Azure URL is the storage account's name, which the reads take."""
    targets = _strings(block.get("storage"))
    if provider != "azure":
        return targets
    # A target that is no blob URL stays as it is: the adapter reports it Unknown before any read.
    accounts = (account if isinstance(account := azure.storage_account_of(t), str) else t for t in targets)
    return tuple(dict.fromkeys(accounts))


def build_adapter(provider: str, scope: str, config: Mapping[str, Any], runner: ReplayRunner) -> CloudAdapter:
    """The provider's adapter for one scope, answering from *runner*'s saved reads."""
    block = _block(config, provider) or {}
    if provider == "aws":
        users = block.get("iam_users")
        iam_users = (
            {str(identity): _strings(names) for identity, names in users.items()}
            if isinstance(users, Mapping)
            else {}
        )
        return AwsAdapter(
            runner,
            iam_users_by_identity=iam_users,
            account_id=scope,
            ci_identities=_strings(block.get("identities")),
            audited_accounts=scopes(config, provider),
        )
    if provider == "gcp":
        return GcpAdapter(
            scope,
            runner=runner,
            storage_targets=_strings(block.get("storage")),
            ci_identities=_strings(block.get("identities")),
            audited_projects=scopes(config, provider),
        )
    if provider == "azure":
        return AzureAdapter(
            scope=scope,
            runner=runner.azure(),
            key_vaults=_strings(block.get("key_vaults")),
            identities=_azure_identities(block, scope),
        )
    raise ValueError(f"no adapter for cloud provider {provider!r}")


def _replay(
    provider: str,
    scope: str,
    config: Mapping[str, Any],
    paths: Sequence[Path],
    repo: str,
    policy: ReadPolicy | None = None,
    *,
    converged: bool = True,
) -> tuple[CloudSnapshot, ReplayRunner]:
    """The snapshot of one scope over the saved rounds *paths*, and the runner that recorded what is missing.

    With *policy*, a read the vetted-ops policy refuses is Unknown naming the
    policy line and is never missing; ``converged=False`` makes a read still
    missing say that the plan loop stopped without it.
    """
    runner = ReplayRunner(
        SavedReads.load(paths, provider, scope), provider, policy=policy, converged=converged
    )
    adapter = build_adapter(provider, scope, config, runner)
    storage = _storage_targets(provider, _block(config, provider) or {})
    return collect_snapshot(adapter, repo, storage), runner


def _policy(args: argparse.Namespace, provider: str) -> tuple[ReadPolicy | None, list[str]]:
    """*provider*'s part of --vetted-ops-policy, or None without the flag, and its warnings.

    A named file that does not exist is looked for where vetted-ops looks
    (:func:`~repo_hardening.cloud.read_policy.resolve`: committed, then
    personal layer); with no policy anywhere, the reads are not filtered and
    a warning says so. A file that exists but cannot be read or parsed is an error.
    """
    if args.vetted_ops_policy is None:
        return None, []
    try:
        path = resolve_read_policy(args.vetted_ops_policy)
        if path is None:
            missing = (
                f"no vetted-ops policy at {args.vetted_ops_policy} or where vetted-ops looks for one; "
                "the plan is not filtered by it, so vetted-op-cloud batch decides every read"
            )
            return None, [missing]
        policy = load_read_policy(path, provider)
    except PolicyError as exc:
        raise CloudAuditError(str(exc)) from None
    return policy, grant_warnings(policy)


_CATALOGUES_BY_PROVIDER = {
    "aws": aws.CATALOGUE_OPERATIONS,
    "gcp": gcp.CATALOGUE_OPERATIONS,
    "azure": azure.CATALOGUE_OPERATIONS,
}


def grant_warnings(policy: ReadPolicy | None) -> list[str]:
    """One line per catalogue read of the policy's provider that the audit's caller is not granted."""
    if policy is None:
        return []
    return [
        f"[callers] {CALLER} is not granted {op}; its reads are UNKNOWN until the operator grants it"
        for op in policy.ungranted(_CATALOGUES_BY_PROVIDER[policy.provider])
    ]


# plan
# --------------------------------------------------------------------------


def _answered_any(
    paths: Sequence[Path],
    provider: str,
    scope: str,
    config: Mapping[str, Any],
    repo: str,
    policy: ReadPolicy | None,
) -> bool:
    """Whether the newest round holds any read the plan before it asked for."""
    _, previous = _replay(provider, scope, config, paths[:-1], repo, policy)
    asked = previous.missing[:MAX_PLAN_READS]
    if not asked:
        return True
    newest = SavedReads.load(paths[-1:], provider, scope)
    return any(newest.get(op, params) is not None for op, params in asked)


def _stopped(
    paths: Sequence[Path],
    provider: str,
    scope: str,
    config: Mapping[str, Any],
    repo: str,
    policy: ReadPolicy | None,
) -> bool:
    """Whether a plan loop with reads still missing must stop: the round limit, or a round that answered none."""
    done = _round_number(paths[-1], provider, scope) if paths else 0
    return done >= MAX_ROUNDS or bool(
        paths and not _answered_any(paths, provider, scope, config, repo, policy)
    )


def _operations(reads: Sequence[_Read]) -> dict[str, int]:
    """How many reads of each operation *reads* holds, by operation name."""
    counts: dict[str, int] = {}
    for op, _ in reads:
        counts[op] = counts.get(op, 0) + 1
    return dict(sorted(counts.items()))


def _remove_stale(out: Path) -> None:
    # A plan left by an earlier round must not be run again.
    if out.is_file() and not out.is_symlink():
        try:
            out.unlink()
        except OSError as exc:
            raise CloudAuditError(f"cannot remove the earlier plan {out}: {exc}") from None


def plan(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    """Plan the next round of reads for one provider and scope.

    An earlier plan at ``--out`` is removed first, so whatever the exit, only
    a plan this run wrote (exit 10) is left there.
    """
    _remove_stale(args.out)
    config = results.load_config(args.config)
    provider, scope = args.provider, args.scope
    if config.get("cloud_state") != "providers" or provider not in configured_providers(config):
        raise CloudAuditError(f"the configuration lists no {provider} provider")
    if not SCOPE_ID.fullmatch(scope):
        raise CloudAuditError(
            f"{provider} scope {scope!r} is not an account, project or subscription ID "
            "(letters, digits and hyphens, starting with a letter or digit, at most 64)"
        )
    if scope not in scopes(config, provider):
        raise CloudAuditError(f"{provider} scope {scope!r} is not in cloud.{provider}.{SCOPE_KEYS[provider]}")
    if not args.saved_dir.is_dir():
        raise CloudAuditError(f"--saved-dir {args.saved_dir} is not a directory")
    not_before = not_before_time(args.not_before)
    policy, policy_warnings = _policy(args, provider)
    paths = round_files(args.saved_dir, provider, scope, not_before)
    done = _round_number(paths[-1], provider, scope) if paths else 0
    _, runner = _replay(provider, scope, config, paths, args.repo, policy)
    missing = runner.missing
    reads = missing[:MAX_PLAN_READS]
    summary: dict[str, Any] = {
        "complete": not missing,
        "round": done + 1,
        "save": save_name(provider, scope, done + 1),
        "reads": len(reads),
        "operations": _operations(reads),
        "warnings": policy_warnings,
    }
    if not missing:
        return summary, 0
    if _stopped(paths, provider, scope, config, args.repo, policy):
        return {
            **summary,
            "converged": False,
            "hint": "evaluate now: every read still missing is UNKNOWN (not read: the read plan did not converge)",
        }, EXIT_NOT_CONVERGED
    document = {
        "version": PLAN_VERSION,
        "provider": provider,
        "scope": scope,
        "reads": [{"op": op, "params": params} for op, params in reads],
    }
    args.out.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {**summary, "plan": str(args.out)}, EXIT_READS_NEEDED


# evaluate
# --------------------------------------------------------------------------


def _row(measure: str, status: str, evidence: str, confirm: str = "") -> dict[str, str]:
    row = {"id": measure, "status": status, "evidence": evidence}
    if status == "UNKNOWN":
        row["confirm"] = confirm or "check this measure by hand"
    return row


def merge(
    measures: Sequence[str], findings: Sequence[tuple[str, Sequence[dict[str, str]]]]
) -> list[dict[str, str]]:
    """One row per measure: any GAP is a GAP, else any UNKNOWN is UNKNOWN, else PASS.

    *findings* pairs a label (the provider and scope) with that scope's rows;
    the evidence of the merged row names the label of each row of its status.
    """
    merged: list[dict[str, str]] = []
    for measure in measures:
        rows = [(label, row) for label, scoped in findings for row in scoped if row["id"] == measure]
        if not rows:
            merged.append(_row(measure, "UNKNOWN", "no cloud scope was evaluated"))
            continue
        worst = max((row["status"] for _, row in rows), key=_SEVERITY.__getitem__)
        chosen = [(label, row) for label, row in rows if row["status"] == worst]
        evidence = "; ".join(
            f"{label}: {row['evidence']}" if label else row["evidence"] for label, row in chosen
        )
        confirm = "; ".join(dict.fromkeys(row.get("confirm", "") for _, row in chosen if row.get("confirm")))
        merged.append(_row(measure, worst, evidence, confirm))
    return merged


def _scope_findings(
    provider: str,
    scope: str,
    config: Mapping[str, Any],
    args: argparse.Namespace,
    logins: Sequence[CloudLogin],
    policy: ReadPolicy | None,
    not_before: datetime | None,
) -> list[dict[str, str]]:
    paths = round_files(args.saved_dir, provider, scope, not_before)
    snapshot, runner = _replay(provider, scope, config, paths, args.repo, policy)
    if runner.missing and _stopped(paths, provider, scope, config, args.repo, policy):
        # The loop stopped with reads missing (plan exit 11): those reads say so.
        snapshot, _ = _replay(provider, scope, config, paths, args.repo, policy, converged=False)
    identities = [] if isinstance(snapshot.identities, Unknown) else [r.identity for r in snapshot.identities]
    return evaluate_cloud(snapshot, evaluation_parameters(logins, identities, args.repo))


def _uniform(measures: Sequence[str], status: str, evidence: str, confirm: str = "") -> list[dict[str, str]]:
    return [_row(measure, status, evidence, confirm) for measure in measures]


_CORRECT_CONFIG = (
    "set cloud in repo-health-config.md to the providers CI logs in to (or remove the login steps), and rerun"
)


def evaluate(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    """Evaluate every configured provider and scope and write the cloud result file."""
    config = results.load_config(args.config)
    state = config.get("cloud_state")
    if state not in ("none", "providers"):
        return {
            "ok": False,
            "needs": "cloud-answer",
            "hint": "ask which cloud providers CI uses (or none), record the answer, and run again",
        }, EXIT_NEEDS_ANSWER
    selection = results.load_selection(args.selection)
    # One row per measure, even when the selection lists a measure twice.
    measures = list(
        dict.fromkeys(str(m["id"]) for m in selection["measures"] if str(m["id"]) in DECIDABLE_MEASURES)
    )
    logins = cloud_logins(Repo(args.project_root))
    providers = configured_providers(config) if state == "providers" else []
    lines = contradiction(state, providers, logins)
    findings: list[tuple[str, Sequence[dict[str, str]]]] = []
    warnings: list[str] = []
    if state == "none":
        if lines:
            findings.append(("", _uniform(measures, "UNKNOWN", "; ".join(lines), _CORRECT_CONFIG)))
        else:
            answered = config.get("cloud_answered")
            when = f" (answered {answered})" if answered else ""
            findings.append(
                ("", _uniform(measures, "PASS", f"{results.NOTHING_TO_CHECK}no cloud provider{when}"))
            )
    else:
        if not args.saved_dir.is_dir():
            raise CloudAuditError(f"--saved-dir {args.saved_dir} is not a directory")
        not_before = not_before_time(args.not_before)
        for provider in providers:
            policy, policy_warnings = _policy(args, provider)
            warnings.extend(line for line in policy_warnings if line not in warnings)
            provider_scopes = scopes(config, provider)
            if not provider_scopes:
                key = f"cloud.{provider}.{SCOPE_KEYS[provider]}"
                findings.append(
                    (
                        provider,
                        _uniform(measures, "UNKNOWN", f"{key} is empty", f"list them in {key} and rerun"),
                    )
                )
            for scope in provider_scopes:
                findings.append(
                    (
                        f"{provider} {scope}",
                        _scope_findings(provider, scope, config, args, logins, policy, not_before),
                    )
                )
        # A login to a provider the configuration does not list is a note for the
        # summary (`notes`); it leaves the configured providers' rows alone.
    rows = merge(measures, findings)
    document = {
        "schema": results.RESULT_SCHEMA,
        "profile": selection["profile"],
        "source": SOURCE,
        "results": rows,
    }
    args.out.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return {
        "ok": True,
        "profile": selection["profile"],
        "source": SOURCE,
        "counts": counts,
        # The workflow logins that contradict the configuration, for the summary.
        "notes": lines,
        # The catalogue reads the policy does not grant the audit's caller.
        "warnings": warnings,
        "out": str(args.out),
    }, 0


# suggest
# --------------------------------------------------------------------------

# A value copied from a workflow is data: it must match the format the
# configuration validator and the vetted-ops policy accept, else it is `missing`.
_ROLE_ARN = re.compile(r"arn:aws[a-z-]*:iam::(\d{12}):role/(?:[\w+=,.@-]+/)*([\w+=,.@-]{1,64})", re.ASCII)
_REGION = re.compile(r"[a-z]{2}(?:-[a-z]+)+-\d", re.ASCII)
_PROFILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", re.ASCII)
_S3_BUCKET = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", re.ASCII)
_GCS_BUCKET = re.compile(r"[a-z0-9][a-z0-9._-]{1,220}[a-z0-9]", re.ASCII)
_GCP_PROJECT = r"[a-z][a-z0-9-]{4,28}[a-z0-9]"
_GCP_PROJECT_ID = re.compile(_GCP_PROJECT, re.ASCII)
_GCP_SA = re.compile(rf"[a-z][a-z0-9-]{{0,29}}@({_GCP_PROJECT})\.iam\.gserviceaccount\.com", re.ASCII)
_GCP_POOL = re.compile(
    r"projects/([^/]+)/locations/global/workloadIdentityPools/[^/]+/providers/[^/]+", re.ASCII
)
_GUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", re.ASCII)
#: A Key Vault resource ID, as the vetted-ops policy's `[cloud.azure] key_vaults` accepts it.
_AZURE_KEY_VAULT = re.compile(
    r"/subscriptions/[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    r"/resourceGroups/[A-Za-z0-9_.-]{0,89}[A-Za-z0-9_-]/providers/"
    r"Microsoft\.KeyVault/vaults/[A-Za-z][A-Za-z0-9-]{1,22}[A-Za-z0-9]",
    re.ASCII | re.IGNORECASE,
)

_CATALOGUES = {
    "aws": aws.CATALOGUE_OPERATIONS,
    "gcp": gcp.CATALOGUE_OPERATIONS,
    "azure": azure.CATALOGUE_OPERATIONS,
}

type _Suggested = tuple[dict[str, Any], list[str], list[str]]


def _unique(values: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(values))


def toml_string(value: str) -> str:
    """*value* as a TOML basic string: ``\\`` and ``"`` escaped, a control character refused."""
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in value):
        raise CloudAuditError(f"a control character cannot go in the policy table: {value!r}")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _toml_list(values: Sequence[str]) -> str:
    return "[" + ", ".join(toml_string(value) for value in values) + "]"


def _marker(key: str, why: str) -> str:
    return f"# {key} = SUPPLY THIS: {why}"


def _literals(logins: Sequence[CloudLogin], key: str, pattern: re.Pattern[str]) -> list[str]:
    """The distinct literal values of input *key* across the logins that match *pattern*."""
    return _unique([v for login in logins if (v := login.inputs.get(key)) and pattern.fullmatch(v)])


def _all_named(logins: Sequence[CloudLogin], key: str, pattern: re.Pattern[str]) -> bool:
    """Whether every login names input *key* with a literal that matches *pattern*."""
    return bool(logins) and all(
        (v := login.inputs.get(key)) is not None and pattern.fullmatch(v) for login in logins
    )


def _stored(existing: Mapping[str, Any], scheme: str, pattern: re.Pattern[str]) -> list[str]:
    """The bucket names in the configured ``storage`` targets that start with *scheme*."""
    names = [
        target.removeprefix(scheme).split("/", 1)[0]
        for target in _strings(existing.get("storage"))
        if target.startswith(scheme)
    ]
    return _unique([name for name in names if pattern.fullmatch(name)])


def _suggest_aws(logins: Sequence[CloudLogin], existing: Mapping[str, Any]) -> _Suggested:
    block: dict[str, Any] = {}
    missing: list[str] = []
    arns = [m for login in logins if (m := _ROLE_ARN.fullmatch(login.inputs.get("role-to-assume") or ""))]
    accounts = _unique([m.group(1) for m in arns])
    # With several accounts the ARN says which one's run has to find the role.
    identities = _unique([m.group(0) if len(accounts) > 1 else m.group(2) for m in arns])
    if accounts:
        block["accounts"] = accounts
    else:
        missing.append("accounts")
    if identities:
        block["identities"] = identities
    # Some logins name their role and others do not: the block lists the named ones (a partial
    # list) and `identities` stays missing, so the maintainer completes it.
    if len(arns) < len(logins) or not identities:
        missing.append("identities")
    regions = _literals(logins, "aws-region", _REGION)
    profile = existing.get("sso_profile")
    if not (isinstance(profile, str) and _PROFILE.fullmatch(profile)):
        profile = None
        missing.append("sso_profile")
    buckets = _stored(existing, "s3://", _S3_BUCKET)
    missing.append("iam_users")
    lines = ["[cloud.aws]"]
    if len(regions) == 1:
        lines.append(f"region = {toml_string(regions[0])}")
    lines.append(
        f"buckets = {_toml_list(buckets)}"
        if buckets
        else _marker(
            "buckets",
            "the publishing bucket names (also in repo-health-config.md storage) "
            "and the trail's log bucket (in this policy only)",
        )
    )
    if buckets:
        lines.append(
            "# buckets: add the trail's log bucket too, in this policy only, so the audit can read it"
        )
    lines.append("[cloud.aws.accounts]")
    for account in accounts:
        if profile:
            lines.append(f"{toml_string(account)} = {toml_string(profile)}")
        else:
            lines.append(
                f'# {toml_string(account)} = "SUPPLY THE SSO PROFILE NAME HERE, then remove the leading #"'
            )
    if not accounts:
        lines.append(_marker('"<account ID>"', "the account ID and its SSO profile name"))
    return block, lines, missing


def _suggest_gcp(logins: Sequence[CloudLogin], existing: Mapping[str, Any]) -> _Suggested:
    block: dict[str, Any] = {}
    missing: list[str] = []
    emails = _literals(logins, "service_account", _GCP_SA)
    pools = [_GCP_POOL.fullmatch(p) for p in _literals(logins, "workload_identity_provider", _GCP_POOL)]
    # A pool path names its project by ID or by number; only an ID is a project ID.
    projects = _unique([m.group(1) for m in pools if m and _GCP_PROJECT_ID.fullmatch(m.group(1))])
    # A project read only from a service account's email is a guess (the account may live
    # elsewhere): it is a hint in the placeholder comment, never a value.
    hint = _unique([m.group(1) for e in emails if (m := _GCP_SA.fullmatch(e))])
    if projects:
        block["projects"] = projects
    else:
        missing.append("projects")
    if emails:
        block["identities"] = emails
    if not _all_named(logins, "service_account", _GCP_SA):
        missing.append("identities")
    impersonate = existing.get("impersonate")
    if not (isinstance(impersonate, str) and _GCP_SA.fullmatch(impersonate)):
        impersonate = None
        missing.append("impersonate")
    buckets = _stored(existing, "gs://", _GCS_BUCKET)
    lines = ["[cloud.gcp]"]
    guess = f"; the service account's email names {', '.join(hint)}" if hint else ""
    lines.append(
        f"projects = {_toml_list(projects)}" if projects else _marker("projects", f"the project IDs{guess}")
    )
    lines.append(
        f"impersonate = {toml_string(impersonate)}"
        if impersonate
        else _marker("impersonate", "the audit service account's email")
    )
    lines.append(
        f"buckets = {_toml_list(buckets)}" if buckets else _marker("buckets", "the publishing bucket names")
    )
    return block, lines, missing


def _suggest_azure(logins: Sequence[CloudLogin], existing: Mapping[str, Any]) -> _Suggested:
    block: dict[str, Any] = {}
    missing: list[str] = []
    subscriptions = _literals(logins, "subscription-id", _GUID)
    tenants = _literals(logins, "tenant-id", _GUID)
    clients = _literals(logins, "client-id", _GUID)
    if subscriptions:
        block["subscriptions"] = subscriptions
    else:
        missing.append("subscriptions")
    if len(tenants) == 1:
        block["tenant"] = tenants[0]
    else:
        missing.append("tenant")
    if clients:
        block["identities"] = clients
    if not _all_named(logins, "client-id", _GUID):
        missing.append("identities")
    # The policy stores the resource IDs lower-cased.
    vaults = _unique(
        [v.lower() for v in _strings(existing.get("key_vaults")) if _AZURE_KEY_VAULT.fullmatch(v)]
    )
    if not vaults:
        missing.append("key_vaults")
    accounts = _unique(
        [
            account
            for target in _strings(existing.get("storage"))
            if "://" in target and isinstance(account := azure.storage_account_of(target), str)
        ]
    )
    lines = ["[cloud.azure]"]
    lines.append(
        f"subscriptions = {_toml_list(subscriptions)}"
        if subscriptions
        else _marker("subscriptions", "the subscription IDs")
    )
    lines.append(
        f"tenant = {toml_string(tenants[0])}"
        if len(tenants) == 1
        else _marker("tenant", "the Entra tenant ID")
    )
    lines.append(
        f"storage_accounts = {_toml_list(accounts)}"
        if accounts
        else _marker("storage_accounts", "the storage account names")
    )
    lines.append(
        f"key_vaults = {_toml_list(vaults)}"
        if vaults
        else _marker(
            "key_vaults",
            "the Key Vault resource IDs, /subscriptions/<id>/resourceGroups/<rg>/providers/Microsoft.KeyVault/vaults/<name>",
        )
    )
    return block, lines, missing


_SUGGESTERS = {"aws": _suggest_aws, "gcp": _suggest_gcp, "azure": _suggest_azure}


def suggest(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    """Suggest one provider's configuration block and policy table from the workflows' logins.

    Read-only. A value the workflows cannot show (an SSO profile, bucket names,
    a ``${{ … }}`` expression, a value of the wrong format) is listed under
    ``missing`` as ``cloud.<provider>.<key>`` and marked in the policy table by
    a comment, never invented. The configuration is read for what the
    maintainer has already given (the SSO profile, the impersonated service
    account, the storage targets): those fill the policy table and are not missing.
    """
    config = results.load_config(args.config)
    provider = args.provider
    existing = _block(config, provider) or {}
    logins = [login for login in cloud_logins(Repo(args.project_root)) if login.provider == provider]
    block, lines, missing = _SUGGESTERS[provider](logins, existing)
    if not _strings(existing.get("storage")):
        missing.append("storage")
    return {
        "config_block": block,
        "policy_table": "\n".join(lines) + "\n",
        "grant": sorted(_CATALOGUES[provider]),
        "missing": [f"cloud.{provider}.{key}" for key in _unique(missing)],
    }, 0


# Command
# --------------------------------------------------------------------------


def _run_bounds(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--vetted-ops-policy",
        type=Path,
        help="the vetted-ops policy, read only: a read it would refuse is not planned and is UNKNOWN naming why",
    )
    command.add_argument(
        "--not-before",
        metavar="ISO-TIME",
        help="ignore saved rounds last written before this time (the audit run's start, with a UTC offset)",
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="repo-hardening-cloud",
        description="Plan the cloud reads of a hardening audit in rounds, then evaluate the saved reads.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    planner = commands.add_parser("plan", help="write the next round of reads for one provider and scope")
    planner.add_argument("--provider", required=True, choices=PROVIDERS)
    planner.add_argument("--scope", required=True, help="the account, project or subscription ID")
    planner.add_argument(
        "--config", type=Path, required=True, help="saved output of `repo-health-config hardening`"
    )
    planner.add_argument(
        "--saved-dir", type=Path, required=True, help="the vetted-ops workspace's saved/ directory"
    )
    planner.add_argument("--repo", required=True, help="the repository, owner/name")
    planner.add_argument(
        "--out", type=Path, required=True, help="where to write the plan for vetted-op-cloud batch"
    )
    _run_bounds(planner)

    evaluator = commands.add_parser("evaluate", help="evaluate the saved reads of every provider and scope")
    evaluator.add_argument(
        "--selection", type=Path, required=True, help="the --out file of repo-hardening-select"
    )
    evaluator.add_argument(
        "--config", type=Path, required=True, help="saved output of `repo-health-config hardening`"
    )
    evaluator.add_argument(
        "--saved-dir", type=Path, required=True, help="the vetted-ops workspace's saved/ directory"
    )
    evaluator.add_argument("--repo", required=True, help="the repository, owner/name")
    evaluator.add_argument(
        "--project-root", type=Path, default=Path(), help="checkout whose workflows are read (default: cwd)"
    )
    evaluator.add_argument(
        "--out", type=Path, required=True, help="write the result records to this JSON file"
    )
    _run_bounds(evaluator)

    suggester = commands.add_parser(
        "suggest", help="suggest a provider's configuration and policy table from the workflow logins"
    )
    suggester.add_argument("--provider", required=True, choices=PROVIDERS)
    suggester.add_argument(
        "--config", type=Path, required=True, help="saved output of `repo-health-config hardening`"
    )
    suggester.add_argument(
        "--project-root", type=Path, default=Path(), help="checkout whose workflows are read (default: cwd)"
    )
    return parser


def run(argv: list[str] | None = None) -> tuple[dict[str, Any], int]:
    """The document printed by :func:`main`, and the exit code."""
    args = _parser().parse_args(argv)
    try:
        return {"plan": plan, "evaluate": evaluate, "suggest": suggest}[args.command](args)
    except (results.InputError, CloudAuditError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}, 1


def main(argv: list[str] | None = None) -> int:
    """Entry point for ``repo-hardening-cloud``: one JSON document on stdout."""
    summary, code = run(argv)
    json.dump(summary, sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
