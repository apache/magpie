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
#
# agent-iso.sh — launch an agent CLI with a clean environment.
#
# This is layer 0 of the secure-agent setup (see
# `docs/setup/secure-agent-setup.md`): strip every credential-shaped
# environment variable from the parent shell before exec'ing the
# agent, so it never sees `$AWS_*`, `$GH_TOKEN`, `$ANTHROPIC_API_KEY`,
# etc. that an unrelated terminal session may have exported into your
# interactive shell.
#
# The clean-env strip is agent-agnostic. Sourcing the script exposes an
# isolated `*-iso` entry point and aliases the normal command for every
# supported harness, so the clean launcher is the normal command in an
# interactive shell.
# Only the Claude Code path additionally injects the in-process `--settings`
# sandbox grant below; OpenCode, Copilot and the other harnesses get no
# filesystem isolation from this wrapper (that requires a sandbox the
# adopter runs around the whole agent), except Junie and Grok, whose CLI
# sandboxes are forced, and Goose, which runs inside the sandbox runtime.
#
# Filesystem-level isolation (the bigger lift) is enforced by
# Claude Code's `sandbox` feature — see the `.claude/settings.json`
# block in `docs/setup/secure-agent-setup.md`. This wrapper is the
# environment-variable counterpart.
#
# Usage:
#   - Source it from your shell rc:
#       source /path/to/agent-iso.sh
#       and then invoke the agent CLI normally.
#   - Or invoke directly: `bash agent-iso.sh [claude args ...]`. To
#     isolate OpenCode when executing directly, either set
#     `AGENT_ISO_AGENT=opencode` or invoke via a symlink named
#     `opencode-iso`.
#
# To inject a single credential explicitly for one session:
#   AGENT_ISO_ALLOW=GH_TOKEN claude-iso       # token already set in the shell
#   AGENT_ISO_ALLOW=AWS_PROFILE AWS_PROFILE=read-only claude-iso
#
#   # Keep selected normal commands unwrapped; explicit *-iso commands remain available.
#   AGENT_ISO_EXCLUDE=claude,codex
#   AGENT_ISO_DISABLE_CLAUDE=1
#   AGENT_ISO_EXCLUDE=kiro-cli     # or kiro: the Kiro alias is kiro-cli, its harness name kiro
#
# Current-repo auto-allow:
#   Whenever the wrapper is invoked from inside a git working
#   tree, claude-iso automatically grants the session's sandbox
#   read access to that working tree's root (resolved via
#   `git rev-parse --show-toplevel`). Without this, the agent
#   can't read the source the user just `cd`'d into unless the
#   repo path was hand-listed in `.claude/settings.json` ahead of
#   time. Outside a git repo it's a silent no-op. The path is
#   injected via a one-shot `--settings` merge — nothing on disk
#   changes — and a stderr banner reports what was added.
#   The root must be the nearest directory with a `.git` above the
#   launch directory, and neither the home directory nor a parent of
#   it. A root that git reports from elsewhere (`core.worktree`,
#   GIT_WORK_TREE) is not added, and the banner says so.
#
# Worktree mode (`claude-iso -w` / `claude-iso --worktree`):
#   Additive on top of the current-repo auto-allow above. When
#   `-w` / `--worktree` is present in the args AND the wrapper is
#   invoked from inside a git repo, claude-iso also grants read
#   access to the *main* repo (resolved via
#   `git rev-parse --git-common-dir`, so it works whether you
#   launch from the main checkout or from a nested worktree).
#   The main repo is added only when its own git directory lists
#   the launch worktree; in a submodule, only the submodule's own
#   git directory is added, when it names the checkout. A checkout
#   made with `--separate-git-dir` gets its toplevel only.
#   When run in the main repo, the toplevel and the main repo
#   resolve to the same path and are deduped. Both paths ride
#   into the session via a single `--settings` injection that
#   Claude merges into the loaded settings stack at startup,
#   before the sandbox is initialised.

# ASF hosts for one Antigravity session (#2003).
#
# Antigravity keeps its permission rules in one user-scope file, so an ASF
# project's hosts cannot go there without reaching every repository. Instead
# `agent-iso agy` passes them for one session with `agy --settings`, which is
# never saved, when all of these hold:
#   - the launch starts a session (not `agy plugin …`, `--help`, …) and
#     carries no --settings of the user's own;
#   - the launch directory is inside a git checkout (git run with a clean
#     environment, its reported root checked to contain the launch directory)
#     whose resolved project.md holds one explicit `organization: ASF`, as
#     decided by setup_preflight.organization_network from agy's own installed
#     Magpie plugin, ~/.gemini/config/plugins/magpie/, which the shipped
#     profile denies agents writing (write_file(~/.gemini/config)) and no
#     other harness's sandbox can reach: the check runs outside the sandbox,
#     so it is only ever taken from there and run on the Python 3.14 that
#     magpie-python finds on the PATH directories no sandbox can write, with a
#     stripped environment and no site-packages, its answer counting only when
#     it is exactly the reviewed host list below;
#   - the user approved this checkout (agent_iso_agy_asf_approved).
# AGENT_ISO_ASF=0 turns it off. Anything unexpected means no grant.
# The reviewed host list, as a function rather than a variable: a shell that
# replays this file's functions from a snapshot (`typeset -f`) drops its
# plain variables.
_agent_iso_asf_hosts() {
  printf '%s' "lists.apache.org dist.apache.org repository.apache.org downloads.apache.org archive.apache.org cveprocess.apache.org"
}

