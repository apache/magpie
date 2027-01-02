#!/bin/bash -p
# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
#
# Session-start hook for the magpie-security-tools plugin.
#
# On a marketplace install there is no framework checkout, so `<framework>` is
# ~/.cache/apache-magpie/framework/current. This hook materialises a copy of the
# plugin's tools/ there, once per plugin version, and points `current` at it.
# The plugin cache itself is read-only to a sandboxed command, and `uv run
# --project` writes a .venv and uv.lock into the project; a copy under ~/.cache
# (readable and writable under the framework's sandbox floor) lets the skills'
# `uv run --project <framework>/tools/<tool> …` work unchanged. The
# security-management recipe uses `uvx --from` instead, which keeps its
# environment in the uv cache and writes nothing into the project, so it also
# runs when `<framework>` names a read-only copy such as the plugin install.
# Only sandboxed tools may load from this copy; anything run outside the
# sandbox loads from the plugin install.
#
# Every directory the hook writes into or under, and each of its parents below
# $HOME, is used only when it is a real directory owned by the current user (or
# does not exist yet); otherwise the hook leaves it untouched and reports it.
# The check runs before the hook starts and again right after each `mkdir -p`
# and right before each `ln`, so a parent swapped for a symbolic link in between
# is caught before anything is written through it. The copy is made from inside
# the framework directory: every file and directory is created new, and no
# symbolic link there is followed.
# A directory on the way that is a symbolic link on purpose (a ~/.cache on
# another disk, say) is accepted when its exact path is listed in
# MAGPIE_TRUSTED_SYMLINK_DIRS (colon-separated) and the link leads to a
# directory the user owns. The variable can come from a shell profile or the
# user's agent settings, but also from the `env` of an opened project's
# committed settings, so it never applies at or under ~/.claude: the stable
# link there is what code outside the sandbox runs from, and it keeps the
# strict check. The opt-out can only relax the path to the writable copy,
# which only sandboxed tools load from. Each refusal is reported on stderr
# and, as a `systemMessage`, on stdout, so the user sees it when the session
# starts.
#
# Runs every session, so a marketplace upgrade materialises the new version and
# moves the link without anyone re-pointing it. It only ever replaces a symlink;
# a real file or directory at `current` is left alone and reported.
#
# It also keeps ~/.claude/magpie/security-tools pointing at the plugin's own
# tools/ in the plugin cache. That is the fixed path the secure setup excludes
# `cve-tool` from the sandbox on
# (`~/.claude/magpie/security-tools/cve-tool/launcher/cve-tool …`), since cve-tool
# needs the CVE tool's session under ~/.config/apache-magpie. It names the whole
# tools/ directory because cve-tool's dependencies are sibling tools found by
# relative path. Unlike the writable copy above, the plugin cache and
# ~/.claude/magpie are denied to the agent's edits, so the code that runs
# outside the sandbox cannot be changed from inside it.
#
# The hook runs outside the sandbox, so the session environment does not choose
# what runs: the plugin starts it with a fixed bash in privileged mode, and its
# helpers come from the fixed system PATH below (the last entry is NixOS's
# system profile). `run_launcher` in plugin-links.sh starts the Python launcher.
set -euo pipefail
PATH=/usr/bin:/bin:/usr/sbin:/sbin:/run/current-system/sw/bin
export PATH

# Drain any event JSON delivered on stdin (unused).
cat >/dev/null 2>&1 || true

root="${CLAUDE_PLUGIN_ROOT:-${PLUGIN_ROOT:-}}"
[ -n "$root" ] || exit 0
[ -d "$root/tools" ] || exit 0

# Messages for the user, shown together when the hook exits.
notes=""
json_escape() {
  local s="$1"
  s="${s//\\/\\\\}"
  s="${s//\"/\\\"}"
  s="${s//$'\n'/\\n}"
  s="${s//$'\t'/\\t}"
  printf '%s' "$s"
}
report() {
  echo "magpie-security-tools: $1" >&2
  notes="${notes:+$notes }$1"
}
emit_notes() {
  [ -n "$notes" ] || return 0
  printf '{"systemMessage": "magpie-security-tools: %s"}\n' "$(json_escape "$notes")"
}
trap emit_notes EXIT

# no_opt_out <path>: <path> is at or under ~/.claude, where
# MAGPIE_TRUSTED_SYMLINK_DIRS never applies.
no_opt_out() {
  case "$1" in "$HOME/.claude" | "$HOME/.claude/"*) return 0 ;; esac
  return 1
}

# trusted_link <path>: <path> is listed in MAGPIE_TRUSTED_SYMLINK_DIRS, and
# is not at or under ~/.claude.
trusted_link() {
  local entry
  local -a entries
  no_opt_out "$1" && return 1
  IFS=: read -r -a entries <<<"${MAGPIE_TRUSTED_SYMLINK_DIRS:-}"
  for entry in ${entries[@]+"${entries[@]}"}; do
    case "$entry" in "~/"*) entry="$HOME/${entry#"~/"}" ;; esac
    entry="${entry%/}"
    [ -n "$entry" ] && [ "$entry" = "$1" ] && return 0
  done
  return 1
}

