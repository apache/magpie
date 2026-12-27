#!/bin/bash -p
# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
#
# Session-start hook for the magpie-vetted-ops plugin.
#
# Points the fixed path ~/.claude/magpie/vetted-ops at the dispatcher inside the
# installed plugin version, and ~/.claude/magpie/skill-lock at the write lock the
# batch skills take before posting (it ships here because this plugin is on every
# install; skills run the sandbox-readable copy made below, and the link stays for
# skills of an older version). The permission `allow` rule and the sandbox exclusion
# for `vetted-op-read` name that fixed path, so neither needs a wildcard where the
# plugin version sits. A `*` there also matches spaces: a command with extra `uv`
# options spliced in at that position would be approved without a prompt, and
# would run outside the sandbox.
#
# Runs every session, so a marketplace upgrade moves the link without anyone
# re-pointing it. It only ever replaces a symlink; a real file or directory at
# the path is left alone and reported.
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
# shellcheck source=tools/plugin-links.sh
source "$(dirname "${BASH_SOURCE[0]}")/../../plugin-links.sh"
version="$(plugin_version "$root")"
[ -n "$version" ] || version="unversioned"
link_dir="$HOME/.claude/magpie"

# link_one <name>: point $link_dir/<name> at $root/tools/<name>. Skips a tool this
# plugin version does not carry, and only ever moves a link this plugin made: one
# that is missing or points into this plugin's own cache (any version). A real
# directory (a pinned snapshot's copy) or a link elsewhere (a framework checkout,
# linked by `setup`) is the operator's choice and is left alone, silently.
link_one() {
  local name=$1
  local target="$root/tools/$name"
  local link="$link_dir/$name"
  [ -d "$target" ] || return 0
  mkdir -p "$link_dir"
  advance_link "$target" "$link" "$version" "$root" ln -sfn
}

link_one vetted-ops
link_one skill-lock

# A copy for the commands that run *inside* the sandbox: `vetted-op-checks`, and
# the write lock, which sits in the copy as skill-lock/. The plugin cache behind
# ~/.claude/magpie is read-denied there, so they cannot start from it; ~/.cache is
# readable. The copy is sandbox-writable, which grants nothing: the commands it
# serves run sandboxed, and the checks' record is already documented as keeping an
# agent honest, not as proof. An edited lock can only defeat the coordination it
# provides, which the re-read of each item just before its write already backs up.
# Every command that runs *outside* the sandbox keeps using
# ~/.claude/magpie, which the agent cannot edit. One copy per plugin version.
#
# This hook itself runs outside the sandbox, in a tree the sandbox can write,
# so it never follows what may have been planted there: every directory on the
# way must be a real directory the user owns, the copy is staged in a private
# temporary directory and renamed into place, nothing existing is deleted, and
# the lock's pid file is created exclusively.
[ -d "$root/tools/vetted-ops" ] || exit 0
case "$version" in
  */* | .* ) echo "magpie-vetted-ops: unexpected plugin version '$version'; not copying" >&2; exit 0 ;;
esac
base="$HOME/.cache/apache-magpie/vetted-ops"
target="$base/$version"
current="$base/current"

# real_dir <path>: create it if missing; fail unless it is a real directory the user owns.
real_dir() {
  local dir=$1 owner
  [ -L "$dir" ] && return 1
  # A concurrent session may win mkdir. Check the resulting directory either way.
  [ -d "$dir" ] || mkdir -m 700 "$dir" 2>/dev/null || true
  [ ! -L "$dir" ] && [ -d "$dir" ] || return 1
  # Not `stat`: GNU `stat -f` reports the file system, BSD `stat -c` does not exist.
  # POSIX `find -user` takes a numeric uid on both, and never follows the link
  # checked against above (no -L, no -H).
  owner="$(find "$dir" -maxdepth 0 -user "$(id -u)" -print 2>/dev/null)"
  [ -n "$owner" ]
}
# The copy is staged under ~/.local/state, which no sandbox write rule covers and
# which sits on the same file system as ~/.cache, so publishing is one rename.
stage_root="$HOME/.local/state/apache-magpie"
for dir in "$HOME/.cache" "$HOME/.cache/apache-magpie" "$base" \
  "$HOME/.local" "$HOME/.local/state" "$stage_root"; do
  real_dir "$dir" || { echo "magpie-vetted-ops: $dir is not a plain directory you own; not copying" >&2; exit 0; }
done

# The launcher runs uv with UV_CACHE_DIR pointed here, so a sandboxed command
# cannot influence the environment an outside-sandbox dispatcher starts. Keep
# one directory per plugin version and point `current` at the newest. A real
# directory at `current` is the operator's manual cache and is left alone.
uv_cache="$HOME/.local/share/apache-magpie/vetted-ops/uv-cache"
cache_ready=1
for dir in "$HOME/.local/share" "$HOME/.local/share/apache-magpie" \
  "$HOME/.local/share/apache-magpie/vetted-ops" "$uv_cache"; do
  real_dir "$dir" || cache_ready=
done
if [ -n "$cache_ready" ]; then
  cache_version="$uv_cache/$version"
  if [ ! -e "$cache_version" ] && [ ! -L "$cache_version" ]; then
    mkdir -m 700 "$cache_version" 2>/dev/null || true
  fi
  if [ -d "$cache_version" ] && [ ! -L "$cache_version" ]; then
    current_cache="$uv_cache/current"
    if [ ! -e "$current_cache" ] || [ -L "$current_cache" ]; then
      cache_versions=
      for cache_dir in "$uv_cache"/*; do
        [ -d "$cache_dir" ] && [ ! -L "$cache_dir" ] || continue
        cache_name=${cache_dir##*/}
        case "$cache_name" in
          current | .*) continue ;;
        esac
        cache_versions="$cache_versions$cache_name"$'\n'
      done
      newest_cache=$(printf '%s' "$cache_versions" | newest_version 2>/dev/null || true)
      if [ -n "$newest_cache" ]; then
        # Swap the link in one step, so a launch never finds `current` missing
        # (uv would create a real directory there). `ln -sfn` unlinks first, so it
        # is only the fallback for when the launcher cannot start.
        run_launcher -I -c '
