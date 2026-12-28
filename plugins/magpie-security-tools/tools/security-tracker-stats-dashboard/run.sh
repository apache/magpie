#!/bin/bash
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
#
# Orchestrator - fetch all data then render the dashboard.
#
# Usage: run.sh [output-path]
#
# Env overrides:
#   TRACKER_STATS_CACHE          (default: $TMPDIR/tracker-stats-cache)
#   TRACKER_STATS_OUT            (default: $TMPDIR/airflow_s_monthly.html - or arg $1)
#   TRACKER_STATS_REPO           tracker repo (default: airflow-s/airflow-s)
#   TRACKER_STATS_BUCKETS        monthly | quarterly (overlay)
#   TRACKER_STATS_START          "YYYY-MM" / "YYYY-Qn" (overlay)
#   TRACKER_STATS_UPSTREAM_REPO  upstream repo slug or "none" (overlay)
#   TRACKER_STATS_CONFIG         path to a YAML overlay file
#
# render.py reads its config from `scripts/default-config.yaml`,
# optionally overlaid by $TRACKER_STATS_CONFIG and the env-var quick
# overrides above. See default-config.yaml for the schema.

set -e
HERE="$(cd "$(dirname "$0")" && pwd)"

if [ -n "$1" ]; then
  export TRACKER_STATS_OUT="$1"
fi

# Prefer python with PyYAML if available; render.py falls back to a tiny
# built-in YAML subset parser when pyyaml is missing. Adopters who use
# `uv` can opt in to a clean PyYAML invocation by setting
# TRACKER_STATS_PY=uv-yaml; default is plain python3. `uv tool run` reads no
# project, uv.toml or .python-version of the current directory; `uv run` does,
# even with --no-project.
PY="${TRACKER_STATS_PY:-python3}"
case "$PY" in
  uv-yaml)
    PY_CMD=(uv tool run --with pyyaml==6.0.3 python3)
    ;;
  *)
    PY_CMD=("$PY")
    ;;
esac

echo "-> fetch_issues"
"${PY_CMD[@]}" "$HERE/fetch_issues.py"

echo "-> fetch_roster"
"${PY_CMD[@]}" "$HERE/fetch_roster.py"

echo "-> fetch_bodies"
"${PY_CMD[@]}" "$HERE/fetch_bodies.py"

echo "-> fetch_events"
"${PY_CMD[@]}" "$HERE/fetch_events.py"

echo "-> fetch_prs"
"${PY_CMD[@]}" "$HERE/fetch_prs.py"

echo "-> render"
"${PY_CMD[@]}" "$HERE/render.py"

# render.py prints the path it wrote ("Wrote <path>"), so it is not guessed here.
echo "done"
