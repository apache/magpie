#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
#
# Shared by the three SessionStart hooks that keep fixed paths. They run before a Python launcher
# is necessarily available, including on macOS without GNU sort. Each hook sets
# its fixed PATH before it sources this file.

# The launcher is started from the path it is installed at. It looks uv up on
# PATH, so it also gets the places uv is installed to, after the system's own.
launcher="$HOME/.local/bin/magpie-python"
run_launcher() {
  PATH="$PATH:$HOME/.local/bin:/usr/local/bin:/opt/homebrew/bin:/opt/local/bin:/home/linuxbrew/.linuxbrew/bin:$HOME/.cargo/bin:$HOME/.nix-profile/bin" \
    "$launcher" "$@"
}

plugin_version() {
  local manifest="$1/.claude-plugin/plugin.json"
  [ -f "$manifest" ] || return 0
  sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$manifest" | head -n 1
}

# Dotted release numbers with an optional .devN. Compare numerically, with
# a final release above its dev builds. Prefer known versions to unknown ones.
newest_version() {
  awk '
    function parse(v, out,   n, parts, i, nrel) {
      n = split(v, parts, ".")
      nrel = n
      out["dev"] = -1
      if (n > 1 && substr(parts[n], 1, 3) == "dev") {
        if (substr(parts[n], 4) !~ /^[0-9]+$/) return 0
        out["dev"] = substr(parts[n], 4) + 0
        nrel = n - 1
      }
      for (i = 1; i <= nrel; i++) {
        if (parts[i] !~ /^[0-9]+$/) return 0
        out[i] = parts[i] + 0
      }
      out["n"] = nrel
      return 1
    }
    function cmp(a, b,   A, B, n, i, x, y, oka, okb) {
      oka = parse(a, A)
      okb = parse(b, B)
      if (oka && !okb) return 1
      if (!oka && okb) return -1
      if (!oka && !okb) {
        if (a < b) return -1
        if (a > b) return 1
        return 0
      }
      n = A["n"] > B["n"] ? A["n"] : B["n"]
      for (i = 1; i <= n; i++) {
        x = i <= A["n"] ? A[i] : 0
        y = i <= B["n"] ? B[i] : 0
        if (x < y) return -1
        if (x > y) return 1
      }
      if (A["dev"] < 0 && B["dev"] < 0) return 0
      if (A["dev"] < 0) return 1
      if (B["dev"] < 0) return -1
      if (A["dev"] < B["dev"]) return -1
      if (A["dev"] > B["dev"]) return 1
      return 0
    }
    BEGIN { best = "" }
    {
      if (best == "" || cmp($0, best) > 0) best = $0
    }
    END { if (best != "") print best }
  '
}

# A complete cache can outlive an uninstall. Only allow a downgrade when
# Claude lists this session's install and no scope still has the old version.
# Return 0 when it was removed, 1 when it is still installed, and 2 when that
# cannot be checked (no launcher, or no usable record of this install): the
# caller then keeps the on-disk comparison and says so.
version_was_removed() {
  local registry="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/plugins/installed_plugins.json"
  local root="${CLAUDE_PLUGIN_ROOT:-}" result
  [ -n "$root" ] && [ -f "$registry" ] || return 2
  result=$(run_launcher -I -S -c '
import json, sys
registry, root, previous = sys.argv[1:]
with open(registry, encoding="utf-8") as stream:
    plugins = json.load(stream)["plugins"]
for installs in plugins.values():
    if any(entry.get("installPath") == root for entry in installs):
        if all(entry.get("version") and entry["version"] != previous for entry in installs):
            print("removed")
        elif any(entry.get("version") == previous for entry in installs):
            print("installed")
        break
' "$registry" "$root" "$1" 2>/dev/null) || return 2
  case "$result" in
    removed) return 0 ;;
    installed) return 1 ;;
    *) return 2 ;;
  esac
}

