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
"""``vetted-op-grant``: add the framework's own caller grants, and approve them, in one step.

The policy is a security control the agent never writes, and
`vetted-op-approve` approves it only from your own terminal. A new framework
version often adds an operation a skill now uses (one more `git-*` step, say),
and granting it then took a hand edit and a terminal approval. This entry
point narrows that path to one shape:

- ``plan`` (a read; runs anywhere) lists, per caller the policy declares, the
  operations the framework's example grants that caller and the policy does
  not, each with the reason the example gives for it, and the ``add`` command
  that grants them.
- ``add <caller>:<operation> …`` (run outside the sandbox, behind your
  confirmation) adds exactly those pairs and re-approves the policy. It
  refuses, and writes nothing, unless the policy on disk is byte for byte the
  approved copy (so it never approves a change you did not approve yourself),
  every pair is in the example of the installed package for that caller, and
  the caller is one the policy already declares and the example grants without
  a condition. The edit only inserts lines; the result is parsed back and must
  equal the old policy plus exactly those operations.

The example is `CATALOGUE`, a verbatim copy of the first ``[callers]`` example
of the vetted-ops README under a licence header, shipped inside the package (a
test keeps the two equal), read from the installed package `add` runs from,
never from the repository or a parameter.
"""

import argparse
import difflib
import json
import os
import re
import sys
import tempfile
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from . import config
from .approve import _write as write_approved
from .policy_source import ConfigError, Source, TamperedPath, advisory_read, read_regular_file

PROG = "vetted-op-grant"
EXIT_OK = 0
EXIT_REFUSED = 2
#: The packaged copy of the README's main ``[callers]`` example.
CATALOGUE = "caller_grants.toml"
#: The lines `CATALOGUE` starts with, ahead of the example: a shipped file needs a licence header.
CATALOGUE_HEADER = (
    "# SPDX-License-Identifier: Apache-2.0\n"
    "# https://www.apache.org/licenses/LICENSE-2.0\n"
    "# Generated from the first [callers] example of tools/vetted-ops/README.md: do not edit.\n"
    "\n"
)
#: A comment directly above a caller that limits it to some policies: such a
#: caller is never granted here, only by hand.
_CONDITION = re.compile(r"^\s*#\s*Only in a policy\b")
_KEY = re.compile(r'^\s*(?:"(?P<quoted>[^"]+)"|(?P<bare>[A-Za-z0-9_-]+))\s*=\s*\[')
_TABLE = re.compile(r"^\s*\[")
_PAIR = re.compile(r"^(?P<caller>[a-z0-9][a-z0-9-]{0,99}):(?P<op>[a-z0-9][a-z0-9-]{0,99})$")
#: Where the README's example starts and ends.
_FENCE = re.compile(r"^```toml\n(.*?)^```", re.S | re.M)


class Refused(Exception):
    """The request falls outside what this entry point may do."""


def readme_example(readme: str) -> str:
    """The README's main ``[callers]`` example: its first TOML block with a ``[callers]`` table."""
    for block in _FENCE.findall(readme):
        if re.search(r"^\[callers\]", block, re.M):
            return block
    raise ValueError("the README has no [callers] example")


def catalogue_text(readme: str) -> str:
    """What `CATALOGUE` holds: the licence header, then the README's example."""
    return CATALOGUE_HEADER + readme_example(readme)


@dataclass(frozen=True)
class Grant:
    """One operation the example grants a caller, and the reason it gives."""

    caller: str
    op: str
    reason: str


@dataclass(frozen=True)
class Catalogue:
    """The example's grants, split into those this entry point may add and the conditional rest."""

    grants: dict[str, dict[str, str]]
    conditional: frozenset[str]

    def reason(self, caller: str, op: str) -> str:
        return self.grants[caller][op]


def _comment_text(lines: list[str]) -> str:
    return " ".join(line.strip().lstrip("#").strip() for line in lines).strip()


def _strip_comment(line: str) -> str:
    """``line`` without a trailing ``#`` comment, ``#`` inside a string kept."""
    quoted = False
    for i, ch in enumerate(line):
        if ch == '"':
            quoted = not quoted
        elif ch == "#" and not quoted:
            return line[:i]
    return line


