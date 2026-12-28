#!/bin/bash -p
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
# sandbox-status-line.sh — Claude Code statusLine helper.
#
# Renders one line for the terminal footer that always shows whether
# Claude Code's filesystem/network sandbox is active in the current
# session, so a session that is *not* sandboxed cannot drift
# unnoticed for hours. Alongside the sandbox tag (green `[sandbox]` /
# yellow `[sandbox-auto]` / bold-red `[NO SANDBOX]`) it carries what
# tells several sessions apart across worktrees and repos — which
# project, which branch, which PR:
#
#   [sandbox]  <project> [(<checkout>)]   | <branch><dirty><ahead/behind>
#                                         | #<PR> <title>
#                                         | <model>
#
# - <project> is the session's project directory (`workspace.project_dir`):
#   where Claude Code was launched, or where `/cd` or `EnterWorktree` last
#   moved it. Only when the session
#   has moved to another checkout or worktree does that one follow in
#   parentheses; the branch and PR segments describe where it is now.
#
# Claude-Code-only, unlike the harness-agnostic helpers alongside it:
# it is wired through Claude Code's `statusLine` setting, is fed Claude
# Code's statusLine payload on stdin, and reads Claude Code's
# `sandbox.enabled` settings schema. No other harness the framework
# supports has a status-line hook of that shape — Codex, Antigravity,
# OpenCode and Kiro carry their sandbox posture in their own config and
# surface it, where they surface it at all, through their own UI. A
# harness that grows one gets its own helper; see
# `docs/adapters/add-a-harness.md`.
#
# - Folder name is colour-coded by a stable hash of its basename, so
#   each repo / worktree keeps the same colour across sessions.
# - Inside a linked git worktree renders `<source>/<worktree>` with
#   each segment hash-coloured independently — the source colour stays
#   stable across worktrees. Covers every layout: worktrunk's sibling
#   `<repo>.<branch>/` directories (the repeated `<repo>.` prefix is
#   stripped from the second segment), Claude Code's own
#   `<source>/.claude/worktrees/<name>`, and plain `git worktree add`.
# - Git segment is local-only (no network): branch, dirty marker
#   (`-uno` skips untracked files and changes inside submodules are not
#   counted; `?` when the check was skipped because
#   the repository's config sets a command, or when it failed),
#   ahead/behind vs upstream
#   from cached refs.
# - PR segment runs `gh pr view` once per branch with a 5-min success
#   / 60-s miss cache under `~/.claude/statusline-cache/`.
#   Silent when `gh` is missing, unauthenticated, or the branch has no
#   PR. Wrapped in a portable `timeout` (with a `perl -e 'alarm'`
#   fallback for systems where neither `timeout` nor `gtimeout` is
#   installed) so a hung gh call cannot stall every status-line render.
# - Yellow `[sandbox-auto]` lights up when the active settings set
#   `.sandbox.autoAllowBashIfSandboxed: true` — that flag widens blast
#   radius (bash inside the sandbox skips the per-call allow prompt)
#   and is worth surfacing distinctly from plain `[sandbox]`.
#
# Sandbox tag reads `.sandbox.enabled` from the active settings,
# walked in Claude Code's standard precedence order (most-specific
# first). Only the project the session started in (`workspace.project_dir`)
# is walked, then user scope:
#   1. <repo-root>/.claude/settings.local.json
#   2. <project>/.claude/settings.local.json   (when it is not <repo-root>)
#   3. <project>/.claude/settings.json
#   4. ~/.claude/settings.json
# <project> is the launch directory. <repo-root> is its working-tree
# root, the main checkout for a linked worktree, and <project> itself
# outside a repository. Claude Code reads the local file at the
# repository root, and still reads one left in the launch directory
# alongside it, the root's value winning when both set a key; the
# committed `settings.json` it reads from the launch directory alone.
# `~/.claude/settings.local.json` is deliberately not in the walk:
# Claude Code loads a `settings.local.json` only from a project's
# `.claude/`, never from the home directory, so an `enabled: true`
# there sandboxes nothing. Reading it painted `[sandbox]` /
# `[sandbox-auto]` over sessions that had no sandbox at all.
# First file with `.sandbox.enabled` set (true *or* false) wins. The
# `/sandbox` slash-command toggle persists to project-scope
# `settings.local.json`, so reading that file is what makes the prefix
# update after an in-session toggle. CLI flags like
# `--bypass-permissions` are still not visible here — pair with
# `sandbox-bypass-warn.sh` for per-call signal.
#
# Reading the main checkout's `settings.local.json` is what makes the tag
# correct inside a linked git worktree. Claude Code reads a linked
# worktree's local settings from the *main* checkout — that is where
# `/sandbox` writes the toggle and where `.claude/.cc-writes` lands —
# while the worktree's own `.claude/settings.local.json` typically
# carries only the per-worktree filesystem allowlist and no `enabled`
# key. Without the main checkout the walk falls straight through to user
# scope, so a session the operator switched *out* of the sandbox still
# renders green `[sandbox]` — precisely the silent drift this line exists
# to prevent.
#
# The launch directory's own `settings.local.json` is read as well, after
# the root's: Claude Code still reads one left there (checked live: in a
# linked worktree whose committed `settings.json` says `enabled: true`,
# with nothing in the main checkout, a worktree-local `enabled: false`
# runs unsandboxed; and a launch subdirectory's `enabled: true`, with
# nothing at the root, runs sandboxed). Skipping it would paint a green
# `[sandbox]` over a session that has none. The committed `settings.json` is read from the
# launch directory, the worktree (or a directory in it), and a
# main-checkout or repository-root copy that differs from it is not
# (checked live: a worktree whose committed file sets `enabled: false`,
# or no `enabled` at all, runs unsandboxed although the main checkout's
# sets `true`). This helper is allowed to say nothing; it is not allowed
# to say the wrong thing.
#
# <cwd> is not walked. A `cd` inside a Bash command moves <cwd> but not
# the settings in force, so a repository <cwd> moved into that way must
# not speak for the session, in either direction. The moves that do
# change the settings in force, `/cd` and `EnterWorktree`, move
# `workspace.project_dir` with them (checked live: after either, the
# payload's `cwd` and `workspace.project_dir` name the same new
# directory), so walking `project_dir` follows those as well.
#
# Layout-agnostic: worktrunk's `<repo>.<branch>/` siblings,
# `.claude/worktrees/<name>`, and plain `git worktree add` all resolve
# through the same `--git-dir` / `--git-common-dir` comparison. A bare
# common dir (`clone --bare` + worktrees) has no main checkout at all,
# so there is no project scope to read — its parent directory is not
# one, and is not treated as one.
#
# Wiring (user-scope):
#
#   {
#     "statusLine": {
#       "type": "command",
#       "command": "~/.claude/scripts/sandbox-status-line.sh"
#     }
#   }
#
# See `docs/setup/secure-agent-setup.md` → "Sandbox-state status line" for
# the install steps. This is the only status line Magpie ships and the
# one the setup skill installs. A minimal sandbox-tag-only variant
# existed alongside it until 0.2.0 and was dropped: every segment here
# degrades to silence on its own when its input is missing, so the
# small version was this script with less to say and a second file to
# keep correct.

