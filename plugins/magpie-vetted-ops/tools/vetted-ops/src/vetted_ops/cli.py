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
The dispatcher.

``vetted-op --caller <name> <operation> [param …]``       (reads and writes)
``vetted-op-read --caller <name> <operation> [param …]``  (reads only, by construction)
``vetted-op-tracker --caller <name> <operation> [param …]``  (tracker procedures only, by construction)
``vetted-op-read approval-status``  (whether the discovered policy is an approved copy; JSON)
``vetted-op-read source``  (what ~/.claude/magpie/vetted-ops is: plugin, copy or checkout; JSON)
``vetted-op-read --caller <name> batch-check <manifest.json>``  (check a tracker-write batch; runs nothing)

Everything the caller supplies is a *parameter*, never a fragment of a command.
The operation name selects a builder from the closed catalogue; the builder
returns an argv list; the argv list is executed without a shell. There is no
path by which a parameter becomes an argument to ``gh`` that the catalogue did
not put there.

**Where the privilege boundary is, and where it is not.** ``--caller`` is an
argv string chosen by whoever runs the command. If that is an agent, the agent
picks its own caller name, so ``--caller`` scopes a *cooperating* skill to least
privilege — it is not a boundary against a confused or hostile one, and must
never be described as one.

The boundary is the **entry point**, because the entry point is what a harness
permission rule keys on and argv cannot change which binary is running.
``vetted-op-read`` refuses every write operation in the catalogue before it
looks at policy at all, so it is safe to allowlist outright. ``vetted-op`` can
write and therefore has to keep whatever confirmation the harness puts in front
of it. Splitting them is the whole point: it lets the read path lose its prompts
without the write path losing its gate.