def _array_span(lines: list[str], start: int) -> int:
    """The index of the line that closes the array opened on ``lines[start]``."""
    depth = 0
    for i in range(start, len(lines)):
        code = _strip_comment(lines[i])
        quoted = False
        for ch in code:
            if ch == '"':
                quoted = not quoted
            elif not quoted and ch == "[":
                depth += 1
            elif not quoted and ch == "]":
                depth -= 1
                if depth == 0:
                    return i
    raise ValueError(f"the array opened on line {start + 1} is not closed")


def _callers_section(lines: list[str]) -> tuple[int, int]:
    """The ``[callers]`` table's line range, header excluded."""
    for i, line in enumerate(lines):
        if line.strip().split("#", 1)[0].strip() == "[callers]":
            end = next(
                (j for j in range(i + 1, len(lines)) if _TABLE.match(_strip_comment(lines[j]))), len(lines)
            )
            return i + 1, end
    raise ValueError("no [callers] table")


def _caller_lines(lines: list[str]) -> dict[str, tuple[int, int]]:
    """Caller -> (key line, closing line) of its array in the ``[callers]`` table."""
    start, end = _callers_section(lines)
    found: dict[str, tuple[int, int]] = {}
    i = start
    while i < end:
        match = _KEY.match(lines[i])
        if match:
            close = _array_span(lines, i)
            found[match["quoted"] or match["bare"]] = (i, close)
            i = close + 1
        else:
            i += 1
    return found


def parse_catalogue(text: str) -> Catalogue:
    """The grants and reasons of an example in the README's form."""
    lines = text.splitlines()
    parsed = tomllib.loads(text).get("callers", {})
    grants: dict[str, dict[str, str]] = {}
    conditional: set[str] = set()
    for caller, (key, close) in _caller_lines(lines).items():
        above: list[str] = []
        j = key - 1
        while j >= 0 and lines[j].strip().startswith("#"):
            above.insert(0, lines[j])
            j -= 1
        if any(_CONDITION.match(line) for line in above):
            conditional.add(caller)
            continue
        caller_reason = _comment_text(above)
        reasons: dict[str, str] = {}
        # A comment inside the array heads the lines below it, up to the next comment.
        group: list[str] = []
        in_comment = False
        for index in range(key, close + 1):
            line = lines[index]
            code = _strip_comment(line)
            if not code.strip() and line.strip().startswith("#"):
                group = [*group, line] if in_comment else [line]
                in_comment = True
                continue
            in_comment = False
            values = code.split("=", 1)[1] if index == key else code
            for op in re.findall(r'"([a-z0-9][a-z0-9-]*)"', values):
                reasons[op] = _comment_text(group) or caller_reason
        if set(reasons) != set(parsed.get(caller, ())):
            raise ValueError(f"the example's {caller!r} array could not be read line by line")
        grants[caller] = reasons
    return Catalogue(grants=grants, conditional=frozenset(conditional))


def installed_catalogue() -> Catalogue:
    """The example shipped in the package this process runs from."""
    return parse_catalogue(resources.files(__package__).joinpath(CATALOGUE).read_text(encoding="utf-8"))


def declared(policy: bytes) -> dict[str, list[str]]:
    """The policy's ``[callers]`` table."""
    callers = tomllib.loads(policy.decode("utf-8")).get("callers", {})
    if not isinstance(callers, dict):
        raise Refused("the policy's [callers] is not a table")
    return {str(k): list(v) for k, v in callers.items() if isinstance(v, list)}


def missing(catalogue: Catalogue, policy: bytes) -> list[Grant]:
    """Grants the example gives a caller the policy declares, and the policy lacks."""
    have = declared(policy)
    return [
        Grant(caller, op, reason)
        for caller, ops in sorted(have.items())
        if caller in catalogue.grants
        for op, reason in catalogue.grants[caller].items()
        if op not in ops
    ]


