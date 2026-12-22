#!/usr/bin/env bash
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
# and right before each `ln` and `mv`, so a parent swapped for a symbolic link
# in between is caught before anything is written through it.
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
# `cve-tool` from the sandbox on (`uvx --from
# ~/.claude/magpie/security-tools/cve-tool cve-tool …`), since cve-tool needs
# the CVE tool's session under ~/.config/apache-magpie. It names the whole
# tools/ directory because cve-tool's dependencies are sibling tools found by
# relative path. Unlike the writable copy above, the plugin cache and
# ~/.claude/magpie are denied to the agent's edits, so the code that runs
# outside the sandbox cannot be changed from inside it.
set -euo pipefail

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
# On a refusal, bad_path names the directory that failed.
bad_path=""
safe_dirs() {
  local dir="$1" rest part path="$HOME"
  local -a parts
  bad_path="$dir"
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

if [ ! -f "$target/.complete" ]; then
  mkdir -p "$base"
  unsafe_parent "$base" && exit 0
  # One installer per version: two sessions starting together must not both
  # replace the tree, or the second deletes one the first is already using.
  lock="$base/.lock.$version"
  tries=0
  until mkdir "$lock" 2>/dev/null; do
    # An installer killed mid-copy leaves its lock behind: reclaim it once its
    # owner is gone, so no later session is locked out of this version.
    owner="$(cat "$lock/pid" 2>/dev/null || true)"
    if [ -n "$owner" ] && ! kill -0 "$owner" 2>/dev/null; then
      rm -rf "$lock"
      continue
    fi
    tries=$((tries + 1))
    [ "$tries" -lt 50 ] || { echo "magpie-security-tools: $lock is held; not materialising" >&2; exit 0; }
    sleep 0.2
  done
  echo $$ >"$lock/pid"
  trap 'rm -rf "$lock" 2>/dev/null || true; emit_notes' EXIT
  if [ ! -f "$target/.complete" ]; then
    staging="$(mktemp -d "$base/.staging.XXXXXX")"
    cp -R "$root/tools" "$staging/tools"
    # Framework files a tool reads framework-relative (audit-report's default
    # schema under plugins/magpie-release-management/) ship at the same path.
    if [ -d "$root/plugins" ]; then
      cp -R "$root/plugins" "$staging/plugins"
    fi
    # The organization manifests a project inherits keys from (release-config's
    # org_manifest_chain looks for them under the framework root).
    if [ -d "$root/organizations" ]; then
      cp -R "$root/organizations" "$staging/organizations"
    fi
    # The plugin cache may be read-only; uv writes a .venv and uv.lock beside each project.
    chmod -R u+w "$staging"
    touch "$staging/.complete"
    # Only an incomplete leftover can be here, and nothing is using it.
    unsafe_parent "$target" && exit 0
    rm -rf "$target"
    mv "$staging" "$target"
  fi
fi

if [ -e "$link" ] && [ ! -L "$link" ]; then
  echo "magpie-security-tools: $link exists and is not a symlink; not replacing it" >&2
  exit 0
fi
if [ -L "$link" ] && [ "$(readlink "$link")" = "$target" ]; then
  exit 0
fi
unsafe_parent "$target" && exit 0
advance_link "$target" "$link" "$version" "" point || exit 0
