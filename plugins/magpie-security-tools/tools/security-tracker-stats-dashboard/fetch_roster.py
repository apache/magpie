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

"""Dump the security-team roster (tracker repo's collaborators) to <cache>/roster.txt."""

import os

from gh_retry import run_gh
from private_files import cache_root, private_dir, write_text

ROOT = cache_root()
REPO = os.environ.get("TRACKER_STATS_REPO", "airflow-s/airflow-s")

private_dir(ROOT)

r = run_gh(
    ["gh", "api", f"repos/{REPO}/collaborators", "--jq", ".[].login", "--paginate"],
    timeout=60,
)

logins = [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
write_text(f"{ROOT}/roster.txt", "".join(f"{ln}\n" for ln in sorted(set(logins))))

print(f"Wrote {len(set(logins))} roster handles to {ROOT}/roster.txt")