def insert(policy: bytes, additions: dict[str, list[str]]) -> bytes:
    """``policy`` with each caller's array extended, every other byte kept.

    Lines are only inserted (or one comma added after an array's last element);
    nothing is reformatted. The result must parse to the old policy with exactly
    these operations appended, or the edit is refused.
    """
    text = policy.decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(newline)
    spans = _caller_lines(lines)
    unplaced = sorted(set(additions) - set(spans))
    if unplaced:
        raise Refused(
            f"cannot find the [callers] array of {', '.join(unplaced)} to add to; edit the policy by hand"
        )
    # Work bottom up, so an earlier caller's line numbers stay valid.
    for caller in sorted(additions, key=lambda c: spans[c][0], reverse=True):
        key, close = spans[caller]
        ops = additions[caller]
        closing = lines[close]
        bracket = _strip_comment(closing).rindex("]")
        if key != close and not closing[:bracket].strip():
            # One element per line: add each as a line of its own, as the last one is indented.
            prev = close - 1
            while prev > key and not _strip_comment(lines[prev]).strip():
                prev -= 1
            code = _strip_comment(lines[prev]).rstrip()
            indent = (
                lines[prev][: len(lines[prev]) - len(lines[prev].lstrip())]
                if prev > key
                else " " * (len(closing) - len(closing.lstrip()) + 4)
            )
            if prev > key and not code.endswith(","):
                lines[prev] = code + "," + lines[prev][len(code) :]
            lines[close:close] = [f'{indent}"{op}",' for op in ops]
        else:
            head = closing[:bracket].rstrip()
            sep = " " if head.endswith(",") or head.endswith("[") else ", "
            added = ", ".join(f'"{op}"' for op in ops)
            lines[close] = head + sep + added + closing[bracket:]
    result = newline.join(lines).encode("utf-8")
    before, after = tomllib.loads(text), tomllib.loads(result.decode("utf-8"))
    expected = dict(before)
    expected["callers"] = {
        k: list(v) + additions.get(k, []) if isinstance(v, list) else v
        for k, v in before.get("callers", {}).items()
    }
    if after != expected:
        raise Refused(
            "adding the grants would change more than the listed operations; edit the policy by hand"
        )
    return result


def parse_pairs(raw: list[str]) -> dict[str, list[str]]:
    """``caller:operation`` arguments, grouped by caller, in order, duplicates refused."""
    pairs: dict[str, list[str]] = {}
    for item in raw:
        match = _PAIR.match(item)
        if not match:
            raise Refused(f"{item!r} is not <caller>:<operation>")
        ops = pairs.setdefault(match["caller"], [])
        if match["op"] in ops:
            raise Refused(f"{item!r} is listed twice")
        ops.append(match["op"])
    if not pairs:
        raise Refused("name at least one <caller>:<operation>")
    return pairs


def check(catalogue: Catalogue, policy: bytes, pairs: dict[str, list[str]]) -> None:
    """Refuse any pair this entry point may not add to ``policy``."""
    have = declared(policy)
    for caller, ops in pairs.items():
        if caller in catalogue.conditional:
            raise Refused(f"the example grants {caller!r} only in some policies; grant it by hand")
        if caller not in catalogue.grants:
            raise Refused(f"the framework's example does not name the caller {caller!r}")
        if caller not in have:
            raise Refused(f"the policy does not declare {caller!r}; adding a caller is done by hand")
        for op in ops:
            if op not in catalogue.grants[caller]:
                raise Refused(f"the framework's example does not grant {op!r} to {caller!r}")
            if op in have[caller]:
                raise Refused(f"{caller!r} already has {op!r}")


def _locate(
    cwd: Path, *, reader: Callable[[Path], bytes | None] = read_regular_file
) -> tuple[Path, Path, bytes, Path]:
    """The checkout, its policy and bytes, and the approved copy's path."""
    base = config.checkout_root(cwd)
    found = config._discover_optional(base, reader=reader)
    if found is None:
        raise Refused(f"no vetted-ops policy found in {base}")
    policy, data = found
    return base, policy, data, config.approved_dir() / config.approved_copy_name(base)


