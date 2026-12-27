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
"""`repo-health-config hardening` — the effective `repo_health.hardening` block as JSON.

Exit 0 when the config is valid, 1 when it has errors (the JSON lists
them), 2 on a usage error.
"""

import argparse
import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from repo_health_config.hardening import load, load_files, policy_drift_warnings
from repo_health_config.layers import OVERRIDES_DIR


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="repo-health-config", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    hardening = sub.add_parser("hardening", help="load, layer and check the hardening block: {ok, errors, warnings, sources, config, expired_opt_outs}")
    hardening.add_argument("--project-root", default=".", help="repository root whose Magpie config layers are read (default: cwd)")
    hardening.add_argument("--file", help="check this one file as the committed copy, with no personal layer")
    hardening.add_argument(
        "--vetted-ops-policy",
        metavar="PATH",
        help="vetted-ops policy compared with the cloud block (default: <project-root>/.apache-magpie-overrides/tools/vetted-ops/config.toml)",
    )
    hardening.add_argument(
        "--today",
        metavar="YYYY-MM-DD",
        type=_iso_date,
        help="the date opt-out expiry is judged on (default: today, UTC)",
    )
    return parser


def _iso_date(value: str) -> date:
    """Parse `--today`; argparse reports a bad value as a usage error."""
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"must be YYYY-MM-DD, got {value!r}") from None


def run(argv: list[str] | None = None) -> tuple[dict[str, Any], int]:
    parser = _parser()
    args = parser.parse_args(argv)
    today = args.today or datetime.now(UTC).date()
    if args.file:
        path = Path(args.file)
        if not path.is_file():
            parser.error(f"--file {args.file}: no such file")
        loaded = load_files(path, None)
    else:
        loaded = load(Path(args.project_root).resolve())
    policy = Path(args.vetted_ops_policy) if args.vetted_ops_policy else Path(args.project_root).resolve() / OVERRIDES_DIR / "tools/vetted-ops/config.toml"
    if loaded.config.cloud.state == "providers" and policy.is_file():
        loaded.warnings.extend(policy_drift_warnings(loaded.config.cloud, policy))
    return loaded.as_dict(today), 0 if loaded.ok else 1


def main(argv: list[str] | None = None) -> int:
    result, code = run(argv)
    json.dump(result, sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
