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
Batches of private-tracker writes: one checked manifest, one confirmation.

``vetted-op-read --caller <name> batch-check <manifest.json>``
    checks a manifest against the approved policy and prints its summary and
    digest; runs nothing (allowlisted, like every read).
``vetted-op-tracker-batch --caller <name> --expect <digest> [--start-at N] <manifest.json>``
    checks the same manifest again and runs every entry in order (from entry
    ``N`` on, to resume a stopped batch), stopping at the first failure. Kept on
    ``ask``; runs a policy set to ``batch`` or ``none``.
``vetted-op-tracker-batch-unprompted …`` (same arguments)
    the same, but refuses unless the selected policy sets ``none``. It is the
    only batch entry point an adopter may ``allow``: whichever approved policy
    the caller selects (``--policy-from`` or ``cd``), an unprompted run can
    never act on a policy whose adopter asked for a prompt per batch.

A manifest names operations and their positional parameters, exactly as they
would be passed to ``vetted-op`` one call at a time::

    {"version": 1,
     "ops": [{"op": "issue-add-label", "params": ["12", "needs triage"]},
             {"op": "rollup-append", "params": ["12", "import", "/ws/rollup-12.md"]}]}

Nothing in a manifest widens what a single call could do. Every entry passes
the same parameter validation and the same builder as one ``vetted-op`` call,
and on top of that:

- the operation must be one of `BATCHABLE`, the writes whose only destination
  is the private tracker or its project board, or one of `OUTBOUND_BATCHABLE`,
  the two writes that leave the tracker but that a bulk run repeats per
  tracker: a comment on the upstream repository's security advisory (the
  reporter sees it) and a record push to the CVE tool. Anything else public or
  outbound (a public repository, a CVE allocation, a record publish, an email)
  is refused by name and keeps its own confirmation;
- the built command must address the policy's tracker (or board), checked on
  the argv itself, not only on the operation's name; an advisory comment must
  address the policy's upstream repository, and a record push must be exactly
  the vetted client command with ``--no-promote-to-public`` and no override
  flag;
- a record push may not carry ``CNA_private.state = "PUBLIC"``: the move to
  ``PUBLIC`` is the CVE tool administrators' (it is the cve.org submission).
  The client refuses such a move at run time anyway (``--no-promote-to-public``
  and the cve.org check); a batch refuses it before anything runs;
- the caller must be granted every operation in the manifest;
- the approved policy must turn batching on (``[approval]
  private_tracker_writes = "batch"`` or ``"none"``);
- on GitHub, the tracker repository must report itself private, and the board,
  when a board operation is in the manifest, must report itself not public.

All of that happens before the first write: one invalid entry refuses the whole
batch with nothing run. An entry refused only because a value is not in the
policy's ``[values]`` exits ``EXIT_UNLISTED`` (5) instead, after the whole manifest
was checked, with one JSON line per such value naming its entry index. The digest covers the policy (its bytes' hash, tracker,
backend, board and resolved workspace), the manifest, every body and title file
it names, and every entry's built command; the run refuses a digest that does
not match, so the confirmation the user gives for ``--expect <digest>`` is a
confirmation of exactly what ``batch-check`` summarised, against the same
destination, not of a path whose content (or whose policy) can change.

Each ``gh`` call of an entry that fails before its request left this machine
(a connect-time error: no local port, connection refused, a failed name lookup,
a TLS handshake timeout) is retried a bounded number of times with backoff;
nothing else is retried, since a write whose response was lost has still landed
(see `transient`). A failed entry's outcome is otherwise unknown (the write may
have landed before the error was reported); the entries after it did not run.
Body and title files are kept until every entry has succeeded, so a resumed or
recovery manifest still validates. After a stop the manifest is renamed to
``<name>.stopped-at-<N>.json``, where ``N`` is the failed entry: the same bytes,
so the same digest, but a run of it refuses unless ``--start-at`` is ``N`` or
later, so it cannot be blindly rerun from the start. ``--start-at`` only skips
entries of the approved manifest; ``--expect`` still has to match the digest of
the whole of it. After a full run the manifest is removed.

A manifest with an `OUTBOUND_BATCHABLE` entry runs only on the prompted
``vetted-op-tracker-batch``: the unprompted entry point refuses it, so a
``none`` policy never posts to a reporter or pushes a record without a prompt.