def _command(grants: list[Grant]) -> str:
    pairs = " ".join(f"{g.caller}:{g.op}" for g in grants)
    return f"~/.claude/magpie/vetted-ops/launcher/vetted-op {PROG} add {pairs}"


def plan(cwd: Path, as_json: bool) -> int:
    # `plan` runs inside the sandbox and changes nothing: `add` re-reads the
    # policy strictly, outside it, and acts only on the approved bytes.
    base, policy, data, _ = _locate(cwd, reader=advisory_read)
    catalogue = installed_catalogue()
    grants = missing(catalogue, data)
    conditional = sorted(c for c in catalogue.conditional if c in declared(data))
    if as_json:
        print(
            json.dumps(
                {
                    "policy": str(policy),
                    "checkout": str(base),
                    "missing": [{"caller": g.caller, "op": g.op, "reason": g.reason} for g in grants],
                    "conditional_callers": conditional,
                    "command": _command(grants) if grants else None,
                },
                indent=2,
            )
        )
        return EXIT_OK
    if not grants:
        print(f"{policy}: every caller it declares has the framework example's grants.")
    for grant in grants:
        print(f"{grant.caller}: + {grant.op}" + (f"  ({grant.reason})" if grant.reason else ""))
    if conditional:
        print("Not compared (the example grants them only in some policies): " + ", ".join(conditional))
    if grants:
        print(f"\nTo add and approve them in one step:\n  {_command(grants)}")
    return EXIT_OK


def _write_policy(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".grant-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.chmod(tmp, os.stat(path).st_mode & 0o777)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def add(cwd: Path, raw: list[str]) -> int:
    pairs = parse_pairs(raw)
    base, policy, data, target = _locate(cwd)
    try:
        approved = read_regular_file(target)
    except TamperedPath as exc:
        raise Refused(str(exc)) from None
    if approved != data:
        raise Refused(
            f"{policy} is not the approved copy ({target}), so adding grants here would also approve "
            "changes you have not reviewed. Review and approve it in your own terminal first: "
            f"{config.approval_command(base)}"
        )
    catalogue = installed_catalogue()
    check(catalogue, data, pairs)
    new = insert(data, pairs)
    config.load(source=Source(base=base, policy=policy, data=new))
    # The policy may have been edited since it was read: never overwrite an edit nobody approved.
    if read_regular_file(policy) != data:
        raise Refused(
            f"{policy} changed while the grants were being added; nothing was written. Run the command again."
        )
    _write_policy(policy, new)
    try:
        write_approved(target, new)
    except BaseException:
        # Leave no trace: the policy goes back to the approved bytes, so every entry point still acts.
        _write_policy(policy, data)
        raise
    sys.stdout.writelines(
        difflib.unified_diff(
            data.decode("utf-8").splitlines(keepends=True),
            new.decode("utf-8").splitlines(keepends=True),
            fromfile="approved",
            tofile=str(policy),
        )
    )
    count = sum(len(ops) for ops in pairs.values())
    print(f"\nAdded {count} grant(s) to {policy} and approved it ({target}).")
    for caller, ops in pairs.items():
        for op in ops:
            reason = catalogue.reason(caller, op)
            print(f"  {caller}: + {op}" + (f"  ({reason})" if reason else ""))
    print("If the policy is committed, commit this change so every checkout gets it.")
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=PROG, description=__doc__.split("\n\n", 1)[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p_plan = sub.add_parser("plan", help="list the example's grants the policy lacks, and the add command")
    p_plan.add_argument("--json", action="store_true")
    p_add = sub.add_parser("add", help="add <caller>:<operation> pairs from the example, and approve")
    p_add.add_argument("pairs", nargs="+", metavar="caller:operation")
    args = parser.parse_args(argv)
    cwd = Path.cwd().resolve()
    try:
        if args.command == "plan":
            return plan(cwd, args.json)
        return add(cwd, args.pairs)
    except (Refused, ConfigError, TamperedPath, ValueError, OSError) as exc:
        print(f"{PROG}: refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED
