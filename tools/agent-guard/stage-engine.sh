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
# read-only, where <version> is this copy's framework version, replacing any
# copy of that version already there, and records where the copy came from
# in its STAGED file. It then points
#
#   ~/.local/share/apache-magpie/<harness>/agent-guard/current
#
# at that version. A snapshot install's hook loads only the version named
# there, and only while the project's snapshot is that same version.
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
commit=$(git -C "$framework" rev-parse HEAD 2>/dev/null || printf 'none (not a git checkout)')

for harness in "$@"; do
  base="$HOME/.local/share/apache-magpie/$harness/agent-guard"
  dest="$base/$version"
  work="$dest.partial.$$"
  old="$dest.old.$$"
  mkdir -p "$work/tools/agent-guard/src"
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
  printf 'version: %s\nsource: %s\ncommit: %s\nstaged: %s\n' \
    "$version" "$framework" "$commit" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >"$work/STAGED"
  chmod -R a-w "$work"
  chmod u+w "$work"
  # Replace an existing copy of this version: move it aside, move the new one
  # in, then remove the old one.
  if [ -e "$dest" ]; then
    chmod u+w "$dest"
    mv "$dest" "$old"
  fi
  mv "$work" "$dest"
  chmod a-w "$dest"
  if [ -e "$old" ]; then
    chmod -R u+w "$old"
    rm -rf "$old"
  fi
  printf '%s\n' "$version" >"$base/current.$$"
  mv "$base/current.$$" "$base/current"
  printf 'stage-engine: staged %s for %s at %s (current)\n' "$version" "$harness" "$dest"
done
