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
# sandbox-add-project-root.sh — add the project root, and the
# home-directory paths the dev tools need, to the project-local
# Claude Code sandbox allowlists.
#
# Defensive fix for the harness behaviour described in
# https://github.com/apache/magpie/issues/197 :
# `sandbox.filesystem.allowRead: ["."]` is *not* equivalent to
# `allowWrite: ["."]` in the harness — the read side pre-resolves
# `.` at session start to absolute paths and then drops the literal,
# so reads under CWD fall through to `denyRead: ["~/"]` and fail.
# The defensive measure is to add the project root as an explicit
# absolute path to BOTH `allowRead` and `allowWrite` in the
# project's gitignored `.claude/settings.local.json`. The `.` entry
# stays in the project's committed `.claude/settings.json` —
# the explicit absolute path is belt-and-braces.
#
# Dev-tool paths: the same harness behaviour drops the home-directory
# `allowRead` / `allowWrite` entries of the committed
# `.claude/settings.json` too (`~/.local/bin/`, `~/.cache/`, ...), so
# `prek` and `uv` are not found, or cannot write their caches, inside
# the sandbox. The helper therefore also adds a fixed set of absolute
# paths under `$HOME`:
#   allowRead:  ~/.gitconfig  ~/.config/git  ~/.cache
#               ~/.local/share/uv  ~/.local/bin
#   allowWrite: ~/.cache
# `~/.local/share/uv` is readable, never writable, and the helper removes
# the write an earlier version added: it holds the uv-managed interpreters
# and tool venvs that hooks, MCP servers and the excluded `uvx` / `uv run`
# commands execute outside the sandbox, so a sandboxed command able to
# write there could plant code that runs unsandboxed. uv's cache is the
# same problem, solved differently: the host reads a `cache-dir` from
# `~/.config/uv/uv.toml`, which the sandbox is denied reading (see
# docs/setup/secure-agent-setup.md, "Host-only uv state").
# The set is deliberately NOT a mirror of the committed `allowRead`:
# that list also carries credential paths (`~/.config/apache-magpie/`,
# `~/.gnupg/`), and re-opening them to
# every sandboxed command is a decision for the operator, not for a
# helper that runs from a git hook. `--no-tool-paths` skips the set.
#
# Main checkout: run with `--all-worktrees` from a main checkout, the
# helper also adds that checkout's `.apache-magpie-local/`,
# `.claude/settings.json` and `.claude/settings.local.json` to each linked
# worktree's `allowRead`, never to `allowWrite`: a linked worktree inherits
# them. Only from there: a worktree's `.git` file is sandbox-writable, so
# the single-worktree mode adds nothing. Symlinked paths are never granted.
#
# Working directories: with `permissions.blockReadsOutsideWorkingDirectories`
# on, every read outside the session's working directories asks first.
# The skills keep their scratch files outside the repository, so the
# helper also adds the session scratch root to
# `permissions.additionalDirectories`:
#   /tmp/claude-<uid>        the session scratch root
# It is resolved to a literal absolute path: the setting does not match
# globs such as `/tmp/claude-*`. It is harmless when the read block is
# off. `--no-working-dirs` skips it.
#
# `$HOME/.claude/magpie` is deliberately NOT a working directory, and the
# helper removes it where an earlier version added it: the sandbox makes
# every working directory writable, and the vetted-ops commands that run
# from there are excluded from the sandbox, so a writable checkout would
# let sandboxed code change what runs outside it. The vetted-ops commands
# need the read block off anyway (they spell `~` literally, which the read
# block cannot check; see docs/setup/secure-agent-setup.md, "Read-only
# vetted ops never prompt"). The removal runs even with `--no-working-dirs`.
#
# Scope: writes ONLY to project-local `<repo>/.claude/settings.local.json`,
# never to user-scope (`~/.claude/settings.json`) and never to the
# committed project-scope (`<repo>/.claude/settings.json`).
# - User-scope is shared across every project on the host; per-adopter
#   paths there would pollute every session.
# - Committed project-scope is shared across contributors; machine-
#   specific absolute paths there would leak into the repo.
# - Project-local (`settings.local.json`) is gitignored by convention,
#   per-machine, per-project, and merged on top of the other two by
#   the harness. The right home for this fix.
#
# Sandbox interaction: the target file
# `<repo>/.claude/settings.local.json` is in Claude Code's built-in
# sandbox `denyWithinAllow` set — Bash writes to it from inside a
# sandboxed session fail with `operation not permitted` (verified
# empirically via `echo >> .claude/settings.local.json`). This is
# a SECURITY FEATURE, not a bug: a compromised agent cannot mutate
# the file to broaden its own sandbox. Practical consequence: this
# script writes successfully only from one of:
#   1. A user-terminal context (no Claude Code sandbox active) — e.g.
#      the post-checkout git hook fired by `git checkout` /
#      `git worktree add` run in the operator's shell.
#   2. A `setup-isolated-setup-install` first-run flow that the
#      operator drives outside an agent session.
#   3. An agent's `Bash` tool call with `dangerouslyDisableSandbox: true`
#      — `/magpie-setup adopt`, `update`, `worktree-init` invoke this
#      script that way, proposing the bypass to the operator first so
#      `sandbox-bypass-warn.sh`'s bold-red banner fires as a backstop.
# If invoked from inside a sandboxed session *without* the bypass, jq's
# `mv` fails and this script logs the failure to stderr but exits 0
# — never derails the calling flow.
#
# Usage:
#   sandbox-add-project-root.sh                # current worktree only
#   sandbox-add-project-root.sh --all-worktrees  # main + every linked worktree
#   sandbox-add-project-root.sh --dry-run        # print what would change, do not write
#   sandbox-add-project-root.sh --no-tool-paths  # project root only, no dev-tool paths
#   sandbox-add-project-root.sh --no-working-dirs  # no additionalDirectories entries
#   sandbox-add-project-root.sh --help
#
# Behaviour:
# - Single mode (no `--all-worktrees`): resolves the current worktree
#   via `git rev-parse --show-toplevel`, then writes/updates
#   `<that-path>/.claude/settings.local.json` so its
#   `sandbox.filesystem.allowRead` and `allowWrite` arrays contain
#   the worktree's absolute path and the dev-tool paths, and its
#   `permissions.additionalDirectories` array contains the working
#   directories. Used by the `post-checkout` git
#   hook installed by `/magpie-setup adopt` — when a new worktree
#   is created, the hook fires in the new working tree and the
#   helper writes that worktree's own settings.local.json.
# - All-worktrees mode (`--all-worktrees`): enumerates
#   `git worktree list --porcelain` from the current repo and
#   invokes the same write pass once per worktree, each against
#   the worktree's own `.claude/settings.local.json`. Used by
#   `setup-isolated-setup-install`, `/magpie-setup adopt`,
#   `/magpie-setup update`.
# - The target file is created from scratch if it does not exist
#   (only the `sandbox.filesystem` block and
#   `permissions.additionalDirectories` are written; nothing else is
#   touched). Existing files: idempotent, atomic (`jq` → tmp →
#   `mv`), no-op when the path is already present.
# - Tolerant of missing prerequisites:
#   - Not inside a git repo  → warn on stderr, exit 0.
#   - `jq` not on PATH        → warn on stderr, exit 0.
#   - Invalid existing JSON   → warn on stderr, exit 0.
#   All exit 0 so callers (post-checkout hook, /magpie-setup
#   sub-actions) are not derailed by a half-installed setup.
#
# Invoked from:
# - setup-isolated-setup-install (at install, with --all-worktrees).
# - /magpie-setup adopt + update (with --all-worktrees from the main).
# - /magpie-setup worktree-init (without the flag — current worktree only).
# - The post-checkout git hook installed by /magpie-setup adopt
#   (without the flag — only the new worktree's path).

