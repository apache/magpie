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
"""`release-management atr-client check` — verify the uv-installed client."""

import argparse
import json
from pathlib import Path
from typing import Any

from release_management.atr_client import check as atr_check
from release_management.cli import emit

FAMILY = "atr-client"


def add_parsers(sub: Any) -> None:
    parser = sub.add_parser(FAMILY, help="check the uv-installed ATR client against its commit baseline")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser(
        "check", help="read atr_client_min_commit from release-config preflight JSON"
    )
    command.add_argument("--preflight", required=True, help="file holding `release-config preflight` output")
    command.add_argument("--tools-dir", help="uv tool directory override (primarily for deterministic tests)")
    command.add_argument("--receipt", help="direct_url.json override (primarily for deterministic tests)")


def dispatch(args: argparse.Namespace) -> int:
    try:
        preflight = json.loads(Path(args.preflight).read_text(encoding="utf-8"))
        values = preflight["values"]
        if not isinstance(values, dict) or "atr_client_min_commit" not in values:
            raise KeyError("values.atr_client_min_commit")
        baseline = values["atr_client_min_commit"]
    except (
        OSError,
        json.JSONDecodeError,
        UnicodeDecodeError,
        KeyError,
        TypeError,
        AttributeError,
    ) as exc:
        emit(
            atr_check._result(
                "blocked-invalid-preflight",
                f"ATR client baseline check blocked: cannot read `atr_client_min_commit` from --preflight ({exc}).",
                blocker=True,
            )
        )
        return 2
    out = atr_check.check(
        baseline,
        tools_dir=Path(args.tools_dir) if args.tools_dir else None,
        receipt_path=Path(args.receipt) if args.receipt else None,
    )
    emit(out)
    return 2 if out["blockers"] else 0
