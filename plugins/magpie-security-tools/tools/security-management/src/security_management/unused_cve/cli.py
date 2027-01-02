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
"""`security-management unused-cve …` — keep a CVE ID no issue needs, and give it to the next one.

Every command reads one JSON file, prints JSON and runs nothing. The rules
are in `shared.unused_cve`; security-issue-deduplicate, -invalidate, -sync and
security-cve-allocate use them through these commands and through their own.
"""

import argparse
from typing import Any

from security_management.cli import emit, read_object, refuse
from security_management.shared import unused_cve

FAMILY = "unused-cve"

COMMANDS = {
    "decide": "keep, retract, ask or probe (JSON: cve_id, unused_ids, state, shared, ledger)",
    "keep-plan": "the writes that free the ID (JSON: decide's fields, tracker, number, caller, workspace, date)",
    "pick": "which kept ID an issue gets, or that a new one is reserved (JSON: issues, ledger, comments, states)",
    "claim": "the record that takes a kept ID off the ledger (JSON: cve_id, issue, state, ledger, comments)",
    "check-claim": "whether this tracker holds the ID after the claim landed (JSON: cve_id, issue, comments)",
}


def add_parsers(sub: Any) -> None:
    parser = sub.add_parser(FAMILY, help="unused CVE IDs: keep, pick, claim")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in COMMANDS.items():
        commands.add_parser(name, help=help_text).add_argument(
            "--input", required=True, help="JSON file written with the Write tool"
        )


def dispatch(args: argparse.Namespace) -> int:
    data = read_object(args.input)
    handlers = {
        "decide": unused_cve.decide,
        "keep-plan": unused_cve.keep_plan,
        "pick": unused_cve.pick,
        "claim": unused_cve.claim,
        "check-claim": unused_cve.check_claim,
    }
    result = handlers[args.command](data)
    if result.get("ok") is False:
        return refuse(str(result["refused"]))
    emit(result)
    return 0