import os, sys
target, link = sys.argv[1], sys.argv[2]
tmp = f"{link}.tmp.{os.getpid()}"
try:
    os.symlink(target, tmp)
    os.replace(tmp, link)
except OSError:
    try:
        os.unlink(tmp)
    except OSError:
        pass
' "$uv_cache/$newest_cache" "$current_cache" 2>/dev/null \
          || ln -sfn "$uv_cache/$newest_cache" "$current_cache" 2>/dev/null || true
      fi
    fi
  fi
fi

# Expected from the home directory, which the sandbox cannot replace, never from $base itself.
base_real="$(cd "$HOME" && pwd -P)/.cache/apache-magpie/vetted-ops"
cd "$base" || exit 0
# Every name below is relative to this directory, held as the working directory.
[ "$(pwd -P)" = "$base_real" ] || { echo "magpie-vetted-ops: $base moved while it was checked; not copying" >&2; exit 0; }
target="$version"
current="current"

if [ -L "$target" ] || { [ -e "$target" ] && [ ! -f "$target/.complete" ]; }; then
  echo "magpie-vetted-ops: $target is not a copy this hook made; leaving it alone" >&2
  exit 0
fi

if [ ! -e "$target" ]; then
  # One installer per version: two sessions starting together must not both publish.
  lock=".lock.$version"
  tries=0
  until mkdir "$lock" 2>/dev/null; do
    owner="$(cat "$lock/pid" 2>/dev/null || true)"
    # A lock whose owner is gone, or one left without a pid for over a minute
    # (an installer killed between the two steps), is reclaimed.
    if { [ -n "$owner" ] && ! kill -0 "$owner" 2>/dev/null; } ||
      { [ -z "$owner" ] && [ -n "$(find "$lock" -maxdepth 0 -mmin +1 2>/dev/null)" ]; }; then
      rm -rf "$lock" # a symlink planted here is removed, never followed
      continue
    fi
    tries=$((tries + 1))
    # Well inside the SessionStart hook's timeout.
    [ "$tries" -lt 20 ] || { echo "magpie-vetted-ops: $lock is held; not copying" >&2; exit 0; }
    sleep 0.2
  done
  (set -C; echo $$ >"$lock/pid") 2>/dev/null || { rm -rf "$lock"; exit 0; }
  staging=""
  trap 'rm -rf "$lock" 2>/dev/null || true; [ -z "$staging" ] || rm -rf "$staging" 2>/dev/null || true' EXIT
  if [ ! -e "$target" ] && [ ! -L "$target" ]; then
    # Staged where the sandbox cannot write, so nothing can be planted in it mid-copy.
    staging="$(mktemp -d "$stage_root/vetted-ops.XXXXXX")"
    cp -R "$root/tools/vetted-ops/." "$staging/"
    [ ! -d "$root/tools/skill-lock" ] || cp -R "$root/tools/skill-lock" "$staging/skill-lock"
    # The plugin cache may be read-only; uvx builds from the copy.
    chmod -R u+w "$staging"
    touch "$staging/.complete"
    # rename(2), never `mv`: it does not follow a symlink planted at the name, and it
    # refuses anything already there instead of moving the copy into it. Python
    # starts through the launcher, which only runs an interpreter the sandbox cannot write.
    [ -x "$launcher" ] || { printf 'magpie-vetted-ops: not copying, the Magpie launcher (magpie-python) is not installed. Run these in your own terminal, then start a new session:\n    uv python install 3.14\n    install -m 0755 %s ~/.local/bin/magpie-python\n' "$root/launcher/magpie-python" >&2; exit 2; }
    if run_launcher -I -c 'import os, sys; os.rename(sys.argv[1], sys.argv[2])' "$staging" "$target" 2>/dev/null; then
      staging=""
    else
      echo "magpie-vetted-ops: could not publish $base_real/$target; not linking it" >&2
      exit 0
    fi
    if [ -L "$target" ] || [ ! -f "$target/.complete" ]; then
      echo "magpie-vetted-ops: $target changed while it was being published; not linking it" >&2
      exit 0
    fi
  fi
fi

if [ -e "$current" ] && [ ! -L "$current" ]; then
  echo "magpie-vetted-ops: $current exists and is not a symlink; not replacing it" >&2
  exit 0
fi
if [ -L "$current" ] && [ "$(readlink "$current")" = "$base/$version" ]; then
  exit 0
fi
advance_link "$base/$version" "$current" "$version" "" ln -sfn
