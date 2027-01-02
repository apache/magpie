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
"""Explicit lifecycle hooks for an adopter's trusted host launcher."""

import argparse
import sys

from .agent_identity import IdentityError, issue


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Record an instance with the configured identity adapter.")
    parser.add_argument("kind", choices=("session", "subagent", "worktree"))
    args = parser.parse_args(argv)
    try:
        print(issue(args.kind))
    except IdentityError:
        print("agent-identity: instance registration refused", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
