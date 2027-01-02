#!/usr/bin/env bash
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

# Run the stdlib unittest suites that sit next to skills' sibling scripts
# (plugins/*/skills/*/tests). Those scripts are not workspace members, so
# the workspace pytest hook never sees them.
set -euo pipefail
cd "$(dirname "$0")/../.."
shopt -s nullglob
suites=(plugins/*/skills/*/tests)
[ "${#suites[@]}" -gt 0 ] || exit 0
jobs=$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 2)
case $jobs in '' | *[!0-9]*) jobs=2 ;; esac
[ "$jobs" -ge 1 ] || jobs=1
[ "$jobs" -le 8 ] || jobs=8
# One process per suite, several at once. Each suite's output is held back and
# printed in one piece, so the suites do not mix; xargs fails if any suite did.
export PYTHONDONTWRITEBYTECODE=1
# shellcheck disable=SC2016 # expanded by the inner sh
printf '%s\n' "${suites[@]}" | xargs -P "$jobs" -I{} sh -c '
    rc=0
    out=$(sh plugins/magpie-setup/launcher/magpie-python -m unittest discover -s "$1" -q 2>&1 </dev/null) || rc=1
    [ "$rc" -eq 0 ] || out="$out
FAILED: $1"
    printf "%s\n" "$out" >&2
    exit "$rc"
' sh {} || exit 1