Where the prompt comes from is the harness, not this module: one command is one
permission prompt under an ``ask`` rule, and no prompt under an ``allow`` rule.
The batch entry points are console scripts of their own so that each can have a
rule of its own: ``vetted-op-tracker-batch`` always ``ask``, and only
``vetted-op-tracker-batch-unprompted``, which refuses any policy but ``none``,
ever ``allow`` (see the design note
docs/designs/2026-11-26-vetted-ops-batch-tracker-writes.md).
"""

import argparse
import contextlib
import hashlib
import json
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from . import cve_tool, procedures, tracker_backends, transient
from . import ops as ops_mod
from .config import Config, ConfigError, load
from .git_ops import check_policy_from_upstream, load_source, policy_from_checkout
from .safe_read import rename_regular_file, unlink_regular_file

EXIT_OK = 0
EXIT_POLICY = 3
#: As `cli.EXIT_UNLISTED`: an entry names a value the policy's [values] does not list.
EXIT_UNLISTED = 5


@dataclass(frozen=True)
class SingleCall:
    """The single-call machinery a batch reuses, handed in by `cli`.

    The dependency runs one way: `cli` imports this module and passes its own
    parameter validation, builder, dispatcher and file consumer here, so every
    batch entry goes through exactly the code one `vetted-op` call does, and
    this module imports nothing from `cli`.
    """

    validate: Callable[[ops_mod.Op, list[str], Config], tuple[dict[str, str], bytes | None]]
    build: Callable[[ops_mod.Op, dict[str, str], Config], object]
    dispatch: Callable[[ops_mod.Op, object, dict[str, str], bytes | None, argparse.Namespace, Config], int]
    consume: Callable[[ops_mod.Op, list[str], Config], None]
    reject_repeated_caller: Callable[[Sequence[str]], None]
    #: Prints one unlisted-value refusal (human line, then its JSON lines) for one entry.
    report_unlisted: Callable[..., None]


MANIFEST_VERSION = 1
#: Enough for a scan import's second phase (labels, rollups and board moves for
#: a few dozen findings); a longer list is split, so each summary stays readable.
MAX_ENTRIES = 200
#: The digest prefix the summary prints and ``--expect`` takes.
DIGEST_CHARS = 16

#: The private-tracker writes a batch may contain. Each builds a `gh` call on
#: ``--repo <tracker>`` / ``repos/<tracker>/…``, a procedure whose runner is
#: pinned to the tracker, a mutation on the policy's project board, or (on a
#: non-GitHub tracker) the backend's own call. Writes to the public upstream
#: repository, CVE allocation, the local tracker's push and the rest are absent
#: on purpose and keep one confirmation per call; the two outbound writes a
#: batch may still carry are `OUTBOUND_BATCHABLE`.
BATCHABLE = frozenset(
    {
        "issue-create",
        "issue-create-labeled",
        "issue-add-label",
        "issue-remove-label",
        "issue-set-milestone",
        "issue-add-assignee",
        "issue-remove-assignee",
        "issue-comment",
        "issue-edit-body",
        "issue-edit-title",
        "issue-close",
        "issue-reopen",
        "comment-update",
        "milestone-create",
        "milestone-close",
        "rollup-append",
        "rollup-amend-latest",
        "rollup-fold",
        "body-field-set",
        "board-add-item",
        "board-set-status",
        "board-set-area",
        "board-set-product",
        "board-clear-field",
        "board-archive-item",
    }
)
BOARD_OPS = frozenset(
    {
        "board-add-item",
        "board-set-status",
        "board-set-area",
        "board-set-product",
        "board-clear-field",
        "board-archive-item",
    }
)

#: The writes that leave the private tracker but may ride in a batch, each
#: checked against one fixed shape (`_check_outbound`): a comment on an advisory
#: of the policy's upstream repository, and a record push to the CVE tool that
#: can never move the record to ``PUBLIC``. They run only on the prompted entry
#: point. Allocating an id (``cve-allocate``) stays out, and publishing a record
#: is not a vetted operation at all.
OUTBOUND_BATCHABLE = frozenset({"advisory-comment", "cve-record-update"})

#: The record state a batch never pushes (see the module docstring).
_PUBLIC_STATE = "PUBLIC"

#: How many hex digits of a body's SHA-256 the summary shows.
_HASH_CHARS = 12
#: How many characters of an advisory comment's first line the summary shows.
_PREVIEW_CHARS = 72

_BOARD_PUBLIC_QUERY = "query($id:ID!){node(id:$id){... on ProjectV2{public}}}"

#: A manifest a run stopped in: ``<base>.stopped-at-<N>.json``, N the failed entry.
_STOPPED = re.compile(r"^(?P<base>.+?)(?:\.stopped-at-(?P<at>[1-9][0-9]{0,2}))?\.json$")


class BatchRefused(RuntimeError):
    """The batch as a whole is refused; nothing has run."""


class BatchUnlisted(BatchRefused):
    """Refused only because entries name values the policy's [values] does not list.

    ``unlisted`` holds each such entry's index and refusal, every one in the
    manifest, so the skill asks the user about all of them at once. ``config``
    is the policy the batch was checked against, which the report names.
    """

    def __init__(self, unlisted: Sequence[tuple[int, ops_mod.UnlistedValue]], config: Config) -> None:
        self.unlisted = tuple(unlisted)
        self.config = config
        super().__init__("; ".join(f"entry {index} ({exc.operation}): {exc}" for index, exc in self.unlisted))

    def report(self, caller: str, single: SingleCall) -> int:
        for index, exc in self.unlisted:
            single.report_unlisted(exc, caller, self.config, entry=index)
        return EXIT_UNLISTED


@dataclass(frozen=True)
class Entry:
    """One checked manifest entry, ready to run."""

    index: int
    op: ops_mod.Op
    raw: list[str]
    params: dict[str, str]
    body: bytes | None
    command: object
    #: Where an outbound entry writes, for the summary; empty for a tracker write.
    note: str = ""


@dataclass(frozen=True)
class Batch:
    """A checked manifest: its entries in order and the digest that binds them."""

    manifest: Path
    entries: tuple[Entry, ...]
    digest: str

    @property
    def short(self) -> str:
        return self.digest[:DIGEST_CHARS]

    @property
    def outbound(self) -> tuple[Entry, ...]:
        """The entries that write outside the private tracker."""
        return tuple(e for e in self.entries if e.op.name in OUTBOUND_BATCHABLE)


def _parse(data: bytes) -> list[tuple[str, list[str]]]:
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise BatchRefused(f"the manifest is not UTF-8 JSON: {exc}") from None
    if not isinstance(doc, dict) or set(doc) != {"version", "ops"}:
        raise BatchRefused("the manifest must be an object with exactly the keys 'version' and 'ops'")
    if doc["version"] != MANIFEST_VERSION:
        raise BatchRefused(f"manifest version must be {MANIFEST_VERSION}, got {doc['version']!r}")
    entries = doc["ops"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_ENTRIES:
        raise BatchRefused(f"'ops' must be a list of 1 to {MAX_ENTRIES} entries")
    parsed: list[tuple[str, list[str]]] = []
    for i, entry in enumerate(entries, 1):
        if not isinstance(entry, dict) or set(entry) != {"op", "params"}:
            raise BatchRefused(f"entry {i}: must be an object with exactly the keys 'op' and 'params'")
        name, params = entry["op"], entry["params"]
        if not isinstance(name, str) or not isinstance(params, list):
            raise BatchRefused(f"entry {i}: 'op' must be a string and 'params' a list")
        if not all(isinstance(p, str) for p in params):
            raise BatchRefused(f"entry {i}: every parameter must be a string")
        parsed.append((name, list(params)))
    return parsed


def _record_state(body: bytes | None) -> object:
    """The ``CNA_private.state`` a record push carries (single-call validation already parsed it)."""
    try:
        document = json.loads((body or b"").decode("utf-8"))
    except UnicodeDecodeError, ValueError:
        return None
    private = document.get("CNA_private") if isinstance(document, dict) else None
    return private.get("state") if isinstance(private, dict) else None


def _check_outbound(
    op: ops_mod.Op, command: object, params: dict[str, str], body: bytes | None, config: Config
) -> str:
    """Refuse an outbound entry whose built command is not its one fixed shape; return its summary note."""
    if not isinstance(command, list) or not all(isinstance(a, str) for a in command):
        raise BatchRefused(f"{op.name!r} did not build an argv")
    if op.name == "advisory-comment":
        upstream = config.as_mapping().get("upstream_repo")
        ghsa = params["ghsa"]
        expected = [
            "gh",
            "api",
            "--method",
            "POST",
            f"repos/{upstream}/security-advisories/{ghsa}/comments",
            "-F",
            f"body=@{params['body']}",
        ]
        if not upstream or command != expected:
            raise BatchRefused(f"{op.name!r} does not address an advisory of the upstream repository")
        return f"-> comment the reporter sees, on {upstream} advisory {ghsa}: {_preview(body)}"
    if op.name == "cve-record-update":
        expected = [
            "vulnogram-api-record-update",
            "--pmc",
            params["pmc"],
            "--cve-id",
            params["cve_id"],
            "--json-file",
            "-",
            "--no-promote-to-public",
        ]
        if not cve_tool.is_cve_tool_argv(command) or command[5:] != expected:
            raise BatchRefused(
                f"{op.name!r} is not the vetted record push with --no-promote-to-public and no override flag"
            )
        state = _record_state(body)
        if isinstance(state, str) and state.strip().upper() == _PUBLIC_STATE:
            raise BatchRefused(
                f"the record for {params['cve_id']} carries CNA_private.state = {state!r}; a batch never "
                "pushes a record to PUBLIC (the CVE tool administrators make that move, and it is the "
                "cve.org submission): regenerate it at READY"
            )
        shown = state if isinstance(state, str) else "(none)"
        return f"-> CVE tool record {params['cve_id']} ({params['pmc']}), state {shown}, never to PUBLIC"
    raise BatchRefused(f"{op.name!r} is not an outbound write a batch may carry")  # pragma: no cover


def _check_target(op: ops_mod.Op, command: object, config: Config) -> None:
    """Refuse a built command that does not address the private tracker or its board."""
    if isinstance(command, tracker_backends.BackendCall):
        return  # a non-GitHub tracker: the backend call reaches nothing else
    if op.backend == "procedure":
        if not isinstance(command, procedures.Plan) or command.tracker != config.tracker_repo:
            raise BatchRefused(f"{op.name!r} did not plan against the tracker")
        return
    if op.backend != "gh" or not isinstance(command, list) or command[:1] != ["gh"] or len(command) < 3:
        raise BatchRefused(f"{op.name!r} did not build a gh call")
    tracker = config.tracker_repo
    if op.name in BOARD_OPS:
        board = config.as_mapping().get("board_project_id")
        if command[1:3] != ["api", "graphql"] or not board or f"project={board}" not in command:
            raise BatchRefused(f"{op.name!r} does not address the policy's project board")
        return
    if command[1] == "issue":
        repos = [command[i + 1] for i, a in enumerate(command[:-1]) if a in ("--repo", "-R")]
        if repos != [tracker]:
            raise BatchRefused(f"{op.name!r} does not address the tracker {tracker!r}")
        return
    if command[1] == "api":
        paths = [a for a in command[2:] if a.startswith("repos/")]
        if not paths or not all(p.startswith(f"repos/{tracker}/") for p in paths):
            raise BatchRefused(f"{op.name!r} does not address the tracker {tracker!r}")
        return
    raise BatchRefused(f"{op.name!r} built a gh {command[1]!r} call, not a tracker write")


def _destination(config: Config) -> bytes:
    """The policy identity and everything in it that decides where a batch writes."""
    backend = config.tracker_backend
    return json.dumps(
        {
            "policy_sha256": config.policy_sha256,
            "tracker_repo": config.tracker_repo,
            "tracker_backend": dict(sorted(vars(backend).items())) if backend is not None else "github",
            "board_project_id": config.as_mapping().get("board_project_id"),
            "workspace": str(config.workspace),
            "private_tracker_writes": config.private_tracker_writes,
        },
        sort_keys=True,
        default=str,
    ).encode("utf-8")


def _built(command: object) -> bytes:
    """A canonical form of one entry's built command, for the digest."""
    if isinstance(command, tracker_backends.BackendCall):
        shape: object = {"backend": command.op, "argv": command.argv}
    elif isinstance(command, procedures.Plan):
        shape = {
            "procedure": command.op,
            "tracker": command.tracker,
            "params": dict(sorted(command.params.items())),
        }
    else:
        shape = {"argv": command}
    return json.dumps(shape, sort_keys=True, default=str).encode("utf-8")


