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

"""The command a skill's pre-flight runs, and the JSON it answers with.

One invocation, one verdict.  `{"verdict": "ok"}` means continue in
silence and is the overwhelmingly common answer; anything else lists
findings, each naming the `preflight-detail.md` section whose rules apply.
The agent never interprets the state itself — that is the whole point of
the command existing.

**Exit status is always 0 for a verdict.**  A finding is not an error; it
is the answer.  A non-zero exit means the check itself could not run, and
the caller falls back to reading the detail file rather than assuming the
project is fine.
"""

import argparse
import os
import sys
from pathlib import Path

from .core import (
    DEFAULT_VERIFY_INTERVAL_DAYS,
    Finding,
    Verdict,
    cached_project_findings,
    container_gateway_findings,
    family_not_adopted_findings,
    inherited_path_findings,
    isolated_setup_findings,
    repo_hardening_suggestions,
    skill_findings,
    verify_findings,
    welcome_findings,
)
from .delegation import findings as delegation_findings
from .harness import detect_harness
from .installed import read_installed
from .lockfile import MalformedLock
from .oversize import findings as oversize_findings
from .python_runtime import findings as python_runtime_findings
from .threat_model_companion import findings as threat_model_findings
from .upgrade import findings as upgrade_findings
from .upgrade import skill_dir_from


def _delegation(root: Path, skill: str) -> list[Finding]:
    """Delegation findings, never fatal to the verdict.

    Unreadable override files are already reported per file; anything worse
    (a layer directory that cannot be listed) drops delegation for this run,
    which leaves the framework default -- the safe reading -- in charge.
    """
    try:
        return delegation_findings(root, skill)
    except OSError:
        return []


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="setup-preflight",
        description="Resolve this project's Magpie setup state and one skill's fingerprint.",
    )
    parser.add_argument("--skill", required=True, help="the skill's frontmatter `name:`")
    parser.add_argument("--hash", dest="surface_hash", help="that skill's `surface_hash:`")
    parser.add_argument(
        "--requires",
        action="append",
        default=[],
        metavar="FILE",
        help="one `requires_config:` entry; repeat for each",
    )
    parser.add_argument("--project-root", default=".", type=Path)
    parser.add_argument(
        "--skill-dir",
        type=Path,
        help="the directory this skill was loaded from; its plugin manifest gives the running "
        "Magpie version, which no other session can overwrite",
    )
    parser.add_argument(
        "--plugin-list",
        metavar="PATH",
        help="harness plugin listing JSON to use instead of running it ('-' for stdin)",
    )
    parser.add_argument(
        "--verify-interval-days",
        type=int,
        default=DEFAULT_VERIFY_INTERVAL_DAYS,
        help="0 disables the periodic verify suggestion",
    )
    parser.add_argument(
        "--isolated-setup-interval-days",
        type=int,
        default=None,
        help="days between isolated-setup-update reminders (default: the "
        "`isolated_setup_update_interval_days` config key, else 7); 0 disables the timer",
    )
    parser.add_argument(
        "--no-welcome",
        action="store_true",
        help="omit the skill family's first-run welcome guide",
    )
    parser.add_argument(
        "--no-repo-hardening",
        action="store_true",
        help="omit the scheduled suggestion to run repo-hardening-audit",
    )
    parser.add_argument(
        "--no-oversize",
        action="store_true",
        help="skip the check for skills and agent-instruction files this branch grew past their budget",
    )
    parser.add_argument(
        "--no-rules",
        action="store_true",
        help="omit each finding's rules text (the verdict alone)",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="recompute the project scope instead of reusing a recent identical verdict",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root: Path = args.project_root

    try:
        harness, installed = read_installed(args.plugin_list)
        # Session checks still apply when the plugin listing is unavailable.
        session = harness or detect_harness(os.environ, require_session=True)
        if args.no_cache:
            from .core import project_findings

            project, cached = project_findings(root, installed, harness), False
        else:
            project, cached = cached_project_findings(root, installed, harness=harness)
        findings = [
            *([] if args.no_welcome else welcome_findings(root, args.skill)),
            *upgrade_findings(root, installed, harness, skill_dir=skill_dir_from(args.skill_dir)),
            *project,
            *skill_findings(root, args.skill, args.surface_hash, args.requires),
            *_delegation(root, args.skill),
            *family_not_adopted_findings(root, args.skill, session),
            *inherited_path_findings(root),
            *isolated_setup_findings(root, args.isolated_setup_interval_days),
            *python_runtime_findings(),
            *container_gateway_findings(root, session),
            *verify_findings(root, args.verify_interval_days),
            *([] if args.no_repo_hardening else repo_hardening_suggestions(root)),
            *threat_model_findings(root, args.skill, session),
            *([] if args.no_oversize else oversize_findings(root)),
        ]
    except MalformedLock as exc:
        print(f"setup-preflight: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"setup-preflight: {exc}", file=sys.stderr)
        return 2

    verdict = Verdict("action" if findings else "ok", findings, project_cached=cached)
    print(verdict.to_json(with_rules=not args.no_rules))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
