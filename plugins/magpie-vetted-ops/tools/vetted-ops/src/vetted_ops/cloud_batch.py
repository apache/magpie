#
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
"""
`vetted-op-cloud batch`: a checked plan of cloud reads, run in one call and saved to one file.

``vetted-op-cloud --caller <name> [--scope <id>] batch <plan.json> --save <name>``

A plan names catalogue operations and their parameters, exactly as single
calls would take them::

    {"version": 1, "provider": "aws", "scope": "123456789012",
     "reads": [{"op": "aws-iam-list-roles", "params": {}},
               {"op": "aws-iam-get-role", "params": {"role": "ci-release"}}]}

The plan's ``scope`` must be the account, project or subscription the call
selects (``--scope``, or the policy's only one), or the plan is refused.
Nothing in a plan widens what a single call could do. Before anything runs,
every entry passes the checks of a single call (catalogue lookup, the caller's
grant, `parse_params`, `select_scope`, `build_argv`) and must be of the plan's
one provider; the first entry that fails refuses the whole plan. The save
target is checked too, and the session is confirmed once.

The reads then run in order; a failed read does not stop the others. Their
filtered outputs go to ``<workspace>/saved/<name>`` through `ops.save_output`
and are never printed: stdout carries one line per read (operation, ok, error
code) and one closing line naming the file. When a failure shows an expired
or missing login (`session_expired`), stderr names the login command, as a
single call's failure does.
"""

import json
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from . import cloud, ops
from .cloud import CloudError, CloudOp, Scope
from .config import Config, ConfigError
from .policy_source import TamperedPath, read_regular_file

PLAN_VERSION = 1
SAVED_VERSION = 1
#: The most reads one plan may hold.
MAX_READS = 500
#: The largest plan file read, in bytes.
MAX_PLAN_BYTES = 1024 * 1024

_PLAN_KEYS = frozenset({"version", "provider", "scope", "reads"})
#: An account, project or subscription ID, as the policy lists them.
_SCOPE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,63}")
_READ_KEYS = frozenset({"op", "params"})
_PARAM_NAME = re.compile(r"[a-z_]{1,64}")
_OP_NAME = re.compile(r"[a-z0-9-]{1,100}")


@dataclass(frozen=True)
class Plan:
    """A plan's provider and scope, and its reads, each an operation name and its named parameters."""

    provider: str
    #: The account, project or subscription the plan was made for; the call must select the same one.
    scope: str
    reads: tuple[tuple[str, dict[str, str]], ...]


def _refuse(what: str) -> CloudError:
    # A plan path can name any file this account may read, and this runs
    # outside the sandbox: a structural refusal never quotes what the file holds.
    return CloudError(f"the plan is not a read plan: {what}")


def load_plan(path: Path) -> Plan:
    """The plan at ``path``; raises `CloudError` when it is not a well-formed plan.

    The file must be a regular file of at most `MAX_PLAN_BYTES`, holding the
    schema above with 1 to `MAX_READS` reads, and every parameter a string. A
    refusal says which rule failed, never what the file holds.
    """
    try:
        data = read_regular_file(Path(path).resolve())
    except TamperedPath, OSError:
        raise CloudError("the plan file cannot be read as a regular file") from None
    if data is None:
        raise CloudError("the plan file does not exist")
    if len(data) > MAX_PLAN_BYTES:
        raise _refuse(f"larger than {MAX_PLAN_BYTES} bytes")
    try:
        raw = json.loads(data.decode("utf-8"))
    except UnicodeDecodeError, json.JSONDecodeError:
        raise _refuse("not UTF-8 JSON") from None
    if not isinstance(raw, dict) or set(raw) != _PLAN_KEYS:
        raise _refuse(f"it must be an object with exactly {', '.join(sorted(_PLAN_KEYS))}")
    if raw["version"] != PLAN_VERSION or isinstance(raw["version"], bool):
        raise _refuse(f"version must be {PLAN_VERSION}")
    provider = raw["provider"]
    if provider not in cloud.PROVIDERS:
        raise _refuse(f"provider must be one of {', '.join(cloud.PROVIDERS)}")
    scope = raw["scope"]
    if not isinstance(scope, str) or not _SCOPE_ID.fullmatch(scope):
        raise _refuse("scope must be an account, project or subscription ID")
    reads = raw["reads"]
    if not isinstance(reads, list) or not reads:
        raise _refuse("reads must be a non-empty list")
    if len(reads) > MAX_READS:
        raise _refuse(f"it holds more than {MAX_READS} reads")
    entries: list[tuple[str, dict[str, str]]] = []
    for index, read in enumerate(reads, start=1):
        if not isinstance(read, dict) or set(read) != _READ_KEYS:
            raise _refuse(f"entry {index} must be an object with exactly op and params")
        op, params = read["op"], read["params"]
        if not isinstance(op, str) or not _OP_NAME.fullmatch(op):
            raise _refuse(f"entry {index}: op must be an operation name")
        if not isinstance(params, dict) or not all(
            isinstance(k, str) and _PARAM_NAME.fullmatch(k) and isinstance(v, str) for k, v in params.items()
        ):
            raise _refuse(f"entry {index}: params must map parameter names to strings")
        entries.append((op, dict(params)))
    return Plan(provider, scope, tuple(entries))