def check(config: Config, caller: str, manifest: str, single: SingleCall) -> Batch:
    """Check every entry of the manifest at ``manifest``; refuse the whole batch on any fault."""
    if config.private_tracker_writes == "each":
        raise BatchRefused(
            "batching is off: the policy sets [approval] private_tracker_writes = 'each' (the default), "
            "so every tracker write keeps its own confirmation; run each one through vetted-op-tracker "
            "or vetted-op, or ask the user to set it to 'batch' and re-approve the policy"
        )
    if config.tracker_repo is None and config.tracker_backend is None:
        raise BatchRefused("the policy declares no tracker, so there is nothing a batch may write to")
    if not manifest.endswith(".json"):
        raise BatchRefused(f"the manifest must be a .json file: {manifest!r}")
    try:
        data = ops_mod.read_body(manifest, workspace=config.workspace)
    except ops_mod.ParamError as exc:
        raise BatchRefused(f"manifest: {exc}") from None
    items = _parse(data)
    permitted = config.ops_for(caller)

    digest = hashlib.sha256(b"vetted-ops-batch/2\0")

    def feed(part: bytes) -> None:
        digest.update(len(part).to_bytes(8, "big") + part)

    # The destination first: the same manifest checked under one approved
    # policy and run under another (another tracker, board or workspace) does
    # not match.
    feed(_destination(config))
    feed(data)
    entries: list[Entry] = []
    # Unlisted values are collected across the whole manifest (any other fault
    # still refuses at once), so the user is asked about all of them together.
    unlisted: list[tuple[int, ops_mod.UnlistedValue]] = []
    for index, (name, values) in enumerate(items, 1):
        try:
            op = ops_mod.resolve(name)
            if name not in BATCHABLE | OUTBOUND_BATCHABLE or not op.writes:
                raise BatchRefused(
                    f"{name!r} is not a private-tracker write, nor an advisory comment or record push, "
                    "so it cannot be batched; run it on its own, where it keeps its own confirmation"
                )
            if name not in permitted:
                raise BatchRefused(f"caller {caller!r} is not permitted to run {name!r}")
            params, body = single.validate(op, values, config)
            command = single.build(op, params, config)
            note = ""
            if name in OUTBOUND_BATCHABLE:
                note = _check_outbound(op, command, params, body, config)
            else:
                _check_target(op, command, config)
        except ops_mod.UnlistedValue as exc:
            unlisted.append((index, exc))
            continue
        except (BatchRefused, ops_mod.ParamError, ConfigError) as exc:
            raise BatchRefused(f"entry {index} ({name}): {exc}") from None
        if unlisted:
            continue  # refused anyway; keep checking only to find the other unlisted values
        for part in [body or b"", *(params[t].encode("utf-8") for t in op.title_files)]:
            feed(part)
        # What runs is what was summarised: the built command itself.
        feed(_built(command))
        entries.append(Entry(index, op, list(values), params, body, command, note))
    if unlisted:
        raise BatchUnlisted(unlisted, config)
    return Batch(Path(manifest), tuple(entries), digest.hexdigest())


