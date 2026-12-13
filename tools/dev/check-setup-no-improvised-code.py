#!/usr/bin/env magpie-python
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
"""Fail when a setup instruction tells the agent to compose code.

`setup` must reach every write through a shipped operation: the settings
merge, the lock write, the template scaffold, or a console script in
`setup_preflight`.  A sentence that tells the agent to write a file itself, or
to compose a script, leaves the mechanics open and brings back the unreviewed
code the named operations removed.

The check is deliberately narrow: it matches the imperative phrases, not a
word such as "script" in ordinary prose, and a line that also says "never",
"do not", "avoid", "instead of" or "without" is a prohibition, not an
instruction.  Inline code and fenced blocks are skipped, because a quoted
anti-pattern is documentation, not a step.

Usage: check-setup-no-improvised-code.py [FILE ...]   (no files: the setup skills)
Exit status: 0 clean, 1 findings.
"""

import re
import sys
from pathlib import Path

SETUP_SKILLS = Path("plugins/magpie-setup/skills")

FORBIDDEN = (
    re.compile(r"\bwrite\s+(?:the|this)\s+file\s+yourself\b", re.IGNORECASE),
    re.compile(r"\bwrite\s+it\s+yourself\b", re.IGNORECASE),
    re.compile(r"\bcompose\s+(?:a|the)?\s*(?:script|code|file)\b", re.IGNORECASE),
    re.compile(r"\bhand-write\s+(?:a|the)\s+(?:\w+\s+){0,2}(?:file|script)\b", re.IGNORECASE),
    re.compile(r"\binline\s+(?:python|code|script)\b", re.IGNORECASE),
)
PROHIBITION = re.compile(r"\b(?:never|don't|do not|must not|avoid)\b", re.IGNORECASE)
IMMEDIATE_PROHIBITION = re.compile(r"\b(?:instead of|without)\s+$", re.IGNORECASE)
CODE_SPAN = re.compile(r"`[^`]*`")
FENCE = re.compile(r"^\s*(?:```|~~~)")


def is_prohibited(prose: str, start: int) -> bool:
    """True when a negator just before ``start`` governs the imperative."""
    before = re.split(r"[,;:]", prose[:start])[-1]
    if IMMEDIATE_PROHIBITION.search(before):
        return True
    return bool(PROHIBITION.search(" ".join(before.split()[-5:])))


def findings_in(path: str, text: str) -> list[str]:
    """`path:line: message` for each imperative that asks for composed code."""
    out: list[str] = []
    in_fence = False
    for number, line in enumerate(text.splitlines(), start=1):
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        stripped = line.strip()
        if stripped.startswith("<!--") or stripped.startswith("#!"):
            continue
        prose = CODE_SPAN.sub("", line)
        for pattern in FORBIDDEN:
            match = pattern.search(prose)
            if match and not is_prohibited(prose, match.start()):
                out.append(
                    f"{path}:{number}: {match.group(0)!r} asks the agent to compose code; "
                    "use a shipped setup operation instead"
                )
                break
    return out


def files_from_args(args: list[str]) -> list[Path]:
    if args:
        return [Path(arg) for arg in args]
    return [path for path in sorted(SETUP_SKILLS.rglob("*.md")) if "/fixtures/" not in path.as_posix()]


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    findings: list[str] = []
    for path in files_from_args(args):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            print(f"check-setup-no-improvised-code: {exc}", file=sys.stderr)
            return 2
        findings += findings_in(path.as_posix(), text)
    for finding in findings:
        print(finding)
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