def check_plan(
    plan: Plan, config: Config, caller: str, scope_id: str | None
) -> tuple[Scope, list[tuple[CloudOp, dict[str, str], list[str]]]]:
    """The scope the plan runs under, and every entry checked as a single call would be, with its argv.

    Nothing runs. Raises `CloudError` when the plan's scope is not the one the
    call selects, or naming the first invalid entry (counted from 1).
    """
    try:
        policy = cloud.cloud_policy(config.cloud)
    except ConfigError as exc:
        raise CloudError(str(exc)) from None
    scope = cloud.select_scope(policy, plan.provider, scope_id)
    if plan.scope != scope.scope_id:
        raise CloudError(f"the plan is for scope {plan.scope!r}, but this call selects {scope.scope_id!r}")
    permitted = config.ops_for(caller)
    checked: list[tuple[CloudOp, dict[str, str], list[str]]] = []
    for index, (name, raw) in enumerate(plan.reads, start=1):
        try:
            op = cloud.resolve(name)
            if op.provider != plan.provider:
                raise CloudError(f"{op.name!r} is a {op.provider} operation in a {plan.provider} plan")
            if op.name not in permitted:
                raise CloudError(f"caller {caller!r} is not permitted to run {op.name!r}")
            params = cloud.parse_params(op, [f"{k}={v}" for k, v in raw.items()])
            argv = cloud.build_argv(op, params, scope)
        except CloudError as exc:
            raise CloudError(f"entry {index}: {exc}") from None
        checked.append((op, params, argv))
    return scope, checked


#: Where each provider's CLI names its error code in its error output.
_ERROR_CODES: Mapping[str, tuple[re.Pattern[str], ...]] = {
    "aws": (re.compile(r"An error occurred \(([A-Za-z][A-Za-z0-9_.]{0,99})\)"),),
    "gcp": (
        re.compile(r"^ERROR: \([^)\n]*\) ([A-Z][A-Z0-9_]{2,99}):", re.MULTILINE),
        re.compile(r"""^[ \t]*["']?status["']?[ \t]*[:=][ \t]*["']?([A-Z][A-Z0-9_]{2,99})\b""", re.MULTILINE),
        re.compile(
            r"""^[ \t]*["']?reason["']?[ \t]*[:=][ \t]*["']?([A-Za-z][A-Za-z0-9_]{1,99})\b""", re.MULTILINE
        ),
    ),
    "azure": (re.compile(r"ERROR: \(([A-Za-z][A-Za-z0-9_.]{0,99})\)"),),
}


def error_code(provider: str, stderr: str) -> str | None:
    """The provider's error code in a failed call's raw ``stderr``, or None.

    AWS: the ``X`` of ``An error occurred (X)``; Google Cloud: the status word
    gcloud prints (``PERMISSION_DENIED``, ``NOT_FOUND``), else a ``status`` or
    ``reason`` field; Azure: the ``Code`` of ``ERROR: (Code)``. Read before
    `cloud.redact_stderr` cuts the text, and only a plain word is returned.

    The code reaches stdout, so one that looks like what `cloud.redact_stderr`
    hides is dropped (None): a key ID, a JSON web token, or a long run that
    holds a digit. Long codes of letters only (``NoSuchLifecycleConfiguration``)
    are kept, since the providers' own codes are words.
    """
    for pattern in _ERROR_CODES.get(provider, ()):
        match = pattern.search(stderr)
        if match is not None:
            return match.group(1) if _plain_code(match.group(1)) else None
    return None


def _plain_code(code: str) -> bool:
    """Whether ``code`` shows nothing the stderr redaction would hide."""
    if cloud._KEY_ID.search(code) or cloud._JWT.search(code):
        return False
    return not (cloud._LONG_RUN.search(code) and any(ch.isdigit() for ch in code))