``vetted-op-tracker`` applies the same idea to the sandbox rather than to the
prompt. It refuses everything except the ``procedure`` operations — the status
rollup and body-field procedures, whose runner refuses any ``gh`` call outside
``repos/<tracker>/`` — so it can be excluded from the sandbox (where ``gh``
cannot verify TLS) while its writes keep their confirmation.
"""

import argparse
import functools
import http.client
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from pathlib import Path

from . import (
    agent_identity,
    cve_tool,
    discussions,
    host_probes,
    identity_http,
    procedures,
    programs,
    tracker_backends,
    transient,
    trust,
    wiki,
)
from . import batch as batch_mod
from . import ops as ops_mod
from .config import (
    DEFAULT_LABEL_GUARDS,
    Config,
    ConfigError,
    approval_status,
    describe,
    load,
    unapproved_policy_error,
)
from .safe_read import unlink_regular_file

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_POLICY = 3
EXIT_COMMAND = 4
#: A well-formed value the policy's [values] allowlist does not list: the one
#: refusal a skill recovers from by asking the user (see `report_unlisted`).
EXIT_UNLISTED = 5

#: The `vetted-op-read` subcommand that reports whether the discovered policy is approved.
APPROVAL_STATUS = "approval-status"
SOURCE = "source"
#: The `vetted-op-read` subcommand that reports the secure-setup facts the sandbox hides (host_probes.py).
HOST_PROBES = "host-probes"
#: The `vetted-op-read` subcommand that checks a tracker-write batch (see batch.py).
BATCH_CHECK = "batch-check"


def _with_safe_path(entry: Callable[..., int]) -> Callable[..., int]:
    """Run an entry point with ``PATH`` reduced to the directories programs are started from (programs.py)."""

    @functools.wraps(entry)
    def run(*args: object, **kwargs: object) -> int:
        try:
            programs.restrict_path()
            return entry(*args, **kwargs)
        except FileNotFoundError as exc:
            if not isinstance(exc, programs.ProgramMissing) and exc.filename not in programs.PROGRAMS:
                raise
            print(f"vetted-op: refused: {programs.explain(exc)}", file=sys.stderr)
            return EXIT_POLICY

    return run


def _upstream_label_names(config: Config) -> Callable[[], list[str]]:
    """
    Read the upstream's label names, through the `upstream-label-list` read, when first asked.

    Any failure to read or parse refuses the label: an unknown list never admits one.
    """

    def names() -> list[str]:
        op = ops_mod.resolve("upstream-label-list")
        argv = build_argv(op, {}, config)
        if not isinstance(argv, list):
            raise ops_mod.ParamError("the upstream's labels cannot be listed on this tracker backend")
        done = subprocess.run(argv, check=False, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if done.returncode != 0:
            raise ops_mod.ParamError("could not list the upstream's labels to check the label against")
        try:
            rows = json.loads(done.stdout)
            return [row["name"] for row in rows if isinstance(row.get("name"), str)]
        except (ValueError, TypeError, AttributeError) as exc:
            raise ops_mod.ParamError(f"could not read the upstream's label list: {exc}") from None

    return names


def _validate_params(
    op: ops_mod.Op, values: list[str], config: Config
) -> tuple[dict[str, str], bytes | None]:
    if len(values) != len(op.params):
        raise ops_mod.ParamError(
            f"operation {op.name!r} takes {len(op.params)} parameter(s) "
            f"({', '.join(op.params) or 'none'}), got {len(values)}"
        )

    resolved: dict[str, str] = {}
    body: bytes | None = None
    for name, raw in zip(op.params, values, strict=True):
        # A parameter is never an option. Rejecting a leading dash removes the
        # whole class of "smuggle a flag into gh" tricks before any validator
        # even runs.
        if raw.startswith("-"):
            raise ops_mod.ParamError(f"parameter {name!r} may not start with '-': {raw!r}")

        if name in op.enums:
            key = op.enums[name]
            # A missing [values] key stays a ConfigError (exit 3): the policy is
            # incomplete, which is not something one approved value fixes.
            allowed, patterns = config.enum_values(key), config.enum_patterns(key)
            if key == "upstream_labels":
                # A read only filters by a label; a write is what can start CI or a merge.
                validate = ops_mod.upstream_label(
                    allowed,
                    patterns,
                    config.label_guards() if op.writes else (),
                    _upstream_label_names(config) if config.labels_from_repo() else None,
                )
            else:
                validate = ops_mod.enum(allowed, patterns)
            try:
                resolved[name] = validate(raw)
            except ops_mod.ParamError as exc:
                # Only a plain name is a candidate for the policy; anything else
                # (a control character, a quote, 101 characters) stays malformed.
                if not ops_mod.plain_value(raw):
                    raise
                raise ops_mod.UnlistedValue(
                    operation=op.name, parameter=name, key=key, values=[raw], detail=str(exc)
                ) from None
            if name == "pmc":
                # A listed PMC still has to be a PMC name: it becomes a token file name.
                resolved[name] = ops_mod.pmc(resolved[name])
        elif name in op.validators:
            resolved[name] = op.validators[name](raw)
        elif name in op.body_files:
            # Read the content here and hand `gh` a "-" so it takes the body on
            # stdin. The bytes that were validated are then, necessarily, the
            # bytes that get published — there is no second open to race.
            if body is not None:
                raise ops_mod.ParamError(
                    f"operation {op.name!r} declares more than one body parameter; "
                    f"the dispatcher pipes exactly one body on stdin"
                )
            body = ops_mod.read_body(raw, workspace=config.workspace)
            resolved[name] = "-"
        elif name in op.title_files:
            resolved[name] = ops_mod.read_title(raw, workspace=config.workspace)
        elif (
            name == "number"
            and config.tracker_backend is not None
            and tracker_backends.is_tracker_op(op.name)
        ):
            # A non-GitHub tracker's IDs are the backend's own (SEC-0012, FOOSEC-12).
            resolved[name] = ops_mod.tracker_id(raw)
        elif name == "number":
            resolved[name] = ops_mod.number(raw)
        elif name in {"comment_id", "run_id"}:
            resolved[name] = ops_mod.database_id(raw)
        elif name in {"ref", "base", "head", "prefix"}:
            resolved[name] = ops_mod.ref(raw)
        elif name == "path":
            resolved[name] = ops_mod.repo_path(raw)
        elif name == "login":
            resolved[name] = ops_mod.login(raw)
        elif name == "team":
            resolved[name] = ops_mod.team(raw)
        elif name == "labels":
            resolved[name] = raw  # Validated against policy by the operation builder.
        elif name == "title":
            resolved[name] = ops_mod.title(raw)
        elif name == "thread":
            resolved[name] = ops_mod.mail_thread(raw)
        elif name == "query":
            resolved[name] = ops_mod.query(raw)
        elif name == "ids":
            resolved[name] = ops_mod.literal_ids(raw)
        elif name == "attachment":
            resolved[name] = ops_mod.attachment_name(raw)
        elif name == "ghsa":
            resolved[name] = ops_mod.ghsa(raw)
        elif name in {"item_id", "content_id"}:
            resolved[name] = ops_mod.node_id(raw)
        elif name == "vuln_id":
            resolved[name] = ops_mod.vuln_id(raw)
        elif name == "package_name":
            resolved[name] = ops_mod.package_name(raw)
        elif name == "version":
            resolved[name] = ops_mod.version(raw)
        elif name == "commit_hash":
            resolved[name] = ops_mod.commit_hash(raw)
        elif name == "cve_id":
            resolved[name] = ops_mod.cve_id(raw)
        elif name == "pmc":
            resolved[name] = ops_mod.pmc(raw)
        elif name == "date":
            resolved[name] = ops_mod.date(raw)
        elif name == "year":
            resolved[name] = ops_mod.year(raw)
        elif name == "month":
            resolved[name] = ops_mod.month(raw)
        elif name == "since":
            resolved[name] = ops_mod.since(raw)
        elif name == "cursor":
            resolved[name] = ops_mod.cursor(raw)
        elif name == "action":
            resolved[name] = ops_mod.action(raw)
        elif name == "field":
            resolved[name] = ops_mod.field_name(raw)
        elif name == "board_field":
            resolved[name] = ops_mod.board_field(raw)
        elif name == "name":
            resolved[name] = ops_mod.report_name(raw)
        elif name == "plan":
            resolved[name] = ops_mod.plan_name(raw)
        else:  # pragma: no cover - guarded by the catalogue test
            raise ops_mod.ParamError(f"operation {op.name!r} declares unknown parameter {name!r}")
    if op.name == "cve-record-update" and body is not None:
        # The record is pushed to the id on the command line; its own id has to be
        # that one, so content written for one record never lands on another.
        ops_mod.check_cve_record(body, resolved["cve_id"])
    if op.check_body is not None and body is not None:
        # The operation's own shape check (a ruleset or environment document),
        # on the same bytes that will travel on stdin. It also sees the policy's
        # upstream repo, for a body that has to name it (`asf-allowlist-report`).
        op.check_body(body, {**resolved, "upstream_repo": config.upstream_repo})
    return resolved, body


def report_unlisted(
    exc: ops_mod.UnlistedValue, caller: str | None, config: Config, *, entry: int | None = None
) -> None:
    """Print an unlisted-value refusal: the human line, then one JSON object line per value.

    Both go to stderr. A skill parses the JSON lines (each starts with ``{``),
    never the prose, and asks the user whether to add the value to the named
    ``[values]`` key or skip the write; it never edits the policy itself.
    """
    where = f"entry {entry} ({exc.operation}): " if entry is not None else ""
    print(f"vetted-op: refused: {where}{exc}", file=sys.stderr)
    approved = config.approved_copy()
    for record in exc.records(
        caller=caller,
        policy=str(config.policy_path) if config.policy_path is not None else None,
        approved_copy=str(approved) if approved is not None else None,
        entry=entry,
    ):
        print(json.dumps(record), file=sys.stderr)


def _without_file_titles(op: ops_mod.Op, params: dict[str, str], command: list[str]) -> list[str]:
    """A dry run's argv for display: like a body, a title read from a file shows only as its size."""
    hidden = {
        f"title={params[name]}": f"title=<from file, {len(params[name])} chars>" for name in op.title_files
    }
    return [hidden.get(argument, argument) for argument in command]


def build_argv(
    op: ops_mod.Op, params: dict[str, str], config: Config
) -> list[str] | dict[str, object] | procedures.Plan | wiki.WikiPlan | tracker_backends.BackendCall:
    # A non-GitHub security tracker: every tracker operation becomes a call of
    # that backend's CLI. The gh builder never runs, so nothing can fall back to
    # a GitHub repository; operations with no counterpart refuse by name.
    backend = config.tracker_backend
    if backend is not None and tracker_backends.is_tracker_op(op.name):
        call = tracker_backends.translate(backend, op.name, params)
        if call.argv[:4] != ["uv", "run", "--quiet", "--directory"]:  # pragma: no cover
            raise ops_mod.ParamError(f"operation {op.name!r} produced a malformed backend argv")
        return call
    result = op.build(config.as_mapping(), **params)
    if op.backend == "gh":
        if not isinstance(result, list) or not all(isinstance(a, str) for a in result):
            raise ops_mod.ParamError(f"operation {op.name!r} produced a malformed argv")
        if result[0] != "gh":
            raise ops_mod.ParamError(f"operation {op.name!r} tried to run {result[0]!r}, not gh")
    elif op.backend == "http-read":
        if not isinstance(result, dict):
            raise ops_mod.ParamError(f"operation {op.name!r} produced a malformed request descriptor")
    elif op.backend == "procedure":
        if not isinstance(result, procedures.Plan):
            raise ops_mod.ParamError(f"operation {op.name!r} produced a malformed procedure plan")
        if result.tracker != config.tracker_repo:
            raise ops_mod.ParamError(f"operation {op.name!r} planned against a repo other than the tracker")
    elif op.backend == "wiki":
        if not isinstance(result, wiki.WikiPlan):
            raise ops_mod.ParamError(f"operation {op.name!r} produced a malformed wiki plan")
        if result.tracker != config.tracker_repo:
            raise ops_mod.ParamError(f"operation {op.name!r} planned against a wiki other than the tracker's")
    elif op.backend == "tracker-cli":  # pragma: no cover - its builder always refuses on GitHub
        raise ops_mod.ParamError(f"operation {op.name!r} needs a non-GitHub security tracker")
    elif op.backend == "cve-tool":
        if (
            not isinstance(result, list)
            or not all(isinstance(a, str) for a in result)
            or not cve_tool.is_cve_tool_argv(result)
        ):
            raise ops_mod.ParamError(f"operation {op.name!r} produced a malformed CVE-tool argv")
    elif op.backend == "discussions":
        if (
            not isinstance(result, list)
            or not all(isinstance(a, str) for a in result)
            or not discussions.is_argv(result)
        ):
            raise ops_mod.ParamError(f"operation {op.name!r} produced a malformed Discussions argv")
    else:
        raise ops_mod.ParamError(f"operation {op.name!r} has unknown backend {op.backend!r}")
    return result


def _reject_repeated_caller(argv: Sequence[str]) -> None:
    """
    Refuse a second ``--caller``.

    argparse keeps the last occurrence, so ``--caller read-only … --caller
    privileged`` resolves to the privileged one while still matching a
    permission rule written against the read-only prefix. That turns a
    prefix-matched allow rule into a bypass, so repetition is an error rather
    than a last-wins convenience.

    Counting the exact spelling is enough because the parser is built with
    ``allow_abbrev=False``: a prefix such as ``--call`` never parses at all.
    """
    seen = sum(1 for a in argv if a == "--caller" or a.startswith("--caller="))
    if seen > 1:
        raise ops_mod.ParamError(
            "--caller given more than once; it selects the policy entry and must be unambiguous"
        )


def _entry_point_admits(
    op: ops_mod.Op, *, read_only: bool, tracker_only: bool, label_only: bool = False
) -> bool:
    """Whether an operation exists at all on this entry point."""
    if read_only and op.writes:
        return False
    if label_only and op.name not in LABEL_OPS:
        return False
    return not (tracker_only and not _tracker_entry(op))


#: What `vetted-op-label` runs: adding or removing one upstream label, nothing else.
LABEL_OPS = frozenset({"pr-add-label", "pr-remove-label", "repo-issue-add-label", "repo-issue-remove-label"})


def _refuse_guarded_label(params: dict[str, str], config: Config) -> None:
    """
    Refuse, on `vetted-op-label`, a label a guard matches, even one `upstream_labels` names.

    The entry point is meant to run without a prompt, so a label that makes the
    forge act (CI with the project's secrets, a merge, a release) goes through
    `vetted-op`, which keeps the confirmation. The framework's default guards
    always apply here, on top of the policy's own: a policy that narrows or
    empties `upstream_labels_guarded` relaxes `vetted-op`, never this entry point.
    """
    label = params.get("label", "")
    guards = [*config.label_guards(), *(re.compile(p) for p in DEFAULT_LABEL_GUARDS)]
    hit = next((g.pattern for g in guards if g.search(label)), None)
    if hit is not None:
        raise ops_mod.ParamError(
            f"label {label!r} matches the guarded pattern {hit!r}, and this is the unprompted label "
            "dispatcher; run it through 'vetted-op', which stays behind confirmation"
        )


def _tracker_entry(op: ops_mod.Op) -> bool:
    """Whether `vetted-op-tracker` runs this operation: the procedures, plus the
    few tracker writes declared ``tracker_entry`` (the local tracker's push, the
    tracker wiki's report page)."""
    return op.backend == "procedure" or op.tracker_entry


@_with_safe_path
def main(
    argv: list[str] | None = None,
    *,
    read_only: bool = False,
    tracker_only: bool = False,
    label_only: bool = False,
) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if label_only:
        prog = "vetted-op-label"
        description = "Add or remove one upstream label that no guard matches. No pass-through arguments."
    elif read_only:
        prog = "vetted-op-read"
        description = "Run one fixed, policy-scoped read operation. No pass-through arguments."
    elif tracker_only:
        prog = "vetted-op-tracker"
        description = (
            "Run one fixed tracker procedure (status rollup / body field). No pass-through arguments."
        )
    else:
        prog = "vetted-op"
        description = "Run one fixed, policy-scoped GitHub operation. No pass-through arguments."
    # allow_abbrev=False: every long option is matched exactly, as the checks on
    # the raw argv (a single `--caller`) assume; a prefix such as `--call` is an error.
    parser = argparse.ArgumentParser(prog=prog, description=description, allow_abbrev=False)
    parser.add_argument("--caller", help="the skill or plugin invoking this operation")
    parser.add_argument("--config", type=Path, default=None, help="path to the policy TOML")
    parser.add_argument(
        "--policy-from",
        metavar="DIR",
        type=Path,
        default=None,
        help="discover the policy from this absolute directory instead of the working directory "
        "(only an approved policy is accepted from there, reads included)",
    )
    parser.add_argument("--dry-run", action="store_true", help="print the argv that would run, then exit")
    parser.add_argument(
        "--expected-block-hash",
        metavar="SHA256",
        help="for release-plan-put only, refuse unless the current plan block has this SHA-256",
    )
    parser.add_argument(
        "--update-only",
        action="store_true",
        help="for release-plan-put only, refuse instead of creating a missing plan page",
    )
    parser.add_argument(
        "--save",
        metavar="NAME",
        default=None,
        help="write a read operation's output to <workspace>/saved/NAME and print one JSON line instead",
    )
    parser.add_argument(
        "operation",
        nargs="?",
        help="operation name, or 'list-ops' / 'policy'"
        + (" / 'approval-status' / 'source' / 'host-probes' / 'batch-check'" if read_only else ""),
    )
    parser.add_argument("params", nargs="*", help="operation parameters, positionally")
    args = parser.parse_args(argv)

    if args.operation in (None, "list-ops"):
        for name, op in sorted(ops_mod.OPS.items()):
            if not _entry_point_admits(
                op, read_only=read_only, tracker_only=tracker_only, label_only=label_only
            ):
                continue
            kind = "write" if op.writes else "read "
            print(f"{kind}  {name:<22} {' '.join(op.params)}\n        {op.summary}")
        return EXIT_OK

    if args.policy_from is not None and args.operation in (APPROVAL_STATUS, SOURCE, HOST_PROBES):
        print(f"{prog}: refused: {args.operation} takes no --policy-from", file=sys.stderr)
        return EXIT_USAGE
    if read_only and args.operation == APPROVAL_STATUS:
        return _approval_status(args, prog)
    if read_only and args.operation == SOURCE:
        return _source(args, prog)
    if read_only and args.operation == HOST_PROBES:
        return _host_probes(args, prog)

    # Every entry point runs outside the sandbox, so a policy it acts on must
    # be one the agent cannot write. `--config` names any file, including one
    # the agent just wrote with a wider workspace (say ~/.ssh, whose body would
    # then be posted), other endpoints, or another repository, so it is refused
    # wherever an operation would run, reads included. Discovery only takes the
    # committed policy or an untampered personal one, both write-denied, and
    # only when it is an approved copy. A dry run, `policy` and `list-ops`
    # publish nothing and keep it.
    if args.config is not None and args.operation not in ("policy",) and not args.dry_run:
        print(
            f"{prog}: refused: --config is not accepted when an operation runs; this entry point "
            "runs outside the sandbox, so it only acts on the discovered, approved policy "
            "(.apache-magpie-overrides/tools/vetted-ops/config.toml or the personal layer); "
            "use --policy-from DIR for another repository's checkout",
            file=sys.stderr,
        )
        return EXIT_POLICY

    # `--policy-from` lets a session in one repository use another repository's
    # policy (a site repository's) without a `cd`, which would put the call back
    # in the sandbox. The read entry point runs unprompted, so the directory may
    # only be a checkout the operator listed in their own operator-git.toml
    # (checked before anything on disk is touched: no probing of the host), and
    # the policy found there acts only when it is an approved copy whose
    # upstream's table lists that checkout.
    base: Path | None = None
    if args.policy_from is not None:
        if sum(1 for a in raw if a == "--policy-from" or a.startswith("--policy-from=")) > 1:
            print(f"{prog}: refused: --policy-from given more than once", file=sys.stderr)
            return EXIT_POLICY
        if args.config is not None:
            print(f"{prog}: refused: --policy-from and --config exclude each other", file=sys.stderr)
            return EXIT_POLICY
        from .git_ops import policy_from_checkout

        try:
            base = policy_from_checkout(args.policy_from)
        except ConfigError as exc:
            print(f"{prog}: refused: {exc}", file=sys.stderr)
            return EXIT_POLICY

    # After the --policy-from checks above (once, no --config, a listed
    # checkout): the batch check loads the approved policy the same way the
    # batch scripts do, including the upstream check.
    if read_only and args.operation == BATCH_CHECK:
        return _batch_check(args, prog)

    try:
        # Every entry point acts only on a policy the user approved (see
        # `config.approved_dir`); dry runs and `policy` publish nothing.
        approved_only = (not args.dry_run and args.operation != "policy") or base is not None
        if base is None:
            config = load(args.config, approved_only=approved_only)
        else:
            from .git_ops import check_policy_from_upstream, load_source

            # `load_source` discovers through `policy_source`, as `agent-guard`
            # does when resolving an upstream. Approve and validate the bytes
            # discovered by this invocation.
            config = load(args.config, approved_only=approved_only, source=load_source(base))
            check_policy_from_upstream(config, base)
    except ConfigError as exc:
        print(f"vetted-op: config error: {exc}", file=sys.stderr)
        return EXIT_POLICY

    if args.operation == "policy":
        print(describe(config))
        return EXIT_OK

    if not args.caller:
        print("vetted-op: --caller is required for any operation", file=sys.stderr)
        return EXIT_USAGE

    try:
        _reject_repeated_caller(raw)
        op = ops_mod.resolve(args.operation)
        # Deliberately ahead of the policy lookup. This refusal does not depend
        # on the config, on --caller, or on anything else the invoker chose: on
        # this entry point a write operation does not exist. That is what makes
        # the entry point allowlistable when `vetted-op` is not.
        if read_only and op.writes:
            raise ops_mod.ParamError(
                f"{op.name!r} writes, and this is the read-only dispatcher; "
                f"run it through 'vetted-op', which stays behind confirmation"
            )
        # The same shape for the tracker entry point: it runs outside the
        # sandbox, so everything but the tracker procedures — whose runner
        # refuses any gh call outside repos/<tracker>/ — does not exist here,
        # whatever the policy or --caller say.
        if tracker_only and not _tracker_entry(op):
            raise ops_mod.ParamError(
                f"{op.name!r} is not a tracker procedure, and this is the tracker dispatcher; "
                f"run it through 'vetted-op' or 'vetted-op-read'"
            )
        # And for the label entry point, which runs without a prompt: only the
        # four label writes exist on it, whatever the policy grants the caller.
        if label_only and op.name not in LABEL_OPS:
            raise ops_mod.ParamError(
                f"{op.name!r} is not a label operation, and this is the label dispatcher; "
                f"run it through 'vetted-op' or 'vetted-op-read'"
            )
        permitted = config.ops_for(args.caller)
        if op.name not in permitted:
            raise ops_mod.ParamError(
                f"caller {args.caller!r} is not permitted to run {op.name!r}; "
                f"permitted: {', '.join(sorted(permitted)) or '(none)'}"
            )
        params, body = _validate_params(op, list(args.params), config)
        if label_only:
            # After the policy's own check, so an unlisted label still gets the
            # offer to add it; a guarded one never runs here, listed or not.
            _refuse_guarded_label(params, config)
        if (args.expected_block_hash is not None or args.update_only) and op.name != "release-plan-put":
            raise ops_mod.ParamError("--expected-block-hash and --update-only apply to release-plan-put only")
        if args.expected_block_hash is not None:
            params["expected_hash"] = ops_mod.sha256(args.expected_block_hash)
        if args.update_only:
            params["update_only"] = "true"
        command = build_argv(op, params, config)
        # A procedure or wiki dry run still runs its reads (which rollup comment
        # to patch, whether a field changes, what the store holds), so it runs
        # a command like the operation itself and needs the same policy: the
        # discovered, approved one. A translated tracker call only prints.
        # The approval is the one `load` decided for the bytes this config was
        # parsed from; the policy file is never read a second time.
        if args.dry_run and _preview_reads(op, command) and not config.approved:
            if args.config is not None:
                raise ConfigError(
                    f"--config is not accepted for a dry run of {op.name!r}, which still runs its reads; "
                    "it acts only on the discovered, approved policy"
                )
            raise unapproved_policy_error(config.policy_path or Path("?"), config.base or Path.cwd())
        # A write's output is its confirmation and stays on screen; a procedure
        # already keeps its bodies out of the caller's context.
        if args.save is not None and (op.writes or op.backend in ("procedure", "wiki")):
            raise ops_mod.ParamError(f"--save applies to read operations only, and {op.name!r} is not one")
    except ops_mod.UnlistedValue as exc:
        report_unlisted(exc, args.caller, config)
        return EXIT_UNLISTED
    except (ops_mod.ParamError, ConfigError) as exc:
        print(f"vetted-op: refused: {exc}", file=sys.stderr)
        return EXIT_POLICY

    code = _dispatch(op, command, params, body, args, config)
    if code == EXIT_OK and op.writes and not args.dry_run:
        _consume(op, list(args.params), config)
    return code


def stable_source(home: Path | None = None) -> dict[str, object]:
    """What ``~/.claude/magpie/vetted-ops`` is: the plugin's, a pinned snapshot's copy, or a checkout's.

    - ``plugin``: a link into the harness's plugin cache (a marketplace install);
    - ``copy``: a real directory (a pinned snapshot, copied out by `setup`);
    - ``checkout``: a link anywhere else (a framework checkout's own ``tools/``),
      whose code the agent can edit: agent-guard asks before every launch;
    - ``missing``: nothing there, so no vetted operation can start.
    """
    root = home or Path(os.path.expanduser("~"))
    stable = root / ".claude" / "magpie" / "vetted-ops"
    if not os.path.lexists(stable):
        return {"stable": "~/.claude/magpie/vetted-ops", "kind": "missing", "resolves_to": None}
    resolved = os.path.realpath(stable)
    if not stable.is_symlink():
        kind = "copy"
    elif os.path.commonpath([resolved, os.path.realpath(root / ".claude" / "plugins")]) == os.path.realpath(
        root / ".claude" / "plugins"
    ):
        kind = "plugin"
    else:
        kind = "checkout"
    return {"stable": "~/.claude/magpie/vetted-ops", "kind": kind, "resolves_to": resolved}


def _source(args: argparse.Namespace, prog: str) -> int:
    """Print what the stable path the dispatchers start from is, as one JSON object.

    The sandbox cannot read ``~/.claude/magpie``; `vetted-op-read` runs outside it,
    so `setup verify` asks it. It takes nothing and prints a kind and a path.
    """
    if (
        args.config is not None
        or args.caller is not None
        or args.save is not None
        or args.dry_run
        or args.expected_block_hash is not None
        or args.update_only
        or args.params
    ):
        print(f"{prog}: refused: {SOURCE} takes no options or parameters", file=sys.stderr)
        return EXIT_USAGE
    print(json.dumps(stable_source()))
    return EXIT_OK


def _host_probes(args: argparse.Namespace, prog: str) -> int:
    """Print the secure-setup facts the sandbox hides, as one JSON object (see host_probes.py).

    Like `source`, it takes nothing: the files it reads are fixed, so it cannot
    be aimed at another one, and it prints derived facts, never a file's content.
    """
    if (
        args.config is not None
        or args.caller is not None
        or args.save is not None
        or args.dry_run
        or args.expected_block_hash is not None
        or args.update_only
        or args.params
    ):
        print(f"{prog}: refused: {HOST_PROBES} takes no options or parameters", file=sys.stderr)
        return EXIT_USAGE
    print(json.dumps(host_probes.probe()))
    return EXIT_OK


def _batch_check(args: argparse.Namespace, prog: str) -> int:
    """Check a tracker-write manifest against the approved policy and print its summary.

    It runs nothing, so it lives on the read entry point and never prompts. It
    takes the approved policy only (`--config` is refused): the summary it
    prints, and the digest the batch run is held to, are about the policy the
    run will act on. Body and title files show by size, never by content.
    """
    extra = [
        flag
        for flag, given in (
            ("--config", args.config is not None),
            ("--save", args.save is not None),
            ("--dry-run", args.dry_run),
            ("--expected-block-hash", args.expected_block_hash is not None),
            ("--update-only", args.update_only),
        )
        if given
    ]
    if extra or not args.caller or len(args.params) != 1:
        print(
            f"{prog}: refused: usage: {prog} --caller <name> [--policy-from DIR] {BATCH_CHECK} <manifest.json>"
            + (f" (takes no {', '.join(extra)})" if extra else ""),
            file=sys.stderr,
        )
        return EXIT_USAGE
    return batch_mod.check_main(args.caller, args.params[0], args.policy_from, BATCH_SINGLE)


def _approval_status(args: argparse.Namespace, prog: str) -> int:
    """Print whether the discovered policy is an approved copy, as one JSON object.

    `vetted-op-read` runs outside the sandbox, so it can read the approved
    directory a sandboxed session cannot, and tell that session when a policy
    change still waits for the user's re-approval. It answers about the
    discovered policy only: `--config` is refused, so the subcommand cannot be
    aimed at an arbitrary file to learn whether it exists or matches an approved
    policy. It prints two paths, a boolean and the approval command, never a file's content.
    """
    extra = [
        flag
        for flag, given in (
            ("--config", args.config is not None),
            ("--caller", args.caller is not None),
            ("--save", args.save is not None),
            ("--dry-run", args.dry_run),
            ("--expected-block-hash", args.expected_block_hash is not None),
            ("--update-only", args.update_only),
            ("parameters", bool(args.params)),
        )
        if given
    ]
    if extra:
        print(
            f"{prog}: refused: {APPROVAL_STATUS} takes no {', '.join(extra)}; it reports on the "
            "policy discovered from the working directory, as the write entry points find it",
            file=sys.stderr,
        )
        return EXIT_USAGE
    try:
        status = approval_status()
    except ConfigError as exc:
        print(f"vetted-op: config error: {exc}", file=sys.stderr)
        return EXIT_POLICY
    print(json.dumps(status))
    return EXIT_OK


def _preview_reads(op: ops_mod.Op, command: object) -> bool:
    """Only native procedure and wiki previews run reads under the approved policy."""
    return op.backend in ("procedure", "wiki") and not isinstance(command, tracker_backends.BackendCall)


def _dispatch(
    op: ops_mod.Op,
    command: object,
    params: dict[str, str],
    body: bytes | None,
    args: argparse.Namespace,
    config: Config,
) -> int:
    """Run a validated operation and return the dispatcher's exit code."""
    # A batch hands each entry its own retry state. A refusal here precedes every request.
    retry: transient.Retry | None = getattr(args, "retry", None)
    executes = not args.dry_run or _preview_reads(op, command)
    if executes and op.backend != "http-read":
        try:
            agent_identity.bind("dispatch", op.name)
        except agent_identity.IdentityError:
            if retry is not None:
                retry.not_sent = True
            print("vetted-op: identity adapter refused dispatch", file=sys.stderr)
            return EXIT_POLICY

    if isinstance(command, tracker_backends.BackendCall):
        return _run_backend(command, body, dry_run=args.dry_run, save=args.save, config=config)

    if op.backend == "procedure":
        if not isinstance(command, procedures.Plan):
            raise ops_mod.ParamError(f"operation {op.name!r} produced a malformed procedure plan")
        exec_fn = retry.wrap(procedures.subprocess_exec) if retry is not None and not args.dry_run else None
        return _run_procedure(op, command, body, dry_run=args.dry_run, exec_fn=exec_fn)

    if op.backend == "wiki":
        if not isinstance(command, wiki.WikiPlan):
            raise ops_mod.ParamError(f"operation {op.name!r} produced a malformed wiki plan")
        return _run_wiki(op, command, body, dry_run=args.dry_run, config=config)

    if args.dry_run:
        if op.backend == "gh":
            if not isinstance(command, list):
                raise ops_mod.ParamError(f"operation {op.name!r} produced invalid command type")
            print(" ".join(_without_file_titles(op, params, command)))
        elif op.backend in {"cve-tool", "discussions"}:
            if not isinstance(command, list):
                raise ops_mod.ParamError(f"operation {op.name!r} produced invalid command type")
            # Like a gh title, a file-read title shows only as its size.
            shown = [
                f"<from file, {len(arg)} chars>" if i and command[i - 1] == "--title" else arg
                for i, arg in enumerate(command)
            ]
            print(" ".join(shown))
            if body is not None:
                print(f"(stdin: {len(body)} bytes)")
        else:
            if not isinstance(command, dict):
                raise ops_mod.ParamError(f"operation {op.name!r} produced invalid request descriptor")
            print(f"{command.get('method', 'GET')} {command.get('url')}")
            if command.get("body"):
                print("Body:", command["body"])
        return EXIT_OK

    if op.backend == "gh":
        if not isinstance(command, list):
            raise ops_mod.ParamError(f"operation {op.name!r} produced invalid command type")
        # No shell. The argv list is passed through verbatim, and any body travels
        # on stdin as bytes we already read — `gh` opens no file of ours.
        trust_tagged = not op.writes and op.name in trust.TRUST_TAGGED_OPS
        rendered = op.render is not None  # a gh read only: `ops._register` refuses anything else
        if trust_tagged or rendered or args.save is not None:
            captured = ops_mod.run_gh(command, stdin=body, capture=True)
            if captured.returncode != EXIT_OK:
                print(f"vetted-op: {op.name} failed (gh exit {captured.returncode})", file=sys.stderr)
                return EXIT_COMMAND
            output = _annotate_gh_read(op.name, captured.stdout, config) if trust_tagged else captured.stdout
            if op.render is not None:
                # The command's own output never reaches the caller, saved or printed.
                try:
                    output = op.render(output, params)
                except ops_mod.OutputRefused as exc:
                    print(f"vetted-op: refused: {exc}", file=sys.stderr)
                    return EXIT_POLICY
            if args.save is not None:
                return _save(args.save, output, config)
            sys.stdout.buffer.write(output)
            sys.stdout.buffer.flush()
            return EXIT_OK
        if retry is not None:
            returncode, _, stderr = retry.exec(transient.passthrough_exec, command, body)
            sys.stderr.write(stderr.decode("utf-8", "replace"))
        else:
            returncode = ops_mod.run_gh(command, stdin=body).returncode
        if returncode != EXIT_OK:
            print(f"vetted-op: {op.name} failed (gh exit {returncode})", file=sys.stderr)
            return EXIT_COMMAND
        return EXIT_OK
    elif op.backend == "http-read":
        if not isinstance(command, dict):
            raise ops_mod.ParamError(f"operation {op.name!r} produced invalid request descriptor")
        if args.save is not None:
            sink = bytearray()
            code = _run_http(command, operation=op.name, body=body, sink=sink)
            return code if code != EXIT_OK else _save(args.save, bytes(sink), config)
        return _run_http(command, operation=op.name, body=body)
    elif op.backend in {"cve-tool", "discussions"}:
        if not isinstance(command, list):
            raise ops_mod.ParamError(f"operation {op.name!r} produced invalid command type")
        # Shipped CLI only, with a scrubbed environment. CVE records travel on
        # stdin as the validated bytes; Discussions reads have no input body.
        stdin = body if body is not None else b""
        env = discussions.child_env() if op.backend == "discussions" else cve_tool.child_env()
        label = "Discussions" if op.backend == "discussions" else "CVE tool"
        if args.save is not None:
            captured = subprocess.run(command, check=False, input=stdin, stdout=subprocess.PIPE, env=env)
            if captured.returncode != EXIT_OK:
                print(f"vetted-op: {op.name} failed ({label} exit {captured.returncode})", file=sys.stderr)
                return EXIT_COMMAND
            return _save(args.save, captured.stdout, config)
        completed = subprocess.run(command, check=False, input=stdin, env=env)
        if completed.returncode != EXIT_OK:
            print(f"vetted-op: {op.name} failed ({label} exit {completed.returncode})", file=sys.stderr)
            return EXIT_COMMAND
        return EXIT_OK
    else:  # pragma: no cover
        raise ops_mod.ParamError(f"unknown backend {op.backend!r}")


def _consume(op: ops_mod.Op, values: list[str], config: Config) -> None:
    """Delete the body and title files a successful write has published.

    They hold text written for the tracker or a public surface, often from a
    private report, and the workspace outlives the session. This runs outside
    the sandbox, so the delete walks from the checked workspace with
    ``O_NOFOLLOW`` and unlinks relative to the parent's descriptor
    (`safe_read.unlink_regular_file`): only a regular file this user owns,
    reached without a symlink, is removed. A failed write keeps its files for
    a retry.
    """
    try:
        root = ops_mod.checked_workspace(config.workspace)
    except ops_mod.ParamError:
        return
    for name, raw in zip(op.params, values, strict=False):
        if name not in op.body_files and name not in op.title_files:
            continue
        path = Path(os.path.abspath(Path(raw).expanduser()))
        try:
            unlink_regular_file(path, root)
        except OSError as exc:
            print(
                f"vetted-op: published, but could not remove {str(path)!r}: {exc.strerror}", file=sys.stderr
            )


def _run_backend(
    call: tracker_backends.BackendCall,
    body: bytes | None,
    *,
    dry_run: bool,
    save: str | None = None,
    config: Config | None = None,
) -> int:
    """
    Run a translated tracker operation: no shell, body on stdin.

    The backend's own exit codes follow the security-tracker contract; its
    refusal (4) — the confidentiality guard, or an amend-latest mismatch — is
    reported as this dispatcher's refusal, everything else as a failed command.
    """
    if dry_run:
        print(" ".join(call.argv))
        if body is not None:
            print(f"(stdin: {len(body)} bytes)")
        return EXIT_OK
    stdin = body if body is not None else b""
    if save is not None and config is not None:
        captured = subprocess.run(call.argv, check=False, input=stdin, stdout=subprocess.PIPE)
        if captured.returncode == EXIT_OK:
            return _save(save, captured.stdout, config)
        completed = captured
    else:
        completed = subprocess.run(call.argv, check=False, input=stdin)
    if completed.returncode == EXIT_OK:
        return EXIT_OK
    if completed.returncode == 4:
        print(f"vetted-op: refused: {call.op} was refused by the tracker backend", file=sys.stderr)
        return EXIT_POLICY
    print(f"vetted-op: {call.op} failed (backend exit {completed.returncode})", file=sys.stderr)
    return EXIT_COMMAND


def _run_procedure(
    op: ops_mod.Op,
    plan: procedures.Plan,
    body: bytes | None,
    *,
    dry_run: bool,
    exec_fn: procedures.ExecFn | None = None,
) -> int:
    """
    Execute a procedure plan through the tracker-only runner.

    In a dry run the reads still execute — which rollup comment to patch, or
    whether a field changes at all, depends on them — and every write is printed
    instead of run. Bodies are reported by size, never echoed, so a dry run does
    not bring the rollup or the issue body into the caller's context either.
    """
    runner = procedures.Runner(plan.tracker, allow_writes=op.writes, dry_run=dry_run, exec_fn=exec_fn)
    if dry_run:
        print(f"dry-run: {plan.describe()}")
    try:
        return plan.execute(runner, body)
    except procedures.ProcedureRefused as exc:
        print(f"vetted-op: refused: {exc}", file=sys.stderr)
        return EXIT_POLICY
    except procedures.RunnerRefused as exc:
        print(f"vetted-op: refused: {op.name} attempted a call outside its bounds: {exc}", file=sys.stderr)
        return EXIT_POLICY
    except procedures.CommandFailed as exc:
        sys.stderr.write(exc.stderr)
        print(f"vetted-op: {op.name} failed (gh exit {exc.returncode})", file=sys.stderr)
        return EXIT_COMMAND
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        # Malformed gh output (JSON the procedure did not expect).
        print(f"vetted-op: {op.name} failed: unexpected gh output ({exc})", file=sys.stderr)
        return EXIT_COMMAND


def _run_wiki(
    op: ops_mod.Op, plan: wiki.WikiPlan, body: bytes | None, *, dry_run: bool, config: Config
) -> int:
    """
    Execute a wiki plan through the wiki-only runner, in its own temporary clone.

    In a dry run the store check and the clone still run (the plan depends on
    them), and the add, commit and push are printed instead of run. The remote's
    transport is the operator's ``[git] transport``, read as ``vetted-op-git`` reads it.
    """
    try:
        transport = wiki.transport_for(config)
    except ConfigError as exc:
        print(f"vetted-op: refused: {exc}", file=sys.stderr)
        return EXIT_POLICY
    with wiki.WikiRunner(
        plan.tracker,
        allow_writes=op.writes,
        transport=transport,
        dry_run=dry_run,
        store=wiki.store_for(plan.op),
    ) as runner:
        if dry_run:
            print(f"dry-run: {plan.describe()}")
        try:
            return wiki.execute(plan, runner, body)
        except procedures.ProcedureRefused as exc:
            print(f"vetted-op: refused: {exc}", file=sys.stderr)
            return EXIT_POLICY
        except procedures.RunnerRefused as exc:
            print(
                f"vetted-op: refused: {op.name} attempted a call outside its bounds: {exc}", file=sys.stderr
            )
            return EXIT_POLICY
        except procedures.CommandFailed as exc:
            sys.stderr.write(exc.stderr)
            print(f"vetted-op: {op.name} failed (exit {exc.returncode})", file=sys.stderr)
            return EXIT_COMMAND
        except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
            print(f"vetted-op: {op.name} failed: {programs.explain(exc)}", file=sys.stderr)
            return EXIT_COMMAND


def _annotate_gh_read(op_name: str, raw: bytes, config: Config) -> bytes:
    """Attach deterministic ``magpie_trust`` metadata to authored GitHub read JSON."""
    parsed = trust.parse_annotatable_json(raw)
    if parsed is None:
        return raw
    repo = getattr(config, trust.TRUST_TAGGED_OPS[op_name], None)
    collaborators, complete = trust.fetch_collaborators(
        repo if isinstance(repo, str) else None,
    )
    return trust.annotate_parsed(parsed, collaborators, complete)


def _save(name: str, data: bytes, config: Config) -> int:
    """Write saved output and report where, in one line the caller can parse."""
    try:
        retention = ops_mod.saved_retention_days(config.values.get("saved_retention_days"))
        path = ops_mod.save_output(name, data, workspace=config.workspace, retention_days=retention)
    except ops_mod.ParamError as exc:
        print(f"vetted-op: refused: {exc}", file=sys.stderr)
        return EXIT_POLICY
    print(json.dumps({"saved": str(path), "bytes": len(data)}))
    return EXIT_OK


def _run_http(
    request_desc: dict[str, object], *, body: bytes | None, operation: str = "", sink: bytearray | None = None
) -> int:
    """Execute an HTTP read operation, streaming to stdout or into ``sink``."""
    url = request_desc.get("url")
    method = request_desc.get("method", "GET")
    headers = request_desc.get("headers", {})
    if not isinstance(headers, dict):
        print("vetted-op: internal error: http headers must be a dict", file=sys.stderr)
        return EXIT_COMMAND

    if not isinstance(url, str) or not url.startswith("https://"):
        print("vetted-op: internal error: http request missing valid https:// url", file=sys.stderr)
        return EXIT_COMMAND

    # Optional request body from the descriptor
    desc_body = request_desc.get("body")
    payload: bytes | None = None
    if isinstance(desc_body, str):
        payload = desc_body.encode("utf-8")
    elif isinstance(desc_body, bytes):
        payload = desc_body
    elif desc_body is not None:
        print("vetted-op: internal error: http body must be str or bytes", file=sys.stderr)
        return EXIT_COMMAND
    elif body is not None:
        payload = body

    req = urllib.request.Request(url, data=payload, method=str(method))
    if "User-Agent" not in headers:
        req.add_header("User-Agent", "apache-magpie-vetted-ops/0.1.0")
    for k, v in headers.items():
        req.add_header(str(k), str(v))

    if agent_identity.INSTANCE in os.environ:
        try:
            identity_http.attach(req, operation)
        except agent_identity.IdentityError:
            print("vetted-op: identity adapter refused HTTP dispatch", file=sys.stderr)
            return EXIT_POLICY

    assertion = req.get_header("X-magpie-identity") if agent_identity.INSTANCE in os.environ else None
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            result = response.read()
            if assertion and assertion.encode() in result:
                print("vetted-op: identity assertion echoed by endpoint", file=sys.stderr)
                return EXIT_COMMAND
            if sink is not None:
                sink.extend(result)
                return EXIT_OK
            sys.stdout.buffer.write(result)
            sys.stdout.buffer.flush()
            return EXIT_OK
    except urllib.error.HTTPError as exc:
        reason = "request refused" if assertion else exc.reason
        print(f"vetted-op: http request failed with {exc.code} {reason}", file=sys.stderr)
        return EXIT_COMMAND
    except urllib.error.URLError as exc:
        reason = "connection error" if assertion else exc.reason
        print(f"vetted-op: http request failed: {reason}", file=sys.stderr)
        return EXIT_COMMAND
    except TimeoutError as exc:
        detail = "" if assertion else f": {exc}"
        print(f"vetted-op: http request timed out{detail}", file=sys.stderr)
        return EXIT_COMMAND
    except http.client.HTTPException, OSError:
        # A malformed status line or response header can contain a reflected assertion.
        if not assertion:
            raise
        print("vetted-op: HTTP response failed", file=sys.stderr)
        return EXIT_COMMAND


def main_label(argv: list[str] | None = None) -> int:
    """
    The `vetted-op-label` console script: `main`, with everything but the four
    upstream label writes made unreachable, and every guarded label refused.

    It is the one write entry point meant for `permissions.allow`: adding or
    removing an ordinary label (an area, a kind, a triage marker) is routine and
    reversible, while a label that starts CI, merges, releases or deploys is
    refused here whatever the policy says, and runs only through `vetted-op`,
    behind the harness's confirmation.
    """
    return main(argv, label_only=True)


def main_read(argv: list[str] | None = None) -> int:
    """The `vetted-op-read` console script: `main`, with writes made unreachable."""
    return main(argv, read_only=True)


def main_tracker(argv: list[str] | None = None) -> int:
    """
    The `vetted-op-tracker` console script: `main`, with everything but the
    tracker procedures made unreachable.

    It gives the rollup and body-field writes the narrowest entry point that
    runs outside the sandbox (where `gh` can verify TLS): every operation but
    the tracker procedures is unreachable, whatever the policy grants. Its
    writes still keep the harness's confirmation — like `vetted-op`, it belongs
    in `ask`, never in `allow`.
    """
    return main(argv, tracker_only=True)


#: The single-call machinery a batch reuses, handed to `batch` so that the
#: dependency runs one way (`cli` imports `batch`; `batch` imports nothing from
#: `cli`) while every batch entry still goes through exactly this code.
BATCH_SINGLE = batch_mod.SingleCall(
    validate=_validate_params,
    build=build_argv,
    dispatch=_dispatch,
    consume=_consume,
    reject_repeated_caller=_reject_repeated_caller,
    report_unlisted=report_unlisted,
)


@_with_safe_path
def main_batch(argv: list[str] | None = None) -> int:
    """The `vetted-op-tracker-batch` console script: a checked batch under a `batch` or `none` policy (see batch.py)."""
    return batch_mod.main(argv, single=BATCH_SINGLE)


@_with_safe_path
def main_batch_unprompted(argv: list[str] | None = None) -> int:
    """The `vetted-op-tracker-batch-unprompted` console script: the same, for a `none` policy only."""
    return batch_mod.main(argv, single=BATCH_SINGLE, unprompted=True)