# safe_dirs <dir>: every directory from just below $HOME down to <dir> is
# absent, or a directory owned by the current user that is not a symbolic link
# (or is one listed in MAGPIE_TRUSTED_SYMLINK_DIRS). $HOME itself is the
# account's own choice and is not checked. A path outside $HOME is refused.
# On a refusal, bad_path names the directory that failed. Otherwise, when <dir>
# exists, real_path is where it is, with only the listed links followed.
bad_path=""
real_path=""
safe_dirs() {
  local dir="$1" rest part path="$HOME"
  local -a parts
  bad_path="$dir"
  real_path="$(cd "$HOME" && pwd -P)" || return 1
  case "$dir" in "$HOME"/*) rest="${dir#"$HOME"/}" ;; *) return 1 ;; esac
  # Split on "/" without glob expansion of the parts.
  IFS=/ read -r -a parts <<<"$rest"
  for part in ${parts[@]+"${parts[@]}"}; do
    [ -n "$part" ] || continue
    path="$path/$part"
    bad_path="$path"
    if [ -L "$path" ] && ! trusted_link "$path"; then
      return 1
    fi
    [ -e "$path" ] || return 0
    [ -d "$path" ] && [ -O "$path" ] || return 1
    if [ -L "$path" ]; then
      real_path="$(cd "$path" && pwd -P)" || return 1
    else
      real_path="$real_path/$part"
    fi
  done
}

# Point symlink "$2" at "$1". `ln -sfn` removes the old link before creating
# the new one, so two sessions starting together can both reach the create and
# the loser fails with "File exists". That loser's goal is already met when the
# link names the same target, so it is a success, not an error. Several
# sessions can race on one link, so it retries a few times before reporting.
point() {
  local attempt
  for attempt in 1 2 3 4 5; do
    unsafe_parent "$(dirname "$2")" && return 1
    ln -sfn "$1" "$2" 2>/dev/null && return 0
    [ -L "$2" ] && [ "$(readlink "$2")" = "$1" ] && return 0
  done
  unsafe_parent "$(dirname "$2")" && return 1
  ln -sfn "$1" "$2"
}

# unsafe_parent <dir>: report and succeed when <dir> fails `safe_dirs`.
unsafe_parent() {
  safe_dirs "$1" && return 1
  if [ -L "$bad_path" ] && no_opt_out "$bad_path"; then
    report "$bad_path is a symbolic link, so $1 was left untouched and Magpie's framework tools may not be found. Paths under $HOME/.claude must be real directories; replace the link with the directory it points at and start a new session."
  elif [ -L "$bad_path" ]; then
    report "$bad_path is a symbolic link, so $1 was left untouched and Magpie's framework tools may not be found. If you made that link on purpose, list it in MAGPIE_TRUSTED_SYMLINK_DIRS (colon-separated, e.g. export MAGPIE_TRUSTED_SYMLINK_DIRS=\"$bad_path\" in your shell profile) and start a new session."
  else
    report "$bad_path is not a directory or is owned by another user, so $1 was left untouched and Magpie's framework tools may not be found."
  fi
}

# shellcheck source=tools/plugin-links.sh
source "$(dirname "${BASH_SOURCE[0]}")/../../plugin-links.sh"
version="$(plugin_version "$root")"
[ -n "$version" ] || version="unversioned"
# cve-tool's launcher runs uv with UV_CACHE_DIR pointed here.
[ ! -d "$root/tools/cve-tool/launcher" ] || publish_uv_cache cve-tool "$version"
stable_dir="$HOME/.claude/magpie"
stable="$stable_dir/security-tools"
if unsafe_parent "$stable_dir"; then
  :
elif [ -e "$stable" ] && [ ! -L "$stable" ]; then
  echo "magpie-security-tools: $stable exists and is not a symlink; not replacing it" >&2
elif [ ! -L "$stable" ] || [ "$(readlink "$stable")" != "$root/tools" ]; then
  mkdir -p "$stable_dir"
  if ! unsafe_parent "$stable_dir"; then
    advance_link "$root/tools" "$stable" "$version" "$root" point || true
  fi
fi

base="$HOME/.cache/apache-magpie/framework"
target="$base/$version"
link="$base/current"

# The version directory, and every directory above it below $HOME, may be
# created, replaced or materialised into only when it passes `safe_dirs`.
unsafe_parent "$target" && exit 0
mkdir -p "$base"
unsafe_parent "$base" && exit 0
# From here on every name is relative to this directory, held as the working
# directory, so a parent replaced later does not move the writes elsewhere.
cd "$base" || exit 0
[ "$(pwd -P)" = "$real_path" ] || {
  report "$base changed while it was checked, so it was left untouched and Magpie's framework tools may not be found."
  exit 0
}

# Copies the framework files of the plugin root (first argument) into the
# directory of that version (second argument) under the working directory.
# Each file and directory is created new, through its opened parent, and never
# through a symbolic link. The copy is built under a name of its own and then
# renamed into place, on the same file system wherever the cache is.
copy_framework='
import os, shutil, sys, uuid

root, version = sys.argv[1:]


def create(name, parent, mode=0o644):
    return os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode, dir_fd=parent)


def make_dir(name, parent):
    os.mkdir(name, 0o755, dir_fd=parent)
    return os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)


def copy(source, name, parent):
    folder = make_dir(name, parent)
    try:
        with os.scandir(source) as entries:
            for entry in entries:
                if entry.is_symlink():
                    os.symlink(os.readlink(entry.path), entry.name, dir_fd=folder)
                elif entry.is_dir():
                    copy(entry.path, entry.name, folder)
                else:
                    # The plugin cache may be read-only; uv writes beside each project.
                    mode = entry.stat().st_mode & 0o777 | 0o600
                    with open(entry.path, "rb") as src, open(create(entry.name, folder, mode), "wb") as dst:
                        shutil.copyfileobj(src, dst)
    finally:
        os.close(folder)


here = os.open(".", os.O_RDONLY | os.O_DIRECTORY)
staging = f".staging.{uuid.uuid4().hex}"
try:
    top = make_dir(staging, here)
    # Besides tools/: the files a tool reads framework-relative (the default
    # schema of audit-report under plugins/magpie-release-management/), and the
    # organization manifests a project inherits keys from (org_manifest_chain in
    # release-config looks for them under the framework root).
    for part in ("tools", "plugins", "organizations"):
        if os.path.isdir(os.path.join(root, part)):
            copy(os.path.join(root, part), part, top)
    os.close(create(".complete", top))
    # Only an incomplete leftover can be here, and nothing is using it.
    if os.path.lexists(version):
        shutil.rmtree(version)
    os.rename(staging, version)
except OSError as error:
    shutil.rmtree(staging, ignore_errors=True)
    sys.exit(str(error))
'

if [ ! -f "$version/.complete" ]; then
  if [ ! -x "$launcher" ]; then
    report "the Magpie launcher (~/.local/bin/magpie-python) is not installed, so the framework tools were not copied to $target. In your own terminal, run \`uv python install 3.14\` and install the launcher as \`/magpie-setup:upgrade\` shows, then start a new session."
    exit 0
  fi
  # One installer per version: two sessions starting together must not both
  # replace the tree, or the second deletes one the first is already using.
  lock=".lock.$version"
  tries=0
  # The pid file decides who holds the lock: two concurrent `mkdir` calls can
  # both succeed on Ubuntu 26.04. It is created new, inside the directory just
  # made: `set -C` refuses a file or link that is already there.
  until mkdir "$lock" 2>/dev/null &&
    (cd "$lock" && [ "$(pwd -P)" = "$real_path/$lock" ] && set -C && echo $$ >pid) 2>/dev/null; do
    if [ -L "$lock" ] || [ -L "$lock/pid" ]; then
      rm -rf "$lock" # removes a link, never follows it
      report "$base/$lock changed while it was taken, so the framework tools were not copied to $target. Start a new session to try again."
      exit 0
    fi
    # An installer killed mid-copy leaves its lock behind: reclaim it once its
    # owner is gone, or after a minute without a pid, so no later session is
    # locked out of this version.
    owner="$(cat "$lock/pid" 2>/dev/null || true)"
    if { [ -n "$owner" ] && ! kill -0 "$owner" 2>/dev/null; } ||
      { [ -z "$owner" ] && [ -n "$(find "$lock" -maxdepth 0 -mmin +1 2>/dev/null)" ]; }; then
      rm -rf "$lock"
      continue
    fi
    tries=$((tries + 1))
    [ "$tries" -lt 50 ] || { echo "magpie-security-tools: $base/$lock is held; not materialising" >&2; exit 0; }
    sleep 0.2
  done
  trap 'rm -rf "$lock" 2>/dev/null || true; emit_notes' EXIT
  if [ ! -f "$version/.complete" ]; then
    if ! problem="$(run_launcher -I -c "$copy_framework" "$root" "$version" 2>&1)"; then
      report "the framework tools were not copied to $target: $problem"
      exit 0
    fi
  fi
fi

if [ -e current ] && [ ! -L current ]; then
  echo "magpie-security-tools: $link exists and is not a symlink; not replacing it" >&2
  exit 0
fi
if [ -L current ] && [ "$(readlink current)" = "$target" ]; then
  exit 0
fi
unsafe_parent "$target" && exit 0
advance_link "$target" current "$version" "" ln -sfn || exit 0