def confirm_private(config: Config, batch: Batch, exec_fn: procedures.ExecFn | None = None) -> str:
    """Refuse unless the tracker (and a board the batch touches) is private; return a one-line note.

    On GitHub this asks the forge rather than trusting the policy: a tracker
    pointed at a public repository by mistake would otherwise publish a batch of
    pre-disclosure text in one confirmation. A non-GitHub tracker is private by
    the security-tracker contract (a Jira security level, a local folder).
    """
    if config.tracker_backend is not None:
        return f"{config.tracker_backend.platform} tracker (private by contract)"
    # Reads only, so a connect-time failure is retried like a batch entry's.
    run = exec_fn or transient.Retry().wrap(procedures.subprocess_exec)
    tracker = config.tracker_repo
    code, out, _ = run(["gh", "api", f"repos/{tracker}", "--jq", ".private"], None)
    if code != 0 or out.strip() != b"true":
        raise BatchRefused(
            f"could not confirm that {tracker} is a private repository; a batch writes only to a private tracker"
        )
    note = f"{tracker} (private: confirmed)"
    if any(e.op.name in BOARD_OPS for e in batch.entries):
        board = str(config.as_mapping().get("board_project_id"))
        code, out, _ = run(
            [
                "gh",
                "api",
                "graphql",
                "-F",
                f"id={board}",
                "-f",
                f"query={_BOARD_PUBLIC_QUERY}",
                "--jq",
                ".data.node.public",
            ],
            None,
        )
        if code != 0 or out.strip() != b"false":
            raise BatchRefused("could not confirm that the project board is not public")
        note += ", board not public: confirmed"
    return note