set -euo pipefail

# --- hook managers whose home cannot spell `~` ------------------------------
#
# Most hook managers keep their environments under `~/.cache/<tool>` and take
# the location from an environment variable they expand themselves, so the
# committed `.claude/settings.json` can name the sandbox home with `~`.
# A manager that does not expand it (pre-commit runs `os.path.realpath` on
# `PRE_COMMIT_HOME`, leaving a literal `~`) cannot be told that way: the value
# would resolve under the session's working directory.
# For those managers this helper writes the absolute sandbox home into the
# project-local `.claude/settings.local.json`, which only this machine reads,
# and removes it again from a project that does not use the manager — a sandbox
# home the repository never reaches is harmless, but a stale absolute path in a
# shared checkout is noise the operator cannot explain. A value already in the
# file is the operator's: it is left alone both while the repository uses the
# manager and when the helper removes its own value after the repository stops
# using it.
#
# Detection follows tools/hook-manager/README.md#detection: a config file at
# the repository root, a tracked nested config for a manager with workspaces,
# or an installed hook that names the manager.
#
# BEGIN generated by tools/dev/sync-hook-managers.py; do not edit
absolute_home_adapters="pre-commit"
absolute_home_adapter() {
  case "$1" in
    pre-commit) printf '%s\n' 'PRE_COMMIT_HOME .cache/pre-commit-sandbox .pre-commit-config.yaml,.pre-commit-config.yml pre-commit.com root' ;;
    *) return 1 ;;
  esac
}
# END generated by tools/dev/sync-hook-managers.py

