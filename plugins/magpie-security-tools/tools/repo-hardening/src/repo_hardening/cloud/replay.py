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

"""Replay the reads a ``vetted-op-cloud batch`` saved into the cloud adapters.

The audit cannot call a cloud CLI from Python, so the agent runs the reads as
batches and each round saves one file::

    {"version": 1, "provider": "aws", "scope": "<id>", "reads": [entry, ...]}

A success entry is ``{"op", "params", "ok": true, "output"}``; a failure entry
is ``{"op", "params", "ok": false, "exit", "code", "stderr"}``. The
:class:`ReplayRunner` hands an adapter the saved output, raises the provider's
own failure for a saved failure, and records a read no round holds, so the next
round can read it. Such a read is Unknown, reading ``not read: <op>``, or
``not read: the read plan did not converge (<op>)`` once the loop has stopped.

Given a :class:`~repo_hardening.cloud.read_policy.ReadPolicy`, the runner
first asks whether the vetted-ops policy would refuse the read: a refused read
is never recorded as missing, so it is never planned, and it raises the
provider's not-read error with the policy's reason, which the adapter turns
into ``Unknown(<reason>)``.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import aws, gcp
from . import azure as _azure
from .read_policy import ReadPolicy

#: The version of the saved-round format this module reads.
SAVED_VERSION = 1
#: The reason prefix of a read the saved rounds do not hold.
NOT_READ = "not read"
#: What a read still missing reads once the plan loop stopped without it.
NOT_CONVERGED = "the read plan did not converge"

type _Key = tuple[str, tuple[tuple[str, str], ...]]

_CLASSIFIERS: dict[str, Callable[[int, str | None, str], Exception]] = {
    "aws": aws.classify_failure,
    "gcp": gcp.classify_failure,
    "azure": _azure.classify_failure,
}


def _key(op: str, params: Mapping[str, str]) -> _Key:
    return op, tuple(sorted(params.items()))


@dataclass(frozen=True)
class SavedRead:
    """One saved read: its output when ``ok``, else its exit status, error code and redacted stderr."""

    op: str
    params: Mapping[str, str]
    ok: bool
    output: Any = None
    exit: int = 0
    code: str | None = None
    stderr: str = ""


@dataclass(frozen=True)
class SavedReads:
    """The reads of every saved round of one provider and scope; a later round wins."""

    provider: str
    scope: str
    reads: Mapping[_Key, SavedRead]

    @classmethod
    def load(cls, paths: Sequence[Path], provider: str, scope: str) -> SavedReads:
        """Read the round files in order; refuse one of another version, provider or scope."""
        reads: dict[_Key, SavedRead] = {}
        for path in paths:
            try:
                document = json.loads(Path(path).read_text(encoding="utf-8"))
            except (OSError, ValueError) as error:
                raise ValueError(f"{path}: cannot read the saved round: {error}") from None
            if not isinstance(document, Mapping):
                raise ValueError(f"{path}: a saved round is a JSON object")
            if document.get("version") != SAVED_VERSION:
                raise ValueError(
                    f"{path}: saved round version {document.get('version')!r} is not {SAVED_VERSION}"
                )
            if document.get("provider") != provider:
                raise ValueError(
                    f"{path}: saved round provider {document.get('provider')!r} is not {provider!r}"
                )
            if document.get("scope") != scope:
                raise ValueError(f"{path}: saved round scope {document.get('scope')!r} is not {scope!r}")
            entries = document.get("reads")
            if not isinstance(entries, list):
                raise ValueError(f"{path}: a saved round has a list of reads")
            for entry in entries:
                read = _saved_read(path, entry)
                reads[_key(read.op, read.params)] = read
        return cls(provider=provider, scope=scope, reads=reads)

    def get(self, op: str, params: Mapping[str, str]) -> SavedRead | None:
        return self.reads.get(_key(op, params))


def _saved_read(path: Path, entry: object) -> SavedRead:
    if not isinstance(entry, Mapping):
        raise ValueError(f"{path}: a saved read is a JSON object")
    op, params, ok = entry.get("op"), entry.get("params"), entry.get("ok")
    if (
        not isinstance(op, str)
        or not isinstance(params, Mapping)
        or not all(isinstance(name, str) and isinstance(value, str) for name, value in params.items())
        or not isinstance(ok, bool)
    ):
        raise ValueError(f"{path}: a saved read has an op, string params and ok")
    if ok:
        return SavedRead(op=op, params=dict(params), ok=True, output=entry.get("output"))
    exit, code, stderr = entry.get("exit"), entry.get("code"), entry.get("stderr")
    if (
        not isinstance(exit, int)
        or isinstance(exit, bool)
        or not (code is None or isinstance(code, str))
        or not isinstance(stderr, str)
    ):
        raise ValueError(f"{path}: a failed saved read has an exit status, a code and a stderr")
    return SavedRead(op=op, params=dict(params), ok=False, exit=exit, code=code, stderr=stderr)


@dataclass
class ReplayRunner:
    """An adapter runner that answers from saved rounds and never calls a cloud CLI.

    Call it as ``runner(op, params)`` for the AWS and Google Cloud adapters, and
    pass :meth:`azure` to the Azure adapter. ``missing`` lists each read no
    round holds, once, in first-seen order: the next round's plan.

    With ``policy``, a read the vetted-ops policy refuses is not missing: it
    raises the provider's not-read error naming the policy line. With
    ``converged=False``, a read still missing says the plan did not converge.
    """

    saved: SavedReads
    provider: str
    missing: list[tuple[str, dict[str, str]]] = field(default_factory=list)
    policy: ReadPolicy | None = None
    converged: bool = True

    def __post_init__(self) -> None:
        if self.provider not in _CLASSIFIERS:
            raise ValueError(f"no replay for cloud provider {self.provider!r}")
        if self.provider != self.saved.provider:
            raise ValueError(f"saved reads are for {self.saved.provider!r}, not {self.provider!r}")

    def __call__(self, op: str, params: Mapping[str, str]) -> Any:
        if self.policy is not None:
            reason = self.policy.refusal(op, params, self.saved.scope)
            if reason is not None:
                raise self._unread(reason)
        read = self.saved.get(op, params)
        if read is None:
            entry = (op, dict(params))
            if entry not in self.missing:
                self.missing.append(entry)
            raise self._unread(
                f"{NOT_READ}: {op}" if self.converged else f"{NOT_READ}: {NOT_CONVERGED} ({op})"
            )
        if read.ok:
            return read.output
        raise _CLASSIFIERS[self.provider](read.exit, read.code, read.stderr)

    def azure(self) -> _azure.AzureRunner:
        """The Azure-signature runner, ``(op, params, *, scope=None)``, sharing ``missing``.

        The saved rounds hold one scope: ``None`` or that scope replays it, and any
        other scope is a caller error (``ValueError``), never another scope's reads.
        """

        def run(op: str, params: Mapping[str, str], *, scope: str | None = None) -> Any:
            if scope is not None and scope != self.saved.scope:
                raise ValueError(f"saved reads are for scope {self.saved.scope!r}, not {scope!r}")
            return self(op, params)

        return run

    def _unread(self, message: str) -> Exception:
        if self.provider == "aws":
            return aws.NotRead(message)
        if self.provider == "gcp":
            return gcp.GcpReadError("not_read", message)
        return _azure.AzureCommandError(message, kind="not_read")
