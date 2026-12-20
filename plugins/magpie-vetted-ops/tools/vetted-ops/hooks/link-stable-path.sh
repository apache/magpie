#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
#
# Session-start hook for the magpie-vetted-ops plugin.
#
# Points the fixed path ~/.claude/magpie/vetted-ops at the dispatcher inside the
# installed plugin version, and ~/.claude/magpie/skill-lock at the write lock the
# batch skills take before posting (it ships here because this plugin is on every
# install, and the plugin cache is read-only, so skills run it with `uvx --from`). The permission `allow` rule and the sandbox exclusion
# for `vetted-op-read` name that fixed path, so neither needs a wildcard where the
# plugin version sits. A `*` there also matches spaces: a command with extra `uv`
# options spliced in at that position would be approved without a prompt, and
# would run outside the sandbox.
#
# Runs every session, so a marketplace upgrade moves the link without anyone
# re-pointing it. It only ever replaces a symlink; a real file or directory at
# the path is left alone and reported.
set -euo pipefail

# Drain any event JSON delivered on stdin (unused).
cat >/dev/null 2>&1 || true

root="${CLAUDE_PLUGIN_ROOT:-${PLUGIN_ROOT:-}}"
[ -n "$root" ] || exit 0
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
  if [ -e "$link" ] && [ ! -L "$link" ]; then
    return 0
  fi
  if [ -L "$link" ]; then
    case "$(readlink "$link")" in
      "$target") return 0 ;;
      "$(dirname "$root")"/*) ;;
      *) return 0 ;;
    esac
  fi
  mkdir -p "$link_dir"
  ln -sfn "$target" "$link"
}

link_one vetted-ops
link_one skill-lock

# A copy for `vetted-op-checks`, the one vetted-ops command that runs *inside*
# the sandbox. The plugin cache behind ~/.claude/magpie is read-denied there, so
# that command cannot start from it; ~/.cache is readable. The copy is
# sandbox-writable, which grants nothing: the command it serves runs sandboxed,
# and its record is already documented as keeping an agent honest, not as
# proof. Every command that runs *outside* the sandbox keeps using
# ~/.claude/magpie, which the agent cannot edit. One copy per plugin version.
#
# This hook itself runs outside the sandbox, in a tree the sandbox can write,
# so it never follows what may have been planted there: every directory on the
# way must be a real directory the user owns, the copy is staged in a private
# temporary directory and renamed into place, nothing existing is deleted, and
# the lock's pid file is created exclusively.
[ -d "$root/tools/vetted-ops" ] || exit 0
version="$(sed -n 's/^ *"version": *"\([^"]*\)".*/\1/p' "$root/.claude-plugin/plugin.json" 2>/dev/null | head -n 1)"
case "$version" in
  "" ) version="unversioned" ;;
  */* | .* ) echo "magpie-vetted-ops: unexpected plugin version '$version'; not copying" >&2; exit 0 ;;
esac
base="$HOME/.cache/apache-magpie/vetted-ops"
target="$base/$version"
current="$base/current"

# real_dir <path>: create it if missing; fail unless it is a real directory the user owns.
real_dir() {
  local dir=$1 owner
  [ -L "$dir" ] && return 1
  [ -d "$dir" ] || mkdir -m 700 "$dir" 2>/dev/null || return 1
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
      # Point `current` at the newest installed version, not whichever session
      # ran last: an older session must not move it back after an upgrade.
      # Version strings are dotted release numbers with an optional `.devN`;
      # compare them numerically, with a final release above its dev builds.
      cache_versions=
      for cache_dir in "$uv_cache"/*; do
        [ -d "$cache_dir" ] && [ ! -L "$cache_dir" ] || continue
        cache_name=${cache_dir##*/}
        case "$cache_name" in
          current | .*) continue ;;
        esac
        cache_versions="$cache_versions$cache_name"$'\n'
      done
      newest_cache=$(printf '%s' "$cache_versions" | awk '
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
      ' 2>/dev/null || true)
      if [ -n "$newest_cache" ]; then
        # Swap the link in one step, so a launch never finds `current` missing
        # (uv would create a real directory there). `ln -sfn` unlinks first, so it
        # is only the fallback for when the launcher cannot start.
        magpie-python -I -c '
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
    # The plugin cache may be read-only; uvx builds from the copy.
    chmod -R u+w "$staging"
    touch "$staging/.complete"
    # rename(2), never `mv`: it does not follow a symlink planted at the name, and it
    # refuses anything already there instead of moving the copy into it. Python
    # starts through the launcher, which only runs an interpreter the sandbox cannot write.
    command -v magpie-python >/dev/null 2>&1 || { printf 'magpie-vetted-ops: not copying, the Magpie launcher (magpie-python) is not installed. Run these in your own terminal, then start a new session:\n    uv python install 3.14\n    install -m 0755 %s ~/.local/bin/magpie-python\n' "$root/launcher/magpie-python" >&2; exit 2; }
    if magpie-python -I -c 'import os, sys; os.rename(sys.argv[1], sys.argv[2])' "$staging" "$target" 2>/dev/null; then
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
ln -sfn "$base/$version" "$current"