# absolute_home_lines <repo-root> prints one line per adapter:
#   set<TAB>VAR<TAB>absolute home    the repository uses that manager
#   unset<TAB>VAR<TAB>absolute home  it does not; drop that value if present,
#                                    and leave any other value of VAR alone
absolute_home_lines() {
  local root="$1" tool entry var rel configs marker scope cfg hook_dir hook used
  local hook_git="env -u GIT_DIR -u GIT_WORK_TREE -u GIT_INDEX_FILE"
  for tool in $absolute_home_adapters; do
    entry=$(absolute_home_adapter "$tool") || continue
    set -- $entry
    var=$1
    rel=$2
    configs=$3
    marker=$4
    scope=$5
    used=0
    if [ -n "$root" ]; then
      for cfg in $(printf '%s' "$configs" | tr ',' ' '); do
        if [ -f "$root/$cfg" ]; then
          used=1
          break
        fi
      done
      if [ "$used" -eq 0 ] && [ "$scope" = "nested" ]; then
        for cfg in $(printf '%s' "$configs" | tr ',' ' '); do
          if [ -n "$($hook_git git -C "$root" ls-files -z -- ":(glob)**/$cfg" 2>/dev/null | tr -d '\0')" ]; then
            used=1
            break
          fi
        done
      fi
      if [ "$used" -eq 0 ]; then
        hook_dir=$($hook_git git -C "$root" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || hook_dir=""
        if [ -n "$hook_dir" ] && [ -d "$hook_dir/hooks" ]; then
          for hook in "$hook_dir"/hooks/*; do
            [ -f "$hook" ] || continue
            case "$hook" in *.sample) continue ;; esac
            if grep -qF -- "$marker" "$hook" 2>/dev/null; then
              used=1
              break
            fi
          done
        fi
      fi
    fi
    if [ "$used" -eq 1 ] && [ -n "${HOME:-}" ]; then
      printf 'set\t%s\t%s\n' "$var" "$HOME/$rel"
    elif [ -n "${HOME:-}" ]; then
      printf 'unset\t%s\t%s\n' "$var" "$HOME/$rel"
    fi
  done
}


# --- option parsing ---------------------------------------------------------

all_worktrees=0
dry_run=0
tool_paths=1
working_dirs=1
while [ $# -gt 0 ]; do
  case "$1" in
    --all-worktrees) all_worktrees=1 ;;
    --dry-run)       dry_run=1 ;;
    --no-tool-paths) tool_paths=0 ;;
    --no-working-dirs) working_dirs=0 ;;
    -h|--help)
      sed -n '19,140p' "$0"  # print the usage + behaviour block above
      exit 0
      ;;
    *)
      printf 'sandbox-add-project-root.sh: unknown option: %s\n' "$1" >&2
      exit 2
      ;;
  esac
  shift
done

# --- non-fatal preflight ----------------------------------------------------

warn() { printf 'sandbox-add-project-root.sh: %s\n' "$*" >&2; }

# Every git command below runs with this configuration over the repository's
# own: no program it names runs (fsmonitor, hooks, an ssh command), only the
# https and ssh transports are allowed, submodules are not recursed into, and
# a partial clone fetches no missing object. Set through GIT_CONFIG_* so it
# also reaches the git that `env -u GIT_DIR …` runs; appended after any
# entries the caller already set.
pin_git_config() {
  local n="${GIT_CONFIG_COUNT:-0}" kv
  case "$n" in '' | *[!0-9]*) n=0 ;; esac
  for kv in core.fsmonitor=false core.hooksPath=/dev/null core.sshCommand=ssh \
    protocol.allow=never protocol.https.allow=always protocol.ssh.allow=always \
    submodule.recurse=false; do
    export "GIT_CONFIG_KEY_$n=${kv%%=*}" "GIT_CONFIG_VALUE_$n=${kv#*=}"
    n=$((n + 1))
  done
  export GIT_CONFIG_COUNT="$n" GIT_NO_LAZY_FETCH=1
}
pin_git_config

if ! command -v git >/dev/null 2>&1; then
  warn "git not on PATH — skipping (no project root to add)."
  exit 0
fi

if ! command -v jq >/dev/null 2>&1; then
  warn "jq not on PATH — skipping. Install jq to enable project-local sandbox-allowlist updates."
  exit 0
fi

if ! git rev-parse --show-toplevel >/dev/null 2>&1; then
  warn "not inside a git working tree — skipping (no project root to add)."
  exit 0
fi

# --- collect (worktree-path, settings-file) pairs ---------------------------

# Pairs are stored as two parallel arrays — bash 3 (macOS default) has no
# associative arrays we can rely on portably.
worktree_paths=()
target_files=()

add_pair() {
  local wt="$1"
  # Skip if we've already queued this worktree (de-dup in --all-worktrees mode).
  local existing
  for existing in "${worktree_paths[@]:-}"; do
    [ "$existing" = "$wt" ] && return 0
  done
  worktree_paths+=("$wt")
  target_files+=("$wt/.claude/settings.local.json")
}

# trusted_main: the main checkout whose inherited files the linked worktrees
# may read, or empty. It is taken only from a trusted starting point: an
# `--all-worktrees` run whose current checkout is itself a main checkout
# (`.git` is a directory). Never from a worktree's own `.git` file, which is
# writable from inside the sandbox, and never from a repository that lists
# the worktree: sandboxed code can create one in writable space and register
# the worktree there.
# A main checkout made with `--separate-git-dir` has a `.git` file, not a
# directory, and so gets no trusted_main either: its `.git` file sits in the
# writable working tree, just like a linked worktree's. Its linked worktrees
# get their own project root and no inherited reads.
trusted_main=""
if [ "$all_worktrees" -eq 1 ]; then
  top=$(env -u GIT_DIR -u GIT_WORK_TREE -u GIT_INDEX_FILE git rev-parse --show-toplevel 2>/dev/null) || top=""
  if [ -n "$top" ] && [ -d "$top/.git" ] && [ ! -L "$top/.git" ]; then
    trusted_main=$(cd "$top" && pwd -P)
  fi
fi

# inherited_reads <worktree>: JSON array of the trusted main checkout's files
# a linked worktree inherits, as read-only grants: the personal layer and the
# two Claude settings files, nothing else under `.claude/` (it can hold
# sibling worktrees). A path that is a symlink is never granted, nor one that
# does not exist yet: the next run from the main checkout adds it.
inherited_reads() {
  local wt="$1" own candidate
  local grants=()
  [ -n "$trusted_main" ] || { printf '[]\n'; return 0; }
  own=$(cd "$wt" 2>/dev/null && pwd -P) || { printf '[]\n'; return 0; }
  [ "$own" = "$trusted_main" ] && { printf '[]\n'; return 0; }
  for candidate in "$trusted_main/.apache-magpie-local" "$trusted_main/.claude/settings.json" "$trusted_main/.claude/settings.local.json"; do
    if [ -e "$candidate" ] && [ ! -L "$candidate" ] && [ ! -L "$trusted_main/.claude" ]; then
      grants+=("$candidate")
    fi
  done
  if [ "${#grants[@]}" -eq 0 ]; then
    printf '[]\n'
  else
    jq -cn '$ARGS.positional' --args "${grants[@]}"
  fi
}

if [ "$all_worktrees" -eq 1 ]; then
  # List the worktrees with the git environment stripped, and from the trusted
  # main checkout when there is one: an inherited GIT_DIR would otherwise list
  # another repository's worktrees, and each would be granted a read of this
  # main checkout's inherited files.
  list_dir="${trusted_main:-.}"
  common_dir=$(env -u GIT_DIR -u GIT_WORK_TREE -u GIT_INDEX_FILE -u GIT_COMMON_DIR \
    git -C "$list_dir" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || common_dir=""
  [ -n "$common_dir" ] && common_dir=$(cd "$common_dir" 2>/dev/null && pwd -P) || common_dir=""

  # A listed worktree is used only when its `.git` belongs to this repository:
  # the main checkout's `.git` directory is the common directory itself, a
  # linked worktree's `.git` is a regular file naming a directory directly
  # under `<common-dir>/worktrees/`, and a main checkout made with
  # `--separate-git-dir` has a regular file naming the common directory itself.
  # Each of them only gets its own project root in its own settings file.
  worktree_belongs() {
    local wt="$1" line="" gitdir
    [ -n "$common_dir" ] && [ ! -L "$wt/.git" ] || return 1
    if [ -d "$wt/.git" ]; then
      [ "$(cd "$wt/.git" 2>/dev/null && pwd -P)" = "$common_dir" ]
      return
    fi
    [ -f "$wt/.git" ] || return 1
    IFS= read -r line <"$wt/.git" || [ -n "$line" ] || return 1
    case "$line" in "gitdir: "?*) gitdir="${line#gitdir: }" ;; *) return 1 ;; esac
    case "$gitdir" in /*) ;; *) gitdir="$wt/$gitdir" ;; esac
    gitdir=$(cd "$gitdir" 2>/dev/null && pwd -P) || return 1
    [ "$gitdir" = "$common_dir" ] || [ "${gitdir%/*}" = "$common_dir/worktrees" ]
  }

  while IFS= read -r line; do
    case "$line" in
      "worktree "*)
        wt="${line#worktree }"
        # For a repository made with `--separate-git-dir`, git lists the git
        # directory itself as the main worktree; the checkout is added below.
        if [ -n "$common_dir" ] && [ "$(cd "$wt" 2>/dev/null && pwd -P)" = "$common_dir" ]; then
          continue
        fi
        if worktree_belongs "$wt"; then
          add_pair "$wt"
        else
          warn "$wt: its .git does not point at this repository or into its worktrees — skipping it."
        fi
        ;;
    esac
  done < <(env -u GIT_DIR -u GIT_WORK_TREE -u GIT_INDEX_FILE -u GIT_COMMON_DIR git -C "$list_dir" worktree list --porcelain)
  # The checkout this runs from, which the listing does not name when it is a
  # `--separate-git-dir` main checkout. Added only when its `.git` belongs to
  # this repository, like every listed one.
  if [ -n "$top" ] && worktree_belongs "$top"; then
    add_pair "$top"
  fi
else
  add_pair "$(git rev-parse --show-toplevel)"
fi

# --- dev-tool paths ---------------------------------------------------------

# JSON arrays handed to jq. Empty when --no-tool-paths is given, or when
# HOME is unset (nothing absolute to expand `~` to).
tool_reads='[]'
tool_writes='[]'
if [ "$tool_paths" -eq 1 ] && [ -n "${HOME:-}" ]; then
  tool_reads=$(jq -cn --arg h "$HOME" \
    '[$h + "/.gitconfig", $h + "/.config/git", $h + "/.cache", $h + "/.local/share/uv", $h + "/.local/bin"]')
  tool_writes=$(jq -cn --arg h "$HOME" '[$h + "/.cache"]')
fi

# --- working directories ----------------------------------------------------

# JSON array handed to jq. Empty when --no-working-dirs is given, or when
# HOME is unset (nothing absolute to resolve).
work_dirs='[]'
if [ "$working_dirs" -eq 1 ] && [ -n "${HOME:-}" ]; then
  work_dirs=$(jq -cn --arg u "$(id -u)" '["/tmp/claude-" + $u]')
fi
# Entries an earlier version added and that must go (see the header).
stale_dirs='[]'
stale_writes='[]'
if [ -n "${HOME:-}" ]; then
  stale_dirs=$(jq -cn --arg h "$HOME" '[$h + "/.claude/magpie", $h + "/.claude/magpie/", "~/.claude/magpie", "~/.claude/magpie/"]')
  stale_writes=$(jq -cn --arg h "$HOME" '[$h + "/.local/share/uv", $h + "/.local/share/uv/", "~/.local/share/uv", "~/.local/share/uv/"]')
fi

# --- update a single project-local settings file ----------------------------

# read_regular <file>: its content, read through one open file. Fails when the
# file opened is not the one at that path, as when the path is a symbolic link.
read_regular() {
  local opened named
  { exec 3< "$1"; } 2>/dev/null || return 1
  # GNU stat, else BSD stat, whose operand-less form describes its stdin.
  if opened=$(stat -L -c '%d:%i' /dev/fd/3 2>/dev/null); then
    named=$(stat -c '%d:%i' "$1" 2>/dev/null) || named=
  else
    opened=$(stat -f '%d:%i' <&3 2>/dev/null) || opened=
    named=$(stat -f '%d:%i' "$1" 2>/dev/null) || named=
  fi
  if [ -z "$opened" ] || [ "$opened" != "$named" ]; then
    exec 3<&-
    return 1
  fi
  cat <&3
  exec 3<&-
}

# folder_id <dir>: its device and inode; of the link itself when it is one.
folder_id() {
  stat -c '%d:%i' -- "$1" 2>/dev/null || stat -f '%d:%i' -- "$1" 2>/dev/null
}

# in_folder <dir> <id> <command...>: run a command inside <dir>, only while
# that is still the folder <id> names. The command uses names relative to the
# folder, so it stays there whatever is put at the path <dir> meanwhile.
in_folder() (
  [ -n "$2" ] && CDPATH='' cd -- "$1" 2>/dev/null && [ "$(folder_id .)" = "$2" ] || exit 1
  shift 2
  "$@"
)

# has_file <file>: prints 1 when it is a file, else 0.
has_file() {
  if [ -f "$1" ]; then echo 1; else echo 0; fi
}

# replace_file <new> <file>: rename <new> to <file>, replacing a symbolic link
# at that path instead of moving <new> into the directory it leads to.
replace_file() {
  case "$(mv --help 2>&1 || true)" in
    *-T*|*\[-[a-z]*T*) mv -T -- "$1" "$2" ;; # GNU, BusyBox
    *) mv -h -- "$1" "$2" ;;                  # macOS, BSD
  esac
}

# update_settings <file> <project-root-abs-path>
#
# Ensure <project-root-abs-path> appears in `.sandbox.filesystem.allowRead`
# and `.sandbox.filesystem.allowWrite` of <file>, along with the dev-tool
# paths (`$tool_reads` / `$tool_writes`), and that the working directories
# (`$work_dirs`) appear in `.permissions.additionalDirectories` and the
# stale ones (`$stale_dirs`) do not, and that no stale write
# (`$stale_writes`) is left in `.sandbox.filesystem.allowWrite`. Atomic write.
# Creates <file> + parent dir if missing.
update_settings() {
  local file="$1"
  local path="$2"
  # What a linked worktree inherits from its trusted main checkout, read-only.
  local parent
  parent=$(inherited_reads "$path")

  # Safety: refuse to touch <file> if it is NOT gitignored in the
  # repo it lives in. settings.local.json is per-machine; writing
  # to a tracked path would create a git diff with absolute paths
  # that should never be committed. The framework's adopt flow
  # adds `/.claude/settings.local.json` to the adopter's
  # .gitignore — if we land here without that entry in place, the
  # adopter setup is incomplete and the user should fix the
  # .gitignore first.
  #
  # Both git calls below run the repo discovery themselves, from the
  # repo root, with the hook environment stripped. That matters: git
  # hooks export GIT_DIR, and with GIT_DIR set but no GIT_WORK_TREE
  # git treats the *current directory* as the work-tree root. Any
  # check run from a subdirectory would then evaluate a root-anchored
  # pattern like `/.claude/settings.local.json` against `.claude/` as
  # the root, where it cannot match — so the check reported "not
  # ignored" for a correctly-ignored file on every invocation from a
  # hook (post-checkout, post-merge, …), and the helper refused to
  # write. See the regression tests in
  # tests/test_sandbox_add_project_root.py.
  local git_env root probe
  git_env="env -u GIT_DIR -u GIT_WORK_TREE -u GIT_INDEX_FILE"

  # `.claude/` may not exist yet, so discover from the nearest
  # existing ancestor rather than from the file's own parent.
  probe=$(dirname "$file")
  while [ ! -d "$probe" ] && [ "$probe" != "/" ] && [ "$probe" != "." ]; do
    probe=$(dirname "$probe")
  done

  root=$($git_env git -C "$probe" rev-parse --show-toplevel 2>/dev/null) || root=""

  if [ -n "$root" ]; then
    if $git_env git -C "$root" check-ignore -q "$file" 2>/dev/null; then
      : # ignored — safe to write
    else
      # Inside a git repo and the path is genuinely not ignored.
      warn "$file is not gitignored — refusing to write. Add /.claude/settings.local.json to the adopter's .gitignore and re-run."
      return 0
    fi
  fi
  # If the parent dir is not in any git repo, we are running under a
  # caller that already verified that. Allow the write to proceed.

  local dir
  dir=$(dirname "$file")
  # Never read or write through a link: jq would copy its target's content
  # into this worktree.
  if [ -L "$file" ] || [ -L "$dir" ]; then
    warn "$file is a symbolic link or sits under one — skipping. Replace the link with a real file and re-run."
    return 0
  fi
  if [ ! -d "$dir" ]; then
    if [ "$dry_run" -eq 1 ]; then
      printf 'sandbox-add-project-root.sh [dry-run]: would mkdir -p %s\n' "$dir" >&2
    else
      mkdir -p "$dir"
    fi
  fi

  # Read and replaced inside this one folder: a link put in its place later is
  # never followed. Empty in a dry run that has no folder yet.
  local name folder
  name="./$(basename "$file")"
  folder=$(folder_id "$dir") || folder=''

  # The file is read once: a link put in its place later is never followed.
  local content='' exists=0
  if [ -n "$folder" ] && ! exists=$(in_folder "$dir" "$folder" has_file "$name"); then
    warn "$dir was replaced while it was read — skipping."
    return 0
  fi
  if [ "$exists" -eq 1 ]; then
    if ! content=$(in_folder "$dir" "$folder" read_regular "$name"); then
      warn "$file could not be read, or it or its folder was replaced — skipping."
      return 0
    fi
    if ! jq empty <<< "$content" >/dev/null 2>&1; then
      warn "$file is not valid JSON — skipping. Fix the file by hand or re-run /setup-isolated-setup-install."
      return 0
    fi
  fi

  # Re-check, on every run and in either mode, the inherited reads granted
  # earlier: a granted path that has since become a symlink (or sits under
  # one) could lead the grant elsewhere, so it is dropped. Dropping a grant
  # is always safe; only an --all-worktrees run from the main checkout adds
  # one back.
  local unsafe='[]' entry
  local dropped=()
  if [ "$exists" -eq 1 ]; then
    while IFS= read -r entry; do
      case "$entry" in
        "$path"/*|"$path") continue ;;
        */.apache-magpie-local|*/.claude/settings.json|*/.claude/settings.local.json) ;;
        *) continue ;;
      esac
      if [ -L "$entry" ] || [ -L "$(dirname "$entry")" ] \
        || { [ -e "$entry" ] && [ "$(cd "$(dirname "$entry")" 2>/dev/null && pwd -P)" != "$(dirname "$entry")" ]; }; then
        dropped+=("$entry")
        warn "dropping the read grant for $entry from $file: it is now a symlink or sits under one."
      fi
    done < <(jq -r '.sandbox.filesystem.allowRead // [] | .[] | strings' <<< "$content")
    if [ "${#dropped[@]}" -gt 0 ]; then
      unsafe=$(jq -cn '$ARGS.positional' --args "${dropped[@]}")
    fi
  fi

  local jq_prog='
    def add_missing($new): reduce $new[] as $x (.; if index([$x]) then . else . + [$x] end);
    .
    | .sandbox.filesystem.allowRead  = (
        (.sandbox.filesystem.allowRead  // [])
        | map(select(. as $r | $unsafe | any(. == $r) | not))
        | add_missing([$p] + $reads + ($parent - $unsafe))
      )
    | .sandbox.filesystem.allowWrite = (
        (.sandbox.filesystem.allowWrite // []) | add_missing([$p] + $writes)
        | map(select(. as $w | $stale_writes | index([$w]) | not))
      )
    | if ($dirs | length) > 0 then
        .permissions.additionalDirectories = (
          (.permissions.additionalDirectories // []) | add_missing($dirs)
        )
      else . end
    | if (.permissions.additionalDirectories | type) == "array" then
        .permissions.additionalDirectories |= map(select(. as $d | $stale | index([$d]) | not))
      else . end
    | if ($envs | length) > 0 then .env = ($envs + (.env // {})) else . end
    | if (.env | type) == "object" then
        (.env |= with_entries(select($stale_vars[.key] != .value)))
        | (if (.env | length) == 0 then del(.env) else . end)
      else . end
  '

  local home_envs='{}' home_stale='{}' action key value
  while IFS=$'\t' read -r action key value; do
    case "$action" in
      set)
        home_envs=$(jq -cn --argjson o "$home_envs" --arg k "$key" --arg v "$value" '$o + {($k): $v}')
        ;;
      unset)
        home_stale=$(jq -cn --argjson a "$home_stale" --arg k "$key" --arg v "$value" '$a + {($k): $v}')
        ;;
    esac
  done < <(absolute_home_lines "${root:-}")

  # Without a file, jq starts from an empty object and the result holds only
  # the sandbox stanza.
  local input=$content updated
  [ "$exists" -eq 1 ] || input='{}'
  if ! updated=$(jq --arg p "$path" --argjson reads "$tool_reads" --argjson writes "$tool_writes" --argjson dirs "$work_dirs" --argjson stale "$stale_dirs" --argjson stale_writes "$stale_writes" --argjson parent "$parent" --argjson unsafe "$unsafe" --argjson envs "$home_envs" --argjson stale_vars "$home_stale" "$jq_prog" <<< "$input"); then
    warn "jq update of $file failed — leaving file untouched."
    return 0
  fi

  if [ "$exists" -eq 1 ] && [ "$updated" = "$content" ]; then
    return 0  # no change
  fi

  if [ "$dry_run" -eq 1 ]; then
    if [ "$exists" -eq 1 ]; then
      printf 'sandbox-add-project-root.sh [dry-run]: would update %s with:\n' "$file" >&2
      # Plain files: the agent sandbox refuses diff a pipe or `<( … )`.
      local shown
      if shown=$(mktemp -d "${TMPDIR:-/tmp}/settings.XXXXXX"); then
        printf '%s\n' "$content" > "$shown/now"
        printf '%s\n' "$updated" > "$shown/new"
        diff -u "$shown/now" "$shown/new" >&2 || true
        rm -rf "$shown"
      fi
    else
      printf 'sandbox-add-project-root.sh [dry-run]: would create %s with:\n' "$file" >&2
      printf '%s\n' "$updated" >&2
    fi
    return 0
  fi

  # The same check once more, for a link that appeared since.
  if [ -L "$file" ] || [ -L "$dir" ]; then
    warn "$file became a symbolic link — skipping."
    return 0
  fi

  # Written under ~/.claude, not next to the settings file: the project's
  # .claude/ is writable inside the agent sandbox, and a command there could
  # open the new file before it is renamed and keep writing to it afterwards.
  local stage tmp
  mkdir -p "$HOME/.claude" 2>/dev/null || true
  if ! stage=$(mktemp -d "$HOME/.claude/.settings-stage.XXXXXX" 2>/dev/null); then
    warn "could not write under $HOME/.claude (inside the agent sandbox?) — leaving $file untouched; run this script from a terminal."
    return 0
  fi
  # A name that no tool loads, wherever the file ends up.
  tmp="$stage/new.${stage##*.}"
  if ! (umask 077 && printf '%s\n' "$updated" > "$tmp"); then
    rm -rf "$stage"
    warn "could not write $tmp — leaving $file untouched."
    return 0
  fi

  # Inside the agent sandbox settings.local.json is write-protected, so the
  # rename fails (the dispatcher's post-checkout runs this sandboxed). Under
  # `set -e` that used to exit here, leaving the staged copy behind and
  # skipping every remaining worktree.
  if ! in_folder "$dir" "$folder" replace_file "$tmp" "$name"; then
    rm -rf "$stage"
    warn "could not replace $file (write-protected inside the agent sandbox, or its folder was replaced?) — leaving file untouched; run this script from a terminal."
    return 0
  fi
  rm -rf "$stage"
  printf 'sandbox-add-project-root.sh: updated %s (project root: %s)\n' "$file" "$path" >&2
}

# --- apply ------------------------------------------------------------------

i=0
while [ "$i" -lt "${#worktree_paths[@]}" ]; do
  update_settings "${target_files[$i]}" "${worktree_paths[$i]}"
  i=$((i + 1))
done

exit 0
