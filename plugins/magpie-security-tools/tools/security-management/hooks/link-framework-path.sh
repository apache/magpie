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
# `uv run --project <framework>/tools/<tool> …` work unchanged, as well as
# `uvx --from`. Only sandboxed tools may load from this copy; anything run
# outside the sandbox loads from the plugin install.
#
# The cache directory and the version directory are used only when each is a
# real directory owned by the current user (or does not exist yet); otherwise
# the hook leaves them untouched and reports it.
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

# Point symlink "$2" at "$1". `ln -sfn` removes the old link before creating
# the new one, so two sessions starting together can both reach the create and
# the loser fails with "File exists". That loser's goal is already met when the
# link names the same target, so it is a success, not an error. Several
# sessions can race on one link, so it retries a few times before reporting.
point() {
  local attempt
  for attempt in 1 2 3 4 5; do
    ln -sfn "$1" "$2" 2>/dev/null && return 0
    [ -L "$2" ] && [ "$(readlink "$2")" = "$1" ] && return 0
  done
  ln -sfn "$1" "$2"
}

version="$(sed -n 's/^ *"version": *"\([^"]*\)".*/\1/p' "$root/.claude-plugin/plugin.json" 2>/dev/null | head -n 1)"
[ -n "$version" ] || version="unversioned"
stable_dir="$HOME/.claude/magpie"
stable="$stable_dir/security-tools"
if [ -e "$stable" ] && [ ! -L "$stable" ]; then
  echo "magpie-security-tools: $stable exists and is not a symlink; not replacing it" >&2
elif [ ! -L "$stable" ] || [ "$(readlink "$stable")" != "$root/tools" ]; then
  mkdir -p "$stable_dir"
  point "$root/tools" "$stable"
fi

base="$HOME/.cache/apache-magpie/framework"
target="$base/$version"
link="$base/current"

# A directory the hook may create, replace or materialise into: absent, or a
# real directory (not a symlink) owned by the current user.
usable_dir() {
  [ -L "$1" ] && return 1
  [ -e "$1" ] || return 0
  [ -d "$1" ] && [ -O "$1" ]
}
for dir in "$base" "$target"; do
  if ! usable_dir "$dir"; then
    echo "magpie-security-tools: $dir is a symlink, not a directory, or owned by another user; leaving it untouched" >&2
    exit 0
  fi
done

if [ ! -f "$target/.complete" ]; then
  mkdir -p "$base"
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
  trap 'rm -rf "$lock" 2>/dev/null || true' EXIT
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
point "$target" "$link"