#: Provider error codes that mean the login session has expired or is missing.
_SESSION_CODES: Mapping[str, frozenset[str]] = {
    "aws": frozenset(
        {
            "ExpiredToken",
            "ExpiredTokenException",
            "InvalidClientTokenId",
            "UnrecognizedClientException",
            "TokenRefreshRequired",
        }
    ),
    "gcp": frozenset({"UNAUTHENTICATED"}),
    "azure": frozenset({"ExpiredAuthenticationToken", "InvalidAuthenticationTokenTenant"}),
}
#: What each CLI prints when its login has expired or is missing, for an error without a code.
_SESSION_TEXT: Mapping[str, re.Pattern[str]] = {
    "aws": re.compile(
        r"token has expired|sso session .{0,80}expired|unable to locate credentials|error loading sso token",
        re.IGNORECASE,
    ),
    "gcp": re.compile(
        r"reauthentication|gcloud auth login|invalid_grant|refreshing your current auth tokens", re.IGNORECASE
    ),
    "azure": re.compile(
        r"az login|AADSTS(?:70043|700082|50173|50078|50076)\b|refresh token has expired"
        r"|interactive authentication is needed",
        re.IGNORECASE,
    ),
}


def session_expired(provider: str, code: str | None, stderr: str) -> bool:
    """Whether a failed read failed because the login session expired or is missing.

    Reads the provider's error code first, then the raw ``stderr`` the CLI
    printed; only a yes or no leaves this function, never the text.
    """
    if code is not None and code in _SESSION_CODES.get(provider, frozenset()):
        return True
    pattern = _SESSION_TEXT.get(provider)
    return pattern is not None and pattern.search(stderr) is not None


def _entry(op: CloudOp, params: dict[str, str], outcome: cloud.ReadOutcome) -> dict[str, object]:
    status, out, stderr = outcome
    if status == cloud.EXIT_OK:
        return {"op": op.name, "params": params, "ok": True, "output": json.loads(out) if out else None}
    raw = stderr.decode("utf-8", errors="replace")
    return {
        "op": op.name,
        "params": params,
        "ok": False,
        "exit": status,
        "code": error_code(op.provider, raw),
        "stderr": cloud.redact_stderr(stderr),
    }


def run_batch(plan_path: str, save_name: str, config: Config, caller: str, scope_id: str | None) -> int:
    """Check the plan and the save target, confirm the session once, run every read, and save them."""
    plan = load_plan(Path(plan_path))
    scope, checked = check_plan(plan, config, caller, scope_id)
    retention = ops.saved_retention_days(config.values.get("saved_retention_days"))
    ops.check_save_target(save_name, workspace=config.workspace)
    forbidden = cloud.agent_writable_roots(config)
    if "ca_bundle" in scope.network:
        cloud.check_ca_bundle(scope.network["ca_bundle"], forbidden=forbidden)
    # Like the other plan checks, a refusal must leave the entire plan unexecuted.
    for op, _, _ in checked:
        cloud.bind_identity(op)
    env, binary = cloud.open_session(scope, forbidden)

    reads: list[dict[str, object]] = []
    expired = False
    for op, params, argv in checked:
        entry: dict[str, object]
        try:
            outcome = cloud.execute(op, argv, scope, binary, env)
            entry = _entry(op, params, outcome)
            if not entry["ok"]:
                code = entry["code"]
                raw = outcome[2].decode("utf-8", errors="replace")
                expired = expired or session_expired(
                    op.provider, code if isinstance(code, str) else None, raw
                )
        except CloudError as exc:
            # Output that is not JSON: saved as a failure with the dispatcher's own message.
            entry = {
                "op": op.name,
                "params": params,
                "ok": False,
                "exit": 0,
                "code": None,
                "stderr": f"{exc}\n",
            }
        reads.append(entry)
        print(json.dumps({"op": op.name, "ok": entry["ok"], "code": entry.get("code")}), flush=True)

    saved = {"version": SAVED_VERSION, "provider": plan.provider, "scope": scope.scope_id, "reads": reads}
    data = (json.dumps(saved, indent=1, sort_keys=True) + "\n").encode("utf-8")
    path = ops.save_output(save_name, data, workspace=config.workspace, retention_days=retention)
    failed = sum(1 for entry in reads if not entry["ok"])
    print(json.dumps({"saved": str(path), "reads": len(reads), "failed": failed}))
    if failed:
        print(f"{cloud.PROG}: {failed} of {len(reads)} reads failed; see {path}", file=sys.stderr)
    if expired:
        print(
            f"{cloud.PROG}: the session has expired, log in again in your own terminal: "
            f"{cloud.login_command(scope, env)}",
            file=sys.stderr,
        )
    return cloud.EXIT_OK