# The resolved path of an existing directory `$1`, or `$1` itself when it does
# not exist, either way with a run of leading slashes folded into one;
# zsh resolves with :A, since it runs chpwd hooks even on `builtin cd`.
_agent_iso_realdir() {
  local dir
  if [[ -n "${ZSH_VERSION-}" ]]; then
    # shellcheck disable=SC2296
    dir="${1:A}"
  else
    dir="$( (builtin cd -P -- "$1" 2>/dev/null && builtin pwd -P) || printf '%s' "$1" )"
  fi
  # bash keeps exactly two leading slashes, which a text comparison misses.
  if [[ "$dir" == //* ]]; then
    dir="/${dir#"${dir%%[!/]*}"}"
  fi
  printf '%s' "$dir"
}

# The resolved path of the file `$1`, every symlink followed. bash has no
# builtin for it and `realpath` is missing on older macOS.
_agent_iso_realfile() {
  if [[ -n "${ZSH_VERSION-}" ]]; then
    # shellcheck disable=SC2296
    printf '%s' "${1:A}"
    return 0
  fi
  local file="$1" link dir hops=0
  while link="$(command -p readlink -- "$file" 2>/dev/null)"; do
    hops=$((hops + 1))
    [[ "$hops" -le 40 ]] || return 1
    case "$link" in
      /*) file="$link" ;;
      *) file="${file%/*}/$link" ;;
    esac
  done
  [[ -e "$file" && ! -L "$file" ]] || return 1
  dir="$(_agent_iso_realdir "${file%/*}/")"
  printf '%s/%s' "${dir%/}" "${file##*/}"
}

# The first `$1` on PATH that no sandboxed agent can have written: both the
# PATH directory and the file it resolves to lie outside the checkout `$2` and
# the other places _agent_iso_writable_dirs lists. A match inside one, such as
# an active virtualenv's python3, would otherwise run outside the sandbox, so
# it is passed over for the next one.
# Printed as PATH spells it, not resolved: a mise or volta shim is a link to
# one program that acts by the name it is called by.
# Fails with 1 when PATH has no `$1`, and with 2, printing the first match,
# when every match was passed over. With 3, it prints the first match passed
# over only because the launch directory is the home directory, where the
# user's own installs live; the caller decides whether to use it.
# A name with a slash is a path the user gave and is no PATH lookup, so it is
# returned as it is.
_agent_iso_find_bin() {
  local rest="$PATH:" entry found real dir writable="" but_home="" refused="" at_home=""
  if [[ "$1" == */* ]]; then
    [[ -f "$1" && -x "$1" ]] || return 1
    printf '%s' "$1"
    return 0
  fi
  while [[ -n "$rest" ]]; do
    entry="${rest%%:*}"
    rest="${rest#*:}"
    # An empty or relative entry follows the current directory.
    [[ "$entry" == /* ]] || entry="$PWD/$entry"
    entry="${entry%/}"
    found="$entry/$1"
    [[ -f "$found" && -x "$found" ]] || continue
    if [[ -z "$writable" ]]; then
      writable="$(_agent_iso_writable_dirs "$2")"
      but_home="$(_agent_iso_without_home "$writable")"
    fi
    dir="$(_agent_iso_realdir "$entry/")"
    real="$(_agent_iso_realfile "$found")" || real=""
    if [[ -n "$real" ]]; then
      if ! _agent_iso_under_any "$dir" "$writable" && ! _agent_iso_under_any "$real" "$writable"; then
        printf '%s' "$found"
        return 0
      fi
      if [[ -z "$at_home" ]] && ! _agent_iso_under_any "$dir" "$but_home" \
        && ! _agent_iso_under_any "$real" "$but_home"; then
        at_home="$found"
      fi
    fi
    refused="${refused:-$found}"
  done
  if [[ -n "$at_home" ]]; then
    printf '%s' "$at_home"
    return 3
  fi
  [[ -n "$refused" ]] || return 1
  printf '%s' "$refused"
  return 2
}

# The newline-separated directories `$1` without the home directory itself.
# They hold it only for a launch from there.
_agent_iso_without_home() {
  local rest="$1" dir home
  home="$(_agent_iso_realdir "${HOME%/}")"
  while [[ -n "$rest" ]]; do
    dir="${rest%%$'\n'*}"
    rest="${rest#"$dir"}"
    rest="${rest#$'\n'}"
    [[ -z "$dir" || "$dir" == "$home" ]] || printf '%s\n' "$dir"
  done
}

# The resolved path of the `$1` _agent_iso_find_bin finds, or failure.
_agent_iso_trusted_bin() {
  local found
  found="$(_agent_iso_find_bin "$1" "$2")" || return 1
  _agent_iso_realfile "$found"
}

# Tells the user that launcher `$1`, started in the home directory, runs `$2`
# from there. A session in home can write most of it anyway, so refusing the
# usual place of an install would protect little.
_agent_iso_warn_home() {
  echo "$1: warning: running $2, which a session started in your home directory can write. Start in a project directory instead." >&2
}

# Tells the user why launcher `$1` stops: every `$2` on PATH was passed over,
# `$3` first.
_agent_iso_refuse_bin() {
  echo "$1: not running $3: it is in a directory a sandboxed session can write (the launch directory or one above it, a temporary directory or a cache), and PATH has no other '$2'. Install '$2' outside those, for example in ~/.local/bin, and put that directory on PATH." >&2
}

# Whether the resolved path `$1` lies outside every place a sandboxed agent can
# write, as _agent_iso_find_bin requires of a command; `$2` is the checkout.
_agent_iso_trusted_path() {
  ! _agent_iso_under_any "$1" "$(_agent_iso_writable_dirs "$2")"
}

# The resolved directories a sandboxed agent may write, one per line: the
# checkout `$1`, the launch directory, temporary directories, ~/.cache, and any
# directory above the launch directory up to the root, which may be a checkout,
# apart from home itself, its parents, and system install locations.
_agent_iso_writable_dirs() {
  local dir here home up
  here="$(_agent_iso_realdir .)"
  # A deleted directory resolves to `.`, which the loop below would never leave.
  [[ "$here" == /* ]] || here="$(_agent_iso_realdir "$PWD")"
  home="$(_agent_iso_realdir "${HOME%/}")"
  up="$here"
  while [[ "$up" == /* && "$up" != "/" ]]; do
    case "$up" in
      "$home"|/usr|/usr/local|/opt|/opt/homebrew|/opt/local|/nix|/nix/store|/bin|/sbin|/Library|/System|/Applications) ;;
      *) [[ "$home" == "$up"/* ]] || printf '%s\n' "$up" ;;
    esac
    up="${up%/*}"
  done
  for dir in "$1" "$here" "$PWD" "${TMPDIR:-/tmp}" /tmp /private/tmp /var/tmp /private/var/tmp /var/folders /private/var/folders "${HOME%/}/.cache" "${XDG_CACHE_HOME-}"; do
    [[ -n "$dir" ]] || continue
    dir="$(_agent_iso_realdir "${dir%/}")"
    dir="${dir%/}"
    [[ -n "$dir" ]] && printf '%s\n' "$dir"
  done
}

# Whether the path `$1` is one of the newline-separated directories `$2` or
# lies under one.
_agent_iso_under_any() {
  local rest="$2" dir
  while [[ -n "$rest" ]]; do
    dir="${rest%%$'\n'*}"
    rest="${rest#"$dir"}"
    rest="${rest#$'\n'}"
    [[ -n "$dir" ]] || continue
    [[ "$1" == "$dir" || "$1" == "$dir"/* ]] && return 0
  done
  return 1
}

# Whether the directory `$1` is the home directory or one above it.
_agent_iso_holds_home() {
  local up
  up="$(_agent_iso_realdir "${HOME%/}")"
  while [[ "$up" == /* ]]; do
    [[ "$1" -ef "$up" ]] && return 0
    up="${up%/*}"
  done
  [[ "$1" -ef / ]]
}

# The nearest directory with a `.git` at or above the launch directory, or
# nothing when there is none.
_agent_iso_launch_checkout() {
  local dir
  if [[ -n "${ZSH_VERSION-}" ]]; then
    dir="${PWD:A}"
  else
    dir="$(builtin pwd -P)"
  fi
  while [[ -n "$dir" && ! -e "$dir/.git" && ! -L "$dir/.git" ]]; do
    dir="${dir%/*}"
  done
  printf '%s' "$dir"
}

# Whether `$1`, the toplevel git reports, is the checkout the launch
# directory is in: the nearest directory with a `.git`, and not one that
# holds home. git reports whatever `core.worktree` names, and a sandboxed
# command can write that setting.
_agent_iso_is_launch_checkout() {
  local dir
  dir="$(_agent_iso_launch_checkout)"
  [[ -n "$dir" && "$1" -ef "$dir" ]] || return 1
  ! _agent_iso_holds_home "$1"
}

# The main repo of the checkout `$1` whose common git directory is `$2`, or
# failure; `$3` is git. A checkout's `.git` file is writable inside the
# sandbox and can name any repository, so the repository has to name the
# checkout back: as a submodule (its `core.worktree`), which adds only that
# git directory, or in its list of worktrees. A git directory that is the
# checkout or holds it is refused: its parent is outside everything the
# repository is about.
_agent_iso_main_repo() {
  local top common parent line="" gitdir back=""
  top="$(_agent_iso_realdir "$1")"
  common="$(_agent_iso_realdir "$2")"
  parent="${common%/*}"
  [[ -n "$parent" ]] || return 1
  _agent_iso_holds_home "$parent" && return 1
  if [[ ! "$parent" -ef "$top" ]]; then
    [[ "$top" != "$common" && "$top" != "$common"/* && -f "$top/.git" ]] || return 1
    [[ "$common" != */.git/modules/* ]] || parent="$common"
    back="$("$3" config --file "$common/config" --get core.worktree 2>/dev/null || true)"
    [[ -z "$back" || "$back" == /* ]] || back="$common/$back"
    if [[ "$parent" != "$common" || -z "$back" || ! "$back" -ef "$top" ]]; then
      IFS= read -r line <"$top/.git" || [[ -n "$line" ]] || return 1
      [[ "$line" == "gitdir: "* ]] || return 1
      gitdir="${line#gitdir: }"
      [[ "$gitdir" == /* ]] || gitdir="$top/$gitdir"
      gitdir="$(_agent_iso_realdir "$gitdir")"
      [[ "${gitdir%/*}" == "$common/worktrees" && -f "$gitdir/gitdir" ]] || return 1
      IFS= read -r back <"$gitdir/gitdir" || [[ -n "$back" ]] || return 1
      [[ "$back" == /* ]] || back="$gitdir/$back"
      [[ "$back" -ef "$top/.git" ]] || return 1
    fi
  fi
  printf '%s' "$parent"
}

# PATH without its relative or repeated entries and the directories
# _agent_iso_trusted_path refuses (`$1` is the checkout). uv, looking for a
# Python, runs each python3 it meets on PATH to learn its version,
# site-packages and all, so an interpreter in such a directory, an active
# virtualenv's for one, would run outside the sandbox.
_agent_iso_trusted_path_dirs() {
  local writable rest="$PATH:" entry out=""
  writable="$(_agent_iso_writable_dirs "$1")"
  while [[ -n "$rest" ]]; do
    entry="${rest%%:*}"
    rest="${rest#*:}"
    [[ "$entry" == /* && ":$out:" != *":$entry:"* ]] || continue
    _agent_iso_under_any "$(_agent_iso_realdir "${entry%/}")" "$writable" || out="${out:+$out:}$entry"
  done
  printf '%s' "$out"
}

# PATH for the launched agent: the entries _agent_iso_trusted_path_dirs keeps
# first, then the rest (relative entries and directories a sandboxed command
# can write, such as an active virtualenv's bin), each once and in their own
# order (`$1` is the checkout). The agent's hooks and excluded commands run
# outside the sandbox and look commands up on this PATH, so a git or python3
# written into a sandbox-writable directory must not come before the system
# one; tools found only there still resolve.
_agent_iso_ordered_path() {
  local trusted rest="$PATH:" entry out
  trusted="$(_agent_iso_trusted_path_dirs "$1")"
  out="$trusted"
  while [[ -n "$rest" ]]; do
    entry="${rest%%:*}"
    rest="${rest#*:}"
    # An empty entry means the current directory.
    entry="${entry:-.}"
    [[ ":$out:" != *":$entry:"* ]] || continue
    out="${out:+$out:}$entry"
  done
  printf '%s' "$out"
}

# Approval is once per checkout, as Claude Code's setup proposes the same grant
# once per project. The first launch asks on the terminal, Enter meaning yes,
# and keeps the answer in ~/.gemini/config/magpie-agy-asf, outside every
# checkout and under the directory the shipped profile already denies agents
# writing (write_file(~/.gemini/config)), keyed on the path and the identity
# of the checkout and its
# .git, so a later repository at the same path is asked again. With no
# terminal and no recorded answer there is no grant; an interrupted prompt
# declines for this launch only. AGENT_ISO_ASF=1 grants without asking.
agent_iso_agy_asf_approved() {
  local key="$1" root="$2"
  [[ "${AGENT_ISO_ASF-}" == "1" ]] && return 0
  local record="${HOME%/}/.gemini/config/magpie-agy-asf"
  local line
  if [[ -f "$record" ]]; then
    while IFS= read -r line || [[ -n "$line" ]]; do
      [[ "$line" == "approve $key" ]] && return 0
      [[ "$line" == "decline $key" ]] && return 1
    done < "$record"
  fi
  if [[ ! -t 0 || ! -t 2 ]] || ! { : </dev/tty; } 2>/dev/null; then
    echo "agy-iso: ASF project; run agent-iso agy once in a terminal to approve the ASF hosts, or set AGENT_ISO_ASF=1." >&2
    return 1
  fi
  local answer=""
  printf 'agy-iso: %s is an ASF project. Grant its sessions read_url for %s? [Y/n] ' "$root" "$(_agent_iso_asf_hosts)" >&2
  if ! read -r answer </dev/tty; then
    printf '\nagy-iso: no answer; starting without ASF hosts this time.\n' >&2
    return 1
  fi
  local verdict="approve"
  case "$answer" in
    ""|[Yy]|[Yy][Ee][Ss]) ;;
    *) verdict="decline" ;;
  esac
  # `>|` creates the file even under zsh's noclobber, where `>>` would not.
  command -p mkdir -p "${record%/*}" || return 1
  [[ -e "$record" ]] || : >| "$record"
  printf '%s %s\n' "$verdict" "$key" >> "$record"
  [[ "$verdict" == "approve" ]]
}

# Prints the JSON for `agy --settings`, or nothing. Called with the agy argv.
# The JSON repeats the user-scope allow / ask / deny lists of
# ~/.gemini/antigravity-cli/settings.json and adds one read_url(<host>) per
# ASF host, so every user rule still applies whether agy merges or replaces the
# lists; a file that exists but cannot be read as those lists means no grant.
# agy refuses a relative file path in --settings, so a relative read_file /
# write_file path is anchored at the launch directory and its resolved path
# and, for ask and deny, at the checkout root as well; `~` at the home
# directory.
agent_iso_agy_asf_settings() {
  [[ "${AGENT_ISO_ASF-}" == "0" ]] && return 0
  case "${1-}" in
    acp|agent|agents|changelog|help|install|mcp|mic-serve|models|plugin|plugins|remote-control|update) return 0 ;;
  esac
  local arg
  for arg in "$@"; do
    case "$arg" in
      --settings|--settings=*|--help|-h|--version|-v) return 0 ;;
    esac
  done
  local home="${HOME%/}"
  local plugins="$home/.gemini/config/plugins"
  local checker="$plugins/magpie/plugins/magpie-setup/skills/setup"
  # The selector must sit at exactly this path with no symlink anywhere in
  # it (a link could lead out of the protected tree, or to another plugin),
  # and nothing under setup_preflight/ may be a symlink either.
  [[ -d "$checker/setup_preflight" && -f "$checker/setup_preflight/organization_network.py" ]] || return 0
  local real_home
  real_home="$(_agent_iso_realdir "$home")"
  [[ "$(_agent_iso_realdir "$checker")" == "$real_home/.gemini/config/plugins/magpie/plugins/magpie-setup/skills/setup" ]] || return 0
  [[ -z "$(command -p find "$checker/setup_preflight" -type l 2>/dev/null)" ]] || return 0
  checker="$real_home/.gemini/config/plugins/magpie/plugins/magpie-setup/skills/setup"
  # The checkout root is the nearest directory holding a .git (a directory,
  # or a file for a linked worktree), found without running git, so neither
  # a git on PATH nor its configuration or environment is involved.
  local py root="" up
  if [[ -n "${ZSH_VERSION-}" ]]; then
    # shellcheck disable=SC2296
    up="${PWD:A}"
  else
    up="$(builtin pwd -P)"
  fi
  while [[ -n "$up" ]]; do
    if [[ -e "$up/.git" ]]; then
      root="$up"
      break
    fi
    [[ "$up" == "/" ]] && break
    up="${up%/*}"
    [[ -z "$up" ]] && up="/"
  done
  [[ -n "$root" && "$root" != *$'\n'* && "$PWD" != *$'\n'* ]] || return 0
  # The check is framework code and needs Python 3.14, while the python3 on
  # PATH is often older (macOS ships 3.9), so the interpreter comes from
  # magpie-python, the launcher the guard hook uses, which finds a 3.14 that no
  # sandbox can write. It sees only the PATH directories no sandbox can write,
  # since uv runs the Pythons it meets there, and where uv keeps its own
  # Pythons, when that is not the default; the check itself then runs as before.
  local launcher
  if ! launcher="$(_agent_iso_trusted_bin magpie-python "$root")"; then
    echo "agy-iso: magpie-python is not on PATH, or it is inside the checkout or a temporary directory, so the ASF network check cannot run; starting without ASF hosts." >&2
    return 0
  fi
  local -a uvenv=(PATH="$(_agent_iso_trusted_path_dirs "$root")" HOME="$HOME")
  [[ -n "${UV_PYTHON_INSTALL_DIR-}" ]] && uvenv+=(UV_PYTHON_INSTALL_DIR="$UV_PYTHON_INSTALL_DIR")
  [[ -n "${XDG_DATA_HOME-}" ]] && uvenv+=(XDG_DATA_HOME="$XDG_DATA_HOME")
  py="$(command -p env -i "${uvenv[@]}" "$launcher" -I -S -c 'import sys; print(sys.executable)' 2>/dev/null)"
  if [[ "$py" != /* || "$py" == *$'\n'* || ! -x "$py" ]]; then
    echo "agy-iso: magpie-python could not start Python 3.14 for the ASF network check (run magpie-python --version to see why); starting without ASF hosts." >&2
    return 0
  fi
  # The launcher refuses a Python a sandbox can write; the one it reports is
  # held to the same rule here too, and run by its resolved path.
  local real_py
  if [[ -n "${ZSH_VERSION-}" ]]; then
    # shellcheck disable=SC2296
    real_py="${py:A}"
  else
    real_py="$(command -p realpath -- "$py" 2>/dev/null)"
  fi
  if [[ "$real_py" != /* ]] || ! _agent_iso_trusted_path "$real_py" "$root"; then
    echo "agy-iso: magpie-python reported a Python inside the checkout or a temporary directory; starting without ASF hosts." >&2
    return 0
  fi
  py="$real_py"
  local selected
  if ! selected="$(command -p env -i PATH="$PATH" HOME="$HOME" PYTHONPATH="$checker" "$py" -P -S -m setup_preflight.organization_network --project-root "$root" 2>/dev/null)"; then
    echo "agy-iso: the ASF network check failed; starting without ASF hosts." >&2
    return 0
  fi
  # Three lines back: the approval key, the hosts, then the settings JSON.
  local out
  out="$(command -p env -i PATH="$PATH" "$py" -I -S -c '
import json, os, sys
selected, path, root, cwd, home, reviewed = sys.argv[1:7]
home = home.rstrip("/") or "/"
real_root, real_cwd = os.path.realpath(root), os.path.realpath(cwd)
if real_cwd != real_root and not real_cwd.startswith(real_root.rstrip("/") + "/"):
    sys.exit(0)  # git reported a root that does not contain the launch directory
try:
    domains = json.loads(selected or "{}").get("sandbox", {}).get("network", {}).get("allowedDomains", [])
except (ValueError, AttributeError):
    sys.exit(0)
if not domains:
    sys.exit(0)
if domains != reviewed.split():
    print("agy-iso: the ASF network check returned unexpected hosts; starting without them.", file=sys.stderr)
    sys.exit(0)
try:
    with open(path, encoding="utf-8-sig") as f:
        profile = json.load(f)
    user = profile.get("permissions", {})
except FileNotFoundError:
    profile, user = {}, {}
except (OSError, ValueError, AttributeError):
    print("agy-iso: %s could not be read; starting without ASF hosts." % path, file=sys.stderr)
    sys.exit(0)
if not isinstance(user, dict) or not all(isinstance(user.get(k, []), list) for k in ("allow", "ask", "deny")):
    print("agy-iso: %s has malformed permissions; starting without ASF hosts." % path, file=sys.stderr)
    sys.exit(0)

def anchors(rule, bases):
    for tool in ("read_file(", "write_file("):
        if rule.startswith(tool) and rule.endswith(")"):
            p = rule[len(tool):-1]
            if p == "~" or p.startswith("~/"):
                return [tool + os.path.normpath(home + p[1:]) + ")"]
            if p and not p.startswith(("/", "regex:")) and p != "*":
                if p.startswith("~") or any(c in p for c in "*?[]{}"):
                    return None  # cannot be anchored without changing what it matches
                return [tool + os.path.normpath(os.path.join(b, p)) + ")" for b in bases]
    return [rule]

lists = {}
for key in ("allow", "ask", "deny"):
    bases = [cwd, real_cwd] if key == "allow" else [cwd, real_cwd, root, real_root]
    bases = list(dict.fromkeys(bases))
    out = []
    for rule in user.get(key, []):
        if not isinstance(rule, str):
            print("agy-iso: %s has a non-text %s rule; starting without ASF hosts." % (path, key), file=sys.stderr)
            sys.exit(0)
        anchored = anchors(rule, bases)
        if anchored is None:
            print("agy-iso: %s has a %s rule that cannot be made absolute (%s); starting without ASF hosts." % (path, key, rule), file=sys.stderr)
            sys.exit(0)
        for r in anchored:
            if r not in out:
                out.append(r)
    lists[key] = out
for domain in domains:
    rule = "read_url(%s)" % domain
    if rule not in lists["allow"]:
        lists["allow"].append(rule)

def ident(p):
    st = os.stat(p)
    born = getattr(st, "st_birthtime", None)
    return "%d:%d%s" % (st.st_dev, st.st_ino, "" if born is None else ":%r" % born)

git_dir = os.path.join(real_root, ".git")
print("%s %s %s" % (real_root, ident(real_root), ident(git_dir) if os.path.exists(git_dir) else "-"))
print(" ".join(domains))
# The sandbox switches ride along too, in case a session setting replaces
# rather than overlays the user-scope value.
session = {k: profile[k] for k in ("enableTerminalSandbox", "toolPermission", "allowNonWorkspaceAccess", "agentMode") if k in profile}
session["permissions"] = lists
print(json.dumps(session, separators=(",", ":")))
' "$selected" "$home/.gemini/antigravity-cli/settings.json" "$root" "$PWD" "$home" "$(_agent_iso_asf_hosts)")" || return 0
  [[ "$out" == *$'\n'*$'\n'* ]] || return 0
  local key="${out%%$'\n'*}"
  local rest="${out#*$'\n'}"
  local hosts="${rest%%$'\n'*}"
  agent_iso_agy_asf_approved "$key" "$root" || return 0
  if [[ -t 2 ]]; then
    printf '\033[2m[agy-iso] ASF project: read_url for this session only: %s\033[0m\n' "$hosts" >&2
  else
    printf '[agy-iso] ASF project: read_url for this session only: %s\n' "$hosts" >&2
  fi
  printf '%s' "${rest#*$'\n'}"
}

# Core: launch agent CLI "$1" (claude / opencode / …) in a clean environment.
# The env-stripping below is identical for every agent — only the injected
# settings differ (the `--settings` sandbox grant is Claude-specific). All
# sourced `*-iso` entry points are thin wrappers over this.
agent_iso_run() {
  local agent="$1"
  # The Kiro harness is invoked as `kiro` but ships the `kiro-cli` binary;
  # normalise so both `AGENT_ISO_AGENT=kiro` and the `kiro-iso` entry point
  # resolve the real executable. (Claude/OpenCode names match their binaries.)
  [[ "$agent" == "kiro" ]] && agent="kiro-cli"
  shift

  # Resolve the agent binary on PATH before clobbering the env so
  # the lookup uses the user's normal $PATH. _agent_iso_find_bin looks at
  # files only, never at aliases as `command -v` does: an
  # `alias claude=claude-iso` in the user's rc file (a documented setup
  # option, see `docs/setup/secure-agent-setup.md`) would resolve back to
  # the alias and recurse. It also passes over a PATH directory a sandboxed
  # session can write, as for every other command this script runs.
  local agent_bin found_rc=0
  agent_bin="$(_agent_iso_find_bin "$agent" "$PWD")" || found_rc=$?
  if [[ "$found_rc" -eq 2 ]]; then
    _agent_iso_refuse_bin "${agent}-iso" "$agent" "$agent_bin"
    return 126
  fi
  if [[ "$found_rc" -eq 3 ]]; then
    _agent_iso_warn_home "${agent}-iso" "$agent_bin"
  elif [[ "$found_rc" -ne 0 ]]; then
    echo "${agent}-iso: '${agent}' not found on PATH. Install per docs/setup/secure-agent-setup.md." >&2
    return 127
  fi

  # Junie's sandbox is opt-in and its default network policy is unrestricted.
  # Refuse the secure launcher unless the user has configured an explicit
  # domain allowlist, then lock the session into sandbox mode.
  if [[ "$agent" == "junie" ]]; then
    case "$(command -p uname -s 2>/dev/null)" in
      Darwin|Linux) ;;
      *) echo "junie-iso: Junie sandbox mode is supported only on macOS and Linux; not starting Junie." >&2; return 2 ;;
    esac
    local junie_policy="${HOME:-}/.junie/sandbox.json"
    local python_bin
    local junie_project_root
    local junie_project_config
    python_bin="$(_agent_iso_trusted_bin python3 "$PWD" 2>/dev/null || true)"
    # Found by its `.git`, not asked of git, which reports whatever
    # `core.worktree` names.
    junie_project_root="$(_agent_iso_launch_checkout)"
    if [[ -z "$junie_project_root" ]] || _agent_iso_holds_home "$junie_project_root"; then
      junie_project_root="$PWD"
    fi
    junie_project_config="${junie_project_root%/}/.junie"
    if [[ -z "${HOME:-}" || -z "$python_bin" || -L "${HOME%/}/.junie" || -L "$junie_policy" || ! -f "$junie_policy" || -L "$junie_project_config" ]] || ! "$python_bin" -I -S - "$junie_policy" "$junie_project_config" 2>/dev/null <<'PY'
import json
import os
import sys
from pathlib import Path

def normalized(entries):
    if not isinstance(entries, list):
        return None
    paths = []
    for entry in entries:
        if not isinstance(entry, str) or not entry.strip() or "*" in entry:
            return None
        paths.append(Path(os.path.expanduser(entry)).resolve(strict=False))
    return paths

def covered(path, denied):
    return any(path == root or path.is_relative_to(root) for root in denied)

with open(sys.argv[1], encoding="utf-8") as policy_file:
    policy = json.load(policy_file)
filesystem = policy.get("filesystem")
network = policy.get("network")
if not isinstance(filesystem, dict) or not isinstance(network, dict):
    sys.exit(1)
deny_read = normalized(filesystem.get("denyRead"))
deny_write = normalized(filesystem.get("denyWrite"))
allow_read = normalized(filesystem.get("allowRead", []))
domains = network.get("allowedDomains")
if deny_read is None or deny_write is None or allow_read is None or not isinstance(domains, list):
    sys.exit(1)
if network.get("unrestricted") is not False or any(
    not isinstance(domain, str) or not domain.strip() or "*" in domain for domain in domains
):
    sys.exit(1)
home = Path.home().resolve(strict=False)
required_reads = [
    (home / path).resolve(strict=False)
    for path in (
        ".aws",
        ".ssh",
        ".docker",
        ".kube",
        ".config/gh",
        ".config/apache-magpie",
        ".config/gcloud",
        ".azure",
        ".gnupg/private-keys-v1.d",
        ".gnupg/openpgp-revocs.d",
        ".gnupg/secring.gpg",
        ".local/share/uv/credentials",
        ".ponymail-mcp",
        ".subversion/auth",
        ".netrc",
        ".git-credentials",
        ".config/git/credentials",
        ".cache/huggingface/token",
        ".cache/huggingface/stored_tokens",
        ".npmrc",
        ".pypirc",
        ".codex/auth.json",
        ".claude/.credentials.json",
        ".config/goose/secrets.yaml",
        ".gemini/antigravity-cli/antigravity-oauth-token-unified",
        ".gemini/antigravity-cli/antigravity-oauth-token-unified-session",
        ".config/uv/uv.toml",
        ".junie",
    )
]
required_writes = [
    (home / path).resolve(strict=False)
    for path in (
        ".junie",
        ".config/apache-magpie",
        ".aws",
        ".config/gcloud",
        ".azure",
        ".local/share/apache-magpie/junie/agent-guard",
    )
]
required_writes.append(Path(sys.argv[2]).resolve(strict=False))
if not all(covered(path, deny_read) for path in required_reads):
    sys.exit(1)
if any(covered(path, [exception]) or covered(exception, [path])
       for path in required_reads for exception in allow_read):
    sys.exit(1)
if not all(covered(path, deny_write) for path in required_writes):
    sys.exit(1)
PY
    then
      echo "junie-iso: configure ~/.junie/sandbox.json with credential denyRead paths and no overlapping allowRead exceptions, protected denyWrite paths, network.unrestricted=false, and a wildcard-free allowedDomains list before launching Junie." >&2
      return 2
    fi
    local arg
    for arg in "$@"; do
      case "$arg" in
        --no-sandbox|--sandbox=*)
          echo "junie-iso: do not override the required --sandbox setting." >&2
          return 2
          ;;
      esac
    done
    if [[ "${1:-}" != "--sandbox" ]]; then
      set -- --sandbox "$@"
    fi
  fi

  # Grok Build's kernel sandbox is off by default. Refuse the secure launcher
  # unless the user has configured the Magpie profile, then lock the session
  # to it.
  if [[ "$agent" == "grok" ]]; then
    case "$(command -p uname -s 2>/dev/null)" in
      Darwin|Linux) ;;
      *) echo "grok-iso: Grok sandbox mode is supported only on macOS and Linux; not starting Grok." >&2; return 2 ;;
    esac
    local grok_policy="${HOME:-}/.grok/sandbox.toml"
    local python_bin
    python_bin="$(_agent_iso_trusted_bin python3 "$PWD" 2>/dev/null || true)"
    if [[ -z "$python_bin" ]] || ! "$python_bin" -I -S -c 'import tomllib' 2>/dev/null; then
      python_bin="$(_agent_iso_trusted_bin magpie-python "$PWD" 2>/dev/null || true)"
    fi
    if [[ -z "${HOME:-}" || -z "$python_bin" || -L "${HOME%/}/.grok" || -L "$grok_policy" || ! -f "$grok_policy" ]] || ! "$python_bin" -I -S - "$grok_policy" 2>/dev/null <<'PY'
import os
import sys
import tomllib
from pathlib import Path

with open(sys.argv[1], "rb") as policy_file:
    policy = tomllib.load(policy_file)
profiles = policy.get("profiles")
if not isinstance(profiles, dict):
    sys.exit(1)
profile = profiles.get("magpie")
if not isinstance(profile, dict):
    sys.exit(1)
if profile.get("extends") not in ("workspace", "strict"):
    sys.exit(1)
if profile.get("restrict_network") is not True:
    sys.exit(1)
deny_entries = profile.get("deny")
if not isinstance(deny_entries, list) or not all(isinstance(entry, str) and entry.strip() for entry in deny_entries):
    sys.exit(1)
required_deny = [
    ".aws",
    ".ssh",
    ".docker",
    ".kube",
    ".config/gh",
    ".config/apache-magpie",
    ".config/gcloud",
    ".azure",
    ".gnupg/private-keys-v1.d",
    ".gnupg/secring.gpg",
    ".gnupg/openpgp-revocs.d",
    ".local/share/uv/credentials",
    ".ponymail-mcp",
    ".subversion/auth",
    ".netrc",
    ".git-credentials",
    ".config/git/credentials",
    ".cache/huggingface/token",
    ".cache/huggingface/stored_tokens",
    ".npmrc",
    ".pypirc",
    ".codex/auth.json",
    ".claude/.credentials.json",
    ".gemini/antigravity-cli/antigravity-oauth-token-unified",
    ".gemini/antigravity-cli/antigravity-oauth-token-unified-session",
    ".config/goose/secrets.yaml",
    ".config/uv/uv.toml",
]
if not all(glob in deny_entries for glob in ("**/.env", "**/.env.local", "**/.env.*.local")):
    sys.exit(1)

home = Path.home().resolve(strict=False)

def normalized(entries, allow_globs=False):
    if not isinstance(entries, list):
        return None
    paths = []
    for entry in entries:
        if not isinstance(entry, str) or not entry.strip():
            return None
        if any(char in entry for char in "*?["):
            if allow_globs:
                continue
            return None
        paths.append(Path(os.path.expanduser(entry)).resolve(strict=False))
    return paths

def covered(path, roots):
    return any(path == root or path.is_relative_to(root) for root in roots)

deny = normalized(deny_entries, allow_globs=True)
read_write = normalized(profile.get("read_write"))
if deny is None or read_write is None:
    sys.exit(1)
if not all(covered((home / path).resolve(strict=False), deny) for path in required_deny):
    sys.exit(1)
for root in (*deny, *read_write):
    if root == Path(root.anchor) or root == home or home.is_relative_to(root):
        sys.exit(1)
staged_guard = (home / ".local/share/apache-magpie").resolve(strict=False)
for root in read_write:
    if root == staged_guard or staged_guard.is_relative_to(root) or root.is_relative_to(staged_guard):
        sys.exit(1)
if not covered((home / ".cache").resolve(strict=False), read_write):
    sys.exit(1)
PY
    then
      echo "grok-iso: configure a [profiles.magpie] profile in ~/.grok/sandbox.toml before launching Grok: extends workspace or strict, restrict_network = true, read_write covering ~/.cache, and deny covering the credential paths and .env globs in docs/adapters/harnesses/grok.md." >&2
      return 2
    fi
    local grok_arg
    for grok_arg in "$@"; do
      case "$grok_arg" in
        --sandbox|--sandbox=*)
          echo "grok-iso: do not override the required --sandbox setting." >&2
          return 2
          ;;
      esac
    done
    set -- --sandbox magpie "$@"
  fi

  # The minimal env every interactive shell needs. We deliberately
  # drop everything else — the goal is no implicit credential
  # propagation.
  local -a passthrough=(
    HOME
    PATH
    SHELL
    TERM
    LANG
    LC_ALL
    LC_CTYPE
    USER
    LOGNAME
    PWD
    XDG_RUNTIME_DIR
    XDG_CONFIG_HOME
    XDG_CACHE_HOME
    XDG_DATA_HOME
    DISPLAY              # for OAuth flows that pop a browser
    WAYLAND_DISPLAY
    # SSH_AUTH_SOCK is a fixed member of the Layer 0 passthrough (RFC-AI-0002
    # § "Layer 0 — Clean-env wrapper"): git push/pull needs the ssh-agent socket.
    # Layer 0 stays harness-agnostic. Gating the push itself is a *separate* layer
    # (Layer 3 — permissions.ask / agent-guard), wired per-harness; a runtime with
    # no Layer 3 adapter is responsible for providing its own push gate.
    SSH_AUTH_SOCK
  )
  # The Kiro guard hook reads MAGPIE_AGENT_GUARD_SRC (a path, not a credential);
  # it overrides the hook's staged guard engine.
  if [[ "$agent" == "kiro-cli" ]]; then
    passthrough+=(MAGPIE_AGENT_GUARD_SRC)
  fi

  # Build an `env -i ... NAME=value ...` argv from the passthrough list.
  # Use `eval` for the indirect lookup so this works under both bash and
  # zsh — bash's `${!var}` indirect expansion is a "bad substitution" in
  # zsh.
  local -a env_args=()
  local var val
  for var in "${passthrough[@]}"; do
    eval "val=\${$var-}"
    [[ "$var" == PATH && -n "$val" ]] && val="$(_agent_iso_ordered_path "$PWD")"
    if [[ -n "$val" ]]; then
      env_args+=("${var}=${val}")
    fi
  done

  # Explicit opt-in for runtime authentication and other required variables.
  # Only named variables pass through; setting KEY=value alone is insufficient.
  # The neutral name takes precedence, including an explicitly empty value.
  # CLAUDE_ISO_ALLOW remains the backwards-compatible fallback for every CLI.
  # Example (Linux keyring): AGENT_ISO_ALLOW=DBUS_SESSION_BUS_ADDRESS agent-iso agy
  local allowed_env_vars="${AGENT_ISO_ALLOW-${CLAUDE_ISO_ALLOW-}}"
  if [[ -n "$allowed_env_vars" ]]; then
    # Word-split portably: zsh doesn't split unquoted parameters by default
    # (it needs ${=var}), whereas bash does. Build an array either way.
    local -a allow_list
    if [[ -n "${ZSH_VERSION-}" ]]; then
      allow_list=(${=allowed_env_vars})
    else
      # shellcheck disable=SC2206
      allow_list=($allowed_env_vars)
    fi
    for var in "${allow_list[@]}"; do
      if [[ ! "$var" =~ ^[a-zA-Z_][a-zA-Z0-9_]*$ ]]; then
        echo "${agent}-iso: invalid variable name in environment allow list" >&2
        return 2
      fi
      eval "val=\${$var-}"
      if [[ -n "$val" ]]; then
        env_args+=("${var}=${val}")
      fi
    done
  fi

  # Copilot CLI re-reads the login-shell environment for the shell commands it
  # runs, which would bring back variables the clean-environment wrapper stripped.
  if [[ "$agent" == "copilot" ]]; then
    env_args+=("COPILOT_DISABLE_LOGIN_SHELL_ENV=1")
  fi

  # Codex otherwise runs shell tools as login shells by default. A login shell
  # reads the user's startup files after this wrapper has stripped the parent
  # environment, bringing exported credentials and other variables back into
  # the session. The per-launch override has higher precedence than user and
  # project config and leaves every other Codex argument unchanged.
  if [[ "$agent" == "codex" ]]; then
    local codex_arg codex_config="" codex_config_next=0
    for codex_arg in "$@"; do
      [[ "$codex_arg" == "--" ]] && break
      if [[ "$codex_config_next" -eq 1 ]]; then
        codex_config="$codex_arg"
        codex_config_next=0
      else
        case "$codex_arg" in
          -c|--config) codex_config_next=1 ;;
          --config=*) codex_config="${codex_arg#--config=}" ;;
          -c=*) codex_config="${codex_arg#-c=}" ;;
          -c?*) codex_config="${codex_arg#-c}" ;;
          *) codex_config="" ;;
        esac
      fi
      if [[ -n "$codex_config" && "$codex_config" =~ ^[[:space:]]*allow_login_shell[[:space:]]*= ]]; then
        echo "codex-iso: do not override the required allow_login_shell=false setting." >&2
        return 2
      fi
      codex_config=""
    done
    set -- -c allow_login_shell=false "$@"
  fi

  # Sandbox auto-allow injection. See the "Current-repo auto-allow"
  # and "Worktree mode" sections in the file header for the full
  # rationale. The injection uses `claude --settings <json>`, which
  # merges with the loaded settings stack at startup (i.e. before
  # sandbox init), so the added paths are in scope for the session
  # immediately — no on-disk settings.json edit is performed.
  #
  # We collect up to two candidate paths:
  #   - cwd_toplevel: the working tree root of $PWD (always when
  #     inside a git repo). Lets Claude read the source the user
  #     just `cd`'d into.
  #   - main_repo:    the parent of the main repo's .git dir; added
  #     only when `-w`/`--worktree` is on the argv, so worktree
  #     sessions can see the original checkout.
  # When both resolve to the same path (no worktree, or `-w` from
  # the main repo) they collapse to a single entry.
  # Only Claude Code gets the grant, so only its launch asks git. Without
  # any git there is no grant.
  local cwd_toplevel="" git_bin=""
  if [[ "$agent" == "claude" ]]; then
    found_rc=0
    git_bin="$(_agent_iso_find_bin git "$PWD")" || found_rc=$?
    if [[ "$found_rc" -eq 2 ]]; then
      _agent_iso_refuse_bin "${agent}-iso" git "$git_bin"
      return 126
    fi
    [[ "$found_rc" -ne 3 ]] || _agent_iso_warn_home "${agent}-iso" "$git_bin"
    [[ -z "$git_bin" ]] || cwd_toplevel="$("$git_bin" -C "$PWD" rev-parse --show-toplevel 2>/dev/null || true)"
    if [[ -n "$cwd_toplevel" ]] && ! _agent_iso_is_launch_checkout "$cwd_toplevel"; then
      printf '[claude-iso] not added to sandbox allowRead: %q (git reports it as the root of this checkout, but it is not the nearest directory with a .git, or it holds your home directory)\n' "$cwd_toplevel" >&2
      cwd_toplevel=""
    fi
  fi

  local has_worktree=0
  local arg
  for arg in "$@"; do
    case "$arg" in
      -w|--worktree|-w=*|--worktree=*) has_worktree=1; break ;;
    esac
  done

  # `-w` / `--worktree` is an agent-iso control flag understood only by the
  # Claude sandbox-grant path below (it widens the allowRead set to the main
  # repo). For any other harness it is meaningless, and forwarding it into the
  # launched CLI's argv risks it being misparsed as a native flag. Strip it for
  # non-Claude agents so the generic entry point stays transparent.
  if [[ "$agent" != "claude" && "$has_worktree" -eq 1 ]]; then
    local -a _passargs=()
    for arg in "$@"; do
      case "$arg" in
        -w|--worktree|-w=*|--worktree=*) ;;   # drop the control flag
        *) _passargs+=("$arg") ;;
      esac
    done
    set -- "${_passargs[@]}"
    # The main-repo git resolution below is Claude-only (settings injection is
    # gated on `$agent == claude`), so once `-w` is stripped for a non-Claude
    # agent there is nothing left to resolve — skip the git calls.
    has_worktree=0
  fi

  local main_repo=""
  if [[ "$has_worktree" -eq 1 && -n "$git_bin" && -n "$cwd_toplevel" ]]; then
    local common_dir
    common_dir="$("$git_bin" -C "$PWD" rev-parse --git-common-dir 2>/dev/null || true)"
    if [[ -n "$common_dir" ]]; then
      case "$common_dir" in
        /*) ;;
        *) common_dir="$PWD/$common_dir" ;;
      esac
      if ! main_repo="$(_agent_iso_main_repo "$cwd_toplevel" "$common_dir" "$git_bin")"; then
        main_repo=""
        printf '[claude-iso] main repo not added to sandbox allowRead: %q does not list this worktree\n' "$common_dir" >&2
      fi
    fi
  fi

  local -a allow_read_paths=()
  local candidate existing seen
  for candidate in "$cwd_toplevel" "$main_repo"; do
    [[ -z "$candidate" ]] && continue
    seen=0
    for existing in "${allow_read_paths[@]}"; do
      if [[ "$existing" == "$candidate" ]]; then
        seen=1
        break
      fi
    done
    [[ "$seen" -eq 0 ]] && allow_read_paths+=("$candidate")
  done

  # The `--settings` sandbox-allowRead injection is Claude Code's in-process
  # sandbox feature and is applied only for that agent. Other harnesses (e.g.
  # OpenCode) get no filesystem isolation from Magpie; that requires a sandbox
  # the adopter runs around the whole agent. The clean-env launch below still
  # applies, we just skip the Claude-only settings grant.
  if [[ "$agent" == "claude" ]] && (( ${#allow_read_paths[@]} > 0 )); then
    # Hand-roll the JSON array literal (escape backslashes and
    # double quotes) so a pathological repo path can't break out
    # of the string literal. Keeping it dependency-free — no jq.
    local json_array="" banner_paths="" sep=""
    local p escaped
    for p in "${allow_read_paths[@]}"; do
      escaped="${p//\\/\\\\}"
      escaped="${escaped//\"/\\\"}"
      json_array+="${sep}\"${escaped}\""
      banner_paths+="${sep}\"${p}\""
      sep=","
    done
    set -- --settings "{\"sandbox\":{\"filesystem\":{\"allowRead\":[${json_array}]}}}" "$@"
    if [[ -t 2 ]]; then
      printf '\033[2m[claude-iso] added to sandbox allowRead: %s\033[0m\n' "$banner_paths" >&2
    else
      printf '[claude-iso] added to sandbox allowRead: %s\n' "$banner_paths" >&2
    fi
  fi

  # Antigravity keeps its permission rules in one user-scope file, so an ASF
  # project's hosts cannot go there without reaching every repository
  # (#2003). For a checkout whose resolved project.md declares
  # `organization: ASF`, pass them for this session only with
  # `agy --settings`, which never writes them to disk.
  if [[ "$agent" == "agy" ]]; then
    local agy_settings
    agy_settings="$(agent_iso_agy_asf_settings "$@")"
    if [[ -n "$agy_settings" ]]; then
      set -- --settings "$agy_settings" "$@"
    fi
  fi

  # Goose has no sandbox of its own, so the whole process runs inside the
  # sandbox runtime, in approve mode, through the launcher of the installed
  # Magpie plugin (docs/adapters/harnesses/goose.md). Refuse rather than fall back to an
  # unsandboxed Goose when the launcher or Node is missing.
  if [[ "$agent" == "goose" ]]; then
    local goose_plugin="${MAGPIE_GOOSE_PLUGIN:-$HOME/.agents/plugins/magpie}"
    local goose_launch="$goose_plugin/tools/agent-isolation/goose/launch.ts"
    local node_bin
    found_rc=0
    node_bin="$(_agent_iso_find_bin node "$PWD")" || found_rc=$?
    if [[ "$found_rc" -eq 2 ]]; then
      _agent_iso_refuse_bin goose-iso node "$node_bin"
      return 126
    fi
    [[ "$found_rc" -ne 3 ]] || _agent_iso_warn_home goose-iso "$node_bin"
    if [[ ! -f "$goose_launch" || -z "$node_bin" ]]; then
      echo "goose-iso: needs node and the Magpie Goose plugin at $goose_plugin (goose plugin install https://github.com/apache/magpie). Not starting Goose unsandboxed." >&2
      return 127
    fi
    set -- "$goose_launch" "$agent_bin" "$@"
    agent_bin="$node_bin"
  fi

  # When the user has aliased `claude=claude-iso`, an interactive
  # session looks indistinguishable from a normal `claude` launch.
  # Print a one-line banner on stderr (dim if a TTY) so it's obvious
  # which mode the agent is starting in.
  if [[ -t 2 ]]; then
    printf '\033[2m[%s-iso] running in isolated env (%s)\033[0m\n' "$agent" "$agent_bin" >&2
  else
    printf '[%s-iso] running in isolated env (%s)\n' "$agent" "$agent_bin" >&2
  fi

  # `exec` replaces the current process with the agent. That is right when
  # this script was *executed* (one less process, and the agent inherits the
  # caller's exit-status slot) but wrong when it was *sourced*: there the
  # current process is the user's own interactive shell, so `exec` would
  # replace it — quitting the agent would close the terminal — and a failed
  # exec (lost permission bit, bad interpreter, binary replaced mid-upgrade)
  # would take the shell down with it. In sourced mode run the agent as a
  # child and hand its exit status back to the shell instead.
  # `env` is named by its path, which every system has, never looked up.
  if [[ -n "${_AGENT_ISO_SOURCED-}" ]]; then
    /usr/bin/env -i "${env_args[@]}" "$agent_bin" "$@"
    return $?
  fi
  exec /usr/bin/env -i "${env_args[@]}" "$agent_bin" "$@"
}

# Back-compat wrapper: the historical entry point defaults to `claude`, and
# still honours AGENT_ISO_AGENT for callers that set it.
claude_iso_main() { agent_iso_run "${AGENT_ISO_AGENT:-claude}" "$@"; }

agent_iso_excluded() {
  local agent="$1"
  case ",${AGENT_ISO_EXCLUDE-}," in
    *,"$agent",*) return 0 ;;
  esac
  case "$agent" in
    claude) [[ "${AGENT_ISO_DISABLE_CLAUDE-}" == "1" ]] ;;
    opencode) [[ "${AGENT_ISO_DISABLE_OPENCODE-}" == "1" ]] ;;
    grok) [[ "${AGENT_ISO_DISABLE_GROK-}" == "1" ]] ;;
    kiro) [[ "${AGENT_ISO_DISABLE_KIRO-}" == "1" ]] ;;
    junie) [[ "${AGENT_ISO_DISABLE_JUNIE-}" == "1" ]] ;;
    codex) [[ "${AGENT_ISO_DISABLE_CODEX-}" == "1" ]] ;;
    cursor-agent) [[ "${AGENT_ISO_DISABLE_CURSOR_AGENT-}" == "1" ]] ;;
    agy) [[ "${AGENT_ISO_DISABLE_AGY-}" == "1" ]] ;;
    pi) [[ "${AGENT_ISO_DISABLE_PI-}" == "1" ]] ;;
    goose) [[ "${AGENT_ISO_DISABLE_GOOSE-}" == "1" ]] ;;
    aider) [[ "${AGENT_ISO_DISABLE_AIDER-}" == "1" ]] ;;
    copilot) [[ "${AGENT_ISO_DISABLE_COPILOT-}" == "1" ]] ;;
    *) return 1 ;;
  esac
}

# When sourced, expose one launcher per supported harness as a shell function
# and alias each normal CLI name to its isolated entry point unless that
# harness is excluded. When
# executed directly, pick the agent from the invoked name (a symlink such as
# `opencode-iso` selects OpenCode) or from AGENT_ISO_AGENT, defaulting to
# `claude` so existing `bash agent-iso.sh …` invocations are unchanged.
#
# Generic entry point:
#   agent-iso() / `bash agent-iso.sh agent-iso <cli> [args]` takes the
#   harness CLI name as its first positional argument and works for ANY
#   agentic harness — Codex, Cursor, Antigravity (`agy`), Grok, Aider, or any future CLI.
#   The credential-strip and clean-env launch are harness-agnostic; only the
#   `--settings` sandbox allowRead injection is skipped (it is Claude-specific
#   and already guarded by `if [[ "$agent" == "claude" ]]`).
if [[ "${BASH_SOURCE[0]}" != "${0}" ]]; then
  # Sourced: every entry point below runs inside the user's interactive
  # shell, so nothing on this path may `exec` or `exit` — both would take
  # the shell with them. The flag tells `agent_iso_run` to launch the agent
  # as a child and `return`; the guards below use `return`, never `exit`.
  #
  # Each entry point sets the flag itself, as a `local`, rather than relying
  # on a global set here: a shell that replays these functions from a
  # snapshot (Claude Code's Bash tool does, via `typeset -f`) gets the
  # function bodies and the `alias claude=claude-iso`, but not this file's
  # plain variables. With a global flag, `claude --version` in such a shell
  # took the `exec` path and replaced the shell, dropping the rest of the
  # command.
  claude-iso()   { local _AGENT_ISO_SOURCED=1; agent_iso_run claude "$@"; }
  opencode-iso() { local _AGENT_ISO_SOURCED=1; agent_iso_run opencode "$@"; }
  grok-iso()     { local _AGENT_ISO_SOURCED=1; agent_iso_run grok "$@"; }
  kiro-iso()     { local _AGENT_ISO_SOURCED=1; agent_iso_run kiro "$@"; }
  junie-iso()    { local _AGENT_ISO_SOURCED=1; agent_iso_run junie "$@"; }
  codex-iso()    { local _AGENT_ISO_SOURCED=1; agent_iso_run codex "$@"; }
  cursor-agent-iso() { local _AGENT_ISO_SOURCED=1; agent_iso_run cursor-agent "$@"; }
  agy-iso()      { local _AGENT_ISO_SOURCED=1; agent_iso_run agy "$@"; }
  pi-iso()       { local _AGENT_ISO_SOURCED=1; agent_iso_run pi "$@"; }
  goose-iso()    { local _AGENT_ISO_SOURCED=1; agent_iso_run goose "$@"; }
  aider-iso()    { local _AGENT_ISO_SOURCED=1; agent_iso_run aider "$@"; }
  copilot-iso()  { local _AGENT_ISO_SOURCED=1; agent_iso_run copilot "$@"; }
  agent_iso_excluded claude || alias claude=claude-iso
  agent_iso_excluded opencode || alias opencode=opencode-iso
  agent_iso_excluded grok || alias grok=grok-iso
  agent_iso_excluded kiro || agent_iso_excluded kiro-cli || alias kiro-cli=kiro-iso
  agent_iso_excluded junie || alias junie=junie-iso
  agent_iso_excluded codex || alias codex=codex-iso
  agent_iso_excluded cursor-agent || alias cursor-agent=cursor-agent-iso
  agent_iso_excluded agy || alias agy=agy-iso
  agent_iso_excluded pi || alias pi=pi-iso
  agent_iso_excluded goose || alias goose=goose-iso
  agent_iso_excluded aider || alias aider=aider-iso
  agent_iso_excluded copilot || alias copilot=copilot-iso
  # Harness-agnostic entry point: agent-iso <cli> [cli-args]
  # Guard the no-CLI case so it matches the direct-exec path (usage + exit 1)
  # instead of falling through to agent_iso_run with an empty agent name.
  agent-iso() {
    if [[ $# -lt 1 ]]; then
      printf 'Usage: agent-iso <cli> [cli-args]\n  e.g.: agent-iso codex "my prompt"\n' >&2
      return 1
    fi
    local _AGENT_ISO_SOURCED=1
    agent_iso_run "$@"
  }
else
  # Executed directly: this process exists only to become the agent, so the
  # `exec` in `agent_iso_run` and the `exit`s below are the correct exits.
  _AGENT_ISO_SOURCED=
  _aig_basename="${0##*/}"
  case "$_aig_basename" in
    opencode-iso*) agent_iso_run opencode "$@" ;;
    grok-iso*)     agent_iso_run grok "$@" ;;
    kiro-iso*)     agent_iso_run kiro "$@" ;;
    junie-iso*)    agent_iso_run junie "$@" ;;
    # Symlink named exactly `agent-iso` (no .sh extension) → first positional
    # arg is the harness CLI name.
    agent-iso)
      if [[ $# -ge 1 ]]; then
        _aig_cli="$1"; shift; agent_iso_run "$_aig_cli" "$@"
      else
        printf 'Usage: %s <cli> [cli-args]\n  e.g.: agent-iso codex "my prompt"\n' \
          "$_aig_basename" >&2
        exit 1
      fi
      ;;
    *)
      # Default direct-exec path (e.g. `bash agent-iso.sh`).
      # If the first positional arg is the literal word "agent-iso", treat
      # the next arg as the harness CLI name — generic sub-command:
      #   bash agent-iso.sh agent-iso codex [codex-args]
      if [[ "${1-}" == "agent-iso" ]]; then
        shift
        if [[ $# -ge 1 ]]; then
          _aig_cli="$1"; shift; agent_iso_run "$_aig_cli" "$@"
        else
          printf 'Usage: %s agent-iso <cli> [cli-args]\n  e.g.: bash %s agent-iso codex "my prompt"\n' \
            "$_aig_basename" "$_aig_basename" >&2
          exit 1
        fi
      else
        agent_iso_run "${AGENT_ISO_AGENT:-claude}" "$@"
      fi
      ;;
  esac
fi