# advance_link TARGET LINK VERSION PLUGIN_ROOT COMMAND [ARG...]
# A stable link names a tool in a sibling plugin install. A cache link
# (empty PLUGIN_ROOT) names a completed copy beside the link itself.
# Serialize the comparison and update across versions, independently of
# the per-version copy locks. A subshell keeps the caller's EXIT trap intact.
advance_link() (
  local destination=$1 link=$2 version=$3 plugin_root=$4
  shift 4
  local lock="$link.lock" tries=0 old old_version old_root suffix copy removed=0
  if [ -L "$link" ] && [ "$(readlink "$link")" = "$destination" ]; then
    return 0
  fi
  # A file created exclusively, not a directory: two concurrent `mkdir` calls
  # can both succeed on Ubuntu 26.04. The tests before it keep the redirection
  # from opening a pipe or device that is already there.
  until [ ! -e "$lock" ] && [ ! -L "$lock" ] && (set -C; : >"$lock") 2>/dev/null; do
    # A killed hook may have left its lock behind; an older version's is an
    # empty directory.
    if [ -n "$(find "$lock" -maxdepth 0 -mmin +1 -print 2>/dev/null)" ]; then
      rm -f "$lock" 2>/dev/null || rmdir "$lock" 2>/dev/null || true
    fi
    tries=$((tries + 1))
    [ "$tries" -lt 40 ] || { echo "magpie: $lock is held; leaving $link alone" >&2; return 0; }
    sleep 0.05
  done
  trap 'rm -f "$lock" 2>/dev/null || true' EXIT

  if [ -L "$link" ]; then
    old=$(readlink "$link") || return 0
    [ "$old" != "$destination" ] || return 0
    old_version=
    if [ -n "$plugin_root" ]; then
      # Keep working operator links, but repair dangling ones.
      suffix=${destination#"$plugin_root"}
      old_root=${old%"$suffix"}
      if [ -e "$link" ]; then
        [ "$old_root" != "$old" ] && [ "${old_root%/*}" = "${plugin_root%/*}" ] || return 0
        old_version=$(plugin_version "$old_root")
      fi
    else
      # Never follow a link out of the sandbox-writable cache. Use the
      # caller's relative path when it has pinned the directory with cd.
      copy=${link%current}${old##*/}
      if [[ ${old##*/} =~ ^[0-9] ]] && [ "${old%/*}" = "${destination%/*}" ] &&
        [ ! -L "$copy" ] && [ ! -L "$copy/.complete" ] && [ -f "$copy/.complete" ]; then
        old_version=${old##*/}
      fi
    fi
    if [ -n "$old_version" ] &&
      [ "$(printf '%s\n' "$old_version" "$version" | newest_version)" = "$old_version" ]; then
      version_was_removed "$old_version" || removed=$?
      if [ "$removed" -eq 2 ]; then
        case "$link" in /*) ;; *) link="$PWD/$link" ;; esac
        echo "magpie: cannot check whether $old_version is still installed; $link stays on it, not $version" >&2
      fi
      [ "$removed" -eq 0 ] || return 0
    fi
  elif [ -e "$link" ]; then
    return 0
  fi
  "$@" "$destination" "$link"
)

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

# publish_uv_cache TOOL VERSION: the protected uv cache a tool's launcher runs uv on,
# so a sandboxed command cannot influence the environment a command outside the
# sandbox starts. Keep one directory per plugin version and point `current` at
# the newest. A real directory at `current` is the operator's manual cache and is
# left alone. Never fails: without the cache the launcher refuses to run and
# names the command that creates it.
publish_uv_cache() {
  local base="$HOME/.local/share/apache-magpie" version=$2 dir name versions="" newest
  local cache="$base/$1/uv-cache"
  local current="$cache/current"
  case "$version" in */* | .* | "") return 0 ;; esac
  for dir in "$HOME/.local" "$HOME/.local/share" "$base" "$base/$1" "$cache"; do
    real_dir "$dir" || return 0
  done
  if [ ! -e "$cache/$version" ] && [ ! -L "$cache/$version" ]; then
    mkdir -m 700 "$cache/$version" 2>/dev/null || true
  fi
  [ -d "$cache/$version" ] && [ ! -L "$cache/$version" ] || return 0
  [ ! -e "$current" ] || [ -L "$current" ] || return 0
  for dir in "$cache"/*; do
    [ -d "$dir" ] && [ ! -L "$dir" ] || continue
    name=${dir##*/}
    [ "$name" = current ] || versions="$versions$name"$'\n'
  done
  newest=$(printf '%s' "$versions" | newest_version 2>/dev/null || true)
  [ -n "$newest" ] || return 0
  [ "$(readlink "$current" 2>/dev/null || true)" != "$cache/$newest" ] || return 0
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
' "$cache/$newest" "$current" 2>/dev/null \
    || ln -sfn "$cache/$newest" "$current" 2>/dev/null || true
}
