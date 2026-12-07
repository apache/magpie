#!/bin/sh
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

# Stage this framework copy's agent-guard engine for snapshot installs.
#
#   sh tools/agent-guard/stage-engine.sh [--version <version>] <harness>...
#
# Run it from a fresh copy of the framework (see
# docs/setup/staged-guard-engine.md), in your own terminal. For each harness
# (claude, codex, copilot, grok) it copies the engine and every plugin's
# skills (their guards, SKILL.md and other files) into
#
#   ~/.local/share/apache-magpie/<harness>/agent-guard/<version>/
#
# read-only, where <version> is this copy's framework version. A snapshot
# install's hook loads the engine only from there, and only for the version
# of the project's snapshot. An existing staged version is left unchanged.
# With --version, the copy must be exactly that version.
set -eu

usage() {
  printf 'usage: stage-engine.sh [--version <version>] <claude|codex|copilot|grok>...\n' >&2
  exit 2
}

expected=""
if [ "${1:-}" = "--version" ]; then
  [ $# -ge 2 ] || usage
  expected=$2
  shift 2
fi
[ $# -ge 1 ] || usage
for harness in "$@"; do
  case "$harness" in
    claude | codex | copilot | grok) ;;
    *) usage ;;
  esac
done

framework=$(cd "$(dirname "$0")/../.." && pwd)
engine="$framework/tools/agent-guard/src/agent_guard"
[ -f "$engine/__init__.py" ] || {
  printf 'stage-engine: no agent-guard engine under %s\n' "$framework" >&2
  exit 2
}
version=$(sed -n 's/^version = "\([0-9][0-9A-Za-z.+-]*\)"$/\1/p' "$framework/pyproject.toml" | head -n 1)
[ -n "$version" ] || {
  printf 'stage-engine: cannot read the framework version from %s/pyproject.toml\n' "$framework" >&2
  exit 2
}
if [ -n "$expected" ] && [ "$expected" != "$version" ]; then
  printf 'stage-engine: this copy is version %s, not %s\n' "$version" "$expected" >&2
  exit 2
fi

for harness in "$@"; do
  dest="$HOME/.local/share/apache-magpie/$harness/agent-guard/$version"
  if [ -e "$dest" ]; then
    if [ -f "$dest/tools/agent-guard/src/agent_guard/__init__.py" ]; then
      printf 'stage-engine: %s already staged at %s (left unchanged)\n' "$version" "$dest"
      continue
    fi
    printf 'stage-engine: %s exists but holds no engine; remove it and retry\n' "$dest" >&2
    exit 2
  fi
  work="$dest.partial.$$"
  mkdir -p "$work/tools/agent-guard/src" "$work/plugins"
  cp -R "$engine" "$work/tools/agent-guard/src/"
  # Every plugin's skills, whole: the engine reads their guards and their
  # SKILL.md and other Markdown files (the names and --caller values a skill
  # uses). The top-level skills/ links point into them.
  for skills in "$framework"/plugins/*/skills; do
    [ -d "$skills" ] || continue
    rel=${skills#"$framework"/}
    mkdir -p "$work/$(dirname "$rel")"
    cp -R "$skills" "$work/$rel"
  done
  if [ -d "$framework/skills" ]; then
    cp -R "$framework/skills" "$work/skills"
  fi
  find "$work" -name __pycache__ -type d -prune -exec rm -rf {} +
  chmod -R a-w "$work"
  chmod u+w "$work"
  mv "$work" "$dest"
  chmod a-w "$dest"
  printf 'stage-engine: staged %s for %s at %s\n' "$version" "$harness" "$dest"
done