def _preview(body: bytes | None) -> str:
    """An advisory comment's first non-blank line, printable and cut short, as a JSON string."""
    text = (body or b"").decode("utf-8", "replace")
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    first = "".join(c if c.isprintable() else "?" for c in first)
    if len(first) > _PREVIEW_CHARS:
        first = first[: _PREVIEW_CHARS - 1] + "…"
    return json.dumps(first, ensure_ascii=False)


def _shown(entry: Entry) -> str:
    parts = []
    for name, raw in zip(entry.op.params, entry.raw, strict=True):
        if name in entry.op.body_files:
            data = entry.body or b""
            sha = hashlib.sha256(data).hexdigest()[:_HASH_CHARS]
            parts.append(f"{name}=<file, {len(data)} bytes, sha256 {sha}>")
        elif name in entry.op.title_files:
            parts.append(f"{name}=<file, {len(entry.params[name])} chars>")
        else:
            parts.append(f"{name}={raw}")
    shown = f"{entry.op.name}  " + "  ".join(parts)
    return f"{shown}  {entry.note}" if entry.note else shown


def summary(batch: Batch, caller: str, where: str) -> str:
    """The text the user approves: every entry, bodies by size and hash, and the digest.

    An entry that writes outside the private tracker also says where (``->``):
    an advisory comment with its first line, a record push with the state it
    carries.
    """
    total = len(batch.entries)
    outbound = len(batch.outbound)
    if outbound:
        head = (
            f"batch {batch.short}: {total} write(s) as {caller}: {total - outbound} private-tracker write(s) "
            f"on {where}, and {outbound} outside the tracker (marked ->)"
        )
    else:
        head = f"batch {batch.short}: {total} private-tracker write(s) on {where}, as {caller}"
    lines = [head]
    lines += [f"  {e.index:>3}. {_shown(e)}" for e in batch.entries]
    return "\n".join(lines)


