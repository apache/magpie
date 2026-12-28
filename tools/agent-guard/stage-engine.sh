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

# Stage this framework copy's agent-guard engine for snapshot installs and the framework checkout.
#
#   sh tools/agent-guard/stage-engine.sh [--version <version>] <harness>...
#
# Run it from a fresh copy of the framework (see
# docs/setup/staged-guard-engine.md), in your own terminal. For each harness
# (claude, codex, copilot, freehand, grok, kiro) it copies the engine and every plugin's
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
# at that version, only once every named harness's copy is in place. A
# snapshot install's hook loads only the version named there, and only while
# the project's snapshot is that same version.
# The Freehand and Kiro hooks, and the framework checkout's own Codex and Copilot
# hooks, which have no snapshot to match, load the version named there.
# The agent-guard directory, its version directories and `current` are left
# read-only.
# With --version, the copy must be exactly that version.
set -eu

usage() {
  printf 'usage: stage-engine.sh [--version <version>] <claude|codex|copilot|freehand|grok|kiro>...\n' >&2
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
    claude | codex | copilot | freehand | grok | kiro) ;;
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

# Each harness's agent-guard directory, its version directories and its
# `current` file stay read-only between runs. This run makes the directory
# writable only while it works, and the EXIT trap makes it read-only again
# and removes unfinished copies, whatever happens.
lock() {
  for h in "$@"; do
    b="$HOME/.local/share/apache-magpie/$h/agent-guard"
    [ -d "$b" ] || continue
    for leftover in "$b/$version.partial.$$" "$b/current.$$"; do
      if [ -e "$leftover" ]; then
        chmod -R u+w "$leftover"
        rm -rf "$leftover"
      fi
    done
    [ ! -e "$b/current" ] || chmod a-w "$b/current"
    chmod a-w "$b"
  done
}
trap 'lock "$@"' EXIT

# 1. Build every harness's copy beside the live ones.
for harness in "$@"; do
  base="$HOME/.local/share/apache-magpie/$harness/agent-guard"
  mkdir -p "$base"
  chmod u+w "$base"
  work="$base/$version.partial.$$"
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
done

# 2. Move each copy into place. An existing copy of this version is moved
# aside first and put back if the new one cannot be moved in.
for harness in "$@"; do
  base="$HOME/.local/share/apache-magpie/$harness/agent-guard"
  dest="$base/$version"
  work="$dest.partial.$$"
  old="$dest.old.$$"
  if [ -e "$dest" ]; then
    chmod u+w "$dest"
    mv "$dest" "$old"
  fi
  if ! mv "$work" "$dest"; then
    if [ -e "$old" ]; then
      mv "$old" "$dest"
      chmod a-w "$dest"
    fi
    printf 'stage-engine: could not move the new copy into %s; the previous copy is unchanged\n' "$dest" >&2
    exit 2
  fi
  chmod a-w "$dest"
  if [ -e "$old" ]; then
    chmod -R u+w "$old"
    rm -rf "$old"
  fi
done

# 3. Only once every copy is in place, point every harness at this version.
for harness in "$@"; do
  printf '%s\n' "$version" >"$HOME/.local/share/apache-magpie/$harness/agent-guard/current.$$"
done
for harness in "$@"; do
  base="$HOME/.local/share/apache-magpie/$harness/agent-guard"
  mv -f "$base/current.$$" "$base/current"
  printf 'stage-engine: staged %s for %s at %s (current)\n' "$version" "$harness" "$base/$version"
done