set -u
# Commands come from the system and package-manager directories only,
# whatever PATH the session has. One that is not there drops its segment.
PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:/run/current-system/sw/bin
export PATH

# The launcher is started from the path it is installed at. It looks uv up on
# PATH, so it also gets the places uv is installed to, after the system's own.
# The last is one user's NixOS profile, where home-manager installs when run as a
# NixOS module with `useUserPackages`. `id` names the user; $USER can be overridden.
nix_profile=""
if nix_user=$(id -un 2>/dev/null) && [ -n "$nix_user" ]; then
    nix_profile=":/etc/profiles/per-user/$nix_user/bin"
fi
run_launcher() {
    PATH="$PATH:$HOME/.local/bin:/opt/local/bin:/home/linuxbrew/.linuxbrew/bin:$HOME/.cargo/bin:$HOME/.nix-profile/bin$nix_profile" \
        "$HOME/.local/bin/magpie-python" "$@"
}

# For every git below: a partial clone fetches no missing object (the empty
# protocol list says the same to a git that does not know the first variable),
# and no command writes the index.
export GIT_NO_LAZY_FETCH=1 GIT_ALLOW_PROTOCOL="" GIT_OPTIONAL_LOCKS=0

input=$(cat)

# ---------------------------------------------------------------------------
# 0. Parse stdin once — pull out cwd, the launch directory and the model.
#    `workspace.project_dir` is the directory Claude Code was started in,
#    until `/cd` or `EnterWorktree` moves the session's project; a `cd`
#    inside a Bash command leaves it put while `cwd` follows the session to
#    another checkout or worktree. A payload without it (an older harness)
#    falls back to <cwd>, which is the line this script always rendered.
# ---------------------------------------------------------------------------
# magpie-python, not python3: it runs only an interpreter the sandbox cannot
# write, and starts `-c` with -P, so a json.py planted in the session's
# directory is never imported. Without it, this degrades to silence like any
# other missing input.
parsed=$(printf '%s' "$input" | run_launcher -c 'import json,sys
try:
    d = json.load(sys.stdin)
except Exception:
    print(); sys.exit(0)
ws = d.get("workspace") or {}
cwd = d.get("cwd") or ws.get("current_dir") or ""
project = ws.get("project_dir") or ""
m = d.get("model") or {}
model = m.get("display_name") or m.get("id") or ""
print(f"{cwd}\t{project}\t{model}")' 2>/dev/null)
cwd="" project_dir="" model=""
if [ -n "$parsed" ]; then
    cwd=${parsed%%$'\t'*}
    rest=${parsed#*$'\t'}
    project_dir=${rest%%$'\t'*}
    model=${rest#*$'\t'}
fi
[ -z "$cwd" ] && cwd="$PWD"
[ -z "$project_dir" ] && project_dir="$cwd"
# Physical paths, so /tmp and /private/tmp (or any symlinked parent) compare
# equal to what git reports.
real=$(cd "$cwd" 2>/dev/null && pwd -P) && cwd=$real
real=$(cd "$project_dir" 2>/dev/null && pwd -P) && project_dir=$real

# ---------------------------------------------------------------------------
# 1. Worktree roots
#    `resolve_checkout <dir>` sets `co_root` (the working tree containing
#    <dir>), `co_common` (its common git dir), `co_main` (the main checkout,
#    set only for a *linked* worktree), `co_source` (the repository name of a
#    linked worktree) and `co_wt` (that worktree's display name). It runs for
#    <cwd>, whose `wt_root` feeds the git and PR segments, and for the launch
#    directory, which names the project the folder segment always shows and
#    whose settings are the ones the walk in section 5 reads.
#
#    `--git-dir` != `--git-common-dir` is the exact test for "linked
#    worktree" and is layout-agnostic — it holds for worktrunk's sibling
#    `<repo>.<branch>/` directories, for Claude Code's own
#    `<source>/.claude/worktrees/<name>`, and for a plain `git worktree add`
#    anywhere else. Matching on the directory name instead would only ever
#    know the layouts someone thought to enumerate.
# ---------------------------------------------------------------------------
resolve_checkout() {
    local d=$1 gdir gcommon
    co_root="" co_common="" co_main="" co_source="" co_wt=""
    co_root=$(git -C "$d" rev-parse --show-toplevel 2>/dev/null) || { co_root=""; return 0; }
    gdir=$(git -C "$d" rev-parse --git-dir 2>/dev/null || true)
    gcommon=$(git -C "$d" rev-parse --git-common-dir 2>/dev/null || true)
    # Both come back relative to <d> when <d> *is* the working-tree root
    # and absolute from a subdirectory below it, so resolve each to a real
    # path before comparing — a raw string compare reports every
    # subdirectory of a plain checkout as a linked worktree.
    [ -n "$gdir" ] && [[ "$gdir" != /* ]] && gdir="$d/$gdir"
    [ -n "$gcommon" ] && [[ "$gcommon" != /* ]] && gcommon="$d/$gcommon"
    gdir=$(cd "$gdir" 2>/dev/null && pwd -P) || gdir=""
    gcommon=$(cd "$gcommon" 2>/dev/null && pwd -P) || gcommon=""
    co_common=$gcommon
    if [ -n "$gdir" ] && [ -n "$gcommon" ] && [ "$gdir" != "$gcommon" ]; then
        # <main>/.git -> <main>, but only when the common dir *is* a `.git`.
        # `git clone --bare` + `git worktree add` is a linked worktree with no
        # main checkout at all: the common dir is `<repo>.git` and its parent
        # is whatever directory happens to contain it. Reading that parent as
        # project scope is worse than reading nothing — it is an unrelated
        # directory whose `.claude/settings.json`, if any, belongs to someone
        # else's project and can send the tag either way.
        case "$gcommon" in
            */.git)
                co_main=$(cd "$gcommon/.." 2>/dev/null && pwd -P) || co_main=""
                [ "$co_main" = "$co_root" ] && co_main=""
                co_source=${co_main:+$(basename "$co_main")}
                ;;
            *)
                # Bare: no settings scope to read, but the repository still has
                # a name worth rendering — `<repo>.git` -> `<repo>`.
                co_main=""
                co_source=$(basename "$gcommon")
                co_source=${co_source%.git}
                ;;
        esac
    fi
    if [ -n "$co_source" ]; then
        co_wt=$(basename "$co_root")
        # worktrunk names worktrees "<repo>.<branch>" as siblings of the main
        # checkout, so the repo name would otherwise appear twice. Strip the
        # repeated prefix and its separator; layouts that do not repeat it
        # (".claude/worktrees/<name>") fall through untouched.
        case "$co_wt" in
            "$co_source"[._-]*) co_wt=${co_wt#"$co_source"?} ;;
        esac
    fi
}

resolve_checkout "$cwd"
wt_root=$co_root
cwd_common=$co_common
cwd_source=$co_source
cwd_wt=$co_wt

resolve_checkout "$project_dir"
project_root=$co_root
project_main=$co_main
project_common=$co_common
project_source=$co_source
project_wt=$co_wt

# ---------------------------------------------------------------------------
# 2. Folder (colour-coded by hash)
#    Always the session's project (`workspace.project_dir`): where it was
#    launched, or where `/cd` or `EnterWorktree` moved it. A linked worktree
#    renders as "<source>/<worktree>", each segment hash-coloured
#    independently, so the source colour stays stable across all worktrees
#    of the same repo.
#
#    When the session has since moved to *another* checkout or worktree,
#    that one follows in parentheses: "magpie (fix-thing)". Only the
#    worktree name when it belongs to the same repository; "<repo>" or
#    "<repo>/<worktree>" otherwise. A move to a subdirectory of the same
#    working tree is not a new checkout and adds nothing.
# ---------------------------------------------------------------------------
palette=(33 39 45 51 75 81 87 105 111 117 123 141 147 153 159 165 171 177 183 189 195 201 207 213 219 220 226 214 208 202 196 199 203 209 215 221 227 154 118 82 46 47 48 49 50 84 120 156 190 228)
n=${#palette[@]}

paint() {
    local idx
    idx=$(printf '%s' "$1" | cksum | awk '{print $1}')
    printf '\033[38;5;%dm%s\033[0m' "${palette[$((idx % n))]}" "$1"
}

# render <source> <worktree> <name>: "<source>/<worktree>" for a linked
# worktree, else <name>.
render() {
    if [ -n "$1" ]; then
        printf '%s/%s' "$(paint "$1")" "$(paint "$2")"
    else
        paint "$3"
    fi
}

# inside <path> <root>: <path> is <root> or below it.
inside() { [ "$1" = "$2" ] || [[ "$1" == "$2"/* ]]; }

folder_out=$(render "$project_source" "$project_wt" "$(basename "$project_dir")")

# Compared by working tree, not by path: Claude Code's own
# `<project>/.claude/worktrees/<name>` sits *under* the project directory
# and is still another checkout.
moved=""
if [ -n "$wt_root" ]; then
    [ "$wt_root" = "$project_root" ] || moved=1
else
    inside "$cwd" "${project_root:-$project_dir}" || moved=1
fi
if [ -n "$moved" ]; then
    if [ -n "$cwd_source" ] && [ -n "$project_common" ] && [ "$cwd_common" = "$project_common" ]; then
        here=$(paint "$cwd_wt")
    else
        here=$(render "$cwd_source" "$cwd_wt" "$(basename "${wt_root:-$cwd}")")
    fi
    folder_out="$folder_out ($here)"
fi

# ---------------------------------------------------------------------------
# 3. Git status
# ---------------------------------------------------------------------------
git_info=""
branch=""

# A cache directory that is a symlink or owned by another user is not used:
# the dirty check then shows "?" and the PR segment stays silent.
cache_dir="$HOME/.claude/statusline-cache"
mkdir -p "$cache_dir" 2>/dev/null
if [ -L "$cache_dir" ] || [ ! -O "$cache_dir" ]; then
    cache_dir=""
fi

# git_status: `git status` of <cwd>'s working tree under a configuration
# written here, not the repository's own. Git takes config and info/attributes
# from the common directory, so it gets a temporary one that links to the
# repository's refs and holds only the settings that decide how the files and
# the index are read; none of them names a program. What the repository's
# config says by the time git starts makes no difference.
git_status() {
    [ -n "$cache_dir" ] && common=$(mktemp -d "$cache_dir/.git.XXXXXX" 2>/dev/null) || return 1
    # This function runs in a command substitution, so its trap and variables
    # are its own; a `local` would be gone by the time the trap runs.
    trap 'rm -rf "$common"' EXIT
    keys='^(core\.(repositoryformatversion|filemode|ignorecase|precomposeunicode|symlinks|autocrlf|eol|safecrlf|checkstat|trustctime|sparsecheckout|sparsecheckoutcone)|extensions\.(objectformat|refstorage)|index\.sparse)$'
    # With -z an entry is `key<newline>value` up to a NUL (`key` alone when it
    # has no value), so a value that holds a newline stays one value. Only a
    # value of letters and digits is copied.
    nl=$'\n'
    git -C "$cwd" config -z --get-regexp "$keys" 2>/dev/null |
        while IFS= read -r -d '' entry; do
            key="${entry%%"$nl"*}"
            [[ "$key" =~ $keys ]] || continue
            setting=""
            if [ "$entry" != "$key" ]; then
                value="${entry#*"$nl"}"
                [[ "$value" != *[!A-Za-z0-9]* ]] || continue
                setting=" = $value"
            fi
            printf '[%s]\n\t%s%s\n' "${key%%.*}" "${key#*.}" "$setting"
        done >"$common/config" || return 1
    ln -s "$cwd_common/refs" "$cwd_common/packed-refs" "$cwd_common/reftable" "$common/" || return 1
    GIT_DIR="$git_dir" GIT_COMMON_DIR="$common" GIT_OBJECT_DIRECTORY="$cwd_common/objects" GIT_WORK_TREE="$wt_root" \
        git -C "$wt_root" -c core.fsmonitor=false -c core.hooksPath=/dev/null status --porcelain --no-renames -uno --ignore-submodules=all 2>/dev/null
}

if git_dir=$(git -C "$cwd" rev-parse --git-dir 2>/dev/null); then
    if [[ "$git_dir" != /* ]]; then
        git_dir="$cwd/$git_dir"
    fi
    head_file="$git_dir/HEAD"
    if [ -f "$head_file" ]; then
        head_content=$(cat "$head_file")
        if [[ "$head_content" == ref:* ]]; then
            branch="${head_content#ref: refs/heads/}"
        else
            branch="${head_content:0:7} (detached)"
        fi
    fi

    # When the repository's own (local or worktree) config sets
    # core.fsmonitor, core.hooksPath or a filter command, the dirty check
    # is skipped and shown as "?"; reading config runs nothing. Any include
    # directive in that config also skips it: a file-scoped `git config`
    # does not follow includes unless asked to, while `git status` does.
    # Otherwise `git status` runs with the fsmonitor off, no hooks
    # directory, without descending into submodules, and under the
    # configuration `git_status` writes; a failure is shown as "?" too.
    dirty=""
    command_keys='^(core\.fsmonitor|core\.hookspath|filter\..*\.(clean|smudge|process)|include\..*|includeif\..*)$'
    if git -C "$cwd" config --local --includes --get-regexp "$command_keys" >/dev/null 2>&1 ||
       git -C "$cwd" config --worktree --includes --get-regexp "$command_keys" >/dev/null 2>&1; then
        dirty="?"
    elif [ -n "$wt_root" ]; then
        if changes=$(git_status); then
            [ -n "$changes" ] && dirty="*"
        else
            dirty="?"
        fi
    fi

    ahead_behind=""
    if upstream=$(git -C "$cwd" rev-parse --abbrev-ref "@{u}" 2>/dev/null); then
        if counts=$(git -C "$cwd" rev-list --left-right --count "HEAD...@{u}" 2>/dev/null); then
            ahead=$(printf '%s' "$counts" | awk '{print $1}')
            behind=$(printf '%s' "$counts" | awk '{print $2}')
            [ "${ahead:-0}" -gt 0 ] 2>/dev/null && ahead_behind="+$ahead"
            [ "${behind:-0}" -gt 0 ] 2>/dev/null && ahead_behind="${ahead_behind}-$behind"
            [ -n "$ahead_behind" ] && ahead_behind=" $ahead_behind"
        fi
    fi

    [ -n "$branch" ] && git_info=" | $branch$dirty$ahead_behind"
fi

# ---------------------------------------------------------------------------
# 4. PR title (cached per repo+branch)
# ---------------------------------------------------------------------------
pr_info=""
if [ -n "$branch" ] && [[ "$branch" != *"(detached)" ]] && command -v gh >/dev/null 2>&1; then
    if [ -n "$cache_dir" ] && repo_root=$(git -C "$cwd" rev-parse --show-toplevel 2>/dev/null); then
        safe_key=$(printf '%s/%s' "$repo_root" "$branch" | tr '/ ' '__')
        cache_file="$cache_dir/pr_${safe_key}"

        # TTL: 5 min on success, 60 s on miss so we re-probe quickly after
        # `gh auth login`, a PR open, or gh being installed.
        now=$(date +%s)
        cache_mtime=0
        # GNU stat (Linux) first, BSD stat (macOS) fallback. Order
        # matters: on Linux, BSD's `-f %m` is misread as "filesystem
        # mode" and stat exits 0 with multi-line garbage on stdout
        # that breaks the arithmetic on the next line under `set -u`.
        [ -f "$cache_file" ] && cache_mtime=$(stat -c %Y "$cache_file" 2>/dev/null || stat -f %m "$cache_file" 2>/dev/null || echo 0)
        age=$(( now - cache_mtime ))
        ttl=300
        [ -s "$cache_file" ] || ttl=60

        if [ "$age" -ge "$ttl" ]; then
            # Portable timeout wrapper: prefer `timeout` / `gtimeout`; fall
            # back to perl (present on macOS by default; plain `timeout` is
            # not, which silently broke this segment previously).
            if command -v timeout >/dev/null 2>&1; then
                tmo=(timeout 3)
            elif command -v gtimeout >/dev/null 2>&1; then
                tmo=(gtimeout 3)
            else
                tmo=(perl -e 'alarm shift; exec @ARGV' 3)
            fi
            pr_raw=$(cd "$cwd" && "${tmo[@]}" gh pr view --json number,title --jq '"#\(.number) \(.title)"' 2>/dev/null || true)
            # Written to a new temporary file, then renamed over the
            # cache name.
            if tmp_cache=$(mktemp "$cache_dir/.pr.XXXXXX" 2>/dev/null); then
                printf '%s' "$pr_raw" > "$tmp_cache" && mv -f "$tmp_cache" "$cache_file" 2>/dev/null
                rm -f "$tmp_cache" 2>/dev/null
            fi
        else
            [ -L "$cache_file" ] && pr_raw="" || pr_raw=$(cat "$cache_file")
        fi

        if [ -n "$pr_raw" ]; then
            if [ "${#pr_raw}" -gt 55 ]; then
                pr_raw="${pr_raw:0:55}..."
            fi
            pr_info=" | $pr_raw"
        fi
    fi
fi

# ---------------------------------------------------------------------------
# 5. Sandbox state — green [sandbox] / yellow [sandbox-auto] / bold-red
#    [NO SANDBOX] suffix. Walks settings.local.json + settings.json of the
#    project the session started in, then `~/.claude/settings.json` (user
#    scope has no loaded `settings.local.json`). First file with
#    `.sandbox.enabled` set (true *or* false) wins — `/sandbox` writes to
#    project `settings.local.json`, so that is the file that flips when the
#    user toggles in-session.
#
#    The project is `project_dir`, which stays put while a Bash `cd` moves
#    <cwd>, and moves with `/cd` and `EnterWorktree`. A linked worktree's
#    root `settings.local.json` is its *main* checkout's, not the
#    worktree's: without it a worktree session whose sandbox is off reads
#    user scope instead and renders a green `[sandbox]` it has not
#    earned. The launch directory's own `settings.local.json` is read
#    after it, because Claude Code still reads one left there, and its
#    committed `settings.json` is the launch directory's own. A launch
#    directory below its working-tree root takes `settings.json` from
#    itself only. <cwd> is left out of the walk, as the header says.
#
#    The yellow `[sandbox-auto]` variant lights up when
#    `.sandbox.autoAllowBashIfSandboxed` is true in the same file —
#    it signals that bash commands inside the sandbox skip the per-call
#    allow prompt, which is a wider blast radius than vanilla sandbox.
# ---------------------------------------------------------------------------
sandbox=""
sandbox_auto=""
default_mode=""
# The places Claude Code reads the project files from: `settings.local.json`
# at the repository root (a linked worktree's main checkout; the launch
# directory itself outside a repository) and, after it, one left in the
# launch directory; `settings.json` in the launch directory alone.
local_dir=${project_main:-${project_root:-$project_dir}}
launch_local=""
[ "$project_dir" != "$local_dir" ] && launch_local=$project_dir
json_dir=$project_dir
# One Python start walks every candidate, in order: the launcher costs more
# per start than python3 did. The same walk reports the first
# `permissions.defaultMode` it meets (section 5b).
v=$(run_launcher -c 'import json,sys
en = au = dm = ""
for f in sys.argv[1:]:
    try:
        d = json.load(open(f))
    except Exception:
        continue
    if not isinstance(d, dict):
        continue
    p = d.get("permissions")
    if not dm and isinstance(p, dict) and isinstance(p.get("defaultMode"), str):
        dm = p["defaultMode"]
    s = d.get("sandbox")
    e = s.get("enabled") if isinstance(s, dict) else None
    if en or e is None:
        continue
    a = s.get("autoAllowBashIfSandboxed")
    en = "true" if e is True else ("false" if e is False else "")
    au = "true" if a is True else ("false" if a is False else "")
print(f"{en}\t{au}\t{dm}")' \
    "${local_dir:+$local_dir/.claude/settings.local.json}" \
    "${launch_local:+$launch_local/.claude/settings.local.json}" \
    "${json_dir:+$json_dir/.claude/settings.json}" \
    "$HOME/.claude/settings.json" 2>/dev/null)
if [ -n "$v" ]; then
    sandbox=${v%%$'\t'*}
    rest=${v#*$'\t'}
    sandbox_auto=${rest%%$'\t'*}
    default_mode=${rest#*$'\t'}
fi

# ---------------------------------------------------------------------------
# 5b. Skipped permissions — a white-on-red `!!! PERMISSIONS SKIPPED !!!` tag
#     ahead of the sandbox tag. The statusLine payload carries no permission
#     mode (Claude Code re-runs this script when the mode changes, but does
#     not say what it is), so two signals stand in for it:
#       - `permissions.defaultMode: bypassPermissions` in the settings walk;
#       - `--dangerously-skip-permissions` or `--permission-mode
#         bypassPermissions` on the command line of an ancestor process
#         (the `claude` that runs this script, through a shell or a wrapper).
#     This script runs outside the Bash sandbox, so `ps` can see them. A mode
#     switched on in-session (shift+tab) is not visible here; the
#     magpie-setup plugin's warning band covers that.
#     Why bypass is discouraged: docs/quick-start/security.md.
# ---------------------------------------------------------------------------
skip_perms=""
[ "$default_mode" = "bypassPermissions" ] && skip_perms=1
if [ -z "$skip_perms" ]; then
    pid=$PPID
    for _ in 1 2 3 4 5 6; do
        case "$pid" in ''|0|1) break ;; esac
        line=$(ps -o ppid= -o args= -p "$pid" 2>/dev/null) || break
        [ -z "$line" ] && break
        args=${line#"${line%%[![:space:]]*}"}
        ppid=${args%%[[:space:]]*}
        args=${args#"$ppid"}
        case "$args" in
            *--dangerously-skip-permissions*|*"--permission-mode bypassPermissions"*|*--permission-mode=bypassPermissions*)
                skip_perms=1
                break
                ;;
        esac
        pid=$ppid
    done
fi

esc=$(printf '\033')
green="${esc}[1;32m"
yellow="${esc}[1;33m"
red="${esc}[1;31m"
reset="${esc}[0m"

if [ "$sandbox" = "true" ]; then
    if [ "$sandbox_auto" = "true" ]; then
        sandbox_tag="${yellow}[sandbox-auto]${reset}"
    else
        sandbox_tag="${green}[sandbox]${reset}"
    fi
else
    sandbox_tag="${red}[NO SANDBOX]${reset}"
fi
if [ -n "$skip_perms" ]; then
    sandbox_tag="${esc}[1;97;41m!!! PERMISSIONS SKIPPED !!!${reset} $sandbox_tag"
fi

model_info=""
[ -n "$model" ] && model_info=" | $model"

# ---------------------------------------------------------------------------
# 6. Emit — sandbox tag leads, then folder / git / PR / model.
# ---------------------------------------------------------------------------
printf '%s %s%s%s%s' "$sandbox_tag" "$folder_out" "$git_info" "$pr_info" "$model_info"