def stopped_at(manifest: Path) -> int | None:
    """The entry a previous run of this manifest stopped at (from its name), or None for a fresh one."""
    match = _STOPPED.match(manifest.name)
    return int(match["at"]) if match and match["at"] else None


def check_start(batch: Batch, start_at: int | None) -> int:
    """The entry to start from: refuse a stopped manifest run from the start, or past either end."""
    stopped = stopped_at(batch.manifest)
    floor = stopped or 1
    if start_at is None:
        # Even at entry 1: its outcome may be unknown, so the resume is always explicit.
        if stopped is not None:
            raise BatchRefused(
                f"a run of this manifest stopped at entry {floor}, so it is not run from the start again; "
                f"resume with --start-at {floor} (or later, once the tracker shows that entry took effect)"
            )
        return 1
    if not floor <= start_at <= len(batch.entries):
        raise BatchRefused(
            f"--start-at must be between {floor} and {len(batch.entries)} for this manifest, got {start_at}"
            + (f" (it stopped at entry {floor}; entries before it already ran)" if stopped else "")
        )
    return start_at


def run(
    batch: Batch,
    config: Config,
    single: SingleCall,
    out: TextIO | None = None,
    *,
    start_at: int = 1,
    retry: Callable[[], transient.Retry] = transient.Retry,
) -> int:
    """Run the entries in order from ``start_at``; stop at the first that fails and report what ran.

    Each entry gets a fresh `transient.Retry`, so its ``gh`` calls are retried
    when they fail before a request was sent, and never otherwise. When an
    entry still fails, its outcome is **unknown** unless its first call never
    reached GitHub: a write can land and still exit non-zero (a timeout, a
    dropped connection, a procedure whose write went through before a later
    read failed). The report says which, and how to resume; the caller reads
    the tracker before resuming at an entry whose outcome is unknown. Body and
    title files are consumed only once every entry succeeded, so after a stop
    each one is still there for the resumed run.
    """
    stream = out or sys.stdout
    total = len(batch.entries)
    resumed = stopped_at(batch.manifest) is not None
    todo = batch.entries[start_at - 1 :]
    if start_at > 1:
        print(f"resuming at entry {start_at}: entries 1-{start_at - 1} are skipped", file=stream, flush=True)
    for entry in todo:
        print(f"[{entry.index}/{total}] {_shown(entry)}", file=stream, flush=True)
        attempts = retry()
        ns = argparse.Namespace(dry_run=False, save=None, retry=attempts)
        try:
            code = single.dispatch(entry.op, entry.command, entry.params, entry.body, ns, config)
            not_sent = attempts.not_sent
        except ops_mod.ParamError as exc:
            # Refused before anything ran.
            print(f"vetted-op: refused: {exc}", file=sys.stderr)
            code, not_sent = EXIT_POLICY, True
        if code != EXIT_OK:
            _stopped(batch, config, entry, start_at=start_at, not_sent=not_sent, stream=stream)
            return code
    # Every entry succeeded: only now are its files, and the manifest, spent.
    # The entries a resume skipped ran in the stopped run (or, for the entry it
    # stopped at, were found to have taken effect), so theirs are spent too.
    for entry in batch.entries if resumed else todo:
        single.consume(entry.op, entry.raw, config)
    _remove_manifest(batch, config)
    done: dict[str, object] = {"batch": "done", "digest": batch.short, "ran": len(todo), "total": total}
    if start_at > 1:
        done["skipped"] = list(range(1, start_at))
    print(json.dumps(done), file=stream)
    return EXIT_OK


def _stopped(
    batch: Batch, config: Config, entry: Entry, *, start_at: int, not_sent: bool, stream: TextIO
) -> None:
    """Report a stop and keep the manifest under its stopped name, so it can be resumed but not rerun."""
    total = len(batch.entries)
    i = entry.index
    # The manifest keeps its bytes (and so its digest) under a name that
    # records where it stopped; if it cannot be renamed it goes, as before
    # resuming existed: rerunning it would repeat the entries that succeeded.
    kept = _rename_stopped(batch, config, i)
    resume: dict[str, object] | None = None
    if kept is not None:
        if not_sent:
            resume = {"manifest": str(kept), "start_at": i}
        else:
            resume = {
                "manifest": str(kept),
                "start_at_if_not_landed": i,
                "start_at_if_landed": i + 1 if i < total else None,
            }
    report: dict[str, object] = {
        "batch": "stopped",
        "digest": batch.short,
        "succeeded": [e.index for e in batch.entries[start_at - 1 : i - 1]],
        "unknown": i,
        "op": entry.op.name,
        "not_run": [e.index for e in batch.entries[i:]],
        "total": total,
        "failed_before_request": not_sent,
        "resume": resume,
    }
    if start_at > 1:
        report["skipped"] = list(range(1, start_at))
    print(json.dumps(report), file=stream, flush=True)
    if not_sent:
        print(
            f"vetted-op: entry {i} ({entry.op.name}) failed before reaching GitHub, so it did not take effect",
            file=sys.stderr,
        )
    else:
        print(
            f"vetted-op: entry {i} ({entry.op.name}) failed and its outcome is unknown; "
            f"read {_read_back(entry)} to see whether it took effect before proposing it again",
            file=sys.stderr,
        )
    if resume is not None:
        how = (
            f"--start-at {i}"
            if not_sent
            else f"--start-at {i} if it did not take effect"
            + (f", or --start-at {i + 1} if it did" if i < total else "")
        )
        print(
            f"vetted-op: to resume, run the same batch command with {how} on {kept} "
            "(the same --expect digest: the manifest is unchanged)",
            file=sys.stderr,
        )


def _read_back(entry: Entry) -> str:
    """Where to look for an entry's effect after an unknown outcome."""
    if entry.op.name == "advisory-comment":
        return "the advisory's comments (advisory-comments)"
    if entry.op.name == "cve-record-update":
        return "the record (cve-record-fetch)"
    return "the tracker"


def _rename_stopped(batch: Batch, config: Config, at: int) -> Path | None:
    match = _STOPPED.match(batch.manifest.name)
    base = match["base"] if match else batch.manifest.stem
    new_name = f"{base}.stopped-at-{at}.json"
    kept: Path | None = None
    if new_name == batch.manifest.name:
        kept = batch.manifest
    else:
        with contextlib.suppress(OSError, ops_mod.ParamError):
            kept = rename_regular_file(batch.manifest, new_name, ops_mod.checked_workspace(config.workspace))
    if kept is None:
        _remove_manifest(batch, config)
    return kept


def _remove_manifest(batch: Batch, config: Config) -> None:
    with contextlib.suppress(OSError, ops_mod.ParamError):
        unlink_regular_file(batch.manifest, ops_mod.checked_workspace(config.workspace))


def load_policy(policy_from: Path | None) -> Config:
    """The approved policy a batch acts on, discovered as the single-call dispatchers find it.

    Without ``--policy-from``, from the working directory. With it, under the same
    confinement as `vetted-op`: the directory must be a checkout the operator lists
    in their own operator-git.toml (checked as text before the file system is
    touched), and the approved policy found there must list that checkout for its
    upstream. Each step is the dispatcher's own (`git_ops`), and the discovery
    in the middle runs through `policy_source` — the resolution `agent-guard`
    checks a label write's target with.
    """
    if policy_from is None:
        return load(None, approved_only=True)
    base = policy_from_checkout(policy_from)
    config = load(None, approved_only=True, source=load_source(base))
    check_policy_from_upstream(config, base)
    return config


def check_main(caller: str, manifest: str, policy_from: Path | None, single: SingleCall) -> int:
    """``vetted-op-read batch-check``: check and summarise, run nothing."""
    try:
        config = load_policy(policy_from)
        batch = check(config, caller, manifest, single)
        where = confirm_private(config, batch)
    except BatchUnlisted as exc:
        return exc.report(caller, single)
    except (BatchRefused, ConfigError) as exc:
        print(f"vetted-op: refused: {exc}", file=sys.stderr)
        return EXIT_POLICY
    print(summary(batch, caller, where))
    report: dict[str, object] = {"digest": batch.short, "entries": len(batch.entries), "approved": True}
    if batch.outbound:
        # Only the prompted entry point runs it, whatever the policy's mode.
        report["outside_tracker"] = len(batch.outbound)
        report["prompted_only"] = True
    print(json.dumps(report))
    return EXIT_OK


#: The batch entry point an adopter may put in `allow`; it runs only a `none` policy.
UNPROMPTED_PROG = "vetted-op-tracker-batch-unprompted"


def main(argv: Sequence[str] | None, *, single: SingleCall, unprompted: bool = False) -> int:
    """The body of the `vetted-op-tracker-batch` console script (and, with ``unprompted``, its allowable twin).

    The console scripts themselves are `cli.main_batch` and `cli.main_batch_unprompted`,
    which pass `cli`'s single-call machinery in as ``single``.
    """
    raw = list(sys.argv[1:] if argv is None else argv)
    prog = UNPROMPTED_PROG if unprompted else "vetted-op-tracker-batch"
    # allow_abbrev=False, as every other vetted-ops parser: the repeated-option
    # checks below count exact spellings, so `--policy-f` or `--call` must never
    # parse as `--policy-from` or `--caller`.
    parser = argparse.ArgumentParser(
        prog=prog,
        allow_abbrev=False,
        description=(
            "Run a checked manifest of private-tracker writes, in order, without a prompt; "
            "only for a policy that sets [approval] private_tracker_writes = 'none'."
            if unprompted
            else "Run a checked manifest of private-tracker writes, in order, under one confirmation."
        ),
    )
    parser.add_argument("--caller", required=True, help="the skill invoking this batch")
    parser.add_argument(
        "--expect", required=True, help="the digest `vetted-op-read batch-check` printed for this manifest"
    )
    parser.add_argument(
        "--policy-from",
        metavar="DIR",
        type=Path,
        default=None,
        help="discover the approved policy from this checkout, listed in your operator-git.toml, "
        "instead of the working directory",
    )
    parser.add_argument(
        "--start-at",
        metavar="N",
        type=int,
        default=None,
        help="resume a stopped batch at entry N (the one its stop report names); "
        "the digest is still that of the whole manifest",
    )
    parser.add_argument("manifest", help="the manifest, a .json file in the workspace")
    args = parser.parse_args(raw)
    try:
        single.reject_repeated_caller(raw)
        # argparse keeps the last of a repeated option; like `vetted-op`, refuse it.
        for option in ("--policy-from", "--start-at"):
            if sum(1 for a in raw if a == option or a.startswith(f"{option}=")) > 1:
                raise BatchRefused(f"{option} given more than once")
        config = load_policy(args.policy_from)
        # Ahead of everything else: this entry point may run with no prompt at
        # all, so whichever approved policy the caller selected (by --policy-from
        # or cd) must be one whose adopter chose that. A `batch` policy asked for
        # a prompt per batch, and that prompt lives on the other entry point.
        if unprompted and config.private_tracker_writes != "none":
            raise BatchRefused(
                f"{prog} runs only a policy that sets [approval] private_tracker_writes = 'none'; "
                f"this one sets {config.private_tracker_writes!r}, so run the batch through "
                "vetted-op-tracker-batch, which keeps its confirmation"
            )
        batch = check(config, args.caller, args.manifest, single)
        # An advisory comment reaches the reporter and a record push reaches the
        # CVE tool: neither runs without the prompt, even under `none`.
        if unprompted and batch.outbound:
            names = sorted({e.op.name for e in batch.outbound})
            raise BatchRefused(
                f"{prog} runs only private-tracker writes, and this manifest also carries {names}; "
                "run it through vetted-op-tracker-batch, which keeps its confirmation"
            )
        if args.expect not in (batch.short, batch.digest):
            raise BatchRefused(
                "the manifest, a file it names, or the policy it acts under changed since it was checked "
                f"(digest {batch.short}, "
                f"expected {args.expect}); run batch-check again and show the user the new summary"
            )
        # Only entries of the approved manifest, and never again the ones a
        # stopped run already got through.
        start_at = check_start(batch, args.start_at)
        where = confirm_private(config, batch)
    except BatchUnlisted as exc:
        return exc.report(args.caller, single)
    except (BatchRefused, ConfigError, ops_mod.ParamError) as exc:
        print(f"vetted-op: refused: {exc}", file=sys.stderr)
        return EXIT_POLICY
    print(summary(batch, args.caller, where), flush=True)
    return run(batch, config, single, start_at=start_at)


__all__ = [
    "BATCHABLE",
    "OUTBOUND_BATCHABLE",
    "Batch",
    "BatchRefused",
    "BatchUnlisted",
    "SingleCall",
    "check",
    "check_start",
    "confirm_private",
    "main",
    "run",
    "summary",
]
